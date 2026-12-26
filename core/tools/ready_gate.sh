#!/bin/bash
# ready_gate.sh <line_dir> <N>
#
# 打印第 N 个实现轮里**没过的必过闸门**的名字（一行一个）；全过就什么都不打印。
# 用的是这一轮协调方已经跑出来的闸门原文（gates/iN-<名>.txt）—— 和审计方看到的是同一份证据，不重跑。
#
# 为什么要有它：审计方判 READY，引擎原先直接 `touch READY`，闸门结果只是递给审计方的参考。
# 实测（2026-11-26，01/etcd-io__raft-smoke 第 1 轮）：题包建在 work/pkg/，声明的位置 work/out/pkg/
# 是空的，三道闸门全红。要是审计方那一轮判了 READY，交付出去的就是一个空目录。
# 交付缝只卡格式与有效性（必过闸门），审计方的判断不能盖过它们 —— 见 audit_round.sh 的 READY 分支。
#
# 闸门清单取不到时打印 `gatelist`：取不到不是「没有闸门所以全过」。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
L=$(readlink -f "$1"); N=$2
LIST=$("$LOOM_PY" "$CODE/tools/adapter.py" gates implement "$L" "i$N" 2>/dev/null) || { echo gatelist; exit 0; }
[ -n "$LIST" ] || { echo gatelist; exit 0; }
while IFS=$'\t' read -r NAME CMD PASSRE JSON REQ FIX; do
  [ -z "${NAME:-}" ] && continue
  [ "${REQ:-1}" = 1 ] || continue
  grep -qE "$PASSRE" "$L/gates/i$N-$NAME.txt" 2>/dev/null || echo "$NAME"
done <<< "$LIST"
