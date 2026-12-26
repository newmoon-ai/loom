#!/bin/bash
# loom_events.sh "<YYYY-MM-DD HH:MM:SS>" [放各类战役根的目录]
#
# 打印严格晚于该时刻、值得协调方动手的事件（带两位类别前缀，按时间排）：判决、READY、协调方改判、失败、
# 要人（COORD-NEEDED）、题包放错、实现轮结束（带闸门汇总）、闸门重跑。
#
# 用法是**在控制机上每分钟新开一次 ssh 拉一次**，把最后一条的时间当下一次的起点：
#   since=$(date -u '+%F %T'); while true; do out=$(ssh <合成机> "bash $CODE/../tools/loom_events.sh '$since'");
#     [ -n "$out" ] && { echo "$out"; since=$(echo "$out" | tail -1 | awk '{print $2" "$3}'); }; sleep 60; done
# 不要用一条长连接 `tail -F`：2026-11-26 实测两次 —— 一次是 mawk 从管道读入按块缓冲、30 分钟一条不吐；
# 一次是连接不断也不出数据，漏了 10 条事件（三条主线收敛都在里面）。轮询一次失败只丢这一分钟。
ROOT=${2:-${LOOM_CAMPAIGNS:?要 LOOM_CAMPAIGNS 或第二个参数}}
PAT="VERDICT|READY|FAILED|COORD|MISPLACED|OVERRIDDEN|OVERRIDE|AUTHOR-END i|GATES-RERUN"
for f in "$ROOT"/*/EVENTS.log; do
  [ -f "$f" ] || continue
  c=$(basename "$(dirname "$f")"); c=${c:0:2}
  awk -v c="$c" -v s="$1" '($1" "$2) > s {print c" "$0}' "$f"
done | sort -k2,3 | grep -E "$PAT"
