#!/bin/bash
# coord_revoke.sh <line_id> <K> "<理由>" [理由文件]
#
# 协调方撤回实现第 K 轮的 READY，让这条线按新规则再走一轮。
#
# 什么时候用：题包签了 READY 之后，协调方发了新的 A 类规则（判据隔离、判定不得自报……），
# 而这个包正好中招。**只用于正确性**：判分能被伪造、材料泄漏、判据量错了东西。
# 不许因为难度撤回（用户 2026-11-26 裁定：偏易也交付）。
#
# 为什么要有这个脚本：11-26 到 11-27 我手工撤回了三次（raft-smoke 的判据没降权、07 主线同因、
# nftables 数 PASS 行），每次都要记得改标记、补 request、重拼下一轮、改 STATE、放行 —— 漏一步线就死在原地。
#
# 做的事（和引擎的 READY-OVERRIDDEN 分支一致，外加留痕）：
#   1. 线在跑就先停（pause_line.sh；僵尸进程不算活着）；
#   2. review/iK-READY → iK-READY-revoked，touch iK-REVISE；
#   3. 撤回理由追加进 iK-request.md —— 下一轮的作者输入会原样带上；
#   4. compose_round <线> i K 写出 in/i(K+1).txt；
#   5. STATE 写成 IDONE iK audited=REVISE，记 COORD-REVOKE 事件，resume_line.sh 放行。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
[ $# -ge 3 ] || { echo "用法: coord_revoke.sh <line_id> <K> \"<一句话理由>\" [理由文件]"; exit 2; }
ID=$1; K=$2; WHY=$3; WHYFILE=${4:-}
L=$P/lines/$ID; R=$L/review
[ -d "$L" ] || { echo "没有这条线: $ID"; exit 2; }
[ -e "$R/i$K-READY" ] || { echo "i$K 不是 READY（找不到 $R/i$K-READY），不改"; exit 2; }
[ "$(cat "$L/IROUND" 2>/dev/null)" = "$K" ] || { echo "IROUND=$(cat "$L/IROUND" 2>/dev/null) ≠ $K：compose_round 会拼错轮次，不改"; exit 2; }
[ -z "$WHYFILE" ] || [ -s "$WHYFILE" ] || { echo "理由文件 $WHYFILE 不存在或为空"; exit 2; }

if [ -s "$L/.running" ]; then
  read -r pid what _ < "$L/.running"
  st=$(ps -o stat= -p "$pid" 2>/dev/null | tr -d ' ')
  if [ -n "$st" ] && [ "${st#Z}" = "$st" ]; then
    bash "$CODE/tools/pause_line.sh" "$ID" | tail -1
    sleep 3
    st=$(ps -o stat= -p "$pid" 2>/dev/null | tr -d ' ')
    if [ -n "$st" ] && [ "${st#Z}" = "$st" ]; then echo "进程 $pid（$what）没停下来，不改"; exit 1; fi
  fi
fi

mv "$R/i$K-READY" "$R/i$K-READY-revoked"
# 线**根目录**那个 READY 文件也必须挪走 —— loomd 的 step() 第一句就是
# `if exists(L/STOP) or exists(L/READY): return None`，只改 review/ 下的标记，
# 撤回会「成功」但守护进程永远不再派发这条线（2026-11-27 实测：八条线撤回后状态、
# 标记、下一轮输入全对，EVENTS 也记了，却一条都没起来）。
if [ -e "$L/READY" ]; then
  mv "$L/READY" "$L/READY-revoked-i$K"
  echo "线根 READY 文件挪为 READY-revoked-i$K（否则 loomd 不再派发这条线）"
fi
touch "$R/i$K-REVISE"
if ! grep -q "协调方撤回 READY" "$R/i$K-request.md" 2>/dev/null; then
  {
    echo; echo "---"; echo
    echo "## 协调方撤回 READY（$(date '+%F %T')）"; echo
    echo "$WHY"; echo
    [ -n "$WHYFILE" ] && { cat "$WHYFILE"; echo; }
    echo "这是**正确性**问题，不是难度问题：不要借这一轮改判据点、真值、规模或题面难度。"
    echo "改完以新规则要求的臂实测 0 + 参考解满分（3 次）为准重新签 READY。"
    echo "原标记改名为 \`i$K-READY-revoked\`，留在原处备查。"
  } >> "$R/i$K-request.md"
fi
"$LOOM_PY" "$CODE/tools/compose_round.py" "$ID" i "$K" >/dev/null || { echo "compose_round 失败，线保持暂停"; exit 1; }
echo "IDONE i$K audited=REVISE rc=0 $(date '+%F %T') 协调方撤回 READY" > "$L/STATE"
loom_event "$ID COORD-REVOKE i$K READY->REVISE $WHY"
bash "$CODE/tools/resume_line.sh" "$ID" | tail -1
echo "REVOKED-BY-COORD $ID i$K → in/i$((K+1)).txt $(wc -c < "$L/in/i$((K+1)).txt") 字节"
