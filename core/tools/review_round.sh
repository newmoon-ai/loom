#!/bin/bash
# review_round.sh <line_id> <K>   reviewer round on candidate dK (one reviewer session for the whole line),
# then compose the next input: REVISE -> in/d(K+1).txt, CONVERGED -> in/i1.txt, ABANDON -> STOP.
#
# The verdict markers are the engine's, not the adapter's: every category converges a design the same way, and a
# round that ends without one of the three markers is a round that did not happen (the daemon re-runs it).
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
ID=$1; K=$2; L=$P/lines/$ID; R=$L/review
mkdir -p "$R/ws"
PR=$L/in/review-d$K.txt
# A second dispatch after NOVERDICT is a new session turn on the same candidate.
# The resumed role omits the header, so regenerating the input would invalidate
# the first turn's binding. The fresh role message is still composed every time.
review_source_action=render
if [[ "${LOOM_BATCH:-}" == P19-checkpoint ]]; then
  review_source_action=$("$LOOM_PY" -IB "$CODE/../tools/workspace/prompt.py" --review-source "$L" "$K") || exit 75
fi
if [[ "$review_source_action" == render ]]; then
{
  if [ ! -s "$L/session.reviewer" ]; then
    "$LOOM_PY" "$CODE/tools/line_header.py" "$ID"; echo
    echo "# 本线 BRIEF"; echo; cat "$L/BRIEF.md"; echo
  fi
  bash "$CODE/tools/prompt_delta.sh" "$L" reviewer "$ADAPTER/prompts/candidate/REVIEWER.md" "$DOCS/FIXED.md"
  echo "# 候选第 $K 轮复核"
  echo
  echo "- 作者产物:\`$L/snap/d$K/\`(和 \`$L/work/out/\` 当前内容相同)"
  for g in "$L"/gates/d$K-*.txt; do
    [ -e "$g" ] || continue
    echo "- 闸门 \`$(basename "$g")\`:$(grep -m1 -E '^OVERALL|verdict=|^LEAKSCAN' "$g" 2>/dev/null)"
    # FAIL 原文**内联**，不要只给结论行。原先复核方要自己开文件才看得见哪一条挂了
    # （实测复核侧「读仓库/找代码」273 次、占它工时 22.6%）。
    grep -E '^(FAIL|WARN)' "$g" 2>/dev/null | head -12 | sed 's/^/    /'
  done
  # 作者的逐条回应**内联**。2026-11-29 实测 06/arx：复核方的提示词里只有三行路径，
  # 作者的回应原文从来没进过它的上下文；而作者那边 8 轮报告里 RESOLVED/DISPUTED 一条都没写。
  # 两边因此各说各话，同一个洞被堵了四遍。这里把回应行直接贴上来，没有就明说「作者没写」。
  if [ "$K" -gt 1 ]; then
    echo
    echo "## 作者对你上一轮必修的逐条回应（原文）"
    _ans=$(grep -nE '^[[:space:]]*(\*\*)?(RESOLVED|DISPUTED|PARTIAL|COULD_NOT_SETTLE|UNRESOLVED)' \
             "$L/snap/d$K/CANDIDATE.md" "$L/work/out/CANDIDATE.md" 2>/dev/null | head -40)
    if [ -n "$_ans" ]; then
      printf '%s\n' "$_ans" | sed 's/^/    /'
    else
      echo "    没找到逐条回应（这条要求 2026-11-29 才下发，老线可能还没写到）。"
      echo "    **不要**把它当必修 —— 它不是判据缺陷。也不要替作者从产物里猜「上一条修没修」："
      echo "    猜不出来就在 findings 里写一句「上一轮第 N 条我无法确认是否已处理，请逐条标注」，"
      echo "    然后照常判这一轮。"
    fi
    echo
    echo "- 你上一轮的意见:\`$R/d$((K-1))-findings.md\`、\`$R/d$((K-1))-request.md\`"
  fi
  echo "- 本轮要写:\`$R/d$K-findings.md\`、\`$R/d$K-request.md\`,以及判决标记 \`$R/d$K-CONVERGED\` / \`$R/d$K-REVISE\` / \`$R/d$K-ABANDON\` 三选一。"
} > "$PR"
elif [[ "$review_source_action" != reuse ]]; then
  echo "unexpected review source action" >&2
  exit 75
fi
echo "RUNNING d$K reviewer $(date '+%F %T')" > "$L/STATE"
loom_event "$ID REVIEW-START d$K"
bash "$CODE/tools/run_agent.sh" "$L" reviewer "$PR"
RC=$?
# 复核 / 审计要协调方裁决时写 review/COORD-NOTE.md。提示词一直说「引擎会记 COORD-NEEDED 事件」，引擎其实没做 ——
# 2026-11-26 05/google__nftables-smoke 的裁决请求因此在盘上躺了两轮、2.5 小时没人看见。每轮结束看一眼，新的就记事件。
# 只在**请求方写的内容**变了才记事件：协调方把答复追加进同一个文件（一律以 `> **协调方` / `> **已裁决` /
# `> **已处理` 开头）会让 mtime 变新，于是答复本身被当成新请求报上来 —— 实测 2026-11-27
# 10/tamasfe__aide-smoke、02/xdevplatform__xurl、03/tobert__pcstat 都这么空报过一次。
# 做法：把协调方那几行剔掉后算哈希，存进 .coord-seen，和上次比。
if [ -s "$R/COORD-NOTE.md" ]; then
  CSUM=$(grep -vE '^[[:space:]]*> \*\*(协调方|已裁决|已处理)' "$R/COORD-NOTE.md" | sha256sum | cut -d' ' -f1)
  if [ "$CSUM" != "$(cat "$R/.coord-seen" 2>/dev/null)" ]; then
    loom_event "$ID COORD-NEEDED $(grep -m1 -vE '^[[:space:]]*(#|$|> \*\*(协调方|已裁决|已处理))' "$R/COORD-NOTE.md" | head -c 150)"
    printf '%s\n' "$CSUM" > "$R/.coord-seen"
  fi
fi
# 结算统一在 settle_verdict.sh 里（见 audit_round.sh 末尾的理由）。
bash "$CODE/tools/settle_verdict.sh" "$ID" d "$K" "$RC"
