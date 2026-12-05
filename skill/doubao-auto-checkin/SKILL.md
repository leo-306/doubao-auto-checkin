---
name: doubao-auto-checkin
description: 豆包电脑版每日签到与额度领取的安装、执行与排错。当用户说「豆包签到」「今天签到了吗」「帮我装个自动签到」「签到失败了」，或提到每日额度、签到额度、签到时间时使用。只通过 macOS 辅助功能点击已登录客户端，不读取任何凭据。
---

# 豆包每日签到

仓库：`https://github.com/leo-306/doubao-auto-checkin`

安装步骤和参数以仓库根的 `AGENTS.md` 为唯一来源，本 skill 只做路由和判断，不复制那份步骤。

## 第一步：找已安装副本

按顺序找 `checkin.py`，第一个命中就用它，不要重复安装：

1. 当前仓库（本 skill 在 `skill/doubao-auto-checkin/`，仓库根就是 `../..`）
2. `$DOUBAO_HOME`
3. `~/Library/Application Support/doubao-auto-checkin`
4. `~/Documents/doubao-auto-checkin`

都没找到 → 走安装。

## 按意图执行

**安装 / 设定时**

```bash
bash skill/doubao-auto-checkin/scripts/bootstrap.sh --time 09:20
```

仓库内运行就用当前这份；技能被单独拷出去时，脚本会自己找已装副本，找不到才 clone 到 `~/Library/Application Support/doubao-auto-checkin`。最后统一调 `install-macos.sh`。幂等，可重复跑；`--dry-run` 只看计划。

**立刻签到 / 查状态**

```bash
python3 <repo>/checkin.py run      # 真签到
python3 <repo>/checkin.py status   # 只看，不点击，不写结果
```

输出一行 JSON，`report` 字段可直接转述给用户，不要改写数值。

**排错**

```bash
python3 <repo>/checkin.py doctor
```

按 `result` 处理，别急着重装：

| `result` / 现象 | 处置 |
|---|---|
| `NEED_AX` | 引导授权：系统设置 → 隐私与安全性 → 辅助功能，勾选 `python3` 与 `bin/doubao-ax-signin`。授权无法自动化，不要让用户重装 |
| `NO_CLIENT` | 客户端没装或拉不起来，让用户手动打开一次 |
| `NO_WINDOW` | 进程在但窗口唤不出（常见于更新弹窗），点一下 Dock 图标再跑 |
| `UI_NOT_READY` | 界面没渲染完或处于登出态，确认客户端是登录状态后重试一次 |
| `UNCONFIRMED` | 点了但没拿到成功证据。让用户自己看一眼额度，**不要连点**；现场快照在 `data/shots/dump-*.json` |
| `NOT_FOREGROUND` | 豆包切不到前台，没点。等应用空闲或让用户手动跑一次 `checkin.py run` |
| `ALREADY` | 今天已签，属正常结果，不是错误 |

## 定时

本 skill 不负责调度。要周期执行，用平台的定时任务能力（本地环境）或 `install-macos.sh` 装 launchd，命令固定为 `checkin.py poll`——`poll` 当天已签会秒退，不碰客户端。

## 边界

- 不读钥匙串、不读 `Cookies`、不读客户端数据目录；权限失败就去引导授权，**不要改成解密 Cookie 的方案**
- 不把 `checkin.py` 复制进本 skill 目录，避免两份代码漂移
- 不修改仓库里的按钮文案匹配来「适配」报错，先看 `doctor` 打印的客户端版本
