#!/bin/bash
# cand_round.sh <line_id> <input_file>   one candidate-stage author round + the adapter's gates + a snapshot.
#
# Category-agnostic: what a candidate IS, and what makes one well-formed, comes from ADAPTER.toml. This script
# only owns the line's bookkeeping -- round number, STATE, snapshot, event log -- which is identical for every
# category and is the part three separate pipelines had each rewritten.
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
ID=$1; IN=$(readlink -f "$2"); L=$P/lines/$ID
K=$(( $(cat "$L/ROUND" 2>/dev/null || echo 0) + 1 ))
echo "RUNNING d$K author $(date '+%F %T') prompt=$IN" > "$L/STATE"
loom_event "$ID AUTHOR-START d$K"
bash "$CODE/tools/run_agent.sh" "$L" author "$IN"
RC=$?
# Invariant 6 (docs/ENGINE.md): a round that died in transport -- 429, socket, CLI crash -- never happened.
# Do not consume the round number: the daemon re-dispatches the same input on the same session. Advancing it
# would hand the reviewer an empty product and cost a full review round (RepoQA paid that once).
MARK=$("$LOOM_PY" "$CODE/tools/adapter.py" get report.candidate)
RND=$(ls -t "$L/rounds" 2>/dev/null | grep '^author-r.*\.jsonl$' | head -1)
HASREP=0
[ -n "$RND" ] && grep -q "$MARK" "$L/rounds/$RND" && HASREP=1
if [ $RC -ne 0 ] && [ $HASREP -eq 0 ]; then
  echo "FAILED d$K rc=$RC no-report $(date '+%F %T') prompt=$IN" > "$L/STATE"
  loom_event "$ID AUTHOR-FAILED d$K rc=$RC (round not consumed)"
  exit 0
fi
# 尾巴（闸门+快照+结算）统一在 finish_cand.sh 里 —— reap() 要能单独补跑它。
bash "$CODE/tools/finish_cand.sh" "$ID" "$K" "$RC" "$HASREP" "$IN"
