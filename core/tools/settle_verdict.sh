#!/bin/bash
# settle_verdict.sh <ID> <i|d> <N> <RC>
#
# 一轮复核/审计跑完之后的「结算」：读判决标记 → 拼下一轮输入 → 写 STATE → 记事件。
#
# 为什么单独成一个脚本（2026-11-29）：这段逻辑原先在 audit_round.sh 和 review_round.sh 里各写一份，
# 而 salvage_verdict.py（从 findings 里救回丢掉的判决）需要走**同一条**结算路径。
# 复制第三份 = 三个口径，READY 的闸门否决那一支尤其不能有第二份实现。
#
# 口径只有一条：判决由标记文件给出，READY 还要过 ready_gate.sh（必过闸门），审计判断盖不过闸门。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
ID=$1; STAGE=$2; N=$3; RC=${4:-0}
L=$P/lines/$ID
R=$L/review
V=NOVERDICT

if [[ "${LOOM_BATCH:-}" == P19-checkpoint && "$STAGE" == i ]]; then
  exec "$LOOM_PY" -IB "$CODE/../tools/workspace_coordinator.py" settle "$L" "$N" "$RC"
fi
if [ "$STAGE" = d ]; then
  for v in CONVERGED ABANDON REVISE; do [ -e "$R/d$N-$v" ] && { V=$v; break; }; done
  # P19-REDESIGN. Never convert an abandoned design into a pass.
  if [[ "${LOOM_BATCH:-}" == P19-checkpoint && "$V" == ABANDON && "$RC" == 0 && -f "$L/PUBLISH-HOLD" && -s "$R/d$N-findings.md" ]]; then
    "$LOOM_PY" "$CODE/tools/compose_round.py" "$ID" d "$N" || exit 1
    printf '%s\n' "协调方要求同题重新设计。保留弃题证据，自写测试、改造起点、重新独立评审。" > "$L/gates/d$N-redesign.txt"
    V=REDESIGN
  fi
  case $V in
    REVISE)    "$LOOM_PY" "$CODE/tools/compose_round.py" "$ID" d "$N" ;;
    CONVERGED) "$LOOM_PY" "$CODE/tools/compose_round.py" "$ID" i 0 ;;
    ABANDON)   touch "$L/STOP" ;;
  esac
  echo "DONE d$N reviewed=$V rc=$RC $(date '+%F %T')" > "$L/STATE"
  loom_event "$ID VERDICT d$N $V rc=$RC"
  exit 0
fi

# 第三态 BLOCKED（2026-12-05 加）：作者侧必修 0 条、阻断全在协调方。
# 不认它的后果实测到了：审计方按 v18 的提示词写了 `iN-BLOCKED`，而这里只找 READY/REVISE ⇒
# STATE 落成 `audited=NOVERDICT` ⇒ 触发「无判决」的重试机制（最多重判 4 次、还会换会话），
# 白跑审计轮。loomd 认它、这里不认，就是半截接线。
for v in READY REVISE BLOCKED; do [ -e "$R/i$N-$v" ] && { V=$v; break; }; done
case $V in
  REVISE) "$LOOM_PY" "$CODE/tools/compose_round.py" "$ID" i "$N" ;;
  BLOCKED)
    # **不拼下一轮输入**：作者侧 0 条必修，拼出来的输入会是一份空要求，
    # 而空要求比没有输入更坏（作者会去猜该改什么）。loomd 看到这个判决会写裁定请求并停派。
    echo "  判决 BLOCKED：阻断全在协调方，不拼下一轮作者输入，等裁定" ;;
  READY)
    # 审计方判 READY，但这一轮有必过闸门没过：不能交付。转成 REVISE，原因写进 request，
    # 用同一套 compose 接着下一轮（修了继续，不是停线）。判断不能盖过格式与有效性闸门。
    BAD=$(bash "$CODE/tools/ready_gate.sh" "$L" "$N" | tr '\n' ' ')
    if [ -n "${BAD// /}" ]; then
      mv "$R/i$N-READY" "$R/i$N-READY-overridden"
      touch "$R/i$N-REVISE"
      {
        echo
        echo "## 协调方：READY 被闸门否决"
        echo
        echo "审计判了 READY，但这一轮这些**必过闸门**没有过：\`$BAD\`（原文在下面的闸门报告里）。"
        echo "交付缝只看格式与有效性闸门，审计判断不能盖过它们。先把它们修到 PASS、自己重跑一遍，其余照审计意见。"
      } >> "$R/i$N-request.md"
      V=REVISE-gates
      loom_event "$ID READY-OVERRIDDEN i$N failing=$BAD"
      "$LOOM_PY" "$CODE/tools/compose_round.py" "$ID" i "$N"
    else
      touch "$L/READY"
    fi ;;
esac
echo "IDONE i$N audited=$V rc=$RC $(date '+%F %T')" > "$L/STATE"
loom_event "$ID VERDICT i$N $V rc=$RC"
