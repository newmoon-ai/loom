#!/bin/bash
# coord_converge.sh <line_id> <K> "<理由>"
#
# 协调方把候选第 K 轮的 REVISE 改判为 CONVERGED，直接进实现阶段。
#
# 什么时候用：复核方判了 REVISE，但**唯一挡轮的是难度**（认真读者全过 / 闭卷命中 / spec 占比）。
# 用户 2026-11-26 裁定：「偏易也可以提交，不要卡他；尽量难就行，难不上去就算了」—— 只因难度不许 REVISE。
# 在那条规则送到复核方之前开跑的复核轮，仍会按旧校准要求「先加深一轮」，这里把它改回来。
# 别的 A 类问题没修完时**不要**用它：那是正当的 REVISE。
#
# 做的事和引擎收敛时一样（review_round.sh 的 CONVERGED 分支），外加留痕：
#   1. 如果作者已经开跑了 d(K+1)，停掉它（pause_line.sh；轮的进程组会变成僵尸等守护进程回收，不算活着）；
#   2. review/dK-REVISE → dK-REVISE-overridden，touch dK-CONVERGED；
#   3. 改判理由追加进 dK-findings.md —— compose_round 会把它原样带进实现第 1 轮的输入；
#   4. in/d(K+1).txt → .overridden；compose_round <线> i 0 写出 in/i1.txt；
#   5. STATE 写成 DONE dK reviewed=CONVERGED，记 COORD-OVERRIDE 事件，resume_line.sh 放行。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
[ $# -ge 3 ] || { echo "用法: coord_converge.sh <line_id> <K> \"<理由>\""; exit 2; }
ID=$1; K=$2; WHY=$3
L=$P/lines/$ID; R=$L/review
[ -d "$L" ] || { echo "没有这条线: $ID"; exit 2; }
[ -e "$R/d$K-REVISE" ] || [ -e "$R/d$K-REVISE-overridden" ] || { echo "d$K 不是 REVISE，不改"; exit 2; }
[ "$(cat "$L/ROUND" 2>/dev/null)" = "$K" ] || { echo "ROUND=$(cat "$L/ROUND" 2>/dev/null) ≠ $K：compose_round 会拼错轮次，不改"; exit 2; }
NEXT=d$((K+1))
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
[ -e "$R/d$K-REVISE" ] && mv "$R/d$K-REVISE" "$R/d$K-REVISE-overridden"
touch "$R/d$K-CONVERGED"
if ! grep -q "协调方改判：CONVERGED" "$R/d$K-findings.md" 2>/dev/null; then
  {
    echo; echo "---"; echo
    echo "## 协调方改判：CONVERGED（$(date '+%F %T')）"; echo
    echo "$WHY"; echo
    echo "原标记改名为 \`d$K-REVISE-overridden\`。实现阶段照上面复核意见里的其余条目处理；"
    echo "在本轮里尽力加深判据（不为此多开一轮），加深不上去就在 README 与 meta.json 如实标「偏易：……」。"
    echo "如果候选 $NEXT 的作者轮已经开跑又被停掉，会话里那段上下文忽略即可。"
  } >> "$R/d$K-findings.md"
fi
[ -e "$L/in/$NEXT.txt" ] && mv "$L/in/$NEXT.txt" "$L/in/$NEXT.txt.overridden"
"$LOOM_PY" "$CODE/tools/compose_round.py" "$ID" i 0 >/dev/null || { echo "compose_round 失败，线保持暂停"; exit 1; }
echo "DONE d$K reviewed=CONVERGED rc=0 $(date '+%F %T') 协调方改判" > "$L/STATE"
loom_event "$ID COORD-OVERRIDE d$K REVISE->CONVERGED $WHY"
bash "$CODE/tools/resume_line.sh" "$ID" | tail -1
echo "CONVERGED-BY-COORD $ID d$K → in/i1.txt $(wc -c < "$L/in/i1.txt") 字节"
