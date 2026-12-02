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
