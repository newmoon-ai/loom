#!/bin/bash
# audit_round.sh <line_id> <N>   auditor round on implement iN (the line's reviewer session continues),
# then compose: REVISE -> in/i(N+1).txt, READY -> mark the line READY.
#
# The auditor is handed every gate report the coordinator produced this round, by whatever names the adapter's
# gates have, plus any JSON a gate emitted (the existence arms, for program rebuild). It is not told to trust them.
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
ID=$1; N=$2; L=$P/lines/$ID; R=$L/review
mkdir -p "$R/ws"
if [[ "${LOOM_BATCH:-}" == P19-checkpoint ]]; then
  "$LOOM_PY" -IB "$CODE/../tools/workspace_coordinator.py" begin "$L" "$N" || exit 75
  PR=$L/in/audit-i$N.txt
  echo "RUNNING i$N auditor $(date '+%F %T')" > "$L/STATE"
  loom_event "$ID AUDIT-START i$N"
  bash "$CODE/tools/run_agent.sh" "$L" reviewer "$PR"
  RC=$?
  exec bash "$CODE/tools/settle_verdict.sh" "$ID" i "$N" "$RC"
fi
PKG=$L/work/$("$LOOM_PY" "$CODE/tools/adapter.py" get artifact.package)
PR=$L/in/audit-i$N.txt
{
  bash "$CODE/tools/prompt_delta.sh" "$L" auditor "$ADAPTER/prompts/implement/AUDITOR.md" "$DOCS/FIXED.md"
  echo "# 实现第 $N 轮审计"
  echo
  echo "- 任务包:\`$PKG/\`(冻结副本 \`$L/snap/i$N/\`,不含镜像 tar)"
  for g in "$L"/gates/i$N-*.txt; do
    [ -e "$g" ] || continue
    echo "- 闸门 \`$(basename "$g")\`:$(grep -m1 -E '^OVERALL|verdict=|^LEAKSCAN' "$g" 2>/dev/null)(全文 \`$g\`)"
    # FAIL/WARN 原文内联：原先只给结论行加一个路径，审计方要自己开文件才看得见哪一条挂了。
    grep -E '^(FAIL|WARN)' "$g" 2>/dev/null | head -12 | sed 's/^/    /'
  done
  for j in "$L"/gates/i$N-*.json; do
    [ -e "$j" ] || continue
    echo "- 协调方独立重跑 \`$(basename "$j")\`:$(head -c 600 "$j" | tr -d '\n')"
  done
  # 作者的逐条回应内联。2026-11-29 实测：两侧提示词不对称 —— 作者拿到复核意见的**全文**
  # （arx 的输入 d6 30 KB → d12 96 KB），而复核/审计方只拿到几行路径；加上作者那边
  # RESOLVED/DISPUTED 实测 8 轮全 0 条，于是判决方只能从产物里重新猜「上一条修没修」，
  # 猜不出来就再打回一次 —— 这正是同族变体被堵四遍、轮数爆掉的直接原因。
  if [ "$N" -gt 1 ]; then
    echo
    echo "## 作者对你上一轮必修的逐条回应（原文）"
    # 按**真实产物**找报告：第一版写死了 `IMPLEMENT_REPORT.md`，而那个文件名全战役不存在
    # （`[report].implement` 是在 agent 最后一条消息里搜的标记串，不是文件名；各类实际写成
    # `IMPLEMENT-REPORT-r7.md` / `IMPLEMENT-REPORT-i10.md` / 压根没写）。
    # `pkg/README.md` 也要扫：04 的回应表就写在 `work/out/pkg/README.md:527-528`
    # 的表格里，而那条线 `work/out/` 下**没有任何** `*REPORT*.md`。审计方找到了它
    # （`04/review/COORD-NOTE.md:1479`），探测器没有。
    _rep=$(ls -t "$L"/work/out/*REPORT*.md "$L"/work/*REPORT*.md "$L/snap/i$N"/*REPORT*.md \
                 "$L"/work/out/CANDIDATE.md "$L/snap/i$N/CANDIDATE.md" \
                 "$L"/work/out/pkg/README.md "$L/snap/i$N/pkg/README.md" 2>/dev/null | head -6)
    # 前缀字符类里加 `#`：04-4 的 7 条全写成 `### MF-1 · RESOLVED（…）`，
    # 旧字符类 `[-*0-9.]*` 不含 `#` ⇒ 实测命中 0/7。
    # `awk '!seen[$0]++'` 去重：`ls -t` 会同时命中 `IMPLEMENT-REPORT.md` 和
    # `IMPLEMENT-REPORT-i1.md`，于是同样几行被贴两遍（实测 04-5）。
    # 两种行形状都认：
    #   (a) 行首形状 —— `RESOLVED …` / `- RESOLVED …` / `### MF-1 · RESOLVED（…）`
    #       （`#` 是 2026-12-14 加的：04-4 的 7 条全是小标题形状，旧字符类命中 0/7）
    #   (b) **表格行** —— `| **MF-i1-1** | … | **RESOLVED** | …`
    #       04 的回应表就是这个形状，写在 `work/out/pkg/README.md:527-528`，
    #       状态词在**第二列**不在行首。只把 README 加进扫描范围抓不到它。
    # `awk '!seen[$0]++'` 去重：`ls -t` 会同时命中 `IMPLEMENT-REPORT.md` 和
    # `IMPLEMENT-REPORT-i1.md`，于是同样几行被贴两遍（实测 04-5）。
    _st='(RESOLVED|DISPUTED|PARTIAL|COULD_NOT_SETTLE|UNRESOLVED)'
    #   (c) **小标题行** —— `### MF-1 · RESOLVED（…）`：`###` 和状态词之间还隔着
    #       编号和分隔符（`MF-1 ·`），所以仅把 `#` 加进前缀字符类抓不到它。
    #       这一支要求整行是 markdown 小标题，范围够窄，不会把散文吞进来。
    _ans=$([ -n "$_rep" ] && grep -hnE "^[[:space:]]*([-*0-9.]*[[:space:]]*(\*\*)?$_st|\|.*(\*\*)?$_st(\*\*)?[[:space:]]*\||#+[[:space:]].*$_st)" $_rep 2>/dev/null | awk '!seen[$0]++' | head -40)
    if [ -n "$_ans" ]; then
      printf '%s\n' "$_ans" | sed 's/^/    /'
    else
      echo "    探测器没找到逐条回应。**这不等于作者没写** —— 实测 0/21 命中，"
      echo "    而回应往往在别处或换了形状：表格单元里的中文「已修」、\`### MF-1 · RESOLVED\`"
      echo "    这种小标题、或者写进了 \`pkg/README.md\` 而不是报告文件。"
      echo "    动手判之前先自己翻一遍：\`work/out/*REPORT*.md\`、\`work/out/CANDIDATE.md\`、"
      echo "    \`work/out/pkg/README.md\`。找到了就按它核；真的没有就在 findings 里写"
      echo "    也不要替作者从产物里猜「上一条修没修」：猜不出来就在 findings 里写一句"
      echo "    「上一轮第 N 条我无法确认是否已处理，请在报告里逐条标注」，然后照常判这一轮。"
    fi
    echo
    echo "- 你上一轮的意见:\`$R/i$((N-1))-findings.md\`、\`$R/i$((N-1))-request.md\`"
  fi
  echo "- 本轮要写:\`$R/i$N-findings.md\`、\`$R/i$N-request.md\`,以及判决标记 \`$R/i$N-READY\` / \`$R/i$N-REVISE\` / \`$R/i$N-BLOCKED\` 三选一（BLOCKED = 作者侧必修 0 条、阻断全在协调方,同时写 COORD-NOTE.md）。"
} > "$PR"
touch "$R/.audit-brief-sent"
echo "RUNNING i$N auditor $(date '+%F %T')" > "$L/STATE"
loom_event "$ID AUDIT-START i$N"
bash "$CODE/tools/run_agent.sh" "$L" reviewer "$PR"
RC=$?
# 复核 / 审计要协调方裁决时写 review/COORD-NOTE.md。提示词一直说「引擎会记 COORD-NEEDED 事件」，引擎其实没做 ——
# 2026-11-26 05/google__nftables-smoke 的裁决请求因此在盘上躺了两轮、2.5 小时没人看见。每轮结束看一眼，新的就记事件。
# 只在**请求方写的内容**变了才记事件：协调方把答复追加进同一个文件（一律以 `> **协调方` / `> **已裁决` /
# `> **已处理` 开头）会让 mtime 变新，于是答复本身被当成新请求报上来 —— 实测 2026-11-27
# 10/tamasfe__aide-smoke、02/xdevplatform__xurl、03/tobert__pcstat 都这么空报过一次。
# 做法：把协调方那几行剔掉后算哈希，存进 .coord-seen，和上次比。
# 2026-11-29（06/arx__arxlibertatis-smoke，子代理排查出来的）：只看 COORD-NOTE.md 还不够 ——
# 审计方把豁免请求写进了 `iN-findings.md`，而**没有任何东西读那里**，于是
# **连续四轮的裁决请求一次都没到达协调方**；而那条线的包其实已经全绿（45/45 臂、三次 OFFICIAL PASS），
# 唯一挡着它的就是那个没人看见的请求。
# 所以：本轮的 findings/request 里如果出现「要协调方定」的措辞，而 COORD-NOTE.md 还不存在，
# 就把 COORD-NOTE.md 建起来（把命中的那几行摘进去），再走下面的同一套去重逻辑。
# 这是**把请求搬到唯一被监听的那个文件里**，不替审计方改判决、不改它写的内容。
if [ ! -s "$R/COORD-NOTE.md" ]; then
  _HITS=$(grep -hnE '协调方(裁决|决定|确认|定|答复)|请协调方|需要协调方|由协调方|COORD[ -]?NEEDED|待裁决|请裁决|豁免' \
            "$R/i$N-findings.md" "$R/i$N-request.md" 2>/dev/null | head -12)
  if [ -n "$_HITS" ]; then
    {
      echo "# COORD-NOTE · i$N（引擎代建）"
      echo
      echo "审计方把裁决请求写在了 \`review/i$N-findings.md\` / \`i$N-request.md\` 里，"
      echo "而引擎只监听这个文件 —— 所以把命中的行摘到这里，让它被看见。**原文仍以那两份为准。**"
      echo
      printf '%s\n' "$_HITS" | sed 's/^/- /'
    } > "$R/COORD-NOTE.md"
    loom_event "$ID COORD-NOTE-SYNTHESIZED i$N（请求写在 findings 里，引擎代建 COORD-NOTE）"
  fi
fi
if [ -s "$R/COORD-NOTE.md" ]; then
  # 协调方写进同一个文件的东西都要剔掉，否则答复本身会被当成新请求报上来。
  # 2026-11-29：原先只剔 `> **协调方…` 这种引用行，而 11-28 的十类通告用的是普通标题
  # `# 协调方通告 · …`、逐线裁决用的是 `## 协调方裁决 · …` —— 都没被剔，
  # 于是 06/stripe__smokescreen-smoke 的同一条请求被报了 3 次，最后一次还在已裁决之后。
  CSUM=$(grep -vE '^[[:space:]]*(> )?[#*> ]*\**(协调方(通告|裁决|答复|补充)?|已裁决|已处理)' \
           "$R/COORD-NOTE.md" | sha256sum | cut -d' ' -f1)
  if [ "$CSUM" != "$(cat "$R/.coord-seen" 2>/dev/null)" ]; then
    loom_event "$ID COORD-NEEDED $(grep -m1 -vE '^[[:space:]]*(#|$|> \*\*(协调方|已裁决|已处理))' "$R/COORD-NOTE.md" | head -c 150)"
    printf '%s\n' "$CSUM" > "$R/.coord-seen"
  fi
fi
# 结算（判决 → 下一轮输入 → STATE → 事件）统一在 settle_verdict.sh 里。
# 2026-11-29 抽出来的：salvage_verdict.py 要走同一条路径，READY 的闸门否决那一支不能有第二份实现。
bash "$CODE/tools/settle_verdict.sh" "$ID" i "$N" "$RC"
