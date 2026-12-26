#!/usr/bin/env bash
# QQ 桥看门狗：每 30 秒查 daemon 心跳与队列积压。
# daemon 死了自动拉起；进程活着但心跳过期（假死）由 daemon-start
# 验 cmdline 后杀掉重拉；连续拉起失败 3 次才 wake 告警（防抖动误报）；
# pending 超 5 分钟无人认领告警。纯脚本，正常轮次零额度。
set -euo pipefail
umask 077
if [ -z "${HATCH_HOOK_RUNTIME:-}" ] || [ ! -r "$HATCH_HOOK_RUNTIME" ]; then
  echo "qq-maintenance: HATCH_HOOK_RUNTIME 未设置或不可读，拒绝运行" >&2
  exit 1
fi
source "$HATCH_HOOK_RUNTIME"

BRIDGE=${QQ_BRIDGE_DIR:-$HOME/workspace/qq-bridge}
STATE_DIR=${QQ_HOOK_STATE_DIR:-$HOME/hooks/state}
DATA=$BRIDGE/data
PENDING=$STATE_DIR/qq-pending.json
PROC=$STATE_DIR/qq-processing.json
FAIL_STATE=$DATA/watchdog-state.json
NOW=$(date +%s)
mkdir -p "$STATE_DIR" "$DATA"

exec 9>"$STATE_DIR/qq-maintenance.lock"
flock -n 9 || exit 0

fails=0
last_alert=0
if [ -s "$FAIL_STATE" ]; then
  fails=$(jq -r '.fails // 0' "$FAIL_STATE" 2>/dev/null || echo 0)
  last_alert=$(jq -r '.last_alert // 0' "$FAIL_STATE" 2>/dev/null || echo 0)
fi
save_state() {
  printf '{"fails":%s,"last_alert":%s}\n' "$1" "$2" \
    > "$FAIL_STATE.tmp.$$" && mv "$FAIL_STATE.tmp.$$" "$FAIL_STATE"
}

# daemon 存活判定：pid 活着且心跳 <180 秒
daemon_ok=0
health=$("$BRIDGE/run-qq.sh" health 2>/dev/null || echo '{}')
pid=$(printf '%s' "$health" | jq -r '.daemon_pid // empty' 2>/dev/null || true)
hb_age=$(printf '%s' "$health" | jq -r '.heartbeat_age_secs // -1' 2>/dev/null || echo -1)
if [ -n "$pid" ] && [ "$hb_age" -ge 0 ] && [ "$hb_age" -lt 180 ]; then
  daemon_ok=1
fi

if [ "$daemon_ok" = "1" ]; then
  if [ "$fails" -ge 3 ]; then
    save_state 0 0
    wake "daemon_recovered" "{}"
  fi
  save_state 0 "$last_alert"
else
  # 死了就拉起；假死（心跳过期）daemon-start 会杀掉重拉，不再被挡回
  "$BRIDGE/run-qq.sh" daemon-start >/dev/null 2>&1 || true
  fails=$((fails + 1))
  if [ "$fails" -ge 3 ] && [ $((NOW - last_alert)) -ge 3600 ]; then
    save_state "$fails" "$NOW"
    wake "daemon_down" "{\"consecutive_fails\":$fails}"
  fi
  save_state "$fails" "$last_alert"
  silent "daemon restarted, fails=$fails"
fi

# pending 无人认领超 5 分钟告警（有人认领走 watch 的回收逻辑）
if [ -s "$PENDING" ] && [ ! -f "$PROC" ] \
    && jq -e 'type == "object" and (.msgs | type == "array")' \
        "$PENDING" >/dev/null 2>&1; then
  count=$(jq '[.msgs[]?] | length' "$PENDING" 2>/dev/null || echo 0)
  mtime=$(stat -c %Y "$PENDING" 2>/dev/null || echo "$NOW")
  age=$((NOW - mtime))
  if [ "$count" -gt 0 ] && [ "$age" -ge 300 ]; then
    wake "pending_unclaimed" \
      "{\"count\":$count,\"minutes\":$((age / 60))}"
  fi
fi

# 全链路自检：每 30 分钟跑一次 selftest（连接/心跳/token/队列/去重存储），
# 不只看进程活着。失败才 wake 告警，1 小时内不重复。纯脚本零额度。
SELFTEST_STATE=$DATA/selftest-state.json
last_selftest=0
last_selftest_alert=0
if [ -s "$SELFTEST_STATE" ]; then
  last_selftest=$(jq -r '.last_run // 0' "$SELFTEST_STATE" 2>/dev/null || echo 0)
  last_selftest_alert=$(jq -r '.last_alert // 0' "$SELFTEST_STATE" 2>/dev/null || echo 0)
fi
if [ $((NOW - last_selftest)) -ge 1800 ] && [ "$daemon_ok" = "1" ]; then
  if selftest_out=$("$BRIDGE/run-qq.sh" selftest 2>/dev/null); then
    printf '{"last_run":%s,"last_alert":%s,"ok":true}\n' \
      "$NOW" "$last_selftest_alert" > "$SELFTEST_STATE.tmp.$$" \
      && mv "$SELFTEST_STATE.tmp.$$" "$SELFTEST_STATE"
  else
    printf '{"last_run":%s,"last_alert":%s,"ok":false}\n' \
      "$NOW" "$NOW" > "$SELFTEST_STATE.tmp.$$" \
      && mv "$SELFTEST_STATE.tmp.$$" "$SELFTEST_STATE"
    if [ $((NOW - last_selftest_alert)) -ge 3600 ]; then
      wake "selftest_failed" "{\"detail\":$(printf '%s' "${selftest_out:-{}}" | jq -c . 2>/dev/null || echo '{}')}"
    fi
  fi
fi

silent "ok"
