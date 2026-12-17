#!/usr/bin/env bash
# doubao-auto-checkin 安装器（macOS）
#
# 做三件事：检查环境与登录态（doctor）→ 装 launchd 定时任务 → 再跑一次 doctor。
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
            HOUR=$((10#$HOUR))
            MINUTE=$((10#$MINUTE))
            (( HOUR <= 23 && MINUTE <= 59 )) || die "时间超出范围：$2"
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

[ "$(uname -s)" = "Darwin" ] || die "只支持 macOS（其他系统可用 DOUBAO_COOKIE 环境变量手动运行 checkin.py）"

PYTHON=""
for cand in "${DOUBAO_PYTHON:-}" /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3 "$(command -v python3 || true)"; do
    [ -n "$cand" ] && [ -x "$cand" ] || continue
    if "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
        PYTHON="$cand"
        break
    fi
done
[ -n "$PYTHON" ] || die "没找到可用的 python3（需要 Python 3.8+）"

ok "Python：$PYTHON ($("$PYTHON" -V 2>&1))"

if command -v openssl >/dev/null 2>&1 || [ -x /usr/bin/openssl ]; then
    ok "openssl：$(command -v openssl || echo /usr/bin/openssl)"
else
    die "找不到 openssl（解密本机 Cookie 需要）"
fi

# 登录态检查：会读一次本机 Cookie 并请求签到状态接口（只查不领）
if [ "$DRY_RUN" -eq 1 ]; then
    say "[dry-run] 跳过 doctor（需要先确认本机已登录豆包）"
elif ! "$PYTHON" "$HERE/checkin.py" doctor; then
    die "自检未通过：请先打开并登录豆包电脑版（或 Chrome 登录 www.doubao.com），再重跑本脚本"
fi

# ---------------------------------------------------------------- 定时任务

if [ "$DRY_RUN" -eq 1 ]; then
    say "[dry-run] 写入 $PLIST"
    say "[dry-run] 计划：每天 $(printf '%02d:%02d' "$HOUR" "$MINUTE") 执行 $PYTHON $HERE/checkin.py poll"
    say "[dry-run] launchctl bootstrap gui/$(id -u) $PLIST"
    exit 0
fi

mkdir -p "$HOME/Library/LaunchAgents" "$HERE/data"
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

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST" || die "launchctl bootstrap 失败，看 $PLIST"
ok "已安装定时任务 ${LABEL}：每天 $(printf '%02d:%02d' "$HOUR" "$MINUTE")"

say ""
say "日志：$HERE/data/checkin.log"
say "定时输出：$HERE/data/launchd.out / launchd.err"
say "卸载：$0 --uninstall"