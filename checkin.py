#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
doubao-auto-checkin — 豆包电脑版每日签到自动领额度（非官方）

用法:
    python3 checkin.py run        # 签到，输出一行 JSON
    python3 checkin.py silent     # 签到，只写日志（供定时任务用）
    python3 checkin.py poll       # 当天已签则秒退，未签才签到
    python3 checkin.py status     # 只查状态，不点击、不写结果文件
    python3 checkin.py doctor     # 自检：客户端 / 辅助功能权限 / 依赖 / 目录

原理:
    1. 按 bundle id 找到已登录的豆包客户端
    2. 通过 macOS 辅助功能（AX）读界面，找「立即签到」按钮
    3. 先把客户端切到前台再点（后台点击是空操作），点完必须拿到成功证据
       才判定成功；拿不到就报 UNCONFIRMED，绝不把「按钮消失」当成功
    4. 输出结果 JSON，写 data/last-result.json，点击现场快照写 data/shots/

不读钥匙串、不读 Cookie、不注入浏览器、不调用任何私有接口。
"""

import json
import os
import subprocess
import sys
from datetime import datetime

# ---------------------------------------------------------------- 常量

APP_PATHS = [
    "/Applications/Doubao.app",
    os.path.expanduser("~/Applications/Doubao.app"),
]

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DOUBAO_DATA_DIR") or os.path.join(BASE_DIR, "data")
LOG_PATH = os.environ.get("DOUBAO_CHECKIN_LOG") or os.path.join(DATA_DIR, "checkin.log")
RESULT_PATH = os.path.join(DATA_DIR, "last-result.json")

AX_SRC = os.path.join(BASE_DIR, "ax", "doubao_signin.swift")
AX_BIN = os.path.join(BASE_DIR, "bin", "doubao-ax-signin")
AX_TIMEOUT = int(os.environ.get("DOUBAO_AX_TIMEOUT", "90"))


# ---------------------------------------------------------------- 工具

def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str():
    return datetime.now().strftime("%Y-%m-%d")


def log_line(payload):
    os.makedirs(DATA_DIR, exist_ok=True)
    line = "[%s] %s\n" % (now_str(), json.dumps(payload, ensure_ascii=False))
    try:
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 512 * 1024:
            with open(LOG_PATH, "r+", encoding="utf-8") as f:
                tail = f.readlines()[-200:]
                f.seek(0)
                f.truncate()
                f.writelines(tail)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def emit(result, report, needs_attention=False, persist=True, **extra):
    payload = {
        "result": result,
        "report": report,
        "needs_attention": needs_attention,
        "ts": now_str(),
    }
    payload.update(extra)
    if persist:
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(RESULT_PATH, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
    return payload


def save_snapshot(payload):
    """把点击现场的文案快照落盘：成功和失败都留痕，事后能复核到底看到了什么。"""
    snapshot = payload.get("snapshot") or []
    probe = payload.get("probe") or []
    if not snapshot and not probe:
        return
    shots = os.path.join(DATA_DIR, "shots")
    try:
        os.makedirs(shots, exist_ok=True)
        name = "dump-%s.json" % datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        record = {
            "ts": now_str(),
            "result": payload.get("result"),
            "report": payload.get("report"),
            "evidence": payload.get("evidence"),
            "snapshot": snapshot,
            "probe": probe,
        }
        with open(os.path.join(shots, name), "w", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False, indent=2)
        # 只留最近 20 份，别把磁盘堆满
        old = sorted(f for f in os.listdir(shots) if f.startswith("dump-"))[:-20]
        for f in old:
            try:
                os.remove(os.path.join(shots, f))
            except OSError:
                pass
    except OSError:
        pass


def client_version():
    for app in APP_PATHS:
        manifest = os.path.join(app, "Contents", "Resources", "manifest.json")
        if not os.path.exists(manifest):
            continue
        try:
            with open(manifest, encoding="utf-8") as f:
                return str(json.load(f).get("version") or "")
        except (OSError, ValueError):
            continue
    return ""


def client_running():
    out = subprocess.run(
        ["pgrep", "-f", "Doubao.app/Contents/MacOS/Doubao"],
        capture_output=True, text=True,
    ).stdout.strip()
    return bool(out)


# ---------------------------------------------------------------- AX 辅助程序

def ensure_ax_helper(force=False):
    """按需编译 Swift 辅助程序；源码比二进制新就重编。"""
    if not os.path.exists(AX_SRC):
        raise RuntimeError("NO_AX_SOURCE: 缺少 %s" % AX_SRC)
    need = force or not os.path.exists(AX_BIN)
    if not need:
        try:
            need = os.path.getmtime(AX_SRC) > os.path.getmtime(AX_BIN)
        except OSError:
            need = True
    if not need:
        return AX_BIN
    os.makedirs(os.path.dirname(AX_BIN), exist_ok=True)
    try:
        proc = subprocess.run(
            ["swiftc", "-O", AX_SRC, "-o", AX_BIN],
            capture_output=True, text=True, timeout=180,
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError("SWIFTC_ERROR: 无法编译 AX 辅助程序（需要 Xcode 命令行工具）：%s" % e)
    if proc.returncode != 0:
        raise RuntimeError("SWIFTC_FAILED: %s" % (proc.stderr or "").strip()[:300])
    return AX_BIN


def ax_trusted(binary=None):
    """只检查权限与客户端在线，不点击。返回 (ok, detail)。"""
    binary = binary or AX_BIN
    if not os.path.exists(binary):
        return False, "辅助程序未编译（先跑一次 checkin 或 doctor）"
    try:
        proc = subprocess.run([binary, "--check"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as e:
        return False, "无法执行：%s" % e
    out = (proc.stdout or "").strip().splitlines()
    result = ""
    if out:
        try:
            result = json.loads(out[-1]).get("result", "")
        except ValueError:
            result = ""
    if result == "AX_OK":
        return True, "已授权，客户端在线"
    if result == "NEED_AX":
        return False, "未授权：系统设置 → 隐私与安全性 → 辅助功能，勾选运行本脚本的程序"
    if result == "NO_CLIENT":
        return False, "客户端未运行：先打开豆包"
    return False, "辅助程序未返回预期结果"


def checkin(do_click=True):
    """通过辅助功能点击客户端里的「立即签到」。不触碰任何凭据。"""
    binary = ensure_ax_helper()
    cmd = [binary] if do_click else [binary, "--dry"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=AX_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise RuntimeError("AX_TIMEOUT: 客户端界面响应超时（%ss）" % AX_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError("AX_ERROR: 无法执行辅助程序：%s" % e)

    lines = (proc.stdout or "").strip().splitlines()
    payload = {}
    if lines:
        try:
            payload = json.loads(lines[-1])
        except ValueError:
            payload = {}

    result = payload.get("result") or "ERROR"
    report = payload.get("report") or (proc.stderr or "").strip()[:200] or "未知错误"
    detail = payload.get("detail")
    reward = payload.get("reward")
    evidence = payload.get("evidence")

    save_snapshot(payload)

    if result == "SUCCESS":
        return {"result": "SUCCESS", "report": report, "needs_attention": False,
                "gained": reward, "evidence": evidence}
    if result == "ALREADY":
        return {"result": "ALREADY", "report": report, "needs_attention": False,
                "evidence": evidence}
    if result == "PENDING" and not do_click:
        return {"result": "PENDING", "report": report, "needs_attention": False,
                "evidence": evidence}
    if result == "UNCONFIRMED":
        # 点了但拿不到成功证据：既不能报成功，也不能说没事，交给人确认
        return {"result": "UNCONFIRMED", "report": report, "needs_attention": True,
                "evidence": evidence}
    raise RuntimeError("%s: %s" % (detail or result, report))


# ---------------------------------------------------------------- 命令

def already_done_today():
    try:
        with open(RESULT_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    return (data.get("ts", "").startswith(today_str())
            and data.get("result") in ("SUCCESS", "ALREADY"))


def cmd_run(mode="run"):
    try:
        if mode == "poll" and already_done_today():
            return emit("ALREADY", "今日已签到（本次跳过）", False)
        res = checkin(do_click=(mode != "status"))
        return emit(persist=(mode != "status"), **res)
    except RuntimeError as e:
        return emit("ERROR", str(e), True, error=str(e).split(":")[0])
    except Exception as e:  # noqa: BLE001
        return emit("ERROR", "未预期错误：%s" % e, True, error="UNEXPECTED")


def cmd_doctor():
    checks = []

    def add(item, ok, detail=""):
        checks.append({"item": item, "ok": bool(ok), "detail": detail})

    running = client_running()
    add("豆包客户端", running, "运行中" if running else "未启动（签到前会自动拉起）")
    version = client_version()
    add("客户端版本", bool(version), version or "未识别")

    try:
        binary = ensure_ax_helper()
        add("AX 辅助程序", True, os.path.relpath(binary, BASE_DIR))
    except RuntimeError as e:
        add("AX 辅助程序", False, str(e))

    ok_ax, detail = ax_trusted(AX_BIN if os.path.exists(AX_BIN) else None)
    add("辅助功能权限", ok_ax, detail)
    add("目录可写", os.access(BASE_DIR, os.W_OK), BASE_DIR)

    ok = all(c["ok"] for c in checks)
    for c in checks:
        print("%s %s%s" % ("✓" if c["ok"] else "✗", c["item"],
                           (" —— " + c["detail"]) if c["detail"] else ""))
    print("\n结论：%s" % ("全部通过，可以签到" if ok else "存在阻塞项，请先处理 ✗ 项"))
    return 0 if ok else 1


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    cmd = args[0] if args else "run"

    if cmd == "doctor":
        return cmd_doctor()

    if cmd not in ("run", "silent", "poll", "status"):
        print("用法: checkin.py [run|silent|poll|status|doctor]", file=sys.stderr)
        return 2

    payload = cmd_run(cmd)

    if cmd in ("silent", "poll"):
        log_line(payload)
        if cmd == "silent":
            print(json.dumps(payload, ensure_ascii=False))
    else:
        print(json.dumps(payload, ensure_ascii=False))

    return 0 if payload["result"] in ("SUCCESS", "ALREADY", "PENDING") else 1


if __name__ == "__main__":
    sys.exit(main())
