# AGENTS.md

给「帮我把这个仓库跑起来」的 Agent 看的执行说明。人不用读这份，直接看 [README](README.md)。

## 目标

把本仓库装成每天自动领取豆包「天天领额度」的签到奖励（每日 200 额度）。签到走**网页端活动接口**，登录态优先借用本机已登录豆包网页的 Chrome 实例（开着远程调试端口，在页面内带 `X-Bogus` 签名调用接口，不点客户端界面），没有可用实例时退回读取本机豆包电脑版（或浏览器）Cookie + HTTP 接口。

## 一条命令

```bash
git clone https://github.com/leo-306/doubao-auto-checkin.git "$HOME/Library/Application Support/doubao-auto-checkin" \
  && cd "$HOME/Library/Application Support/doubao-auto-checkin" \
  && chmod +x install-macos.sh checkin.py \
  && ./install-macos.sh --time 09:20
```

`install-macos.sh` 幂等，依次完成：

1. 检查 macOS / `python3`（3.8+）/ `openssl`
2. 跑 `python3 checkin.py doctor`：找到本机豆包的登录 Cookie（读钥匙串密钥解密）并请求一次签到状态接口（只查不领）
3. 写 `~/Library/LaunchAgents/com.doubao.autocheckin.plist` 并 `launchctl bootstrap`
4. 打印日志与卸载方式

## 前置条件

- macOS 12+（非 macOS 可用 `DOUBAO_COOKIE` 环境变量手动运行）
- **已安装并登录过豆包电脑版**（或 Chrome / Edge / Brave 登录过 `www.doubao.com`）——Cookie 从它们的本地 Cookie 库读取
- Python 3.8+（标准库即可，无第三方依赖）
- 系统自带 `openssl`（用来解密 Chromium 的 v10 Cookie）

## 需要用户动手的一步

**登录态来自用户自己已登录的客户端/浏览器**：

- 如果 `doctor` 报 `NO_COOKIE` / `NO_LOGIN`：让用户打开豆包电脑版并确认已登录，再重跑。
- 第一次读取 `Doubao Safe Storage` 钥匙串条目时 macOS 可能弹窗询问，让用户点「始终允许」；不要绕过，也不要要求用户提供 Cookie。
- 如果 `doctor` 报 `AUTH_EXPIRED`：Cookie 过期了，重新登录豆包电脑版再跑。

## 用户问「读 Cookie 安全吗」怎么答

按事实回答，**不要承诺「零风险」**：

- 只读 `doubao.com` 域名的 Cookie（`sessionid` 等），不是全量导出；Cookie 只放在内存里，不落盘、不打印、不写日志
- 解密密钥来自 macOS 钥匙串里豆包客户端自己的 `Doubao Safe Storage` 条目，读取时系统会弹授权框
- 网络请求只发往 `https://www.doubao.com` 的签到活动接口（`/alice/ug/campaign/...`），没有其他外发
- 不启动浏览器、不截图、不模拟点击、不改客户端配置
- 代码可自行核验：`checkin.py` 单文件；`data/`、`bin/`、`.venv/` 都在 `.gitignore`
- 风险点如实说：登录 Cookie 等价于账号登录态，任何能读到它的程序都能操作该账号；所以只从用户本人的机器读取，不要复制到别处或提交进仓库

## 验收

```bash
python3 checkin.py doctor        # 全 ✓（Python / 浏览器通道（可选）/ openssl / Cookie 来源 / 登录态 / 签到接口 / 目录可写）
python3 checkin.py status        # 只查状态：ALREADY（已签）或 PENDING（未签）
python3 checkin.py run           # 真签到；今天已签时返回 ALREADY，幂等
launchctl print "gui/$(id -u)/com.doubao.autocheckin" | head -5
```

`checkin.py poll` 是定时任务用的命令：先看 `data/last-result.json`，当天已成功则秒退；否则先查状态，已签返回 `ALREADY`，未签才调领取接口。结果写 `data/checkin.log`。

结果码：

- `SUCCESS` —— 本次签到成功（`gained` 为到账额度）
- `ALREADY` —— 今天已经签过（正常结果，不是错误）
- `PENDING` —— 仅 `status` 会返回：今天还没签
- `ERROR` —— 带 `error` 字段：`NO_COOKIE` / `NO_LOGIN` / `KEYCHAIN_DENIED` / `COOKIE_UNREADABLE` / `AUTH_EXPIRED` / `NO_TASK` / `CLAIM_REFUSED` / `BROWSER_UNAVAILABLE` / `API_ERROR` / `NETWORK_ERROR`

## 不要做

- 不要把 Cookie、钥匙串密钥、账号信息写进仓库、日志、README 或提交记录
- 不要要求用户把 Cookie 粘贴到聊天里；优先读本机登录态（确实不行才用 `DOUBAO_COOKIE` 环境变量，且只写本机不落仓库）
- 不要为此再引入界面自动化 / 辅助功能权限方案
- 不要提交 `data/`、`bin/`、`.venv/`、日志

## 踩过的坑（改代码前先看）

- **钥匙串服务名有多个同名条目**：豆包客户端实际可读的是 `Doubao Safe Storage`；先试 `Doubao Browser Safe Storage` 会卡在授权弹窗。`security` 子进程必须设超时（代码里 `CTL_TIMEOUT`），否则会一直挂着。
- **`security find-generic-password` 读到的密钥只在内存里用**，不要打印或拼进日志；Cookie 串同理。
- **接口需要稳定的设备标识**：`web_id` / `tea_uuid` 由 `data/device.json` 里的随机种子派生，种子丢了会换设备标识；不要每次运行都随机生成。
- **`code` 要按数字判**：`0` 成功；`710012001` 登录失效；`710010702` 是服务端「系统错误」——详情接口偶发时可以重试，领取接口返回它表示被拒绝（`CLAIM_REFUSED`），**当天不要在网页接口反复重试**，让用户去豆包电脑版点「立即签到」。
- **网页接口不能真正领取**：`POST /alice/ug/campaign/landing/checkin` 在本机 Web 会话里一律回 `710010702 系统错误`，2026-12-17 实测在已登录豆包网页的 Chrome 页面里带 `X-Bogus`（`window.bdms.frontierSign({'X-MS-PAYLOAD': payload})`）+ `msToken` 调用也是同样错误，点客户端自己的「立即签到」也是「签到失败，请稍后重试」。因此 `poll` 当天 `CLAIM_REFUSED` 后不再重复发写请求。
- **浏览器通道（`DOUBAO_TRANSPORT=auto|browser|http`）**：默认端口 `9222,9333,17331,17332`（`DOUBAO_BROWSER_PORTS` 可覆盖）。在 Chrome 实例里用 `PUT /json/new?url=` 临时开标签页打开 `https://www.doubao.com/chat/`，通过 `Runtime.evaluate` 做带签名的 `fetch`（`credentials:'include'`），完成即 `GET /json/close/<id>` 关掉标签页；只开临时标签页，不动用户已有标签页，也不用 Playwright 等第三方依赖（代码里自带极简 CDP WebSocket 客户端）。`auto` 下浏览器未登录/不可用会自动退回 Cookie + HTTP。`status`/`doctor` 的接口检查不走浏览器通道。
- **领取接口幂等**：已签时返回 `data.idempotent=true`，按 `ALREADY` 处理；签完再查一次 detail 拿最新连续天数与累计额度当成功证据。
- **Cookie 库版本 ≥ 24 时**，解密结果前 32 字节是 host 的 SHA-256，要去掉。
- **Cookie 库被客户端占用**：先复制到临时目录（连同 `-wal`/`-shm`）再只读查询，别直接打开原库。