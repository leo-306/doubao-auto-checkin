#!/usr/bin/env bash
# doubao-auto-checkin 安装器（macOS）
#
# 做四件事：编译 AX 辅助程序 → 检查辅助功能权限 → 装 launchd 定时任务 → 跑 doctor。
# 幂等：重复运行会更新同名任务，不会叠加。
#
# 用法:
#   ./install-macos.sh                  # 默认每天 09:20
#   ./install-macos.sh --time 08:30     # 自定义时间
#   ./install-macos.sh --dry-run        # 只打印计划，不改系统
#   ./install-macos.sh --uninstall      # 卸载定时任务

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LABEL="com.doubao.autocheckin"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
AX_SRC="$HERE/ax/doubao_signin.swift"
AX_BIN="$HERE/bin/doubao-ax-signin"
HOUR=9
MINUTE=20
DRY_RUN=0
DO_UNINSTALL=0

say()  { printf '%s\n' "$*"; }
ok()   { printf '✓ %s\n' "$*"; }
warn() { printf '! %s\n' "$*"; }
die()  { printf '✗ %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
    case "$1" in
        --time)
            [ $# -ge 2 ] || die "--time 需要一个值，例如 --time 08:30"
            HOUR="${2%%:*}"
            MINUTE="${2##*:}"
            [[ "$HOUR" =~ ^[0-9]+$ && "$MINUTE" =~ ^[0-9]+$ ]] || die "时间格式应为 HH:MM"
            shift 2
            ;;
        --dry-run)   DRY_RUN=1; shift ;;
        --uninstall) DO_UNINSTALL=1; shift ;;
        -h|--help)   sed -n '2,14p' "$0"; exit 0 ;;
        *)           die "未知参数：$1" ;;
    esac
done

# ---------------------------------------------------------------- 卸载

if [ "$DO_UNINSTALL" -eq 1 ]; then
    if [ -f "$PLIST" ]; then
        if [ "$DRY_RUN" -eq 1 ]; then
            say "[dry-run] launchctl bootout gui/$(id -u)/$LABEL"
            say "[dry-run] rm $PLIST"
        else
            launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
            rm -f "$PLIST"
            ok "已卸载定时任务 $LABEL"
        fi
    else
        warn "没有找到 $PLIST，可能本来就没装"
    fi
    say "脚本文件和 data/ 已保留；要清干净就手动删掉整个目录。"
    exit 0
fi

# ---------------------------------------------------------------- 环境检查

[ "$(uname -s)" = "Darwin" ] || die "只支持 macOS"

APP=""
for cand in /Applications/Doubao.app "$HOME/Applications/Doubao.app"; do
    [ -d "$cand" ] && APP="$cand" && break
done
[ -n "$APP" ] || die "没找到豆包客户端，先从官网装好并登录一次"

PYTHON=""
for cand in "${DOUBAO_PYTHON:-}" /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3 "$(command -v python3 || true)"; do
    [ -n "$cand" ] && [ -x "$cand" ] || continue
    if "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
        PYTHON="$cand"
        break
    fi
done
[ -n "$PYTHON" ] || die "没找到可用的 python3（需要 Python 3.8+，已装 Xcode CLT 的话 /usr/bin/python3 就够）"

ok "客户端：$APP"
ok "Python：$PYTHON ($("$PYTHON" -V 2>&1))"

# ---------------------------------------------------------------- 编译辅助程序

if [ ! -x "$AX_BIN" ] || [ "$AX_SRC" -nt "$AX_BIN" ]; then
    if ! xcode-select -p >/dev/null 2>&1; then
        warn "缺少 Xcode Command Line Tools（编译 Swift 需要）"
        say "请先运行：xcode-select --install，装完再重跑本脚本"
        exit 1
    fi
    if [ "$DRY_RUN" -eq 1 ]; then
        say "[dry-run] swiftc -O $AX_SRC -o $AX_BIN"
    else
        mkdir -p "$HERE/bin"
        swiftc -O "$AX_SRC" -o "$AX_BIN" || die "编译失败"
        ok "已编译 AX 辅助程序"
    fi
else
    ok "AX 辅助程序已是最新"
fi

# ---------------------------------------------------------------- 辅助功能权限

AX_STATE="unknown"
if [ -x "$AX_BIN" ]; then
    AX_STATE="$("$AX_BIN" --check 2>/dev/null | tail -1 | "$PYTHON" -c 'import json,sys
try: print(json.loads(sys.stdin.read().strip()).get("result",""))
except Exception: print("")' 2>/dev/null || true)"
fi

if [ "$AX_STATE" != "AX_OK" ]; then
    warn "还没有辅助功能权限（当前：${AX_STATE:-未知}）"
    say ""
    say "  需要手动勾选一次，无法用脚本代劳："
    say "  系统设置 → 隐私与安全性 → 辅助功能 → 点「+」加入下面这个文件"
    say "    $PYTHON"
    say "  以及（如果用 launchd 定时跑）："
    say "    $AX_BIN"
    say ""
    if [ "$DRY_RUN" -eq 0 ]; then
        open "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility" 2>/dev/null || true
        say "已尝试打开系统设置面板。勾选后回来按回车继续（最多等 3 分钟）…"
        for _ in $(seq 1 36); do
            if [ -x "$AX_BIN" ] && "$AX_BIN" --check 2>/dev/null | grep -q '"AX_OK"'; then
                AX_STATE="AX_OK"
                break
            fi
            sleep 5
        done
        [ "$AX_STATE" = "AX_OK" ] || die "仍未获得辅助功能权限，授权后重跑本脚本即可"
        ok "辅助功能权限已就绪"
    fi
else
    ok "辅助功能权限已就绪"
fi

# ---------------------------------------------------------------- 定时任务

if [ "$DRY_RUN" -eq 1 ]; then
    say "[dry-run] 写入 $PLIST"
    say "[dry-run] 计划：每天 $(printf '%02d:%02d' "$HOUR" "$MINUTE") 执行 $PYTHON $HERE/checkin.py poll"
    say "[dry-run] launchctl bootstrap gui/$(id -u) $PLIST"
    exit 0
fi

mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<PLIST_EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>$PYTHON</string>
        <string>$HERE/checkin.py</string>
        <string>poll</string>
    </array>
    <key>WorkingDirectory</key>
    <string>$HERE</string>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key><integer>$HOUR</integer>
        <key>Minute</key><integer>$MINUTE</integer>
    </dict>
    <key>StandardOutPath</key>
    <string>$HERE/data/launchd.out</string>
    <key>StandardErrorPath</key>
    <string>$HERE/data/launchd.err</string>
    <key>RunAtLoad</key>
    <false/>
</dict>
</plist>
PLIST_EOF

mkdir -p "$HERE/data"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST" || die "launchctl bootstrap 失败，看 $PLIST"
ok "已安装定时任务 $LABEL：每天 $(printf '%02d:%02d' "$HOUR" "$MINUTE")"

# ---------------------------------------------------------------- 收尾自检

say ""
"$PYTHON" "$HERE/checkin.py" doctor || warn "doctor 有未通过项，先按上面提示处理"
say ""
say "日志：$HERE/data/checkin.log"
say "定时输出：$HERE/data/launchd.out / launchd.err"
say "卸载：$0 --uninstall"
