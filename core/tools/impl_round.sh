#!/bin/bash
# impl_round.sh <line_id> <input_file>   one implement-stage author round, then the coordinator's own gates.
#
# The gates are the adapter's (format gate, existence arms, leak scan for program-rebuild; a different list for
# another category) and they are re-run HERE, by the coordinator, not trusted from the author's report. That rule
# is the reason the pipeline catches its own mistakes, so it lives in the engine and is not negotiable per category.
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
ID=$1; IN=$(readlink -f "$2"); L=$P/lines/$ID
N=$(( $(cat "$L/IROUND" 2>/dev/null || echo 0) + 1 ))
echo "RUNNING i$N author $(date '+%F %T') prompt=$IN" > "$L/STATE"
loom_event "$ID AUTHOR-START i$N"
bash "$CODE/tools/run_agent.sh" "$L" author "$IN"
RC=$?
# Invariant 6 (docs/ENGINE.md): a round that died in transport -- 429, socket, CLI crash -- never happened.
# Do not consume the round number: the daemon re-dispatches the same input on the same session. Advancing it
# would hand the reviewer an empty product and cost a full review round (RepoQA paid that once).
MARK=$("$LOOM_PY" "$CODE/tools/adapter.py" get report.implement)
RND=$(ls -t "$L/rounds" 2>/dev/null | grep '^author-r.*\.jsonl$' | head -1)
HASREP=0
[ -n "$RND" ] && grep -q "$MARK" "$L/rounds/$RND" && HASREP=1
if [ $RC -ne 0 ] && [ $HASREP -eq 0 ]; then
  echo "FAILED i$N rc=$RC no-report $(date '+%F %T') prompt=$IN" > "$L/STATE"
  loom_event "$ID AUTHOR-FAILED i$N rc=$RC (round not consumed)"
  exit 0
fi
# 包放错位置的时候，把话说清楚。
# 实测：01 的一条实现线在 work/pkg/ 下建了一个完整的 918 MB 题包，而声明的产物路径是 work/out/pkg/
# （提示词里写了三处）—— 闸门只看声明的那个，于是只会报一句「没有 task.toml」，看不出是放错了地方。
# 这里**不替它挪**（那会把漂移藏起来），只在闸门产物里写一份准确的定位，下一轮的输入会原样带上它。
# 尾巴（闸门+快照+结算）统一在 finish_impl.sh 里 —— reap() 要能单独补跑它。
bash "$CODE/tools/finish_impl.sh" "$ID" "$N" "$RC" "$HASREP"
