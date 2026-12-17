#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
doubao-auto-checkin — 豆包「天天领额度」每日自动签到（非官方）

用法:
    python3 checkin.py run        # 签到，输出一行 JSON
    python3 checkin.py silent     # 签到，只写日志（供定时任务用）
    python3 checkin.py poll       # 查状态，已签则结束，未签才领取（定时用这个）
    python3 checkin.py status     # 只查状态，不领取、不写结果文件
    python3 checkin.py doctor     # 自检：Cookie 来源 / 登录态 / 接口连通 / 目录

原理（接口优先 + 客户端点击兜底）:
    1. 从本机已登录的豆包电脑版（优先）或 Chrome / Edge / Brave 的 Cookie 库里，
       读出 doubao.com 的登录 Cookie（macOS 下用钥匙串里的 Safe Storage 密钥解密）
    2. 首选接口：按豆包电脑版活动页的请求参数调用「天天领额度」活动接口（参考 workbuddy-auto-signin）：
         POST /alice/ug/campaign/v3/detail/          查看今天是否已签
         POST /alice/ug/campaign/landing/checkin     领取今日额度
    3. 接口失败时兜底（DOUBAO_TRANSPORT=auto 默认）：激活豆包电脑版，用 macOS 辅助功能
       找到「立即签到」按钮并真实点击，点完回查接口确认
    4. 接口幂等：今天签过直接报 ALREADY，不会重复领
    5. 输出结果 JSON，写 data/last-result.json 和 data/checkin.log

Cookie 只在内存中使用，不落盘、不打印、不写日志。
也可以用环境变量 DOUBAO_COOKIE 直接传入 Cookie 字符串（优先于本机自动读取）。
环境变量 DOUBAO_TRANSPORT=auto|http|ui：auto=接口优先、失败点击兜底；http=只用接口；ui=只用点击
"""

import base64
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime

# ---------------------------------------------------------------- 常量

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DOUBAO_DATA_DIR") or os.path.join(BASE_DIR, "data")
LOG_PATH = os.environ.get("DOUBAO_CHECKIN_LOG") or os.path.join(DATA_DIR, "checkin.log")
RESULT_PATH = os.path.join(DATA_DIR, "last-result.json")
DEVICE_PATH = os.path.join(DATA_DIR, "device.json")

DETAIL_URL = "https://www.doubao.com/alice/ug/campaign/v3/detail/"
CHECKIN_URL = "https://www.doubao.com/alice/ug/campaign/landing/checkin"
CAMPAIGN_GROUP = "pc_incentive_task_mvp_v3"

CODE_OK = 0
CODE_LOGIN_INVALID = 710012001   # Cookie 失效 / 未登录
CODE_SYSTEM_ERROR = 710010702    # 服务端「系统错误」：查询偶发，领取返回时表示被拒绝（别当成“没活动”）

TIMEOUT = int(os.environ.get("DOUBAO_TIMEOUT", "20"))
CTL_TIMEOUT = 15                 # 调用 security / openssl 等本地命令的超时（秒）
RETRY_DELAYS = (3, 8)            # 网络错误 / 5xx 时的重试间隔（秒）

COOKIE_HOSTS = ("doubao.com", ".doubao.com", "www.doubao.com", ".www.doubao.com")

# 与豆包电脑版 2.40.20 客户端前端（hot_update_biz.pak 里的 bootstrapAccount）保持一致的请求参数：
# aid=582478（电脑版）、device_platform=web + doubao_device_platform=desktop、pc_version=2.40.20 等。
CLIENT_VERSION = "2.40.20"
CLIENT_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
             "(KHTML, like Gecko) SamanthaDoubao/%s Chrome/147.0.0.0 Safari/537.36" % CLIENT_VERSION)
# 客户端资源包版本 1.0.12.5243 → runtime_version 13.52.43（客户端 eP() 里按固定规则换算）
RUNTIME_VERSION = "13.52.43"

COMMON_PARAMS = {
    "version_code": "20800",
    "language": "zh-CN",
    "device_platform": "web",
    "doubao_device_platform": "desktop",
    "aid": "582478",
    "real_aid": "582478",
    "pkg_type": "release_version",
    "pc_version": CLIENT_VERSION,
    "doubao_pc_version": CLIENT_VERSION,
    "samantha_web": "1",
    "web_platform": "desktop",
    "use-olympus-account": "1",
}

# AX 点击兜底：激活豆包客户端，找到「立即签到」按钮并点击（源码见 ax/doubao_signin.swift）
AX_SRC = os.path.join(BASE_DIR, "ax", "doubao_signin.swift")
AX_BIN = os.path.join(BASE_DIR, "bin", "doubao-ax-signin")
AX_TIMEOUT = int(os.environ.get("DOUBAO_AX_TIMEOUT", "90"))


class CheckinError(Exception):
    """带稳定错误码的异常，错误码会写进 result JSON 的 error 字段。"""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------- 通用工具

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


def already_done_today():
    try:
        with open(RESULT_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    return (data.get("ts", "").startswith(today_str())
            and data.get("result") in ("SUCCESS", "ALREADY"))


def claim_refused_today():
    """今天已经有过一次领取被服务端拒绝：poll 不再重复发写请求。"""
    try:
        with open(RESULT_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    return (data.get("ts", "").startswith(today_str())
            and data.get("result") == "ERROR"
            and data.get("error") == "CLAIM_REFUSED")


# ---------------------------------------------------------------- 设备标识

def device_ids_for(seed):
    """由稳定的随机种子派生网页端标识（web_id / tea_uuid），同一账号保持一致。"""
    h = hashlib.sha256(("doubao-dev:%s" % seed).encode("utf-8")).digest()
    web_id = "76" + "".join(str(b % 10) for b in h[:8])
    tea_uuid = "".join(str(b % 10) for b in h[8:16]).ljust(16, "7")
    return web_id, tea_uuid


def load_seed():
    """读取（或生成并保存）本机设备种子。不含任何账号信息或凭据。"""
    try:
        with open(DEVICE_PATH, encoding="utf-8") as f:
            seed = str(json.load(f).get("seed") or "")
            if seed:
                return seed
    except (OSError, ValueError):
        pass
    seed = uuid.uuid4().hex
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(DEVICE_PATH, "w", encoding="utf-8") as f:
            json.dump({"seed": seed}, f)
        try:
            os.chmod(DEVICE_PATH, 0o600)
        except OSError:
            pass
    except OSError:
        pass
    return seed


def api_url(base, seed):
    web_id, tea_uuid = device_ids_for(seed)
    params = dict(COMMON_PARAMS)
    params.update({
        "web_id": web_id,
        "tea_uuid": tea_uuid,
        "device_id": "",
        "region": "CN",
        "sys_region": "CN",
        "web_tab_id": str(uuid.uuid4()),
        "runtime": "local_web",
        "runtime_version": RUNTIME_VERSION,
    })
    return "%s?%s" % (base, urllib.parse.urlencode(params))


# ---------------------------------------------------------------- Cookie 读取

def _expand(path):
    return os.path.expanduser(path)


def cookie_stores():
    """按优先级返回可用的 Cookie 库位置（macOS）。"""
    home = _expand("~")
    app_support = os.path.join(home, "Library", "Application Support")
    stores = [
        {"label": "豆包电脑版", "root": os.path.join(app_support, "DoubaoWork"),
         "services": ["DoubaoWork Safe Storage", "DoubaoWork Browser Safe Storage"]},
        {"label": "豆包", "root": os.path.join(app_support, "Doubao"),
         "services": ["Doubao Safe Storage", "Doubao Browser Safe Storage"]},
        {"label": "Chrome", "root": os.path.join(app_support, "Google", "Chrome"),
         "services": ["Chrome Safe Storage"]},
        {"label": "Edge", "root": os.path.join(app_support, "Microsoft Edge"),
         "services": ["Microsoft Edge Safe Storage"]},
        {"label": "Brave", "root": os.path.join(app_support, "BraveSoftware", "Brave-Browser"),
         "services": ["Brave Safe Storage"]},
    ]
    override = os.environ.get("DOUBAO_COOKIE_DB")
    if override:
        stores.insert(0, {"label": "DOUBAO_COOKIE_DB", "root": _expand(override),
                          "services": ["Doubao Safe Storage", "Doubao Browser Safe Storage",
                                       "DoubaoWork Safe Storage", "Chrome Safe Storage"]})
    return stores


def _cookie_dbs(store):
    try:
        names = os.listdir(store["root"])
    except OSError:
        return []
    out = []
    for profile in sorted(n for n in names if n == "Default" or n.startswith("Profile ")):
        for parts in (("Network", "Cookies"), ("Cookies",)):
            file = os.path.join(store["root"], profile, *parts)
            if os.path.exists(file):
                out.append({"store": store, "profile": profile, "file": file})
                break
    if not out:
        # 少数版本直接把 Cookies 放在根目录
        for parts in (("Network", "Cookies"), ("Cookies",)):
            file = os.path.join(store["root"], *parts)
            if os.path.exists(file):
                out.append({"store": store, "profile": "Default", "file": file})
                break
    return out


def _query_cookie_db(file):
    """拷贝一份（避免被运行中的浏览器锁住）后只读查询 doubao.com 的 Cookie。"""
    tmp = tempfile.mkdtemp(prefix="doubao-ck-")
    try:
        copy_path = os.path.join(tmp, "Cookies")
        shutil.copy2(file, copy_path)
        for ext in ("-wal", "-shm", "-journal"):
            if os.path.exists(file + ext):
                try:
                    shutil.copy2(file + ext, copy_path + ext)
                except OSError:
                    pass
        db = sqlite3.connect(copy_path)
        try:
            row = db.execute("select value from meta where key='version'").fetchone()
            version = int(row[0]) if row else 0
            sql = ("select host_key, name, value, encrypted_value, expires_utc from cookies "
                   "where host_key in (%s)" % ",".join("?" for _ in COOKIE_HOSTS))
            rows = db.execute(sql, COOKIE_HOSTS).fetchall()
        finally:
            db.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return rows, version


def _chrome_time_to_ms(t):
    try:
        t = int(t or 0)
    except (TypeError, ValueError):
        return 0
    return t - 11644473600000 if t else 0


def _alive(expires_utc, now_ms):
    ms = _chrome_time_to_ms(expires_utc)
    return not ms or ms > now_ms


def find_cookie_dbs(first_only=False):
    """找出存在未过期 sessionid 的库（不解密、不碰钥匙串）。first_only=True 时按优先级找到即停。"""
    found = []
    now_ms = int(time.time() * 1000)
    for store in cookie_stores():
        for db in _cookie_dbs(store):
            try:
                rows, _ = _query_cookie_db(db["file"])
            except (OSError, sqlite3.Error):
                continue
            if any(r[1] == "sessionid" and _alive(r[4], now_ms) for r in rows):
                found.append(db)
        if found and first_only:
            return found
    return found


def _keychain_password(services):
    last = ""
    for service in services:
        try:
            proc = subprocess.run(
                ["/usr/bin/security", "find-generic-password", "-w", "-s", service],
                capture_output=True, text=True, timeout=CTL_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            raise CheckinError(
                "KEYCHAIN_DENIED",
                "读取钥匙串「%s」等待授权超时：请在弹窗里点「始终允许」，或先手动运行一次 doctor" % service,
            )
        except (OSError, subprocess.SubprocessError) as e:
            last = str(e)
            continue
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
        last = (proc.stderr or "").strip()[:120]
        if any(k in last.lower() for k in ("cancel", "denied", "user interaction", "拒绝", "取消")):
            raise CheckinError(
                "KEYCHAIN_DENIED",
                "钥匙串未授权读取 %s 的 Cookie 密钥，请手动运行一次并点「始终允许」" % service,
            )
    raise CheckinError("KEYCHAIN_MISSING", "钥匙串里没找到 Cookie 密钥（%s）" % (last or "未安装客户端"))


def _openssl_bin():
    for cand in (shutil.which("openssl"), "/usr/bin/openssl", "/usr/local/bin/openssl"):
        if cand and os.path.exists(cand):
            return cand
    raise CheckinError("NO_OPENSSL", "找不到 openssl，无法解密 Cookie")


def _aes_cbc_decrypt(encrypted, key):
    openssl = _openssl_bin()
    iv = ("20" * 16)  # 16 个空格
    proc = subprocess.run(
        [openssl, "enc", "-d", "-aes-128-cbc", "-K", key.hex(), "-iv", iv],
        input=encrypted, capture_output=True, timeout=15,
    )
    if proc.returncode != 0:
        raise ValueError("aes decrypt failed")
    return proc.stdout


def _decrypt_cookie(encrypted, key, version):
    if len(encrypted) < 3 or encrypted[:3] not in (b"v10", b"v11"):
        raise ValueError("unsupported cookie format")
    plain = _aes_cbc_decrypt(encrypted[3:], key)
    if version >= 24:
        plain = plain[32:]  # 新版在明文前加了 host_key 的 SHA-256
    return plain.decode("utf-8")


def read_cookie_from_db(db):
    """解密一处 Cookie 库，返回 (cookie 串, 来源标签)。"""
    rows, version = _query_cookie_db(db["file"])
    password = _keychain_password(db["store"]["services"])
    key = hashlib.pbkdf2_hmac("sha1", password.encode("utf-8"), b"saltysalt", 1003, 16)

    now_ms = int(time.time() * 1000)
    by_name = {}
    unreadable = 0
    for host, name, value, encrypted, expires_utc in rows:
        if not _alive(expires_utc, now_ms):
            continue
        if not value and encrypted:
            try:
                value = _decrypt_cookie(bytes(encrypted), key, version)
            except (ValueError, UnicodeDecodeError):
                unreadable += 1
                continue
        if value is None:
            unreadable += 1
            continue
        prev = by_name.get(name)
        if prev is None or len(host) > len(prev[0]):
            by_name[name] = (host, value)

    if not by_name.get("sessionid"):
        if unreadable:
            raise CheckinError(
                "COOKIE_UNREADABLE",
                "%s 的 Cookie 用了不支持的加密方式（%d 条解不开），请重新登录客户端或改用 DOUBAO_COOKIE"
                % (db["store"]["label"], unreadable),
            )
        raise CheckinError("NO_LOGIN", "%s 里没有有效的豆包登录态（sessionid）" % db["store"]["label"])

    cookie = "; ".join("%s=%s" % (name, value) for name, (_, value) in by_name.items())
    label = db["store"]["label"]
    if db["profile"] != "Default":
        label += "（%s）" % db["profile"]
    return cookie, label


def load_cookie():
    """返回 (cookie 字符串, 来源说明)。优先环境变量，其次本机客户端/浏览器。不打印 Cookie。"""
    env_cookie = (os.environ.get("DOUBAO_COOKIE") or "").strip()
    if env_cookie:
        cookie = env_cookie
        if cookie.lower().startswith("cookie:"):
            cookie = cookie.split(":", 1)[1].strip()
        cookie = cookie.replace("\r", "").replace("\n", " ").strip().rstrip(";")
        if "sessionid=" not in cookie:
            raise CheckinError("NO_LOGIN", "DOUBAO_COOKIE 里没有 sessionid，不算有效登录态")
        return cookie, "环境变量 DOUBAO_COOKIE"

    dbs = find_cookie_dbs(first_only=True)
    if not dbs:
        raise CheckinError(
            "NO_COOKIE",
            "没找到已登录的豆包会话：请打开并登录豆包电脑版（或 Chrome 登录 www.doubao.com）后再试",
        )
    errors = []
    tried = set()
    for db in find_cookie_dbs():
        if db["file"] in tried:
            continue
        tried.add(db["file"])
        try:
            cookie, label = read_cookie_from_db(db)
            return cookie, label
        except CheckinError as e:
            errors.append(e)
            if len(errors) >= 4:
                break
    raise errors[-1]


# ---------------------------------------------------------------- 网页接口

def _post_json(url, cookie, body):
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={
        "Cookie": cookie,
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*",
        "Agw-Js-Conv": "str",
        "Referer": "https://www.doubao.com/pc/agent-explore",
        "Origin": "https://www.doubao.com",
        "User-Agent": CLIENT_UA,
    })
    status = 0
    text = ""
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            status = resp.status
            text = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        status = e.code
        try:
            text = e.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            text = ""
    try:
        payload = json.loads(text)
    except ValueError:
        raise CheckinError("API_BAD_RESPONSE", "豆包接口返回无法解析（HTTP %s）" % status)
    if not isinstance(payload, dict):
        raise CheckinError("API_BAD_RESPONSE", "豆包接口返回格式异常（HTTP %s）" % status)
    return payload


def _int_code(payload):
    try:
        return int(payload.get("code"))
    except (TypeError, ValueError):
        return None


def _request_with_retry(url, cookie, body):
    last = None
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            payload = _post_json(url, cookie, body)
            code = _int_code(payload)
            if code is None and attempt < len(RETRY_DELAYS):
                last = CheckinError("API_BAD_RESPONSE", "豆包接口暂时异常，稍后重试")
            else:
                return payload
        except CheckinError as e:
            if e.code != "API_BAD_RESPONSE":
                raise
            last = e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = CheckinError("NETWORK_ERROR", "网络请求失败：%s" % e)
        if attempt < len(RETRY_DELAYS):
            time.sleep(RETRY_DELAYS[attempt])
    raise last or CheckinError("NETWORK_ERROR", "网络请求失败")


# ---------------------------------------------------------------- 点击兜底（AX）

def ensure_ax_helper(force=False):
    """按需编译 Swift 辅助程序；源码比二进制新就重编。"""
    if not os.path.exists(AX_SRC):
        raise CheckinError("NO_AX_SOURCE", "缺少 %s，无法使用客户端点击兜底" % AX_SRC)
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
        raise CheckinError("SWIFTC_ERROR", "无法编译 AX 辅助程序（需要 Xcode 命令行工具）：%s" % e)
    if proc.returncode != 0:
        raise CheckinError("SWIFTC_FAILED", (proc.stderr or "").strip()[:300])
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


def ui_click_checkin():
    """兜底：激活豆包客户端，用辅助功能找到「立即签到」按钮并点击。返回辅助程序的 JSON 结果。"""
    binary = ensure_ax_helper()
    try:
        proc = subprocess.run([binary], capture_output=True, text=True, timeout=AX_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise CheckinError("UI_TIMEOUT", "客户端界面响应超时（%ss）" % AX_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        raise CheckinError("UI_ERROR", "无法执行辅助程序：%s" % e)
    lines = (proc.stdout or "").strip().splitlines()
    payload = {}
    if lines:
        try:
            payload = json.loads(lines[-1])
        except ValueError:
            payload = {}
    result = payload.get("result") or "ERROR"
    report = payload.get("report") or (proc.stderr or "").strip()[:200] or "未知错误"
    if result in ("SUCCESS", "ALREADY"):
        return payload
    if result == "NEED_AX":
        raise CheckinError("NEED_AX", "需要到「系统设置 → 隐私与安全性 → 辅助功能」勾选 python3 / 辅助程序")
    if result == "NO_CLIENT":
        raise CheckinError("NO_CLIENT", "豆包客户端没起来")
    if result == "NO_WINDOW":
        raise CheckinError("NO_WINDOW", "没找到客户端窗口，界面没就绪")
    if result == "UNCONFIRMED":
        raise CheckinError("UI_UNCONFIRMED", report)
    raise CheckinError(payload.get("detail") or "UI_ERROR", report)


# ---------------------------------------------------------------- 业务响应判定
# ---------------------------------------------------------------- 业务响应判定

def _check_business_code(payload, action):
    code = _int_code(payload)
    if code == CODE_OK:
        return
    msg = str(payload.get("msg") or payload.get("message") or "").strip()
    if code == CODE_LOGIN_INVALID:
        raise CheckinError("AUTH_EXPIRED", "豆包登录已过期（Cookie 失效），请重新登录豆包电脑版")
    if code == CODE_SYSTEM_ERROR:
        if action == "任务面板查询":
            # 详情接口偶尔也回 710010702（系统错误），是服务端抖动，不是账号没活动
            raise CheckinError("API_BAD_RESPONSE", "豆包接口暂时异常（710010702 系统错误）")
        # 领取被服务端拒绝：不能当“没有活动”，也不能当天反复重试
        raise CheckinError(
            "CLAIM_REFUSED",
            "服务端拒绝领取（710010702 系统错误），今天的额度没领到",
        )
    raise CheckinError("API_ERROR", "豆包%s失败：%s（code %s）" % (action, msg or "未知错误", code))


def fetch_status(cookie, seed):
    """查询今天是否已签到。返回 dict(checked_in, continuous_days, reward_amount, total_amount)。"""
    body = {"campaign_group_code": CAMPAIGN_GROUP}
    payload = _request_with_retry(api_url(DETAIL_URL, seed), cookie, body)
    _check_business_code(payload, "任务面板查询")
    data = payload.get("data") or {}
    tasks = data.get("tasks") if isinstance(data.get("tasks"), list) else []
    task = next((t for t in tasks if isinstance(t, dict) and t.get("task_kind") == "daily_signin"), None)
    if task is None:
        kinds = sorted({str(t.get("task_kind")) for t in tasks if isinstance(t, dict) and t.get("task_kind")})
        raise CheckinError(
            "NO_TASK",
            "这个豆包账号没有「每日签到」任务%s（飞书企业/工作账号没有这个玩法）"
            % (("，现有任务：" + "/".join(kinds)) if kinds else ""),
        )
    checkin = task.get("daily_checkin") or {}
    reward = checkin.get("reward") or {}
    progress = data.get("progress") or {}
    return {
        "checked_in": checkin.get("checked_in_today") is True,
        "continuous_days": _safe_int(checkin.get("continuous_days")),
        "reward_amount": _safe_int(reward.get("reward_amount")),
        "total_amount": _safe_int(progress.get("total_amount")),
    }


def claim(cookie, seed):
    """领取今日签到奖励。返回 dict(state='signed'|'already', credit)。"""
    body = {"scene": CAMPAIGN_GROUP}
    payload = _request_with_retry(api_url(CHECKIN_URL, seed), cookie, body)
    _check_business_code(payload, "签到")
    data = payload.get("data") or {}
    if data.get("idempotent") is True:
        return {"state": "already"}
    credit = _safe_int(data.get("reward_amount"))
    return {"state": "signed", "credit": credit or None}


def _safe_int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------- 命令

def _status_line(st):
    parts = []
    if st.get("continuous_days"):
        parts.append("连续 %d 天" % st["continuous_days"])
    if st.get("total_amount"):
        parts.append("累计 %d 额度" % st["total_amount"])
    return "（%s）" % "，".join(parts) if parts else ""


def do_status():
    cookie, source = load_cookie()
    seed = load_seed()
    st = fetch_status(cookie, seed)
    return st, source


def cmd_status():
    try:
        st, source = do_status()
        if st["checked_in"]:
            report = "今日已签到" + _status_line(st)
            return emit("ALREADY", report, False, persist=False, source=source,
                        continuous_days=st["continuous_days"], total_amount=st["total_amount"])
        report = "今日尚未签到" + _status_line(st)
        return emit("PENDING", report, False, persist=False, source=source,
                    continuous_days=st["continuous_days"], total_amount=st["total_amount"])
    except CheckinError as e:
        return emit("ERROR", "%s: %s" % (e.code, e.message), True, persist=False, error=e.code)
    except Exception as e:  # noqa: BLE001
        return emit("ERROR", "未预期错误：%s" % e, True, persist=False, error="UNEXPECTED")


def _run_once(mode):
    """接口通道：执行一次「查状态 → 未签则领取 → 回查」。返回 payload dict。"""
    cookie, source = load_cookie()
    seed = load_seed()
    st = fetch_status(cookie, seed)
    if st["checked_in"]:
        return emit("ALREADY", "今日已签到" + _status_line(st), False,
                    source=source, continuous_days=st["continuous_days"],
                    total_amount=st["total_amount"])
    if mode == "poll" and claim_refused_today():
        return emit(
            "ERROR",
            "今天领取已被服务端拒绝过（710010702 系统错误），不再重复请求；"
            "请稍后在豆包电脑版点「立即签到」",
            True, error="CLAIM_REFUSED", source=source,
            continuous_days=st["continuous_days"], total_amount=st["total_amount"],
        )
    res = claim(cookie, seed)
    if res["state"] == "already":
        return emit("ALREADY", "今日已签到" + _status_line(st), False, source=source,
                    continuous_days=st["continuous_days"], total_amount=st["total_amount"])
    credit = res.get("credit") or st.get("reward_amount") or 0
    # 领取后再查一次状态，用服务端数据做成功证据并拿到最新连续天数
    try:
        after = fetch_status(cookie, seed)
    except CheckinError:
        after = st
    gained = credit or None
    report = "签到成功"
    if gained:
        report += "，+%d 额度" % gained
    report += _status_line(after)
    evidence = "checkin 成功，detail 回查 checked_in_today=true" if after.get("checked_in") else "checkin 接口返回成功"
    return emit("SUCCESS", report, False, source=source, gained=gained,
                continuous_days=after.get("continuous_days", 0),
                total_amount=after.get("total_amount", 0), evidence=evidence)


def _confirm_with_http():
    """点击兜底成功后，用只读详情接口回查一次状态；失败返回 None。"""
    try:
        cookie, _ = load_cookie()
        seed = load_seed()
        return fetch_status(cookie, seed)
    except Exception:  # noqa: BLE001
        return None


def _run_ui_fallback():
    """点击兜底：激活豆包客户端 → 找「立即签到」按钮并点击 → 用详情接口回查确认。"""
    ui = ui_click_checkin()
    result = ui.get("result")
    report = ui.get("report") or ""
    evidence = ui.get("evidence") or ""
    source = "点击兜底（豆包客户端 AX）"
    if result == "ALREADY":
        # 界面文案可能来自聊天记录等误匹配，必须用只读详情接口确认
        st = _confirm_with_http()
        if st is None or st.get("checked_in") is not True:
            raise CheckinError("UI_UNCONFIRMED",
                               "客户端界面提示已签到，但接口回查%s，未确认成功"
                               % ("显示今日未签到" if st is not None else "失败"))
        return emit("ALREADY", "今日已签到" + _status_line(st), False, source=source,
                    evidence=evidence, continuous_days=st.get("continuous_days", 0),
                    total_amount=st.get("total_amount", 0))
    # SUCCESS：必须回查接口确认，不能只凭按钮消失/提示判定
    st = _confirm_with_http()
    if st is not None and st.get("checked_in") is not True:
        return emit("UNCONFIRMED", "已点击客户端「立即签到」，但接口回查仍未签到，请人工确认",
                    True, error="UI_UNCONFIRMED", source=source, evidence=evidence)
    gained = ui.get("reward") or (st.get("reward_amount") if st else None) or None
    if report:
        if st is not None:
            report += _status_line(st)
    else:
        report = "签到成功" + ("，+%d 额度" % gained if gained else "") + (_status_line(st) if st else "")
    extra = {}
    if st is not None:
        extra = {"continuous_days": st.get("continuous_days", 0),
                 "total_amount": st.get("total_amount", 0)}
    return emit("SUCCESS", report, False, source=source, gained=gained, evidence=evidence, **extra)


def cmd_run(mode="run"):
    try:
        if mode == "poll" and already_done_today():
            return emit("ALREADY", "今日已签到（本次跳过）")
        pref = (os.environ.get("DOUBAO_TRANSPORT") or "auto").strip().lower()
        if pref in ("ui", "ax", "click"):
            return _run_ui_fallback()
        try:
            return _run_once(mode)
        except CheckinError as e:
            # 接口优先：失败后走客户端点击兜底（登录过期/没有活动任务时兜底也没用，直接报错）
            if pref != "auto" or e.code in ("AUTH_EXPIRED", "NO_TASK"):
                raise
            try:
                return _run_ui_fallback()
            except CheckinError as ui_err:
                if e.code == "CLAIM_REFUSED":
                    return emit(
                        "ERROR",
                        "%s；点击兜底也失败：%s" % (e.message, ui_err.message),
                        True, error="CLAIM_REFUSED",
                    )
                raise ui_err
    except CheckinError as e:
        return emit("ERROR", "%s: %s" % (e.code, e.message), True, error=e.code)
    except Exception as e:  # noqa: BLE001
        return emit("ERROR", "未预期错误：%s" % e, True, error="UNEXPECTED")


def cmd_doctor():
    checks = []

    def add(item, ok, detail=""):
        checks.append({"item": item, "ok": bool(ok), "detail": detail})

    add("Python", sys.version_info >= (3, 8), sys.version.split()[0])

    if os.environ.get("DOUBAO_TRANSPORT", "auto").strip().lower() == "http":
        add("点击兜底（可选）", True, "DOUBAO_TRANSPORT=http，不启用")
    else:
        try:
            binary = ensure_ax_helper()
            ok_ax, detail = ax_trusted(binary)
            add("点击兜底（可选 AX）", ok_ax, detail)
        except CheckinError as e:
            add("点击兜底（可选 AX）", False, e.message)

    try:
        openssl = _openssl_bin()
        add("openssl", True, openssl)
    except CheckinError as e:
        add("openssl", False, e.message)

    cookie = None
    source = ""
    try:
        if (os.environ.get("DOUBAO_COOKIE") or "").strip():
            cookie, source = load_cookie()
            add("Cookie 来源", True, source)
        else:
            dbs = find_cookie_dbs()
            if not dbs:
                add("Cookie 来源", False,
                    "没找到已登录的豆包会话（请先打开并登录豆包电脑版，或 Chrome 登录 www.doubao.com）")
            else:
                add("Cookie 来源", True, "、".join(
                    "%s/%s" % (d["store"]["label"], d["profile"]) for d in dbs))
                try:
                    cookie, source = load_cookie()
                    add("登录态", True, "已从 %s 读取并解密（sessionid 有效）" % source)
                except CheckinError as e:
                    add("登录态", False, e.message)
    except CheckinError as e:
        add("Cookie 读取", False, e.message)

    if cookie:
        try:
            seed = load_seed()
            st = fetch_status(cookie, seed)
            add("签到接口", True, "已连通：%s%s" % (
                "今日已签" if st["checked_in"] else "今日未签",
                _status_line(st)))
        except CheckinError as e:
            add("签到接口", False, "%s: %s" % (e.code, e.message))
        except Exception as e:  # noqa: BLE001
            add("签到接口", False, str(e))
    else:
        add("签到接口", False, "没有可用登录态，跳过")

    add("目录可写", os.access(BASE_DIR, os.W_OK), BASE_DIR)

    ok = all(c["ok"] for c in checks if not c["item"].endswith("（可选）"))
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

    payload = cmd_status() if cmd == "status" else cmd_run(cmd)

    if cmd in ("silent", "poll"):
        log_line(payload)
        if cmd == "silent":
            print(json.dumps(payload, ensure_ascii=False))
    else:
        print(json.dumps(payload, ensure_ascii=False))

    return 0 if payload["result"] in ("SUCCESS", "ALREADY", "PENDING") else 1


if __name__ == "__main__":
    sys.exit(main())