<div align="center">

<img src="assets/cover.jpg" alt="doubao-auto-checkin —— 豆包每日签到自动领额度" width="100%">

# 🫘 doubao-auto-checkin

**每天自动领取豆包「天天领额度」的签到奖励，再也不怕断签**

网页端接口直连 · 不开窗口不抢焦点 · 幂等不重复领 · 零第三方依赖

[![License: MIT](https://img.shields.io/badge/License-MIT-8B5CF6?style=flat&logo=opensourceinitiative&logoColor=white)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-macOS%2012%2B-F43F5E?style=flat&logo=apple&logoColor=white)]()
[![Language](https://img.shields.io/badge/Python-3.8%2B-1F6FEB?style=flat&logo=python&logoColor=white)]()
[![Stars](https://img.shields.io/github/stars/leo-306/doubao-auto-checkin?style=flat&logo=github&logoColor=white&color=F59E0B)](https://github.com/leo-306/doubao-auto-checkin/stargazers)

</div>

> 一个自包含的小工具：读取本机已登录的豆包电脑版（或浏览器）里的 `doubao.com` 登录态，用与豆包电脑版客户端一致的参数调用「天天领额度」活动接口完成每日签到；接口失败时兜底激活豆包客户端点击「立即签到」并回查确认。

> [!TIP]
> **⭐ 顺手点个 Star** —— 官方活动接口改版时修复会推到这里。Star 一下，等哪天连签断了，能一秒翻回来。

---

## ✨ 特性

| | 特性 |
|:---:|---|
| 🌐 | **网页端签到** —— 直接调用 `www.doubao.com` 的活动接口，不用打开窗口、不抢焦点、不受客户端界面改版影响 |
| 🔐 | **只读本机登录态** —— 从豆包电脑版（优先）或 Chrome / Edge / Brave 的 Cookie 库读 `doubao.com` Cookie；Cookie 只在内存里用，不落盘、不打印、不写日志 |
| ♻️ | **幂等** —— 先查状态；今天已签直接报 `ALREADY`，未签才调领取接口；重复运行不会多领 |
| 🧾 | **一行 JSON** —— `report` 是人话，`needs_attention` 标出要人处理的情况 |
| 🧰 | **零第三方依赖** —— Python 标准库 + 系统自带 `openssl`，不用 `pip install` |
| 📦 | **单文件** —— 全部逻辑在 `checkin.py`，外加 `install-macos.sh` 装定时任务 |
| 🔁 | **自动重试** —— 网络抖动或 5xx 短暂重试 2 次 |
| ⏰ | **两种定时** —— 系统级 launchd（零 token）或 AI 自动化（跨平台） |
| 🤖 | **可让 Agent 装** —— 一条链接丢给你的 Agent，它自己 clone、自检、建任务 |

---

## 📋 前置条件

- ✅ macOS 12 及以上（非 macOS 可设置 `DOUBAO_COOKIE` 环境变量手动运行）
- ✅ 已安装并**登录过**豆包电脑版；或者用 Chrome / Edge / Brave 登录过 `https://www.doubao.com`
- ✅ Python 3.8+（标准库即可）
- ✅ 系统自带 `openssl`（macOS 最低档也自带；用来解密 Chromium 的 v10 Cookie）
- ⬜ 可选：装了 `git` 就直接 clone；没有就 Code → Download ZIP 解压

> [!NOTE]
> 第一次读取钥匙串里的 `Doubao Safe Storage` 条目时，macOS 可能弹窗询问是否允许访问，点**始终允许**即可。这一步只需一次。
>
> 别把仓库放在 `~/Documents`、`~/Desktop`、`~/Downloads` 下。macOS 的 TCC 会拦截后台进程读取这些目录，launchd 里跑会静默失败，错误只出现在 `.err` 文件里。建议放 `~/Library/Application Support/` 或任意普通目录。

---

## 🚀 快速开始

### 方式一：把链接丢给 Agent（推荐）

直接丢给你的 Agent，一句话就够——细节它自己会看仓库里的 [`AGENTS.md`](AGENTS.md)：

```text
帮我把这个仓库跑起来并设置每天 09:20 自动签到：https://github.com/leo-306/doubao-auto-checkin
```

如果这个 Agent 已经装了本仓库的 skill，连链接都不用给——说一句「装个豆包自动签到」就行。装法见下面的「给 Agent 装技能」。

### 给 Agent 装技能（可选）

仓库里的 [`skill/doubao-auto-checkin/`](skill/doubao-auto-checkin/) 是一个标准 Agent Skill，包含触发词、执行路由和排错表，不复制任何签到代码。把它放进 Agent 的 skills 目录即可，用软链接最省事——改仓库即生效，不会有两份实现：

```bash
git clone https://github.com/leo-306/doubao-auto-checkin.git ~/.local/share/doubao-auto-checkin
ln -s ~/.local/share/doubao-auto-checkin/skill/doubao-auto-checkin \
      "$HOME/Library/Application Support/Doubao/Default/.doubao/agent_mode/workspace/.user_skills/doubao-auto-checkin"
```

装完新开一个对话，说「装个豆包自动签到」或「今天签到了吗」就能命中。

### 方式二：手动

```bash
git clone https://github.com/leo-306/doubao-auto-checkin.git
cd doubao-auto-checkin

# 1) 自检（会读一次本机 Cookie 并查询当前签到状态，只查不领）
python3 checkin.py doctor

# 2) 跑一次
python3 checkin.py run

# 3) 装每天定时任务（默认 09:20）
./install-macos.sh --time 09:20
```

`doctor` 全绿就说明能用了：

```text
✓ Python —— 3.14.7
✓ openssl —— /usr/bin/openssl
✓ Cookie 来源 —— 豆包/Default
✓ 登录态 —— 已从 豆包 读取并解密（sessionid 有效）
✓ 签到接口 —— 已连通：今日已签（连续 4 天，累计 6900 额度）
✓ 目录可写 —— /path/to/doubao-auto-checkin

结论：全部通过，可以签到
```

---

## 🤖 让 Agent 帮你装：它要做什么

`install-macos.sh` 是给 Agent 用的，一条命令做三件事，可重复运行（幂等）：

1. **检查环境**：macOS、`python3`（按 `/opt/homebrew` → `/usr/local` → `/usr/bin` 顺序挑一个可用的）、`openssl`
2. **检查登录态**：跑 `checkin.py doctor`，读本机 Cookie 并请求一次签到状态接口；没登录会明确提示
3. **装 launchd 任务**：生成 `~/Library/LaunchAgents/com.doubao.autocheckin.plist`、`launchctl bootstrap`

```bash
./install-macos.sh                 # 默认每天 09:20
./install-macos.sh --time 08:30    # 自定义时间
./install-macos.sh --dry-run       # 只打印计划，不改系统
./install-macos.sh --uninstall     # 卸载定时任务（保留脚本和 data/）
```

---

## ⏰ 每日定时

### 模式对比

| 对比项 | 模式 A：系统级 launchd ⭐ | 模式 B：AI 自动化 |
|:---:|---|---|
| **原理** | launchd 直接跑 `checkin.py poll` | Agent 定时触发 → 跑脚本 → 汇报 |
| **Token 消耗** | **零** | 每次一次模型调用 |
| **聊天记录** | 零 | 每次一条 |
| **日志** | `data/checkin.log` + `data/launchd.out` | 聊天记录里 |
| **设置难度** | 低（一条命令） | 中（建一条自动化） |

### 模式 A：launchd（推荐）

```bash
./install-macos.sh --time 09:20
```

它会写入 `~/Library/LaunchAgents/com.doubao.autocheckin.plist`，内容是每天 09:20 执行：

```text
<python3> <repo>/checkin.py poll
```

`poll` 的意义：先看 `data/last-result.json`，**当天已成功就秒退**；否则查询服务端状态，已签报 `ALREADY`，未签才调领取接口。接口幂等，同一天多触发几次也不会重复领取。

**查看状态**

```bash
launchctl print gui/$(id -u)/com.doubao.autocheckin | head -20
tail -n 5 data/checkin.log
```

**卸载**

```bash
./install-macos.sh --uninstall
```

### 模式 B：AI 自动化（跨平台思路）

在任意支持定时触发 + 能跑命令的 Agent 里建一条每天 09:20 的自动化，提示词就是：

```text
运行 <python3> <仓库绝对路径>/checkin.py poll，
把输出 JSON 里的 report 字段一句话汇报给我。
needs_attention 为 true 或退出码非 0 时，额外提醒我处理。
```

适合不想碰 launchd 的人，代价是每次消耗一次模型调用。

---

## 🛠️ 手动运行

```bash
python3 checkin.py run        # 签到，输出 JSON
python3 checkin.py silent     # 签到，结果同时写日志并打印 JSON
python3 checkin.py poll       # 当天已成功则跳过，否则查状态/未签才领（定时用这个）
python3 checkin.py status     # 只看状态，不领取、不写结果
python3 checkin.py doctor     # 自检
```

输出示例：

```json
{"result": "SUCCESS", "report": "签到成功，+200 额度（连续 5 天，累计 7100 额度）", "needs_attention": false, "ts": "2026-12-17 09:20:08", "source": "豆包", "gained": 200, "continuous_days": 5, "total_amount": 7100, "evidence": "checkin 成功，detail 回查 checked_in_today=true"}
{"result": "ALREADY", "report": "今日已签到（连续 4 天，累计 6900 额度）", "needs_attention": false, "ts": "2026-12-16 19:41:02", "source": "豆包", "continuous_days": 4, "total_amount": 6900}
{"result": "PENDING", "report": "今日尚未签到（连续 4 天，累计 6900 额度）", "needs_attention": false, "ts": "...", "source": "豆包"}
{"result": "ERROR",   "report": "AUTH_EXPIRED: 豆包登录已过期（Cookie 失效），请重新登录豆包电脑版", "needs_attention": true, "error": "AUTH_EXPIRED"}
```

| 字段 | 说明 |
|---|---|
| `result` | `SUCCESS` / `ALREADY` / `PENDING`（仅 status）/ `ERROR` |
| `report` | 一句话结论，可直接播报 |
| `needs_attention` | 是否需要人介入（ERROR 时为 `true`） |
| `gained` | 本次到账额度（仅 `SUCCESS`） |
| `continuous_days` / `total_amount` | 连续签到天数 / 活动累计额度 |
| `source` | 登录态来源（豆包 / 豆包电脑版 / Chrome 等） |
| `evidence` | 判定依据，排错时先看这个 |
| `error` | 错误码：`NO_COOKIE` / `NO_LOGIN` / `KEYCHAIN_DENIED` / `COOKIE_UNREADABLE` / `AUTH_EXPIRED` / `NO_TASK` / `CLAIM_REFUSED` / `API_ERROR` / `NETWORK_ERROR` |

退出码：`SUCCESS` / `ALREADY` / `PENDING` → `0`，其余 → `1`。

---

## ⚙️ 工作原理

```
┌──────────────────────────────┐
│ 本机 Cookie 库               │  豆包电脑版 ~/Library/Application Support/Doubao
│  (Chromium SQLite)           │  或 Chrome / Edge / Brave
└──────────────┬───────────────┘
               │ 只看 doubao.com 且未过期的 Cookie
┌──────────────▼───────────────┐
│ 钥匙串 Doubao Safe Storage   │  PBKDF2-SHA1 → AES-128-CBC 解密 v10 Cookie
└──────────────┬───────────────┘
               │ Cookie 只在内存里
┌──────────────▼──────────────────────────────────────────────┐
│ POST www.doubao.com/alice/ug/campaign/v3/detail/            │  查今天是否已签
│   → tasks[daily_signin].daily_checkin.checked_in_today      │
│ POST www.doubao.com/alice/ug/campaign/landing/checkin       │  未签才领（幂等）
└──────────────┬──────────────────────────────────────────────┘
               │
        data/last-result.json + data/checkin.log
```

请求参数与点击兜底：

1. **接口优先**：请求参数对齐豆包电脑版 2.40.20 客户端前端（从客户端资源包 `hot_update_biz.pak` 里的 `bootstrapAccount` / `eP()` / `eA()` 确认）：`aid=582478`、`pc_version=doubao_pc_version=2.40.20`、`device_platform=web` + `doubao_device_platform=desktop`、`runtime=local_web`、`runtime_version=13.52.43`、随机 `web_tab_id`，并带 `Agw-Js-Conv: str` 请求头。
2. **客户端点「立即签到」真正的调用**：`POST /alice/ug/campaign/landing/checkin`，body 为 `{"scene":"pc_incentive_task_mvp_v3"}`；客户端只在 `code ∈ {0,200}` 且 `data.checked_in === true` 时算成功（见客户端 `s2-ug-sidebar-popup-host.*.js` 的 `DailyCheckIn` 调用）。
3. **点击兜底**：`DOUBAO_TRANSPORT=auto`（默认）下，接口失败时激活豆包电脑版，用 macOS 辅助功能（AX）找到「立即签到」按钮并真实点击（`ax/doubao_signin.swift`，按需编译到 `bin/doubao-ax-signin`，首次使用需要到「系统设置 → 隐私与安全性 → 辅助功能」勾选运行程序），点完再用 detail 接口回查确认 `checked_in_today=true`。`DOUBAO_TRANSPORT=http` 只用接口不点击；`DOUBAO_TRANSPORT=ui` 只用点击兜底。

> 实测（2026-12-17）：把接口参数对齐到客户端后，`landing/checkin` 仍返回 `710010702 系统错误`；客户端内点「立即签到」也弹「签到失败，请稍后重试」，日志同样是 `710010702`。这是服务端/账号侧拒绝，不是请求参数问题。遇到 `CLAIM_REFUSED` 当天不要反复重试。

### 登录态来源优先级

1. `DOUBAO_COOKIE` 环境变量（手动指定全文 Cookie，跨平台备用）
2. `DOUBAO_COOKIE_DB` 环境变量指定的 Cookie 库路径
3. 豆包电脑版 `~/Library/Application Support/DoubaoWork`（若装了工作版）
4. 豆包 `~/Library/Application Support/Doubao`
5. Chrome → Edge → Brave 的 `Default` / `Profile N`

---

## 🔧 配置

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `DOUBAO_COOKIE` | 空 | 直接指定 Cookie 字符串；设置后不再读本机 Cookie 库 |
| `DOUBAO_COOKIE_DB` | 空 | 指定 Cookie 库所在目录（含 `Default/Cookies` 或 `Default/Network/Cookies`） |
| `DOUBAO_DATA_DIR` | `./data` | 日志、结果、设备种子目录 |
| `DOUBAO_CHECKIN_LOG` | `$DOUBAO_DATA_DIR/checkin.log` | 日志路径 |
| `DOUBAO_TIMEOUT` | `20` | 接口请求超时秒数 |
| `DOUBAO_PYTHON` | 自动探测 | 指定安装器使用的 python3 |
| `DOUBAO_TRANSPORT` | `auto` | `auto`：接口优先，失败后点击客户端「立即签到」兜底；`http`：只用接口；`ui`：只用点击兜底 |
| `DOUBAO_AX_TIMEOUT` | `90` | 点击兜底等待客户端界面响应的超时秒数 |

`data/checkin.log` 超过 512 KB 自动截断，只留最近 200 行。`data/device.json` 只存一个随机设备种子，不含任何账号信息。

---

## 🩺 故障排查

| 错误码 / 现象 | 原因与处理 |
|---|---|
| `NO_COOKIE` | 没找到已登录的豆包会话。打开并登录豆包电脑版（或浏览器登录 www.doubao.com）后再跑 |
| `NO_LOGIN` | Cookie 库里没有未过期的 `sessionid`。确认已登录，或退出重新登录一次 |
| `KEYCHAIN_DENIED` | 钥匙串授权被拒或弹窗超时。手动跑一次 `python3 checkin.py doctor`，弹窗点「始终允许」 |
| `KEYCHAIN_MISSING` | 钥匙串里没有客户端的安全存储条目。确认豆包电脑版已正常安装并登录过 |
| `COOKIE_UNREADABLE` | Cookie 加密格式不受支持（如 v20）。重新登录客户端，或用 `DOUBAO_COOKIE` |
| `AUTH_EXPIRED` | Cookie 失效（接口返回 710012001）。重新登录豆包电脑版即可 |
| `NO_TASK` | 这个账号没有「每日签到」任务（工作版/飞书企业账号没有这个活动），不是故障 |
| `CLAIM_REFUSED` | 服务端拒绝领取（710010702 系统错误）：接口与点击兜底都会失败，属于服务端/账号侧拒绝，当天 `poll` 不会重复写请求 |
| `NEED_AX` / `NO_CLIENT` / `NO_WINDOW` | 点击兜底的前提不满足：辅助功能未授权（系统设置 → 隐私与安全性 → 辅助功能勾选运行程序）/ 客户端未启动 / 窗口未就绪 |
| `UI_UNCONFIRMED` | 点击了「立即签到」但接口回查仍未签到或拿不到成功证据，请人工确认额度是否到账 |
| `API_ERROR` / `NETWORK_ERROR` | 服务端异常或网络失败，已自动重试 2 次；稍后再试或检查网络 |
| launchd 任务没动静 | 手动 `python3 checkin.py run` 先跑通；再看 `data/launchd.err` 与 `data/checkin.log` |

排错顺序：`doctor` → 手动 `run` → `data/checkin.log` → `data/launchd.err`。

---

## 🔐 安全与隐私

- **只读 `doubao.com` 的 Cookie**：不解密其他域名，不全量导出浏览器数据
- **Cookie 只在内存里用**：不写文件、不打印、不进日志、不进仓库
- **密钥来自系统钥匙串**：读取豆包客户端自己的 `Doubao Safe Storage` 条目，macOS 会弹授权框，可用「始终允许」记住
- **只访问豆包域名**：网络请求只有 `https://www.doubao.com/alice/ug/campaign/...` 两个签到接口
- **默认不碰界面**：接口优先，不截图、不改客户端配置；只有接口失败走点击兜底时才会激活豆包客户端并点「立即签到」（需辅助功能权限）
- **仓库干净**：无密钥、无 Cookie、无账号信息；`data/`、`.venv/`、`bin/` 均在 `.gitignore`

需要如实说明的风险：登录 Cookie 等价于账号登录态，能读到它的程序就能操作该账号。这个工具的设计是只从你本人机器读取、只发往豆包官方域名；代码在 `checkin.py` 单文件里，可以直接读完再决定用不用。

---

## ❓ FAQ

**Q：客户端没开着能签吗？**
A：能。Cookie 存在本地磁盘里，不需要客户端在前台或运行。但**必须是已登录状态**——登出态或 Cookie 过期会报 `AUTH_EXPIRED`。

**Q：会重复领取吗？**
A：不会。先查 `detail`，`checked_in_today=true` 直接报 `ALREADY`；领取接口本身也幂等，重复调用返回 `idempotent:true`。

**Q：为什么第一次运行会弹钥匙串授权？**
A：Chromium 系的 Cookie 用系统钥匙串里的密钥加密。读取时 macOS 会问一次是否允许访问 `Doubao Safe Storage`，点「始终允许」后后续静默运行不再弹。

**Q：接口改了怎么办？**
A：这个项目依赖豆包网页端活动接口（`/alice/ug/campaign/...`）。如果官方改版，`doctor` 或 `run` 会返回 `API_ERROR` 并带上接口的 `code`/`msg`，按提示调整 `checkin.py` 顶部的 URL 与 `CAMPAIGN_GROUP` 即可。

**Q：Windows / Linux 能用吗？**
A：安装脚本只支持 macOS 自动读 Cookie。其他系统可以设置 `DOUBAO_COOKIE` 环境变量后直接运行 `python3 checkin.py run`（配合 cron / 任务计划）。

---

## 📄 License

[MIT](LICENSE)

## 致谢

接口协议参考了开源项目 [dsh-checkin-all](https://www.npmjs.com/package/dsh-checkin-all) 与 [workbuddy-auto-signin](https://github.com/88lin/workbuddy-auto-signin) 的设计思路（本机登录态 + 直接请求接口 + 一行 JSON 汇报）。

## 免责声明

非官方工具，与字节跳动 / 豆包无隶属关系。仅供个人在自己已登录的账号上做重复操作自动化。使用风险自负：活动规则调整可能导致失效或行为变化，请以官方说明为准。

---

<sub>English: A tiny macOS CLI that claims Doubao's daily check-in reward by calling the Doubao web activity API with the locally logged-in session cookie — no UI automation, no accessibility permission, no headless browser. `python3 checkin.py run` to check in, `poll` for scheduling, `./install-macos.sh` to set up launchd.</sub>