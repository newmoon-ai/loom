#!/bin/bash
# resume_line.sh <line_id> [...]     恢复一条被 pause_line.sh 暂停的线
#
# 撤掉 STOP、清掉重试计数，守护进程下一轮轮询就会把这一轮**续上同一个会话**重派
# （STATE 还是 RUNNING + 死 pid → 按 FAILED 走重试分支 → run_agent.sh 带 --resume）。
#
# `.retries` 必须清：暂停一次就占掉一次重试额度，两次之后守护进程会判「连续失败两轮」
# 然后停下等人 —— 那条线就再也不会自己动了。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"

[ $# -ge 1 ] || { echo "用法: resume_line.sh <line_id> [...]"; exit 2; }

for lid in "$@"; do
  L=$P/lines/$lid
  [ -d "$L" ] || { echo "SKIP $lid 没有这条线"; continue; }
  if [ ! -s "$L/session.author" ] && [ ! -s "$L/session.reviewer" ]; then
    echo "WARN $lid 没有任何 session.* —— 恢复后是**全新会话**，之前那一轮的工作只能靠盘上的产物找回来"
  fi
  rm -f "$L/STOP" "$L/PAUSED" "$L/.retries"
  echo "RESUMED $lid（STATE=$(head -c 60 "$L/STATE" 2>/dev/null)）"
  echo "$(date '+%F %T') $lid RESUME" >> "$P/EVENTS.log"
done
