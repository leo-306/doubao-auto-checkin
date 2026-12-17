---
name: doubao-auto-checkin
description: 豆包「天天领额度」每日签到与额度领取的安装、执行与排错。当用户说「豆包签到」「今天签到了吗」「帮我装个自动签到」「签到失败了」，或提到每日额度、签到额度、签到时间时使用。读取本机已登录的豆包电脑版/浏览器登录态，优先用与豆包电脑版客户端一致的参数调用活动接口签到；接口失败时兜底激活豆包客户端点击「立即签到」并回查确认。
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
python3 <repo>/checkin.py status   # 只看状态，不领取，不写结果
```

输出一行 JSON，`report` 字段可直接转述给用户，不要改写数值。

**排错**

```bash
python3 <repo>/checkin.py doctor
```

按 `result` / `error` 处理，别急着重装：

| `result` / `error` | 处置 |
|---|---|
| `NO_COOKIE` | 没找到已登录的豆包会话：让用户打开并登录豆包电脑版（或 Chrome 登录 www.doubao.com）后重跑 |
| `NO_LOGIN` | Cookie 库里没有 `sessionid`：让用户确认客户端/浏览器已登录，或重新登录一次 |
| `KEYCHAIN_DENIED` | 钥匙串授权被拒或超时：让用户手动跑一次 `doctor`，在弹窗点「始终允许」 |
| `COOKIE_UNREADABLE` | Cookie 加密方式不受支持：重新登录客户端，或用 `DOUBAO_COOKIE` 环境变量指定 |
| `AUTH_EXPIRED` | Cookie 失效（接口返回 710012001）：重新登录豆包电脑版 |
| `NO_TASK` | 这个账号没有「每日签到」任务（工作版/飞书企业账号），不是故障 |
| `CLAIM_REFUSED` | 服务端拒绝领取（710010702 系统错误）：接口和点击兜底都领不了，属服务端/账号侧拒绝；当天不再重试，如实告知用户 |
| `NEED_AX` / `NO_CLIENT` / `NO_WINDOW` | 点击兜底前提不满足：辅助功能未授权 / 客户端没启动 / 界面没就绪 |
| `UI_UNCONFIRMED` | 点了「立即签到」但接口回查仍未签到或没有成功证据，提示用户人工确认 |
| `API_ERROR` / `NETWORK_ERROR` | 服务端异常或网络失败（已自动重试 2 次）；稍后再收，检查网络 |
| `ALREADY` | 今天已签，属正常结果，不是错误 |
| `PENDING` | 仅 `status` 返回：今天还没签 |

## 定时

本 skill 不负责调度。要周期执行，用平台的定时任务能力（本地环境）或 `install-macos.sh` 装 launchd，命令固定为 `checkin.py poll`——当天已成功会秒退；否则先查状态，已签不重复领取。

## 边界

- 不把 Cookie、钥匙串密钥写进任何文件、日志或聊天回复
- 不把 `checkin.py` 复制进本 skill 目录，避免两份代码漂移
- 浏览器网页端没有签到入口，不要再加回浏览器/CDP 通道；点击兜底只走豆包客户端的「立即签到」按钮
- 接口或字段变了先看 `doctor` 输出与 `data/checkin.log`，不要直接猜