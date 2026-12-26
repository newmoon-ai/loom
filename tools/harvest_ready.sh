#!/bin/bash
# 把 audited=READY 的线收进交付批次。
#
# 用法：LOOM_LANES=<车道根> bash tools/harvest_ready.sh <批次名> [每类上限]
#
# 跳过规则按**题包要产出的实物名**判，不按线名 —— 这是 2026-11-30 花了三小时才买到的教训：
#   即席脚本按「线名是否已有实物」跳过，抓不到 `<线>-smoke` 和 `<线>` 这种配对：
#   两条线的 `task.toml` 里 `name =` 是**同一个**（06/arx__arxlibertatis-smoke 产出的是
#   `arxlibertatis-archive-abstraction`，而那个早就交付过了）。
#   于是那一轮跑了 3 小时、交付 3 个包、**新增 0 道题** —— 每个包都要在成品镜像上
#   重跑全量臂（十几到三十几分钟），全烧在重复冻结上。
#   题包自己的 `task.toml` 里就有答案，交付前读一下就能跳过。
set -u
LANES=${LOOM_LANES:?LOOM_LANES 没设：它是车道根，下面是 <类>/lines/ 和 <类>/delivery/}

# `--dry-run`：只打印「会收哪些、会跳过哪些」，一个包都不交付。
#
# 2026-11-30 加这个的原因很直接：我想预览一遍，而工具没有空跑模式，
# 于是编了个批次名 `DRYRUN-CHECK` 去调它 —— 它会**真的**往那个垃圾批次里交付，
# 每个包在成品镜像上重跑全量臂十几到三十几分钟。停得够早（没建出批次），
# 但一个没有空跑的工具等于邀请这类误操作。
DRY=0
if [ "${1:-}" = "--dry-run" ] || [ "${1:-}" = "-n" ]; then DRY=1; shift; fi
if [ "$DRY" = 1 ]; then
  BATCH=${1:-"(空跑，不交付)"}
else
  BATCH=${1:?用法：bash tools/harvest_ready.sh [--dry-run] <批次名> [每类上限]}
fi
PER=${2:-99}
CODE=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)

. "$CODE/core/tools/delivery_artifact.sh"
delivery_collect_roots "$LANES" || exit 1
declare -A HAVE=()

harvest_available() {
  local want=$1 label=$2 existing target
  if existing=$(delivery_existing_artifact "$want" "$storage" ${DELIVERY_ROOTS[@]+"${DELIVERY_ROOTS[@]}"}); then
    echo "跳过 $label：实物 $want 已存在于 $existing（按产出名判，不按线名）"
    return 1
  fi
  target=${storage%/}/delivery/$BATCH/$want
  if delivery_target_occupied "$target"; then
    echo "跳过 $label：目标路径已占用 $target"
    return 1
  fi
}

harvest_candidate() {
  local pkg=$1 want=$2 label=$3
  echo "===== $label  →  $want"
  if [ "$DRY" = 1 ]; then
    echo "  （空跑）会交付：$pkg"
  else
    ( set -a; delivery_load_campaign "$D" || exit; set +a
      export P="$D" LOOM_ROOT="$D" LOOM_LANES="$LANES"
      timeout "${LOOM_DELIVER_TIMEOUT:-7200}" bash "$CODE/core/tools/deliver.sh" "$pkg" "$BATCH" 2>&1 | tail -6 )
    delivery_collect_roots "$LANES" || exit 1
  fi
  n=$((n+1))
}

for D in "$LANES"/*/; do
  cls=$(basename "$D"); case "$cls" in [0-9][0-9]-*) ;; *) continue;; esac
  storage=$(delivery_storage_root "$D") || continue
  n=0
  deferred_pkgs=()
  deferred_names=()
  deferred_labels=()
  for L in "$D"lines/*/; do
    [ "$n" -ge "$PER" ] && break
    st=$(cat "$L/STATE" 2>/dev/null) || continue
    case "$st" in *audited=READY*) ;; *) continue;; esac
    rnd=$(printf '%s' "$st" | grep -oE '\bi[0-9]+\b' | head -1)
    PKG="$L/snap/$rnd/pkg"; [ -f "$PKG/task.toml" ] || PKG="$L/work/out/pkg"
    label="$cls/$(basename "$L") $rnd"
    [ -f "$PKG/task.toml" ] || { echo "跳过 $label：找不到 task.toml"; continue; }
    want=$(delivery_preview_name "$PKG" "$D") || continue
    harvest_available "$want" "$label" || continue
    if [ -n "${HAVE[$want]:-}" ]; then
      if [ "$DRY" = 1 ]; then
        echo "跳过 $label：本轮已选产出 $want"
      else
        deferred_pkgs+=("$PKG")
        deferred_names+=("$want")
        deferred_labels+=("$label")
      fi
      continue
    fi
    HAVE["$want"]=1
    harvest_candidate "$PKG" "$want" "$label"
  done

  # 优先把配额给不同产出；只有剩余配额才尝试同名候选，且交付前再查实物。
  for i in "${!deferred_pkgs[@]}"; do
    [ "$n" -ge "$PER" ] && break
    want=${deferred_names[i]}
    label=${deferred_labels[i]}
    harvest_available "$want" "$label" || continue
    harvest_candidate "${deferred_pkgs[i]}" "$want" "$label"
  done
done
[ "$DRY" = 1 ] && echo "（空跑：以上一个包都没有交付）"
echo "HARVEST_DONE $(date '+%F %T')"
