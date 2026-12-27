#!/bin/bash
# new_line.sh <repo_id> [line_id]
# Create a line for one superset repo: directories, BRIEF.md, REPO_ID, and the first candidate input in/d1.txt.
# Exit 0 after publishing STATE, 3 for a material rejection, 1 for an initialization failure.
set -eu
. "$(dirname "$(readlink -f "$0")")/env.sh"
RID=$1
ID=${2:-$(echo "$RID" | tr 'A-Z' 'a-z')}
L=$P/lines/$ID
check_uninitialized() {
  if [ -e "$L/STATE" ]; then
    echo "line $ID already exists: $(cat "$L/STATE")"
    exit 1
  fi
}
check_uninitialized
# GO #187: decide before writing any author inputs. Old in-flight lines are untouched.
if [[ "${LOOM_BATCH:-}" == P19-checkpoint ]]; then
  "$LOOM_PY" -IB "$CODE/tools/p19_input.py" "$L" "$RID" "$LOOM_ADAPTER" || exit 4
elif [ "${LOOM_AUTHOR_TRIAL:-0}" = 1 ] || [ -e "$L/intake.json" ] || [ "${LOOM_BATCH:-}" = GO-production ]; then
  if ! _origin=$("$LOOM_PY" -IB "$CODE/tools/ready_source.py" "$L" "$RID" "${LOOM_ADAPTER##*/}"); then
    echo "NO ADMISSION #187 upstream=${_origin:-UNVERIFIED} repo=$RID" >&2
    exit 4
  fi
fi
# 原料红线：适配器声明了 [material].languages 就在**开线这一秒**核一次，别等作者烧掉一个候选轮
# 才判 UNSUITABLE。2026-12-03 实测：给 04 配了 5 个 TS/Python 的仓，而那张卡写死只做 C/C++/Rust/Go。
# 捕获输出而不只看退出码：那三条「量不到就放过」的路径也 `return 0`，所以**退出码分不出
# 「料验过」和「料没法验」**。判决行记进 `<line>/MATERIAL`，让 fallback 不再和真通过同形。
# 行为一个字节都没变：输出照原样打，退出码照原样传。
if [[ "${LOOM_BATCH:-}" == P19-checkpoint ]]; then
  # The exact upstream image, startup, handbook and provenance were just verified by p19_input.
  # Suitability of an inherited test suite is not the task that will be judged.
  MAT_OUT="MATERIAL-VERDICT: PASS repo=$RID reason=verified-checkpoint"
  printf '%s\n' "$MAT_OUT"
else
MAT_OUT=$("$LOOM_PY" "$CODE/tools/check_material.py" "$RID" 2>&1) && MAT_RC=0 || MAT_RC=$?
printf '%s\n' "$MAT_OUT"
[ "$MAT_RC" -eq 0 ] || exit "$MAT_RC"
# Reserve the material gate's status for the gate, even if a later tool exits 3.
fi
trap 'exit 1' ERR
mkdir -p "$L"
exec 9<"$L"
flock -x 9
check_uninitialized
mkdir -p "$L"/{in,rounds,work/out,review/ws,gates,snap}
# 判决行缺失也要留痕 —— 「没打印」和「通过」必须长得不一样（版本不匹配时就会这样）。
if ! printf '%s\n' "$MAT_OUT" | grep -a '^MATERIAL-VERDICT:' > "$L/MATERIAL"; then
  echo "MATERIAL-VERDICT: UNRECORDED repo=$RID reason=check_material.py 没打印判决行（版本不匹配？）" > "$L/MATERIAL"
fi
echo "$RID" > "$L/REPO_ID"
"$LOOM_PY" "$CODE/tools/make_brief.py" "$RID" "$ID" > "$L/BRIEF.md"
# 统一输入的锚点为空就别派单。
#
# 2026-12-13 实测：一批 50 条线的 BRIEF 全是空模板 —— `superset/<repo>/*/images/sha256-*/
# sealed.json` 这棵证据树没建，于是 make_brief.py 的 `sup_id` 是空字符串、归档是 MISSING。
# **make_brief.py 在这件事上是诚实的**（它打 MISSING 和空值，没有编），
# 但 new_line.sh 照样把单派了出去，而 BRIEF 里那一行自己写着「统一输入就是它」。
#
# 后果不是浪费一轮，是**认错料**：锚点为空时，作者只能隐式取「盘上现在有什么」。
# 实测至少两条线因此绑到了另一条产品线的 `loomqa/<repo>:hist` 镜像（轨迹原文：
# "This looks like an image from a different pipeline (loomqa, \"hist\" tag = history?)"），
# 于是「候选与交付都要对上这个 id」这条约束根本无法执行。
# 这就是「隐式取当前的凭据会说谎，而且外观和真凭据一样」。
#
# 所以：锚点为空 ⇒ 把线停在 UNSUITABLE，**不往下走**，除非 LOOM_FORCE_LINE=1 显式强开。
# 线目录留着不删（便于诊断），STATE 写成 UNSUITABLE 让它不会被当成可派的线。
_ANCHOR=$(grep -a '超集镜像 id' "$L/BRIEF.md" 2>/dev/null | sed -n 's/.*| *`\([^`]*\)`.*/\1/p' | head -1)
if [ -z "${_ANCHOR:-}" ]; then
  if [ "${LOOM_FORCE_LINE:-}" = "1" ]; then
    echo "MATERIAL-VERDICT: FORCED repo=$RID reason=统一输入锚点为空，LOOM_FORCE_LINE=1 强开" >> "$L/MATERIAL"
    echo "原料警告（已强开）：BRIEF 里「超集镜像 id」是空的 —— 作者会隐式取盘上现有的镜像，候选与交付对不上 id。"
  else
    echo "MATERIAL-VERDICT: UNSUITABLE repo=$RID reason=BRIEF 里「超集镜像 id」为空（superset 证据树缺失）" >> "$L/MATERIAL"
    echo "UNSUITABLE-NO-ANCHOR $(date '+%F %T') 统一输入锚点为空" > "$L/STATE"
    echo "**不派单**：BRIEF 里「超集镜像 id」是空的，而那一行就是统一输入。"
    echo "  锚点为空时作者只能隐式取盘上现有的镜像 —— 实测会绑到别条产品线的镜像。"
    echo "  先把 \$LOOM_ROOT/superset/$RID/*/images/sha256-*/sealed.json 这棵证据树补上，"
    echo "  或者 LOOM_FORCE_LINE=1 强开并说明理由。线停在 $L（STATE=UNSUITABLE-NO-ANCHOR）。"
    exit 4
  fi
fi
{ "$LOOM_PY" "$CODE/tools/line_header.py" "$ID"; echo; cat "$ADAPTER/prompts/candidate/AUTHOR.md"; echo; echo "---"; echo
  echo "# 本线 BRIEF"; echo; cat "$L/BRIEF.md"; } > "$L/in/d1.txt"
# Pin the extra design pass at admission. Existing lines keep their original cadence.
if [[ "${LOOM_BATCH:-}" == P19-checkpoint && "${LOOM_CAND_ROUND_CAP:-6}" != 1 ]]; then
  printf '%s\n' interaction-v1 > "$L/in/design-pass"
fi
echo 0 > "$L/ROUND"; echo 0 > "$L/IROUND"
# Publish a complete state file so the schedulers can see the initialized line.
date '+NEW %F %T' > "$L/.STATE.new"
mv -T -- "$L/.STATE.new" "$L/STATE"
loom_event "$ID NEW repo=$RID"
echo "line $ID created at $L"
