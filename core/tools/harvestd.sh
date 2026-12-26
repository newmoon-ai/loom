#!/bin/bash
# harvestd.sh <战役父目录> [批次名] [--once] [--dry-run]
#
# 收割守护：把判了 READY 的线自动过一遍交付门并冻结。**串行**，一次只跑一个包。
#
# 为什么要有它（2026-11-29 十条线的子代理一致指出）：
# `loomd.py` 对 `audited=READY` 的线直接 `return None`（"真的验收完了，停在这里是对的"），
# 交付这一步从来由手写名单驱动（tmp/deliver_batch.sh、deliver3.sh …）。后果实测：
#   * 01/etcd-io__raft-smoke 判了 READY **39 小时**零动作，三道闸门全绿、镜像随包；
#   * 02/alexellis__derek-smoke 34 小时；10/steinbergmedia__vstgui、03/tobert__pcstat 也在等；
#   * 05/sparsemat__sprs 不在任何名单里，而唯一覆盖 05 的那个脚本进程早退出了；
#   * 两个工人跑同一份名单、方向相反 ⇒ 同一个包的交付门被各跑一遍（每遍 30–60 分钟镜像核验+全量臂）。
# 也就是说「零交付」有一大半不是质量问题，是**没人去收**。
#
# 口径：
#   * 只收 STATE 有 `audited=READY` **且** review/ 里有 iN-READY 标记的线（和 loomd 同一套三方核对）；
#   * 交付门由 deliver.sh 跑（它是权威的那一次），没过就退回作者 —— 这里不替它判；
#   * 同一轮次、产出名和包目录 mtime 的包不重试（避免每轮重跑镜像核验）；
#   * 全局一把 flock：收割是重 IO/docker 的活，并行只会互相拖慢还可能撞同名。
set -u
TOOLS=$(dirname "$(readlink -f "$0")")
. "$TOOLS/delivery_artifact.sh"
ROOT=${1:?用法: harvestd.sh <战役父目录> [批次名] [--once] [--dry-run]}
BATCH=${2:-ACCEPT-$(date -u +%Y%m%d)}
case "$BATCH" in --*) BATCH=ACCEPT-$(date -u +%Y%m%d) ;; esac
ONCE=0; DRY=0
for a in "$@"; do
  [ "$a" = --once ] && ONCE=1
  [ "$a" = --dry-run ] && DRY=1
done
LOG=$ROOT/harvestd.log
SLEEP=${HARVEST_SLEEP:-600}

say() { printf '%s %s\n' "$(date -u '+%F %T')" "$*" >> "$LOG"; }

scan() {
  delivery_collect_roots "$ROOT" || return
  for CD in "$ROOT"/[0-9][0-9]-*; do
    [ -f "$CD/loom.env" ] || continue
    if ! STORAGE=$(delivery_storage_root "$CD"); then
      printf '无法解析类别冻结根：%s\n' "$CD" >&2
      return 1
    fi
    for ST in "$CD"/lines/*/STATE; do
      L=$(dirname "$ST")
      LID=$(basename "$L")
      # 入口有两条，因为**审计过关之后还有一段 harbor**（12-04 加的一键三连）。
      # 那一段跑完会把 STATE 改写成 `HDONE h1 harbor=OK <时间>` —— `audited=READY`
      # 这几个字就**不在 STATE 里了**。于是这里原来的单条入口把所有过了 harbor 的线
      # 全部挡在门外：12-05 查的时候 43 条线 harbor/OK 在手、一条都没被收，
      # 中位已经停了 17.8 小时，最久 39.6 小时；那天的 10 道交付全是人手一条条点的。
      #
      # 这是同一类「两端没对账」的缺陷：加了一级，人手跑的那条路教了（它认 harbor=OK），
      # **自动收割没教**。所以第二条入口直接认 `harbor/OK` —— 它比 STATE 更硬：
      # 那个文件里存的是题包指纹，harbor.sh 每次现算，作者改了包旧的 OK 自动作废。
      if ! grep -q 'audited=READY' "$ST" 2>/dev/null && [ ! -f "$L/harbor/OK" ]; then
        continue
      fi
      # 和引擎同一套核对：标记必须在 review/ 里，不能只有 STATE 一面之词
      ls "$L"/review/i*-READY >/dev/null 2>&1 || { say "$LID 跳过：STATE 说 READY 但 review/ 里没有标记"; continue; }
      # 已记账的当前轮次不用再派。加固后的新轮次仍进入候选。
      ROUND=$(cat "$L/IROUND" 2>/dev/null || echo ?)
      if [ -s "$L/DELIVERED" ] && grep -q "^i$ROUND " "$L/DELIVERED" 2>/dev/null; then
        continue
      fi
      PKG=$L/work/out/pkg
      [ -d "$PKG" ] || { say "$LID 跳过：$PKG 不在"; continue; }
      ID=
      if [ -f "$PKG/task.toml" ]; then
        ID=$(delivery_preview_name "$PKG" "$CD") || continue
        TARGET=${STORAGE%/}/delivery/$BATCH/$ID
        # 只有原批次的完整副本需要正式派发补记。残留目录不能遮住其他冻结副本。
        if [ "$DRY" = 1 ] || ! delivery_is_frozen "$TARGET"; then
          message=
          if existing=$(delivery_existing_artifact "$ID" "$STORAGE" ${DELIVERY_ROOTS[@]+"${DELIVERY_ROOTS[@]}"}); then
            message="已有冻结副本 $existing"
          elif delivery_target_occupied "$TARGET"; then
            message="目标路径已占用 $TARGET"
          fi
          if [ -n "$message" ]; then
            message="跳过：$(basename "$CD")/$LID $message"
            if [ "$DRY" = 1 ]; then echo "$message"; else say "$message"; fi
            continue
          fi
        fi
      fi
      PKG_MTIME=$(stat -c %Y "$PKG" 2>/dev/null || echo 0)
      STAMP="$ROUND $PKG_MTIME $ID"
      TRIED=$(cat "$L/.harvest-tried" 2>/dev/null || true)
      # 旧戳只知道目录 mtime，无法确认当时尝试的轮次和产出名。
      [ "$STAMP" = "$TRIED" ] && continue
      if [ "$DRY" = 1 ]; then
        echo "会收：$(basename "$CD")/$LID"
        continue
      fi
      printf '%s\n' "$STAMP" > "$L/.harvest-tried"
      say "收割 $(basename "$CD")/$LID -> $BATCH"
      OUT=$(mktemp)
      # CODE 必须从**本脚本自己的位置**解析（env.sh 负责这件事）—— 第一版从 loom.env 取，
      # 而 loom.env 里没有 CODE（守护进程是从启动环境继承的），于是每条线都
      # `CODE: unbound variable` 秒退：日志里八条「收割完」，一个包都没动，
      # 而且 .harvest-tried 已经盖了戳 ⇒ 下一轮全部跳过。失败必须留痕、且不许消耗这一次机会。
      ( set -a; . "$CD/loom.env"; export LOOM_ROOT="$CD"; set +a
        . "$(dirname "$(readlink -f "$0")")/env.sh"
        export LOOM_ROOT="$CD" LOOM_LANES="$ROOT"
        timeout "${HARVEST_TIMEOUT:-10800}" bash "$CODE/tools/deliver.sh" "$PKG" "$BATCH" ) \
        > "$OUT" 2>&1
      STATUS=$?
      tail -20 "$OUT" >> "$LOG"
      if [ ! -s "$OUT" ]; then
        rm -f "$L/.harvest-tried"       # 一个字都没输出 = 根本没跑起来，这次不算
        say "!! $LID 的交付门没跑起来（零输出），已退回重试资格"
      elif [ "$STATUS" = 2 ] && [ -n "$ID" ] && ! delivery_is_frozen "$TARGET" &&
           delivery_collect_roots "$ROOT" &&
           delivery_existing_artifact "$ID" "$STORAGE" ${DELIVERY_ROOTS[@]+"${DELIVERY_ROOTS[@]}"} >/dev/null; then
        # 扫描之后、交付复查之前，有其他批次冻结了同名产出。
        rm -f "$L/.harvest-tried"
      fi
      rm -f "$OUT"
      say "收割完 $LID（结果见上）"
    done
  done
}

[ "$DRY" = 1 ] && { scan; exit $?; }
exec 9> "$ROOT/.harvestd.lock"
flock -n 9 || { echo "已经有一个收割守护在跑（$ROOT/.harvestd.lock）"; exit 0; }
say "收割守护启动 批次=$BATCH 间隔=${SLEEP}s"
while :; do
  if scan; then
    [ "$ONCE" = 1 ] && break
  else
    status=$?
    [ "$ONCE" = 1 ] && exit "$status"
    say "本轮扫描失败（状态 $status），下个间隔重试"
  fi
  sleep "$SLEEP"
done
say "收割守护退出"
