#!/usr/bin/env bash
# 找到已有安装，没有就 clone 一份，然后交给仓库里的 install-macos.sh。
# 幂等：可重复运行。参数原样透传（--time 08:30 / --dry-run / --uninstall）。
set -euo pipefail

REPO_URL="https://github.com/leo-306/doubao-auto-checkin.git"
DEFAULT_HOME="$HOME/Library/Application Support/doubao-auto-checkin"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 1) 本脚本在仓库内（skill/doubao-auto-checkin/scripts/）→ 直接用这个仓库
if [ -f "$HERE/../../../checkin.py" ]; then
    REPO="$(cd "$HERE/../../.." && pwd)"
else
    # 2) 脚本被单独拷到技能目录 → 找已有的安装副本
    REPO=""
    for cand in "${DOUBAO_HOME:-}" "$DEFAULT_HOME" "$HOME/Documents/doubao-auto-checkin"; do
        [ -n "$cand" ] || continue
        [ -f "$cand/checkin.py" ] && { REPO="$cand"; break; }
    done
    # 3) 都没有 → clone 到 Application Support（不放 Documents，避开 TCC 敏感目录）
    if [ -z "$REPO" ]; then
        printf '未找到已有安装，clone 到 %s\n' "$DEFAULT_HOME"
        mkdir -p "$(dirname "$DEFAULT_HOME")"
        git clone --depth 1 "$REPO_URL" "$DEFAULT_HOME"
        REPO="$DEFAULT_HOME"
    fi
fi

printf '安装目录：%s\n' "$REPO"
[ -f "$REPO/install-macos.sh" ] || { printf '✗ 缺少 install-macos.sh\n' >&2; exit 1; }
[ -f "$REPO/ax/doubao_signin.swift" ] || { printf '✗ 缺少 ax/doubao_signin.swift\n' >&2; exit 1; }

chmod +x "$REPO/install-macos.sh" "$REPO/checkin.py" 2>/dev/null || true
exec "$REPO/install-macos.sh" "$@"
