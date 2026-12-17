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

原理（网页端签到模式）:
    1. 从本机已登录的豆包电脑版（优先）或 Chrome / Edge / Brave 的 Cookie 库里，
       读出 doubao.com 的登录 Cookie（macOS 下用钥匙串里的 Safe Storage 密钥解密）
    2. 调用豆包网页端「天天领额度」活动接口：
         POST /alice/ug/campaign/v3/detail/          查看今天是否已签
         POST /alice/ug/campaign/landing/checkin     领取今日额度
    3. 接口幂等：今天签过直接报 ALREADY，不会重复领
    4. 输出结果 JSON，写 data/last-result.json 和 data/checkin.log

Cookie 只在内存中使用，不落盘、不打印、不写日志。
也可以用环境变量 DOUBAO_COOKIE 直接传入 Cookie 字符串（优先于本机自动读取）。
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

CLIENT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) DoubaoDesktop/2.32.6 Chrome/147.0.7727.149 Safari/537.36")

COMMON_PARAMS = {
    "version_code": "20800",
    "language": "zh",
    "device_platform": "web",
    "doubao_device_platform": "web",
    "aid": "497858",
    "real_aid": "497858",
    "pkg_type": "release_version",
    "pc_version": "2.32.6",
    "doubao_pc_version": "5.72.66",
    "samantha_web": "1",
    "web_platform": "desktop",
    "use-olympus-account": "1",
    "web_tab_id": "0",
}

# 浏览器通道：借用本机已登录豆包网页的 Chrome 实例（开了远程调试端口的那个），
# 在页面里用页面自己的登录态 + frontierSign 签名发请求，不读钥匙串、不点豆包客户端。
# 端口从 DOUBAO_BROWSER_PORTS（逗号分隔）或默认列表里探测；DOUBAO_TRANSPORT=auto|browser|http
DETAIL_PATH = "/alice/ug/campaign/v3/detail/"
CHECKIN_PATH = "/alice/ug/campaign/landing/checkin"
BROWSER_PAGE_URL = "https://www.doubao.com/chat/"
BROWSER_PORTS_DEFAULT = (9222, 9333, 17331, 17332)
_BROWSER_PORT_HINT = None        # 上一次成功的端口，下次优先试
_BROWSER_EVAL_JS = r"""
(async () => {
  const PATH = %s;
  const payload = JSON.stringify(%s);
  const q = new URLSearchParams({
    aid: '497858', real_aid: '497858', version_code: '20800',
    device_platform: 'web', doubao_device_platform: 'web', language: 'zh',
    pkg_type: 'release_version', pc_version: '2.32.6', doubao_pc_version: '5.72.66',
    samantha_web: '1', web_platform: 'desktop', 'use-olympus-account': '1', web_tab_id: '0'
  });
  let wid = null;
  try { wid = JSON.parse(localStorage.getItem('samantha_web_web_id') || '{}').web_id; } catch (e) {}
  if (wid) { q.set('web_id', wid); q.set('tea_uuid', wid); }
  let msToken = null;
  try { const c = JSON.parse(localStorage.getItem('__tea_cache_tokens_497858') || 'null'); msToken = c && c.msToken; } catch (e) {}
  if (msToken) q.set('msToken', msToken);
  const headers = { 'content-type': 'application/json' };
  try {
    if (window.bdms && typeof window.bdms.frontierSign === 'function') {
      const s = window.bdms.frontierSign({ 'X-MS-PAYLOAD': payload });
      if (s && s['X-Bogus']) headers['X-Bogus'] = s['X-Bogus'];
    }
  } catch (e) {}
  const ctrl = new AbortController();
  setTimeout(() => ctrl.abort(), 15000);
  try {
    const r = await fetch('https://www.doubao.com' + PATH + '?' + q.toString(), {
      method: 'POST', headers, credentials: 'include', body: payload, signal: ctrl.signal
    });
    const t = await r.text();
    let j = null;
    try { j = JSON.parse(t); } catch (e) {}
    if (j && typeof j === 'object') return JSON.stringify({ ok: true, payload: j });
    return JSON.stringify({ ok: false, http: r.status, text: t.slice(0, 200) });
  } catch (e) {
    return JSON.stringify({ ok: false, error: String(e) });
  }
})()
"""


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
        "region": "",
        "sys_region": "",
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


# ---------------------------------------------------------------- 浏览器通道（Chrome CDP）

class _CDPError(Exception):
    pass


class _CDPClient:
    """极简 CDP WebSocket 客户端（只用标准库）：握手、发文本帧、读帧、按 id 等响应。"""

    def __init__(self, ws_url, timeout=15):
        u = urllib.parse.urlparse(ws_url)
        host, port = u.hostname, u.port or 80
        self.sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        path = u.path + (("?" + u.query) if u.query else "")
        req = ("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n") % (path, host, port, key)
        self.sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise _CDPError("WebSocket 握手失败")
            buf += chunk
        head, self._buf = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise _CDPError("WebSocket 握手被拒绝")
        self._next_id = 0

    def _send_text(self, text):
        data = text.encode("utf-8")
        header = bytearray([0x81])
        n = len(data)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        mask = os.urandom(4)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(bytes(header) + masked)

    def _read(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise _CDPError("WebSocket 连接断开")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _recv_frame(self):
        b1, b2 = self._read(2)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack(">H", self._read(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", self._read(8))[0]
        mask = self._read(4) if masked else None
        payload = self._read(n)
        if mask:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        return opcode, payload

    def call(self, method, params=None):
        self._next_id += 1
        mid = self._next_id
        self._send_text(json.dumps({"id": mid, "method": method, "params": params or {}}))
        deadline = time.time() + TIMEOUT
        while time.time() < deadline:
            opcode, payload = self._recv_frame()
            if opcode == 0x8:
                raise _CDPError("WebSocket 已被对端关闭")
            if opcode != 0x1:
                continue
            msg = json.loads(payload.decode("utf-8", "replace"))
            if msg.get("id") == mid:
                if "error" in msg:
                    raise _CDPError("CDP 错误：%s" % msg["error"])
                return msg.get("result") or {}
        raise _CDPError("CDP 调用超时")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def browser_ports():
    raw = (os.environ.get("DOUBAO_BROWSER_PORTS") or "").strip()
    if raw:
        out = []
        for part in raw.split(","):
            part = part.strip()
            if part.isdigit():
                out.append(int(part))
        return out
    return list(BROWSER_PORTS_DEFAULT)


def _http_json(port, path, method="GET", timeout=3):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def port_alive(port):
    """这个端口上是不是有一个开了远程调试的 Chrome/Chromium。"""
    try:
        info = _http_json(port, "/json/version")
        return isinstance(info, dict) and "webSocketDebuggerUrl" in info
    except Exception:  # noqa: BLE001
        return False


def browser_call(path, body):
    """在已登录豆包的 Chrome 实例里新开标签页，用页面自己的登录态+签名调用接口，返回 JSON payload。"""
    global _BROWSER_PORT_HINT
    ports = browser_ports()
    if _BROWSER_PORT_HINT in ports:
        ports = [_BROWSER_PORT_HINT] + [p for p in ports if p != _BROWSER_PORT_HINT]
    errors = []
    for port in ports:
        if not port_alive(port):
            continue
        target = None
        cdp = None
        try:
            target = _http_json(port, "/json/new?" + urllib.parse.quote(BROWSER_PAGE_URL, safe=""), method="PUT")
            cdp = _CDPClient(target["webSocketDebuggerUrl"])
            deadline = time.time() + 15
            ready = False
            while time.time() < deadline:
                r = cdp.call("Runtime.evaluate", {
                    "expression": "document.readyState === 'complete' && location.host.endsWith('doubao.com')",
                    "returnByValue": True,
                })
                if (r.get("result") or {}).get("value") is True:
                    ready = True
                    break
                time.sleep(0.5)
            if not ready:
                errors.append(":%d 页面加载超时" % port)
                continue
            # 尽量等签名 SDK（bdms）就绪，没有也能发（只是少个 X-Bogus）
            for _ in range(10):
                r = cdp.call("Runtime.evaluate", {
                    "expression": "!!(window.bdms && typeof window.bdms.frontierSign === 'function')",
                    "returnByValue": True,
                })
                if (r.get("result") or {}).get("value") is True:
                    break
                time.sleep(0.5)
            js = _BROWSER_EVAL_JS % (json.dumps(path), json.dumps(body, ensure_ascii=False))
            r = cdp.call("Runtime.evaluate", {"expression": js, "awaitPromise": True, "returnByValue": True})
            if r.get("exceptionDetails"):
                errors.append(":%d 页面脚本异常" % port)
                continue
            value = (r.get("result") or {}).get("value")
            if not isinstance(value, str):
                errors.append(":%d 页面无返回" % port)
                continue
            out = json.loads(value)
            if out.get("ok") and isinstance(out.get("payload"), dict):
                _BROWSER_PORT_HINT = port
                return out["payload"]
            errors.append(":%d %s" % (port, out.get("error") or out.get("text") or ("HTTP %s" % out.get("http"))))
        except (_CDPError, OSError, ValueError, KeyError) as e:
            errors.append(":%d %s" % (port, e))
        finally:
            if cdp is not None:
                cdp.close()
            if target is not None and target.get("id"):
                try:
                    _http_json(port, "/json/close/" + str(target["id"]))
                except Exception:  # noqa: BLE001
                    pass
    raise CheckinError("BROWSER_UNAVAILABLE", "浏览器实例不可用：%s" % ("；".join(errors) or "没找到开着远程调试端口的 Chrome"))


def _browser_request_with_retry(path, body):
    last = None
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            payload = browser_call(path, body)
            if _int_code(payload) is None and attempt < len(RETRY_DELAYS):
                last = CheckinError("API_BAD_RESPONSE", "豆包接口暂时异常，稍后重试")
            else:
                return payload
        except CheckinError as e:
            if e.code != "BROWSER_UNAVAILABLE":
                raise
            last = e
            break  # 端口都不通，重试没意义
        if attempt < len(RETRY_DELAYS):
            time.sleep(RETRY_DELAYS[attempt])
    raise last or CheckinError("BROWSER_UNAVAILABLE", "浏览器实例不可用")


def browser_transport_enabled():
    pref = (os.environ.get("DOUBAO_TRANSPORT") or "auto").strip().lower()
    if pref in ("http", "off", "0", "cookie"):
        return False
    if pref in ("browser", "cdp", "chrome"):
        return True
    return any(port_alive(p) for p in browser_ports())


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
            "服务端拒绝领取（710010702 系统错误），今天的额度没领到；"
            "请稍后在豆包电脑版点「立即签到」，不要用网页接口反复重试",
        )
    raise CheckinError("API_ERROR", "豆包%s失败：%s（code %s）" % (action, msg or "未知错误", code))


def fetch_status(cookie, seed, browser=False):
    """查询今天是否已签到。返回 dict(checked_in, continuous_days, reward_amount, total_amount)。"""
    body = {"campaign_group_code": CAMPAIGN_GROUP}
    if browser:
        payload = _browser_request_with_retry(DETAIL_PATH, body)
    else:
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


def claim(cookie, seed, browser=False):
    """领取今日签到奖励。返回 dict(state='signed'|'already', credit)。"""
    body = {"scene": CAMPAIGN_GROUP}
    if browser:
        payload = _browser_request_with_retry(CHECKIN_PATH, body)
    else:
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


def _run_once(mode, browser):
    """按指定通道执行一次「查状态 → 未签则领取 → 回查」。返回 payload dict。"""
    cookie, seed, source = None, None, ""
    if browser:
        source = "浏览器实例（Chrome CDP）"
    else:
        cookie, source = load_cookie()
        seed = load_seed()
    st = fetch_status(cookie, seed, browser=browser)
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
    res = claim(cookie, seed, browser=browser)
    if res["state"] == "already":
        return emit("ALREADY", "今日已签到" + _status_line(st), False, source=source,
                    continuous_days=st["continuous_days"], total_amount=st["total_amount"])
    credit = res.get("credit") or st.get("reward_amount") or 0
    # 领取后再查一次状态，用服务端数据做成功证据并拿到最新连续天数
    try:
        after = fetch_status(cookie, seed, browser=browser)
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


def cmd_run(mode="run"):
    try:
        if mode == "poll" and already_done_today():
            return emit("ALREADY", "今日已签到（本次跳过）")
        want_browser = browser_transport_enabled()
        pref = (os.environ.get("DOUBAO_TRANSPORT") or "auto").strip().lower()
        if want_browser:
            try:
                return _run_once(mode, browser=True)
            except CheckinError as e:
                # auto 模式下浏览器通道不可用/未登录：退回本机 Cookie + HTTP 接口
                if pref == "auto" and e.code in ("BROWSER_UNAVAILABLE", "AUTH_EXPIRED", "NETWORK_ERROR"):
                    pass
                else:
                    raise
        return _run_once(mode, browser=False)
    except CheckinError as e:
        return emit("ERROR", "%s: %s" % (e.code, e.message), True, error=e.code)
    except Exception as e:  # noqa: BLE001
        return emit("ERROR", "未预期错误：%s" % e, True, error="UNEXPECTED")


def cmd_doctor():
    checks = []

    def add(item, ok, detail=""):
        checks.append({"item": item, "ok": bool(ok), "detail": detail})

    add("Python", sys.version_info >= (3, 8), sys.version.split()[0])

    alive = [p for p in browser_ports() if port_alive(p)]
    add("浏览器通道（可选）", bool(alive),
        ("检测到 Chrome 远程调试端口：%s（默认优先走浏览器）" % "、".join(str(p) for p in alive))
        if alive else "未检测到开着远程调试端口的 Chrome；auto 模式退回本机 Cookie + HTTP")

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