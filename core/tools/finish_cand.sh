#!/bin/bash
# finish_cand.sh <ID> <N|K> <RC> <HASREP>
#
# cand_round.sh 的尾巴：闸门 → 快照 → 轮号 → STATE → 事件。
# 单独成一个脚本是为了让 loomd 的 reap() 在「agent 跑完了但尾巴丢了」时只补这一段。
# cand_round.sh 自己也调它，所以只有一份实现。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
ID=$1; L=$P/lines/$ID; K=$2; RC=${3:-0}; HASREP=${4:-1}
IN=${5:-}
GSUM=$(bash "$CODE/tools/run_gates.sh" "$L" candidate "d$K")
CK=$(echo "$GSUM" | sed -n 's/^check=\([A-Za-z-]*\).*/\1/p')
# the agent finished but wrote no report: the round counts (it produced files), but it is flagged for the reviewer
[ $HASREP -eq 0 ] && CK="$CK-NO_REPORT"
rm -rf "$L/snap/d$K"; mkdir -p "$L/snap/d$K"
CDIR=$("$LOOM_PY" "$CODE/tools/adapter.py" get artifact.candidate_dir)
cp -a "$L/work/${CDIR:-out}/." "$L/snap/d$K/" 2>/dev/null
mkdir -p "$L/snap/d$K/gates"
cp -a "$L"/gates/d$K-* "$L/snap/d$K/gates/" 2>/dev/null || true
echo "$K" > "$L/ROUND"
if [ $RC -ne 0 ] && [ "${CK%%-*}" != PASS ]; then
  echo "FAILED d$K rc=$RC $GSUM $(date '+%F %T') prompt=$IN" > "$L/STATE"
else
  echo "DONE d$K check=$CK rc=$RC $(date '+%F %T')" > "$L/STATE"
fi
loom_event "$ID AUTHOR-END d$K rc=$RC $GSUM"
