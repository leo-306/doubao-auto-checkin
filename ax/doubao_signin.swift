// doubao-ax-signin — 通过 macOS 辅助功能（AX）点击豆包客户端里的「立即签到」
//
// 不读取钥匙串、不读取 Cookie、不注入浏览器：只操作已经登录的客户端界面。
// 输出一行 JSON：
//   {"result":"SUCCESS","report":"签到成功，+200 额度","reward":200,"evidence":"..."}
// result 取值：SUCCESS / ALREADY / PENDING / UNCONFIRMED / NEED_AX / NO_CLIENT / NO_WINDOW / ERROR
//
// 三条实测得到的事实（决定了下面的判据）：
// 1. 豆包是 Chromium 内嵌页面。窗口不在前台时 AXPress 返回 .success 但界面毫无反应——
//    这就是「定时任务报成功、实际没签到」的根因：任务在后台跑，点击是空操作。
//    所以点击前必须把客户端切到前台，切不过去就报错，不许假装点过。
// 2. 「立即签到」按钮消失不能当成功。面板重渲染、消息卡片被虚拟列表卸载、
//    窗口被销毁都会让按钮消失，而此时服务端结果还没回来。
//    成功 = 按钮连续消失一段时间（树健康时才算）或出现明确成功文案。
// 3. 额度数字「200」在 AX 树里是「今日签到领」「200」「 额度」三个独立节点，
//    不在同一个 label 里，必须按兄弟节点找。
//
// 用法：
//   doubao-ax-signin            真签到
//   doubao-ax-signin --dry      只看状态，不点击
//   doubao-ax-signin --check    只自检权限与客户端
//   doubao-ax-signin --dump     打印整棵 AX 树的可读文案（排错用，不点击）
//   doubao-ax-signin --trace    点击后逐次采样打到 stderr（排错用）
//
// Build: swiftc -O ax/doubao_signin.swift -o bin/doubao-ax-signin

import Cocoa
import ApplicationServices

let BUNDLE_ID = "com.bot.pc.doubao"
let NODE_LIMIT = 60000
let SNAPSHOT_LIMIT = 60
/// 树节点少于这个数，说明窗口/渲染树被销毁了，此时「看不到按钮」不能当证据
let HEALTHY_MIN_NODES = 300
/// 按钮连续消失多久才算「签到了」（秒）
let GONE_CONFIRM_SECONDS = 6.0

struct Probe: Encodable {
    var text: String
    var x: Int
    var y: Int
    var w: Int
    var h: Int
}

struct Payload: Encodable {
    var result: String
    var report: String
    var credit: Int?
    var reward: Int?
    var detail: String?
    var elapsed_ms: Int
    var evidence: String?
    var snapshot: [String]?
    var probe: [Probe]?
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
    case "UNCONFIRMED": code = 2
    case "NEED_AX": code = 3
    case "NO_CLIENT": code = 4
    case "NO_WINDOW": code = 5
    default: code = 1
    }
    exit(code)
}

func elapsedMs(_ started: Date) -> Int { Int(Date().timeIntervalSince(started) * 1000) }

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
func ident(_ el: AXUIElement) -> String { str(el, "AXIdentifier") }
func isEnabled(_ el: AXUIElement) -> Bool { (attr(el, "AXEnabled") as? Bool) ?? true }

func actions(_ el: AXUIElement) -> [String] {
    var names: CFArray?
    AXUIElementCopyActionNames(el, &names)
    return (names as? [String]) ?? []
}

func asAX(_ o: AnyObject?) -> AXUIElement? {
    guard let o = o, CFGetTypeID(o) == AXUIElementGetTypeID() else { return nil }
    return unsafeBitCast(o, to: AXUIElement.self)
}

func asAXValue(_ o: AnyObject?) -> AXValue? {
    guard let o = o, CFGetTypeID(o) == AXValueGetTypeID() else { return nil }
    return unsafeBitCast(o, to: AXValue.self)
}

func axPoint(_ el: AXUIElement, _ name: String) -> CGPoint? {
    guard let v = asAXValue(attr(el, name)) else { return nil }
    var p = CGPoint.zero
    if AXValueGetType(v) == .cgPoint, AXValueGetValue(v, .cgPoint, &p) { return p }
    return nil
}

func axSize(_ el: AXUIElement) -> CGSize? {
    guard let v = asAXValue(attr(el, "AXSize")) else { return nil }
    var s = CGSize.zero
    if AXValueGetType(v) == .cgSize, AXValueGetValue(v, .cgSize, &s) { return s }
    return nil
}

func frameOf(_ el: AXUIElement) -> CGRect? {
    guard let p = axPoint(el, "AXPosition"), let s = axSize(el) else { return nil }
    return CGRect(origin: p, size: s)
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

func labels(_ nodes: [AXUIElement]) -> Set<String> {
    var s = Set<String>()
    for n in nodes {
        let l = label(n)
        if !l.isEmpty { s.insert(l) }
    }
    return s
}

/// 点击之后才出现的文案（与点击前的集合做差），静态文案不能当证据
func freshNodes(_ nodes: [AXUIElement], _ before: Set<String>) -> [AXUIElement] {
    var seen = Set<String>()
    var out: [AXUIElement] = []
    for n in nodes {
        let l = label(n)
        if l.isEmpty || before.contains(l) || seen.contains(l) { continue }
        seen.insert(l)
        out.append(n)
    }
    return out
}

func findSigninButton(_ nodes: [AXUIElement]) -> AXUIElement? {
    for el in nodes where role(el) == "AXButton" && label(el).contains("立即签到") {
        return el
    }
    return nil
}

/// 签到卡片本体。只认短文案节点：卡片里是「今日签到领」「200」「 额度」这种碎片，
/// 而聊天记录里出现的同名长句（用户可能正好在聊签到）不能被当成卡片。
func findCard(_ nodes: [AXUIElement]) -> AXUIElement? {
    for el in nodes {
        let t = label(el).trimmingCharacters(in: .whitespacesAndNewlines)
        if t.isEmpty || t.count > 14 { continue }
        if t.contains("今日签到领") || t == "额度可用于完成工作任务" { return el }
    }
    return nil
}

/// 已签文案。只认签到卡片里的短状态词：聊天记录/会话列表里可能出现
/// “确认已经签到成功”“今日已签到，连续 5 天”这类长句，必须排除，
/// 否则会被误判成已签。
func findSignedText(_ nodes: [AXUIElement]) -> String? {
    let keys = ["今日已签到", "已签到", "今日已领", "明天再来", "明日再来", "已经签到"]
    let banned = ["\"", "“", "”", "：", ":", "，", ",", "。", "！", "!", "？", "?"]
    for el in nodes {
        let t = label(el).trimmingCharacters(in: .whitespacesAndNewlines)
        if t.isEmpty || t.count > 8 { continue }
        if banned.contains(where: { t.contains($0) }) { continue }
        if keys.contains(t) { return t }
    }
    return nil
}

/// 签到卡片的额度数值：数字是独立节点，要在「今日签到领」附近的兄弟节点里找。
func parseReward(_ nodes: [AXUIElement]) -> Int? {
    let labs = nodes.map { label($0).trimmingCharacters(in: .whitespacesAndNewlines) }
    for (i, l) in labs.enumerated() where l.contains("今日签到领") && l.count <= 14 {
        for j in i..<min(i + 4, labs.count) {
            let cand = labs[j]
            guard !cand.isEmpty, cand.count <= 6 else { continue }
            let ns = cand as NSString
            if let re = try? NSRegularExpression(pattern: "^(\\d{1,6})$"),
               let m = re.firstMatch(in: cand, range: NSRange(location: 0, length: ns.length)) {
                return Int(ns.substring(with: m.range(at: 1)))
            }
        }
    }
    return nil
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
                 elapsed_ms: elapsedMs(started), evidence: nil, snapshot: nil, probe: nil))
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
                 elapsed_ms: elapsedMs(started), evidence: nil, snapshot: nil, probe: nil))
}

let app = AXUIElementCreateApplication(client.processIdentifier)

// --check：只自检（权限 + 客户端在线），不读界面、不点击
if CommandLine.arguments.contains("--check") {
    emit(Payload(result: "AX_OK", report: "辅助功能已授权，客户端运行中",
                 credit: nil, reward: nil, detail: "CHECK_ONLY",
                 elapsed_ms: elapsedMs(started), evidence: nil, snapshot: nil, probe: nil))
}

// 让 Chromium 立即构建无障碍树；否则冷启动只能读到菜单栏
AXUIElementSetAttributeValue(app, "AXEnhancedUserInterface" as CFString, kCFBooleanTrue as CFTypeRef)

func windowList() -> [AXUIElement] {
    var v: CFTypeRef?
    AXUIElementCopyAttributeValue(app, "AXWindows" as CFString, &v)
    return (v as? [AXUIElement]) ?? []
}

// 窗口「在不在」只看 AXWindows。AXMainWindow 在窗口已关闭时仍可能返回失效元素，
// 用「AXWindows 空 或 AXMainWindow 非空」判断会把关窗误判成有窗口。
func hasWindow() -> Bool { !windowList().isEmpty }

func unminimizeIfNeeded() {
    for w in windowList() {
        if (attr(w, "AXMinimized") as? Bool) == true {
            AXUIElementSetAttributeValue(w, "AXMinimized" as CFString, kCFBooleanFalse)
        }
    }
}

// --dump：把整棵树的文案打出来排错，不做任何点击
if CommandLine.arguments.contains("--dump") {
    if !hasWindow() { launchClient() }
    var all: [AXUIElement] = []
    let dumpDeadline = Date().addingTimeInterval(15)
    while Date() < dumpDeadline {
        all = harvest(app)
        if findSigninButton(all) != nil || findCard(all) != nil || all.count > 1200 { break }
        usleep(400_000)
    }
    var lines: [String] = []
    let wins = windowList()
    lines.append("WINDOWS | count=\(wins.count) | nodes=\(all.count)")
    for el in all {
        let l = label(el)
        if l.isEmpty { continue }
        var line = "\(role(el)) | \(l.count > 60 ? String(l.prefix(60)) : l)"
        let id = ident(el)
        if !id.isEmpty { line += " | id=\(id)" }
        if !isEnabled(el) { line += " | disabled" }
        if let f = frameOf(el) {
            line += " | @\(Int(f.origin.x)),\(Int(f.origin.y)) \(Int(f.width))x\(Int(f.height))"
        }
        let acts = actions(el)
        if !acts.isEmpty { line += " | actions=\(acts.joined(separator: ","))" }
        lines.append(line)
        if lines.count >= 1500 { break }
    }
    let payload: [String: Any] = ["result": "DUMP", "nodes": all.count, "lines": lines]
    if let data = try? JSONSerialization.data(withJSONObject: payload, options: [.withoutEscapingSlashes]),
       let text = String(data: data, encoding: .utf8) {
        print(text)
    }
    exit(0)
}

// ---------------------------------------------------------------- 等待界面就绪

func ready(_ list: [AXUIElement]) -> Bool {
    findSigninButton(list) != nil
        || list.contains { role($0) == "AXPopUpButton" && label($0).contains("免费体验") }
}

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

/// AXPress：对原生控件有效；对 Chromium 内嵌按钮，窗口不在前台时是空操作
@discardableResult
func axPress(_ el: AXUIElement) -> Bool {
    AXUIElementPerformAction(el, kAXPressAction as CFString) == .success
}

// ---------------------------------------------------------------- 前台与真实点击

func bringToFront() {
    client.activate(options: [.activateAllWindows])
    for w in windowList() { AXUIElementPerformAction(w, kAXRaiseAction as CFString) }
}

/// 真正的前台判定：NSWorkspace 的 frontmostApplication 比 isActive 可信
func isFrontmost() -> Bool {
    if let front = NSWorkspace.shared.frontmostApplication,
       front.processIdentifier == client.processIdentifier {
        return true
    }
    return client.isActive
}

/// 等客户端真正到前台；自动化的前提，前台拿不到就别点。
/// 注意：从后台 CLI 进程调 NSRunningApplication.activate 不可靠（macOS 14 起
/// activateIgnoringOtherApps 是空实现），抢不过就补一次 LaunchServices 的 open -b。
func ensureFrontmost(_ timeout: Double) -> Bool {
    if isFrontmost() { return true }
    bringToFront()
    let start = Date()
    let deadline = start.addingTimeInterval(timeout)
    var opened = false
    while Date() < deadline {
        if isFrontmost() { return true }
        if !opened, Date().timeIntervalSince(start) > 1.2 {
            launchClient()
            opened = true
        }
        usleep(300_000)
    }
    return isFrontmost()
}

func elementAtPoint(_ p: CGPoint) -> AXUIElement? {
    let sys = AXUIElementCreateSystemWide()
    var el: AXUIElement?
    if AXUIElementCopyElementAtPosition(sys, Float(p.x), Float(p.y), &el) == .success {
        return el
    }
    return nil
}

/// 命中测试：这个屏幕坐标上必须就是签到按钮，否则宁可不点
func pointHitsSigninButton(_ p: CGPoint) -> Bool {
    guard let hit = elementAtPoint(p) else { return false }
    if role(hit) == "AXButton" && label(hit).contains("立即签到") { return true }
    var cur = hit
    for _ in 0..<3 {
        guard let parent = asAX(attr(cur, "AXParent")) else { break }
        if role(parent) == "AXButton" && label(parent).contains("立即签到") { return true }
        cur = parent
    }
    return false
}

func clickAt(_ p: CGPoint) {
    guard let src = CGEventSource(stateID: .hidSystemState) else { return }
    let saved = CGEvent(source: nil)?.location
    CGEvent(mouseEventSource: src, mouseType: .mouseMoved,
            mouseCursorPosition: p, mouseButton: .left)?.post(tap: .cghidEventTap)
    usleep(150_000)
    CGEvent(mouseEventSource: src, mouseType: .leftMouseDown,
            mouseCursorPosition: p, mouseButton: .left)?.post(tap: .cghidEventTap)
    usleep(80_000)
    CGEvent(mouseEventSource: src, mouseType: .leftMouseUp,
            mouseCursorPosition: p, mouseButton: .left)?.post(tap: .cghidEventTap)
    usleep(150_000)
    if let s = saved { CGWarpMouseCursorPosition(s) }
}

/// 元素是否真的可见可点：尺寸非零，且中心点落在某块屏幕里。
/// 侧栏折叠时「立即签到」还留在 AX 树里，但宽度是 0 —— 这种元素 AXPress
/// 会返回 .success 却什么都不发生，是「假点击」最主要的来源。
func isClickable(_ el: AXUIElement) -> Bool {
    guard let f = frameOf(el), f.width > 2, f.height > 2 else { return false }
    let p = CGPoint(x: f.midX, y: f.midY)
    return NSScreen.screens.contains { $0.frame.contains(p) }
}

/// 签到卡片在侧栏底部。侧栏折叠或窗口太窄时它会以 0 宽度留在树里，
/// 这里先点「显示侧栏」把布局撑开；撑不开就把原元素交回，由上层报 CARD_HIDDEN。
func revealSigninButton() -> AXUIElement? {
    let deadline = Date().addingTimeInterval(3)
    if let toggle = harvest(app).first(where: { label($0) == "显示侧栏" }) {
        axPress(toggle)
        while Date() < deadline {
            usleep(300_000)
            if let b = findSigninButton(harvest(app)), isClickable(b) { return b }
        }
    }
    return findSigninButton(harvest(app))
}

/// 点击后界面有没有任何反应（按钮消失，或冒出点击前没有的文案）
func interfaceChanged(_ before: Set<String>) -> Bool {
    let after = harvest(app)
    return findSigninButton(after) == nil || !freshNodes(after, before).isEmpty
}

/// 真实鼠标点击（AXPress 无效时的兜底）。
func visualClick(_ el: AXUIElement) -> (Bool, String) {
    AXUIElementPerformAction(el, "AXScrollToVisible" as CFString)
    usleep(300_000)
    guard ensureFrontmost(3.0) else {
        return (false, "客户端切不到前台")
    }
    guard let f = frameOf(el), f.width > 2, f.height > 2 else {
        return (false, "拿不到按钮的有效屏幕位置")
    }
    let p = CGPoint(x: f.midX, y: f.midY)
    guard NSScreen.screens.contains(where: { $0.frame.contains(p) }) else {
        return (false, "按钮落点 \(Int(p.x)),\(Int(p.y)) 不在任何屏幕可见范围内")
    }
    guard pointHitsSigninButton(p) else {
        return (false, "点击坐标上不是签到按钮（窗口可能被遮挡）")
    }
    clickAt(p)
    return (true, "screen-click @\(Int(p.x)),\(Int(p.y))")
}

// ---------------------------------------------------------------- 主流程

var nodes = harvest(app)
if !hasWindow() {
    launchClient()
    nodes = waitForTree(15.0, ready)
}
if !ready(nodes) {
    nodes = waitForTree(6.0, ready)
}
if !ready(nodes) {
    unminimizeIfNeeded()
    nodes = waitForTree(6.0, ready)
}
if !hasWindow() && ready(nodes) == false {
    launchClient()
    nodes = waitForTree(8.0, ready)
}

if !hasWindow() {
    emit(Payload(result: "NO_WINDOW",
                 report: "客户端在运行但主窗口打不开（可能被隐藏或正在弹更新框），手动点一下 Dock 图标再试",
                 credit: nil, reward: nil, detail: "NO_MAIN_WINDOW",
                 elapsed_ms: elapsedMs(started), evidence: nil, snapshot: nil, probe: nil))
}

// ---------------------------------------------------------------- 判断状态

// 已签后卡片可能仍留在 DOM 里（离屏），所以「卡片存在」不能当作「未签」，
// 只有「立即签到」按钮存在才算未签。
let reward = parseReward(nodes)
let button = findSigninButton(nodes)

if button == nil {
    if let s = findSignedText(nodes) {
        emit(Payload(result: "ALREADY", report: "今日已签到，无需重复领取",
                     credit: nil, reward: nil, detail: "SIGNED_TEXT",
                     elapsed_ms: elapsedMs(started), evidence: s, snapshot: nil, probe: nil))
    }
    if findCard(nodes) != nil {
        emit(Payload(result: "ALREADY", report: "今日已签到，无需重复领取",
                     credit: nil, reward: nil, detail: "NO_SIGNIN_BUTTON",
                     elapsed_ms: elapsedMs(started),
                     evidence: "卡片在但没有「立即签到」按钮", snapshot: nil, probe: nil))
    }
    emit(Payload(result: "PENDING",
                 report: "界面没渲染出签到卡片（窗口可能被遮挡或客户端正在加载），稍后重试",
                 credit: nil, reward: nil, detail: "UI_NOT_READY",
                 elapsed_ms: elapsedMs(started), evidence: nil, snapshot: nil, probe: nil))
}

// --dry：只看状态，不点击（供 status 用）
if CommandLine.arguments.contains("--dry") {
    emit(Payload(result: "PENDING",
                 report: "今日尚未签到（有「立即签到」按钮）",
                 credit: nil, reward: reward, detail: "DRY_RUN",
                 elapsed_ms: elapsedMs(started), evidence: nil, snapshot: nil, probe: nil))
}

guard let found = button, isEnabled(found) else {
    emit(Payload(result: "ERROR",
                 report: "找到「立即签到」按钮但处于禁用态，无法点击",
                 credit: nil, reward: reward, detail: "BUTTON_DISABLED",
                 elapsed_ms: elapsedMs(started), evidence: nil, snapshot: nil, probe: nil))
}

// ---------------------------------------------------------------- 点击签到

// 卡片可能被折叠在侧栏外（宽度 0）。先撑开侧栏；撑不开就报错，绝不点不可见元素。
var target = found
if !isClickable(target) {
    if let revealed = revealSigninButton() { target = revealed }
}
guard isClickable(target) else {
    emit(Payload(result: "ERROR",
                 report: "「立即签到」按钮在界面里但不可见（侧栏被折叠或窗口太窄），没有执行点击；展开侧栏或拉宽窗口后重试",
                 credit: nil, reward: reward, detail: "CARD_HIDDEN",
                 elapsed_ms: elapsedMs(started), evidence: nil, snapshot: nil, probe: nil))
}

// 点击前的文案快照：后面只认「点击后新出现」的文案
let beforeLabels = labels(harvest(app))
let cardFrame = frameOf(target)
let cardNearby = (cardFrame ?? .zero).insetBy(dx: -180, dy: -180)

// 关键：必须在前台点。后台的 AXPress 是空操作，点完跟没点一样。
guard ensureFrontmost(5.0) else {
    emit(Payload(result: "ERROR",
                 report: "豆包切不到前台，没有执行点击（后台点击是空操作，点了也白点）。请让客户端窗口可见后重试",
                 credit: nil, reward: reward, detail: "NOT_FOREGROUND",
                 elapsed_ms: elapsedMs(started), evidence: nil, snapshot: nil, probe: nil))
}

// AXPress 对 Chromium 自绘按钮并不可靠：它经常返回 .success 但界面毫无反应。
// 所以按下后先看 2 秒，界面没动静就补一次真实鼠标点击。
var clickNote = "AXPress"
axPress(target)
var reacted = false
let pressDeadline = Date().addingTimeInterval(2.0)
while Date() < pressDeadline {
    usleep(200_000)
    if interfaceChanged(beforeLabels) { reacted = true; break }
}
if !reacted {
    let (ok, note) = visualClick(target)
    guard ok else {
        emit(Payload(result: "ERROR",
                     report: "找到「立即签到」按钮但点不动：\(note)",
                     credit: nil, reward: reward, detail: "CLICK_FAILED",
                     elapsed_ms: elapsedMs(started), evidence: nil, snapshot: nil, probe: nil))
    }
    clickNote = note
}

// 等结果：最多 25 秒
// SUCCESS = 按钮连续消失 ≥6s（且树是健康的）或出现成功文案；
// FAILED  = 出现失败文案；
// 其它    = UNCONFIRMED，绝不当成功
let successKeys = ["签到成功", "领取成功", "签到完成", "已签到", "今日已领", "明天再来", "明日再来"]
let failKeys = ["签到失败", "领取失败", "网络异常", "请重试", "稍后再试", "系统繁忙", "服务异常", "已结束"]
let tracing = CommandLine.arguments.contains("--trace")
func trace(_ s: String) {
    if tracing { FileHandle.standardError.write(("[trace +%4.1fs] " + s + "\n").data(using: .utf8)!) }
}

var verdict = "UNCONFIRMED"
var evidence = "点击后界面没有任何变化"
var snapshot: [String] = []
var probeList: [Probe] = []
var goneSince: Date? = nil
var sawEvidenceText: String? = nil
var treeCollapsed = false

trace("click=\(clickNote) card=\(cardFrame.map { "\(Int($0.origin.x)),\(Int($0.origin.y)) \(Int($0.width))x\(Int($0.height))" } ?? "nil")")

let deadline = Date().addingTimeInterval(25)
while Date() < deadline {
    usleep(300_000)
    let after = harvest(app)
    let healthy = after.count >= HEALTHY_MIN_NODES
    if !healthy { treeCollapsed = true }
    let fresh = freshNodes(after, beforeLabels)
    let stillHasButton = findSigninButton(after) != nil
    if !fresh.isEmpty { snapshot = fresh.map { label($0) } }

    trace("nodes=\(after.count) healthy=\(healthy) btn=\(stillHasButton) fresh=\(fresh.count) \(fresh.prefix(3).map { label($0) }.joined(separator: " / "))")

    // 1) 明确失败文案：短、无引号、出现在卡片附近
    if let hit = fresh.first(where: { n in
        let t = label(n).trimmingCharacters(in: .whitespacesAndNewlines)
        guard t.count <= 30, !t.contains("\""), !t.contains("“") else { return false }
        guard failKeys.contains(where: { t.contains($0) }) else { return false }
        if let f = frameOf(n), cardFrame != nil { return cardNearby.intersects(f) }
        return true
    }) {
        verdict = "FAILED"
        evidence = "\(label(hit))（\(clickNote)）"
        break
    }

    // 2) 明确成功文案：短、无引号、出现在卡片附近
    if let hit = fresh.first(where: { n in
        let t = label(n).trimmingCharacters(in: .whitespacesAndNewlines)
        guard t.count <= 30, !t.contains("\""), !t.contains("“") else { return false }
        guard successKeys.contains(where: { t.contains($0) }) else { return false }
        if let f = frameOf(n), cardFrame != nil { return cardNearby.intersects(f) }
        return true
    }) {
        sawEvidenceText = "\(label(hit))（\(clickNote)）"
    }

    // 3) 按钮消失计时：只有树健康时才算数，否则是窗口被销毁
    if healthy {
        if stillHasButton {
            goneSince = nil
        } else if goneSince == nil {
            goneSince = Date()
        }
    }

    if let g = goneSince, Date().timeIntervalSince(g) >= GONE_CONFIRM_SECONDS {
        verdict = "SUCCESS"
        evidence = sawEvidenceText ?? "「立即签到」按钮消失并持续 \(Int(GONE_CONFIRM_SECONDS))s 以上（\(clickNote)）"
        break
    }

    if verdict == "UNCONFIRMED" && !fresh.isEmpty {
        probeList = fresh.prefix(6).map { n in
            let f = frameOf(n) ?? .zero
            let t = label(n)
            return Probe(text: t.count > 40 ? String(t.prefix(40)) : t,
                         x: Int(f.origin.x), y: Int(f.origin.y),
                         w: Int(f.width), h: Int(f.height))
        }
    }
}

if verdict == "UNCONFIRMED" {
    if treeCollapsed && goneSince == nil {
        evidence = "客户端界面树被销毁（窗口被关闭或渲染进程重建），读不到结果"
    } else if goneSince != nil {
        evidence = "按钮消失后不到 \(Int(GONE_CONFIRM_SECONDS))s 又回来，签到没有生效"
    } else {
        evidence = "点击后「立即签到」按钮一直在，签到没有生效"
    }
}

let gainText = reward.map { "+\($0) 额度" } ?? "额度数值未读到"

switch verdict {
case "SUCCESS":
    emit(Payload(result: "SUCCESS", report: "签到成功，\(gainText)",
                 credit: nil, reward: reward, detail: "CLICKED",
                 elapsed_ms: elapsedMs(started), evidence: evidence,
                 snapshot: snapshot.isEmpty ? nil : Array(snapshot.prefix(SNAPSHOT_LIMIT)),
                 probe: probeList.isEmpty ? nil : probeList))
case "FAILED":
    emit(Payload(result: "ERROR", report: "签到被拒绝：\(evidence)",
                 credit: nil, reward: reward, detail: "SIGNIN_REJECTED",
                 elapsed_ms: elapsedMs(started), evidence: evidence,
                 snapshot: snapshot.isEmpty ? nil : Array(snapshot.prefix(SNAPSHOT_LIMIT)),
                 probe: probeList.isEmpty ? nil : probeList))
default:
    emit(Payload(result: "UNCONFIRMED",
                 report: "点了「立即签到」但没拿到成功证据：\(evidence)。请手动看一眼额度是否到账",
                 credit: nil, reward: reward, detail: "UNCONFIRMED",
                 elapsed_ms: elapsedMs(started), evidence: evidence,
                 snapshot: snapshot.isEmpty ? nil : Array(snapshot.prefix(SNAPSHOT_LIMIT)),
                 probe: probeList.isEmpty ? nil : probeList))
}
