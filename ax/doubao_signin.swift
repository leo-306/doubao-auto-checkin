// doubao-ax-signin — 通过 macOS 辅助功能（AX）点击豆包客户端里的「立即签到」
//
// 不读取钥匙串、不读取 Cookie、不注入浏览器：只操作已经登录的客户端界面。
// 输出一行 JSON：
//   {"result":"SUCCESS","report":"签到成功，+200 额度","credit":200,"reward":200}
// result 取值：SUCCESS / ALREADY / PENDING / NEED_AX / NO_CLIENT / NO_WINDOW / ERROR
//
// Build: swiftc -O ax/doubao_signin.swift -o bin/doubao-ax-signin

import Cocoa
import ApplicationServices

let BUNDLE_ID = "com.bot.pc.doubao"
let NODE_LIMIT = 40000

struct Payload: Encodable {
    var result: String
    var report: String
    var credit: Int?
    var reward: Int?
    var detail: String?
    var elapsed_ms: Int
}

func emit(_ p: Payload) -> Never {
    let enc = JSONEncoder()
    enc.outputFormatting = [.withoutEscapingSlashes]
    if let data = try? enc.encode(p), let text = String(data: data, encoding: .utf8) {
        print(text)
    } else {
        print("{\"result\":\"ERROR\",\"report\":\"输出编码失败\",\"elapsed_ms\":0}")
    }
    let code: Int32
    switch p.result {
    case "SUCCESS", "ALREADY", "PENDING": code = 0
    case "NEED_AX": code = 3
    case "NO_CLIENT": code = 4
    case "NO_WINDOW": code = 5
    default: code = 1
    }
    exit(code)
}

let started = Date()

// ---------------------------------------------------------------- AX 基础

func attr(_ el: AXUIElement, _ name: String) -> AnyObject? {
    var value: AnyObject?
    let err = AXUIElementCopyAttributeValue(el, name as CFString, &value)
    return err == .success ? value : nil
}

func str(_ el: AXUIElement, _ name: String) -> String {
    if let v = attr(el, name) as? String, !v.isEmpty { return v }
    return ""
}

/// 元素的可读文案：标题 + 描述 + 值
func label(_ el: AXUIElement) -> String {
    [str(el, "AXTitle"), str(el, "AXDescription"), (attr(el, "AXValue") as? String) ?? ""]
        .filter { !$0.isEmpty }
        .joined(separator: " | ")
}

func role(_ el: AXUIElement) -> String { str(el, "AXRole") }

func actions(_ el: AXUIElement) -> [String] {
    var names: CFArray?
    AXUIElementCopyActionNames(el, &names)
    return (names as? [String]) ?? []
}

/// 全树采集（含窗口），带节点上限，避免异常页面把进程拖死
func harvest(_ app: AXUIElement) -> [AXUIElement] {
    var out: [AXUIElement] = []
    out.reserveCapacity(6000)
    var stack: [(AXUIElement, Int)] = [(app, 0)]
    while let (el, depth) = stack.popLast() {
        if out.count >= NODE_LIMIT { break }
        out.append(el)
        if depth > 40 { continue }
        if let kids = attr(el, "AXChildren") as? [AXUIElement] {
            for k in kids.reversed() { stack.append((k, depth + 1)) }
        }
    }
    return out
}

// ---------------------------------------------------------------- 启动检查

var trusted = AXIsProcessTrusted()
if !trusted {
    // 首次运行时把系统授权弹窗带出来（用户仍需手动勾选）
    let opts = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
    trusted = AXIsProcessTrustedWithOptions(opts)
}
if !trusted {
    emit(Payload(result: "NEED_AX",
                 report: "未获得辅助功能权限：系统设置 → 隐私与安全性 → 辅助功能，勾选运行本脚本的程序（如终端 / python）",
                 credit: nil, reward: nil, detail: "AX_NOT_TRUSTED",
                 elapsed_ms: Int(Date().timeIntervalSince(started) * 1000)))
}

/// 拉起客户端（已安装但没开时用）。open -b 走 LaunchServices，不阻塞在前台。
func launchClient() {
    let task = Process()
    task.executableURL = URL(fileURLWithPath: "/usr/bin/open")
    task.arguments = ["-b", BUNDLE_ID]
    task.standardError = FileHandle.nullDevice
    task.standardOutput = FileHandle.nullDevice
    try? task.run()
    task.waitUntilExit()
}

func findClient() -> NSRunningApplication? {
    NSRunningApplication.runningApplications(withBundleIdentifier: BUNDLE_ID).first
}

var running = findClient()
if running == nil {
    // 进程没起来也顺手拉一把（这一档不是重点，但顺手兜住）
    launchClient()
    let deadline = Date().addingTimeInterval(15)
    while Date() < deadline, running == nil {
        usleep(400_000)
        running = findClient()
    }
}

guard let client = running else {
    emit(Payload(result: "NO_CLIENT",
                 report: "豆包客户端未安装或启动失败（bundle id \(BUNDLE_ID) 未找到）",
                 credit: nil, reward: nil, detail: "NOT_RUNNING",
                 elapsed_ms: Int(Date().timeIntervalSince(started) * 1000)))
}

let app = AXUIElementCreateApplication(client.processIdentifier)

// --check：只自检（权限 + 客户端在线），不读界面、不点击
if CommandLine.arguments.contains("--check") {
    emit(Payload(result: "AX_OK", report: "辅助功能已授权，客户端运行中",
                 credit: nil, reward: nil, detail: "CHECK_ONLY",
                 elapsed_ms: Int(Date().timeIntervalSince(started) * 1000)))
}

// 让 Chromium 立即构建无障碍树；否则冷启动只能读到菜单栏
AXUIElementSetAttributeValue(app, "AXEnhancedUserInterface" as CFString, kCFBooleanTrue as CFTypeRef)

// 窗口最小化时不动它：AXPress 一般不需要可见窗口。
// 真的点不动了再还原（见下方 press 失败分支），避免无谓地把窗口弹到用户脸上。
func unminimizeIfNeeded() {
    var v: CFTypeRef?
    AXUIElementCopyAttributeValue(app, "AXWindows" as CFString, &v)
    for w in (v as? [AXUIElement]) ?? [] {
        if (attr(w, "AXMinimized") as? Bool) == true {
            AXUIElementSetAttributeValue(w, "AXMinimized" as CFString, kCFBooleanFalse)
        }
    }
}

// ---------------------------------------------------------------- 等待界面就绪

func waitForTree(_ timeout: Double, _ predicate: ([AXUIElement]) -> Bool) -> [AXUIElement] {
    let deadline = Date().addingTimeInterval(timeout)
    var nodes: [AXUIElement] = []
    while Date() < deadline {
        nodes = harvest(app)
        if predicate(nodes) { return nodes }
        usleep(300_000)
    }
    return nodes
}

func pressButton(_ nodes: [AXUIElement], _ text: String) -> Bool {
    for el in nodes where role(el) == "AXButton" && label(el).contains(text) {
        if AXUIElementPerformAction(el, kAXPressAction as CFString) == .success { return true }
    }
    return false
}

func contains(_ nodes: [AXUIElement], _ text: String) -> Bool {
    nodes.contains { label($0).contains(text) }
}

// 就绪判据：出现签到按钮，或出现侧栏底部的账号行（说明界面已渲染完）
func windowList() -> [AXUIElement] {
    var v: CFTypeRef?
    AXUIElementCopyAttributeValue(app, "AXWindows" as CFString, &v)
    return (v as? [AXUIElement]) ?? []
}
// 注意：最小化 / 隐藏时 AXMainWindow 会返回 nil，但 AXWindows 仍有元素，
// 所以判断「窗口在不在」必须看数组，否则会把最小化误判成关窗，进而 open 把窗口拉出来。
func hasWindow() -> Bool { !windowList().isEmpty || attr(app, "AXMainWindow") != nil }

func ready(_ list: [AXUIElement]) -> Bool {
    list.contains { el in
        (role(el) == "AXButton" && label(el).contains("立即签到"))
            || (role(el) == "AXPopUpButton" && label(el).contains("免费体验"))
    }
}

// 三轮：只在「没有窗口」时才 open（关窗后进程还在的常见态）。
// 最小化/隐藏不动窗口——open 会把最小化的窗口硬拉出来，属于打扰。
var nodes = harvest(app)
if !hasWindow() {
    launchClient()
    nodes = waitForTree(15.0, ready)
}
if !ready(nodes) {
    nodes = waitForTree(6.0, ready)
}
if !ready(nodes) {
    // 最后手段：还原最小化窗口再等
    unminimizeIfNeeded()
    nodes = waitForTree(6.0, ready)
}
if !hasWindow() && ready(nodes) == false {
    // 仍无窗口：再叫一次，兜住「进程在但窗口没建出来」
    launchClient()
    nodes = waitForTree(8.0, ready)
}

if !hasWindow() {
    emit(Payload(result: "NO_WINDOW",
                 report: "客户端在运行但主窗口打不开（可能被隐藏或正在弹更新框），手动点一下 Dock 图标再试",
                 credit: nil, reward: nil, detail: "NO_MAIN_WINDOW",
                 elapsed_ms: Int(Date().timeIntervalSince(started) * 1000)))
}

// ---------------------------------------------------------------- 判断状态

// 今日奖励额度：「今日签到领  200  额度」。注意：已签后卡片可能仍留在 DOM 里（离屏），
// 所以「卡片存在」不能当作「未签」，只有「立即签到」按钮存在才算未签。
var reward: Int? = nil
if let line = nodes.map(label).first(where: { $0.contains("今日签到领") }) {
    let ns = line as NSString
    if let re = try? NSRegularExpression(pattern: "(\\d{1,6})"),
       let m = re.firstMatch(in: line, range: NSRange(location: 0, length: ns.length)) {
        reward = Int(ns.substring(with: m.range(at: 1)))
    }
}

let hasButton = nodes.contains { role($0) == "AXButton" && label($0).contains("立即签到") }

if !hasButton {
    if !ready(nodes) {
        emit(Payload(result: "PENDING",
                     report: "界面未渲染出签到区域（窗口可能被遮挡或客户端正在加载），稍后重试",
                     credit: nil, reward: reward, detail: "UI_NOT_READY",
                     elapsed_ms: Int(Date().timeIntervalSince(started) * 1000)))
    }
    emit(Payload(result: "ALREADY",
                 report: "今日已签到，无需重复领取",
                 credit: nil, reward: nil, detail: "NO_SIGNIN_BUTTON",
                 elapsed_ms: Int(Date().timeIntervalSince(started) * 1000)))
}

// ---------------------------------------------------------------- 点击签到

// --dry：只看状态，不点击（供 status 用）
if CommandLine.arguments.contains("--dry") {
    emit(Payload(result: "PENDING",
                 report: "今日尚未签到（有「立即签到」按钮）",
                 credit: nil, reward: reward, detail: "DRY_RUN",
                 elapsed_ms: Int(Date().timeIntervalSince(started) * 1000)))
}

var pressed = pressButton(nodes, "立即签到")
if !pressed {
    // 点不动才还原窗口（最小化/隐藏状态下个别版本会拒绝 AXPress），然后再点一次
    unminimizeIfNeeded()
    usleep(600_000)
    nodes = harvest(app)
    pressed = pressButton(nodes, "立即签到")
}

guard pressed else {
    emit(Payload(result: "ERROR",
                 report: "找到「立即签到」按钮但点击失败（可能窗口已被遮挡）",
                 credit: nil, reward: reward, detail: "PRESS_FAILED",
                 elapsed_ms: Int(Date().timeIntervalSince(started) * 1000)))
}

// 等待成功证据：出现「签到成功」提示，或按钮/卡片消失
var success = false
let deadline = Date().addingTimeInterval(15)
while Date() < deadline {
    usleep(400_000)
    let after = harvest(app)
    let stillHasButton = after.contains { role($0) == "AXButton" && label($0).contains("立即签到") }
    if contains(after, "签到成功") || contains(after, "领取成功") || !stillHasButton {
        success = true
        break
    }
}

let elapsed = Int(Date().timeIntervalSince(started) * 1000)

if success {
    let gain = reward.map { "+\($0) 额度" } ?? "额度已到账"
    emit(Payload(result: "SUCCESS",
                 report: "签到成功，\(gain)",
                 credit: nil, reward: reward, detail: "CLICKED",
                 elapsed_ms: elapsed))
}

emit(Payload(result: "ERROR",
             report: "已点击「立即签到」，但 15 秒内没看到「签到成功」提示，请手动确认",
             credit: nil, reward: reward, detail: "UNCONFIRMED",
             elapsed_ms: elapsed))
