#!/bin/bash
# official_precheck.sh <题包>   把交付门第 2 步（官方审查检查）提前到每个实现轮。
#
# 为什么：这套检查以前只在交付门跑，作者要等审计判了 READY、收割、转换之后才知道，一条 FAIL 白走一整轮。
# 2026-11-30 实测：01/angular 三门全过、审计 READY，交付门挂在 instruction-network（题面写「没有网络」，
# 而官方布局不声明断网）；09/git__git 挂在 score-channel。两条都是作者一行就能改的东西。
# 环内闸门比交付门宽 = 框架 bug。
#
# 跑的就是交付门那一个检查器（tb_official.py check 自己会先转成官方布局），只是不带镜像归档和证据 ——
# 官方布局里本来就没有它们，带上只会把几个 GB 拷进临时目录。
# 最后一行固定是 `OFFICIAL-PRECHECK PASS` 或 `OFFICIAL-PRECHECK FAIL`。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
[ $# -ge 1 ] && [ -f "$1/task.toml" ] || { echo "用法: official_precheck.sh <题包>（要有 task.toml）"; echo "OFFICIAL-PRECHECK FAIL"; exit 2; }
PKG=$(readlink -f "$1")
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
tar -C "$PKG" -cf - --exclude=./environment/image.tar.gz --exclude=./evidence --exclude=./images --exclude=./arms \
  --exclude=./records --exclude=./pkg . | tar -C "$T" -xf -
OUT=$("$LOOM_PY" "$CODE/../tools/official/tb_official.py" check "$T" "$(basename "$(dirname "$(dirname "$(dirname "$PKG")")")")" 2>&1)
printf '%s\n' "$OUT"
# 必须正面看到 PASS：检查器自己崩了不算过
case "$OUT" in
  *"PASS -- delivery accepts this task"*) echo "OFFICIAL-PRECHECK PASS" ;;
  *) echo "OFFICIAL-PRECHECK FAIL" ; exit 1 ;;
esac
