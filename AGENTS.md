# AGENTS.md

给「帮我把这个仓库跑起来」的 Agent 看的执行说明。人不用读这份，直接看 [README](README.md)。

## 目标

把本仓库装成每天自动签到，一次跑通，不向用户索要任何凭据。

## 一条命令

```bash
git clone https://github.com/leo-306/doubao-auto-checkin.git "$HOME/Library/Application Support/doubao-auto-checkin" \
  && cd "$HOME/Library/Application Support/doubao-auto-checkin" \
  && chmod +x install-macos.sh checkin.py \
  && ./install-macos.sh --time 09:20
```

`install-macos.sh` 幂等，依次完成：

1. 检查 macOS / 豆包客户端 / `python3`（3.8+）
2. 编译 `ax/doubao_signin.swift` → `bin/doubao-ax-signin`（缺 Xcode CLT 会提示 `xcode-select --install` 并退出 1）
3. 检查辅助功能权限；没有就打开系统设置面板，轮询等待最多 3 分钟
4. 写 `~/Library/LaunchAgents/com.doubao.autocheckin.plist` 并 `launchctl bootstrap`
5. 跑 `python3 checkin.py doctor`

## 前置条件

- macOS 12+
- 豆包客户端已安装，且**登录过**（工具只点界面，没有登录态就没得点）
- Xcode Command Line Tools（`xcode-select -p` 有输出即可）
- 可选参数：`--time HH:MM`（默认 09:20）、`--dry-run`、`--uninstall`

## 需要用户动手的一步

**辅助功能授权无法自动化**。如果脚本停在权限检查：

1. 告诉用户打开「系统设置 → 隐私与安全性 → 辅助功能」
2. 需要勾选的文件，脚本已经打印出来：Python 解释器（如 `/usr/local/bin/python3`）和 `bin/doubao-ax-signin`
3. 勾选后脚本会自己继续，不要重开一次安装

## 用户问「这权限安全吗」怎么答

用户看到要授权辅助功能，往往会担心。按事实回答，**不要承诺「零风险」**——这个权限本身范围很宽（能读任意 App 的界面文字、模拟点击），能保证的是这个工具的行为：

- 不联网：仓库里没有任何 HTTP 客户端，断网跑结果一样
- 不碰凭据：不读钥匙串、不读 `Cookies`、不读客户端数据目录
- 不截图/不录屏：只遍历 AX 树找「立即签到」这一颗按钮
- 只点一次：找到才 `AXPress`，找不到就返回「今日已签」，不碰其他控件
- 不改系统：不写客户端配置、不改系统设置、不装常驻服务
- 可撤销：系统设置取消勾选立即失效；`./install-macos.sh --uninstall` 摘掉定时任务

还要主动说一句：风险不在工具本身，而在「以后谁用这个被授权的程序」。所以建议勾具体目标（`/usr/local/bin/python3` 或 `bin/doubao-ax-signin`），别勾一个会被反复复用的通用 shell。代码可自行核验：`ax/doubao_signin.swift`（约 310 行）+ `checkin.py`（约 270 行），无预编译二进制、无第三方依赖。

## 验收

```bash
python3 checkin.py doctor        # 5 项全 ✓
bin/doubao-ax-signin --check     # {"result":"AX_OK",...}
launchctl print "gui/$(id -u)/com.doubao.autocheckin" | head -5
```

`checkin.py run` 输出这三种都算正常：

- `SUCCESS` —— 本次签到成功
- `ALREADY` —— 今天已经签过
- `PENDING` —— 界面没就绪，稍后重试

## 不要做

- 不要读钥匙串、不要读 `Cookies` 数据库、不要导出任何 Cookie —— 这个项目刻意不走那条路
- 不要修改 `ax/doubao_signin.swift` 里的匹配文案来「适配」错误，先看 `doctor` 打印的客户端版本
- 不要提交 `data/`、`bin/`、日志或截图

## 四条踩过的坑（改代码前先看）

- **豆包在后台时 `AXPress` 是空操作**：返回 `.success`，界面毫发不动。所以必须先把它切到前台再点；切不到前台就报 `NOT_FOREGROUND`，不要在后台假装点过。前台判定用 `NSWorkspace.frontmostApplication`（`isActive` 会骗人）；后台 CLI 调 `NSRunningApplication.activate` 常常抢不过，1.2s 没抢到就补 `open -b`。
- **按钮不可见时 `AXPress` 同样返回 `.success`**：侧栏折叠 / 窗口太窄时，签到卡片仍留在 AX 树里，但 `AXSize` 宽度是 0（坐标像 `@-600,871 0x54`），按下去没有任何效果。所以点之前必须校验「尺寸 > 2 且中心点落在某块屏幕里」，不可见就先点「显示侧栏」撑开，撑不开报 `CARD_HIDDEN`，绝不点不可见元素。
- **`AXPress` 对 Chromium 自绘按钮普遍不可靠**：按钮明明可见（184×36），`AXPress` 仍返回 `.success` 而界面毫无反应。所以按下后要观察 2 秒，界面没动静就补一次真实鼠标点击（`CGEvent` 屏幕坐标 + 命中测试），再等成功证据。
- **「立即签到」按钮消失 ≠ 签到成功**：面板重渲染、卡片被虚拟列表卸载、窗口销毁都会让按钮消失。成功要么有成功文案，要么按钮连续消失 ≥6s 且 AX 树健康（节点数 ≥300）。拿不到证据只能报 `UNCONFIRMED`。

