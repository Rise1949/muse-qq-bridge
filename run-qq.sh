#!/usr/bin/env bash
# QQ 桥统一入口：设好数据/状态目录，用本桥自己的 venv 跑 qqbot.py
set -euo pipefail
BASE="$(cd "$(dirname "$0")" && pwd)"
export QQ_BRIDGE_DIR="$BASE"
export QQ_DATA_DIR="$BASE/data"
export QQ_HOOK_STATE_DIR="${QQ_HOOK_STATE_DIR:-$HOME/hooks/state}"
PY="$BASE/venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "venv 不存在：先按 README 建 $BASE/venv 并装 requirements.txt" >&2
  exit 1
fi
exec "$PY" "$BASE/code/qqbot.py" "$@"
