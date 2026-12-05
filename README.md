<div align="center">

<img src="assets/cover.jpg" alt="doubao-auto-checkin —— 豆包每日签到自动领额度" width="100%">

# 🫘 doubao-auto-checkin

**每天帮你点一下豆包客户端里的「立即签到」，领 200 额度**

不读钥匙串 · 不碰 Cookie · 不开无头浏览器 · 不带任何密钥

[![License: MIT](https://img.shields.io/badge/License-MIT-8B5CF6?style=flat&logo=opensourceinitiative&logoColor=white)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-macOS%2012%2B-F43F5E?style=flat&logo=apple&logoColor=white)]()
[![Language](https://img.shields.io/badge/Python%20%2B%20Swift-3.8%2B%20%7C%205.5%2B-1F6FEB?style=flat&logo=swift&logoColor=white)]()
[![Stars](https://img.shields.io/github/stars/leo-306/doubao-auto-checkin?style=flat&logo=github&logoColor=white&color=F59E0B)](https://github.com/leo-306/doubao-auto-checkin/stargazers)

</div>

> 一个自包含的小工具：Python 负责调度和幂等，Swift 负责通过 macOS 辅助功能（AX）点那颗按钮。**仓库里没有任何密钥**，运行时不读取任何凭据——因为豆包客户端本身已经是登录态，点界面就够了。

> [!TIP]
> **⭐ 顺手点个 Star** —— 客户端一改版，按钮文案或侧栏结构就可能变，修复会推到这里。Star 一下，等哪天连签断了，能一秒翻回来。

---

## ✨ 特性

| | 特性 |
|:---:|---|
| 🔐 | **零凭据** —— 不读钥匙串、不读 `Cookies` 库、不注入浏览器，仓库不含任何密钥 |
| 🖱️ | **像人一样点** —— 前台 `AXPress`，必要时补一次真实鼠标点击（命中测试确认点在按钮上），不改客户端配置、不写客户端数据目录 |
| 🎯 | **只认证据** —— 点完必须出现成功提示或按钮持续消失才算 `SUCCESS`，拿不到证据就报 `UNCONFIRMED`，不会假报成功 |
| ⚠️ | **会抢一次焦点** —— 豆包在后台时点击是空操作，所以签到前会把它切到前台，跑完不还原 |
| ♻️ | **幂等** —— 只认「立即签到」按钮，没有就是今天已签；重复运行不会多领 |
| 🧾 | **一行 JSON** —— `report` 是人话，`needs_attention` 标出要人处理的情况 |
| 🧰 | **零第三方依赖** —— Python 标准库 + 系统自带的 Swift 编译器 |
| 📦 | **自包含** —— 两个文件（`checkin.py` + `ax/doubao_signin.swift`），不需要 pip / npm |
| ⏰ | **两种定时** —— 系统级 launchd（零 token）或 AI 自动化（跨平台） |
| 🤖 | **可让 Agent 装** —— 一条链接丢给你的 Agent，它自己 clone、编译、授权、建任务 |

---

## 📋 前置条件

- ✅ macOS 12 及以上
- ✅ 已安装并**登录过**豆包电脑版（客户端是登录态，工具才有得点）
- ✅ Xcode Command Line Tools（编译 Swift 辅助程序）：`xcode-select --install`
- ✅ Python 3.8+（macOS 自带的 `/usr/bin/python3` 就够，装了 CLT 之后可用）
- ⬜ 可选：装了 `git` 就直接 clone；没有就 Code → Download ZIP 解压
- ⚠️ 必须授予**辅助功能**权限（系统设置 → 隐私与安全性 → 辅助功能）。这是唯一需要你手动点一次的步骤——**授权本身可随时撤销，且这个工具不联网、不读凭据、不截图**，往下看[权限说明](#关于辅助功能权限安全吗)

> [!WARNING]
> 别把仓库放在 `~/Documents`、`~/Desktop`、`~/Downloads` 下。macOS 的 TCC 会拦截后台进程读取这些目录，launchd 里跑会静默失败，错误只出现在 `.err` 文件里。建议放 `~/Library/Application Support/` 或任意普通目录。

---

## 🚀 快速开始

### 方式一：把链接丢给 Agent（推荐）

直接丢给你的 Agent，一句话就够——细节它自己会看仓库里的 [`AGENTS.md`](AGENTS.md)：

```text
帮我把这个仓库跑起来并设置每天 09:20 自动签到：https://github.com/leo-306/doubao-auto-checkin
```

如果这个 Agent 已经装了本仓库的 skill，连链接都不用给——说一句「装个豆包自动签到」就行。装法见下面的「给 Agent 装技能」。技能只是入口，安装步骤仍然只在这一份 [`AGENTS.md`](AGENTS.md) 里，不会出现两套说法。

### 给 Agent 装技能（可选）

仓库里的 [`skill/doubao-auto-checkin/`](skill/doubao-auto-checkin/) 是一个标准 Agent Skill，包含触发词、执行路由和排错表，不复制任何签到代码。把它放进 Agent 的 skills 目录即可，用软链接最省事——改仓库即生效，不会有两份实现：

```bash
git clone https://github.com/leo-306/doubao-auto-checkin.git ~/.local/share/doubao-auto-checkin
ln -s ~/.local/share/doubao-auto-checkin/skill/doubao-auto-checkin \
      "$HOME/Library/Application Support/Doubao/Default/.doubao/agent_mode/workspace/.user_skills/doubao-auto-checkin"
```

装完新开一个对话，说「装个豆包自动签到」或「今天签到了吗」就能命中。技能里只做一件事：找已装副本 → 没有就 `git clone` 到 `~/Library/Application Support/doubao-auto-checkin` → 交给 `install-macos.sh`。删掉那个软链接就完整卸载，不影响已装的定时任务。

### 方式二：手动

```bash
git clone https://github.com/leo-306/doubao-auto-checkin.git
cd doubao-auto-checkin

# 1) 编译 AX 辅助程序（首次运行也会自动编）
mkdir -p bin && swiftc -O ax/doubao_signin.swift -o bin/doubao-ax-signin

# 2) 授予辅助功能权限
#    系统设置 → 隐私与安全性 → 辅助功能 → 勾选你的终端

# 3) 自检
python3 checkin.py doctor

# 4) 跑一次
python3 checkin.py run
```

`doctor` 全绿就说明能用了：

```text
✓ 豆包客户端 —— 运行中
✓ 客户端版本 —— 2.38.20
✓ AX 辅助程序 —— bin/doubao-ax-signin
✓ 辅助功能权限 —— 已授权，客户端在线
✓ 目录可写 —— /path/to/doubao-auto-checkin

结论：全部通过，可以签到
```

---

## 🤖 让 Agent 帮你装：它要做什么

`install-macos.sh` 就是给 Agent 用的，一条命令做四件事，可重复运行（幂等）：

1. **检查环境**：macOS、豆包客户端、`python3`（按 `/opt/homebrew` → `/usr/local` → `/usr/bin` 顺序挑一个可用的）
2. **编译辅助程序**：源码比二进制新就重编，缺 CLT 会明确告诉你 `xcode-select --install`
3. **辅助功能授权**：检测不到权限时自动打开系统设置对应面板，并轮询等待最多 3 分钟；你勾选后它自己继续
4. **装 launchd 任务**：生成 `~/Library/LaunchAgents/com.doubao.autocheckin.plist`、`launchctl bootstrap`，最后跑 `doctor`

```bash
./install-macos.sh                 # 默认每天 09:20
./install-macos.sh --time 08:30    # 自定义时间
./install-macos.sh --dry-run       # 只打印计划，不改系统
./install-macos.sh --uninstall     # 卸载定时任务（保留脚本和 data/）
```

> [!NOTE]
> 只有一件事 Agent 替不了你：**在系统设置里勾选辅助功能**。macOS 的 TCC 授权必须由人点，脚本只能把面板打开、把需要勾选的文件路径打印出来。
>
> 用 launchd 定时跑时，要勾的是 **辅助程序本体** `bin/doubao-ax-signin`（launchd 不继承终端的授权）；手动在终端跑时，勾的是终端。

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

`poll` 的意义：先看 `data/last-result.json`，**当天已签就秒退，连客户端都不碰**。所以同一天多触发几次没有额外开销，也不会重复领取。

不想用脚本的话，仓库里还有 `doubao-auto-checkin.plist.example` 可以手动改路径后 `launchctl bootstrap`。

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
python3 checkin.py silent     # 签到，结果写日志
python3 checkin.py poll       # 当天已签则秒退，未签才签到（定时用这个）
python3 checkin.py status     # 只看状态，不点击、不写结果
python3 checkin.py doctor     # 自检
```

辅助程序可以单独用，方便排查：

```bash
bin/doubao-ax-signin           # 签到
bin/doubao-ax-signin --dry     # 只看状态，不点
bin/doubao-ax-signin --check   # 只验证权限与客户端在线
```

输出示例：

```json
{"result": "SUCCESS", "report": "签到成功，+200 额度",  "needs_attention": false, "ts": "2026-12-03 09:20:11", "gained": 200, "evidence": "「立即签到」按钮消失并持续 6s 以上（AXPress）"}
{"result": "ALREADY", "report": "今日已签到，无需重复领取", "needs_attention": false, "ts": "2026-12-03 09:20:08"}
{"result": "PENDING", "report": "今日尚未签到（有「立即签到」按钮）", "needs_attention": false, "ts": "..."}
{"result": "UNCONFIRMED", "report": "点了「立即签到」但没拿到成功证据：…", "needs_attention": true, "ts": "..."}
{"result": "ERROR",   "report": "NEED_AX: 未获得辅助功能权限", "needs_attention": true,  "ts": "..."}
```

| 字段 | 说明 |
|---|---|
| `result` | `SUCCESS` / `ALREADY` / `PENDING` / `UNCONFIRMED` / `ERROR` |
| `report` | 一句话结论，可直接播报 |
| `needs_attention` | 是否需要人介入 |
| `gained` | 本次到账额度（仅 `SUCCESS`；读不到数字时为 `null`，`report` 里也不会编造） |
| `evidence` | 判定依据（命中的文案 / 按钮消失时长 / 点击方式），排错时先看这个 |

退出码：`SUCCESS` / `ALREADY` / `PENDING` → `0`，`UNCONFIRMED` → `2`，其余 → `1`。

---

## ⚙️ 工作原理

```
┌────────────────────────┐
│  checkin.py (Python)   │  调度、幂等、日志、JSON 输出
└───────────┬────────────┘
            │ 子进程
┌───────────▼─────────────────────────────────────────┐
│  bin/doubao-ax-signin (Swift)                       │
│  1. 按 bundle id 找到 com.bot.pc.doubao             │
│  2. AXEnhancedUserInterface=true → 让 Chromium 建树  │
│  3. 遍历 AX 树（上限 60000 节点）                    │
│  4. 找 AXButton「立即签到」                          │
│  5. 把客户端切到前台（后台 AXPress 是空操作）          │
│  6. AXPress；无效再补一次带命中测试的真实点击          │
│  7. 25s 内要证据：成功文案 / 按钮消失 ≥6s 且树健康     │
│     拿不到证据 → UNCONFIRMED，绝不报成功              │
└─────────────────────────────────────────────────────┘
```

为什么不用别的路子：

| 方案 | 问题 |
|---|---|
| 直接调私有接口 | `/alice/*` 带 bdms 风控 SDK 签名，裸 HTTP 一律「系统错误」，逆签名成本高且随版本失效 |
| 解 Cookie 再注入浏览器 | 要读钥匙串主密钥 + 全量导出 Cookie，凭据暴露面大，客户端一升级就废 |

### 客户端状态兼容性

实测环境：macOS + 豆包 2.38.20（Chromium 147）。

| 客户端状态 | 行为 | 实测耗时 |
|---|---|---|
| 窗口前台 / 后台 | 直接点，不抢焦点 | 0.55 s |
| `Cmd+H` 隐藏 | 直接读树直接点，跑完仍保持隐藏 | 0.61 s |
| 最小化到 Dock | 直接读树直接点，跑完仍保持最小化 | 0.57 s |
| 点了叉、Dock 图标还在 | `open -b` 唤回窗口后点 | 1.0 s |
| 完全退出 | `open -b` 拉起后点（兜底） | 1.8 s |

三个踩过的坑，也写进了代码注释：

- **只认按钮，不认卡片文案**：签到成功后卡片仍留在离屏 DOM 里，能看到「今日签到领 200 额度」但按钮已消失。按文案判断会永久误报「未签到」。
- **判断窗口看 `AXWindows` 数组**，不看 `AXMainWindow`：后者在最小化/隐藏时返回 `nil`，误判成关窗就会 `open` 把窗口硬拉出来。
- **只有点不动才还原窗口**：正常路径不 unhide、不取消最小化、不抢焦点。

---

## 🔧 配置

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `DOUBAO_AX_TIMEOUT` | `90` | 调用辅助程序的超时秒数 |
| `DOUBAO_DATA_DIR` | `./data` | 日志与结果文件目录 |
| `DOUBAO_CHECKIN_LOG` | `$DOUBAO_DATA_DIR/checkin.log` | 日志路径 |
| `DOUBAO_PYTHON` | 自动探测 | 指定安装器使用的 python3 |

`data/checkin.log` 超过 512 KB 自动截断，只留最近 200 行。

---

## 🩺 故障排查

| 现象 | 原因与处理 |
|---|---|
| `NEED_AX` | 没有辅助功能权限。系统设置 → 隐私与安全性 → 辅助功能；launchd 场景要勾辅助程序本体 |
| `NO_CLIENT` | 客户端没装，或 `open -b com.bot.pc.doubao` 拉不起来 |
| `NO_WINDOW` | 进程在但窗口唤不出（常见于卡在更新弹窗），手动点一下 Dock 图标再跑 |
| `UI_NOT_READY` | 界面没渲染完，或客户端处于登出态（只能读到登录页） |
| `UNCONFIRMED` | 点了但拿不到成功证据（按钮又回来 / 卡片消失但无提示）。**先手动看一眼额度，别连续重试**；现场快照在 `data/shots/dump-*.json` |
| `NOT_FOREGROUND` | 豆包切不到前台（被别的应用占着焦点）。后台点击是空操作，所以没点。等它空闲或手动 `run` 一次 |
| `SWIFTC_FAILED` | 没有 Xcode Command Line Tools，或 `ax/` 源码被改动 |
| launchd 任务没动静 | 手动 `python3 checkin.py run` 先跑通；再看 `data/launchd.err`；确认辅助程序有授权 |

排错顺序：`doctor` → 手动 `run` → `data/checkin.log` → `data/launchd.err`。

---

## 🔐 安全与隐私

- **不读取任何凭据**：不访问钥匙串、不读 `Cookies` 数据库、不申请网络权限
- **不注入浏览器**：不起无头 Chrome，不加载活动页
- **不截图**：定位完全基于 AX 树；`data/` 里只有结果 JSON 和日志
- **不发网络请求**：所有动作止于本机客户端的一次点击
- **不改客户端**：只 `AXPress` 一颗按钮，不写客户端配置或数据目录
- **仓库干净**：无密钥、无 Cookie、无账号信息；`data/`、`.venv/`、`bin/` 均在 `.gitignore`

唯一授予的权限是「辅助功能」（Accessibility），它允许读取任意 App 的界面结构。如果不接受这个权限模型，这个工具就不适合你。

### 关于「辅助功能」权限，安全吗？

先说清楚它有多宽：这是 macOS 权限模型里范围最大的一个，被授权的程序理论上能读取任意 App 的界面文字、模拟点击。所以值不值得给，应该由你判断，而不是由一句「放心」替你决定。

给之前可以这样核验这个工具：

| 能不能 | 事实 |
|---|---|
| 联网？ | ❌ 整个仓库没有任何 HTTP 客户端，断网跑行为一致 |
| 读凭据？ | ❌ 不碰钥匙串、不碰 `Cookies`、不碰客户端数据目录 |
| 看你的屏幕？ | ❌ 不截图、不录屏，只遍历 AX 树找一颗按钮 |
| 乱点别的东西？ | ❌ 只点文案是「立即签到」的按钮；补真实点击前用命中测试确认那个坐标上就是这颗按钮，不是就中止 |
| 抢焦点？ | ⚠️ 会。豆包在后台时点击无效，所以签到前会把它切到前台一次，跑完不还原（不抢焦点就签不上） |
| 改你的东西？ | ❌ 不写客户端配置、不改系统设置、不装后台服务 |
| 能撤销吗？ | ✅ 系统设置里取消勾选立即失效；`./install-macos.sh --uninstall` 同时摘掉定时任务 |

代码量就是全部：`checkin.py` 约 270 行、`ax/doubao_signin.swift` 约 310 行，没有预编译二进制、没有第三方依赖，可以直接读完。

真正的风险不在这个工具，而在「以后谁会用到这个被授权的程序」。所以建议把权限勾给**具体目标**（`/usr/local/bin/python3` 或 `bin/doubao-ax-signin`），不要勾给一个会被反复复用的通用 shell；不放心时随时取消勾选，改用手动 `python3 checkin.py run`。

---

## ❓ FAQ

**Q：为什么必须开辅助功能权限？**
A：因为做法是「读界面 + 点按钮」。AX 是 macOS 唯一能拿到界面结构并触发按钮的接口。不开就只能回到读 Cookie 的老路，那正是这个项目想避开的。

**Q：辅助功能授权会不会有安全风险？**
A：权限本身很宽（能读任意 App 的界面），所以这里不打包票，只给可核验的事实：这个工具不联网、不读凭据、不截图、只按一颗按钮，且随时可以在系统设置里取消。逐条对照见[上面的权限说明](#关于辅助功能权限安全吗)。

**Q：客户端没开着能签吗？**
A：能。会 `open -b` 拉起来再点。但**必须是已登录状态**——登出态只能读到登录页。

**Q：会重复领取吗？**
A：不会。只认「立即签到」按钮，按钮不存在就是已签；`poll` 还会先看本地结果文件当天短路。

**Q：客户端升级后失效了怎么办？**
A：先 `python3 checkin.py doctor` 看客户端版本，再 `bin/doubao-ax-signin --dry` 看还能不能读到按钮。多半是文案或侧栏结构变了，改 `ax/doubao_signin.swift` 里的匹配字符串即可。

**Q：Windows 能用吗？**
A：不能。Windows 版没有同款辅助功能能力，要用 UIAutomation 重写，目前没做。

---

## 📄 License

[MIT](LICENSE)

## 免责声明

非官方工具，与字节跳动 / 豆包无隶属关系。仅供个人在自己已登录的客户端上做重复操作自动化。

使用风险自负：客户端升级、活动规则调整都可能导致失效或行为变化，请以官方说明为准。

---

<sub>English: A tiny macOS CLI that checks in for Doubao desktop's daily reward by pressing the existing button through the Accessibility API — no keychain access, no cookie decryption, no headless browser. `python3 checkin.py run` to sign in, `poll` for scheduling, `./install-macos.sh` to set up launchd.</sub>
