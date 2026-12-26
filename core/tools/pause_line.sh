#!/bin/bash
# pause_line.sh <line_id> [...]      暂停一条线，保留可续跑
#
# 为什么要有这个：推理服务是**整场战役唯一的瓶颈**。实测 31 个 agent 并发时，单轮要 8 小时
# （224 turns，2.2 分钟一个 turn）；并发砍到 1/3，单轮就回到 3 小时左右。总吞吐是定死的，
# 但「半条线」的价值是 0 —— 所以在一个截止时间之前，**少开几条、把开着的跑完**，
# 比同时开满、每条都卡在一半，拿到的成品多。这就是降 WIP。
#
# 做三件事：
#   1. 杀掉本轮的进程组（`.running` 里的 pid 是 setsid 出来的组长）；
#   2. **先把会话 id 落盘**到 `session.<role>` —— run_agent.sh 只在 CLI 正常退出后才写它，
#      半路杀掉就不会写，那条线下次就是全新会话，这一轮的几个小时白扔；
#   3. 放 `STOP`，让守护进程不再派活。
#
# STATE 故意**不改**：守护进程看到 RUNNING + 死 pid 会按 FAILED 处理，去重试同一轮，
# 而 run_agent.sh 带 `--resume $(cat session.<role>)`，于是续上同一个会话接着做。
# 恢复：`resume_line.sh <line_id>`。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"

[ $# -ge 1 ] || { echo "用法: pause_line.sh <line_id> [...]"; exit 2; }

for lid in "$@"; do
  L=$P/lines/$lid
  [ -d "$L" ] || { echo "SKIP $lid 没有这条线"; continue; }

  read -r pid what when < <(cat "$L/.running" 2>/dev/null || echo "- - -")
  role=author
  case "${what:-}" in
    *rev*|*review*) role=reviewer ;;
    *audit*)        role=reviewer ;;
  esac

  # 2 先落会话 id（哪怕进程已经自己死了也要补）
  sidf=$L/session.$role
  if [ ! -s "$sidf" ]; then
    newest=$(ls -t "$L"/rounds/$role-r*.jsonl 2>/dev/null | head -1)
    if [ -n "${newest:-}" ]; then
      sid=$("$LOOM_PY" - "$newest" <<'PY'
import json, sys
for ln in open(sys.argv[1], errors="replace"):
    try: e = json.loads(ln)
    except Exception: continue
    if e.get("session_id"):
        print(e["session_id"]); break
PY
)
      [ -n "${sid:-}" ] && { echo "$sid" > "$sidf"; echo "  session.$role <- $sid（run_agent 没机会写，这里补上）"; }
    fi
  fi

  # 3 先放 STOP，再杀 —— 反过来的话守护进程可能在这两步之间又派一轮
  touch "$L/STOP"
  printf '%s role=%s round=%s pid=%s\n' "$(date '+%F %T')" "$role" "${what:-?}" "${pid:-?}" > "$L/PAUSED"

  # 1 杀进程组
  if [ "${pid:-}" != "-" ] && [ -n "${pid:-}" ] && kill -0 "$pid" 2>/dev/null; then
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null
    for _ in 1 2 3 4 5 6 7 8 9 10; do
      kill -0 "$pid" 2>/dev/null || break
      sleep 1
    done
    kill -0 "$pid" 2>/dev/null && kill -KILL -- "-$pid" 2>/dev/null
    echo "PAUSED $lid（role=$role round=${what:-?} pid=$pid 已停，会话可续）"
  else
    echo "PAUSED $lid（本来就没在跑；已放 STOP）"
  fi
  echo "$(date '+%F %T') $lid PAUSE role=$role round=${what:-?}" >> "$P/EVENTS.log"
done
