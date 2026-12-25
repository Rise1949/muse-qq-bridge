#!/usr/bin/env bash
# QQ 桥消息 hook：每 5 秒查 pending 队列，有消息 wake。
# 桥 daemon 负责收消息落队列；本脚本只管唤醒 worker 与队列自愈，
# 纯脚本运行、不调用模型，空队列零额度。
set -euo pipefail
umask 077
if [ -z "${HATCH_HOOK_RUNTIME:-}" ] || [ ! -r "$HATCH_HOOK_RUNTIME" ]; then
  echo "qq-watch: HATCH_HOOK_RUNTIME 未设置或不可读，拒绝运行" >&2
  exit 1
fi
source "$HATCH_HOOK_RUNTIME"

BRIDGE=${QQ_BRIDGE_DIR:-$HOME/workspace/qq-bridge}
STATE_DIR=${QQ_HOOK_STATE_DIR:-$HOME/hooks/state}
mkdir -p "$STATE_DIR"
PENDING=$STATE_DIR/qq-pending.json
PROC=$STATE_DIR/qq-processing.json
NOW=$(date +%s)

# 单实例锁：重叠触发时后到者安静退出
exec 9>"$STATE_DIR/qq-watch.lock"
flock -n 9 || exit 0
touch "$STATE_DIR/qq-heartbeat"

queue_count() {
  local path=$1
  [ -s "$path" ] || { echo 0; return; }
  if ! jq -e 'type == "object" and (.msgs | type == "array")' \
      "$path" >/dev/null 2>&1; then
    local iso="$path.corrupt-$(date +%s)-$$"
    mv "$path" "$iso" 2>/dev/null || true
    log "PENDING_CORRUPT: quarantined $path as $iso"
    echo -1
    return
  fi
  jq '[.msgs[]?] | length' "$path" 2>/dev/null || echo 0
}

# 崩溃恢复（孤儿回收）：processing 超 10 分钟无人续租即视为 worker 已死，
# 其消息合并回 pending 头部（按 message_id 去重），pending 非空也照样回收，
# 避免新消息进来后孤儿批次永久卡死。用 ctime 判认领时间（mv 刷新 ctime、
# 保留 mtime），同微信桥语义。
pending_msgs=$(queue_count "$PENDING")
if [ "$pending_msgs" = "-1" ]; then
  wake "pending_corrupt" "{}"
  pending_msgs=0
fi
if [ -f "$PROC" ] \
    && [ -n "$(find "$PROC" -cmin +10 2>/dev/null || true)" ]; then
  proc_mtime=$(stat -c %Y "$PROC" 2>/dev/null || echo 0)
  if [ $((NOW - proc_mtime)) -ge 60 ]; then
    if [ "${pending_msgs:-0}" -eq 0 ]; then
      mv "$PROC" "$PENDING"
    else
      tmp="$PENDING.merge.$$"
      if jq -s '{msgs: ((.[0].msgs // []) + (.[1].msgs // [])
                | unique_by(.message_id))}' "$PROC" "$PENDING" > "$tmp" \
          && mv "$tmp" "$PENDING"; then
        rm -f "$PROC"
      else
        rm -f "$tmp"
        log "orphan merge failed, keeping processing file"
      fi
    fi
    log "recovered stale processing (orphan) into pending"
    pending_msgs=$(queue_count "$PENDING")
  fi
fi

if [ "${pending_msgs:-0}" -gt 0 ] 2>/dev/null; then
  wake "pending_qq_messages" \
    "{\"count\":$pending_msgs,\"pending_file\":\"$PENDING\"}"
else
  silent "no new messages"
fi
