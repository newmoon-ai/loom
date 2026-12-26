#!/bin/bash
# probe_fanout.sh <输出 jsonl> <并发数> [镜像筛选正则]
#
# 把一批镜像分片，并发跑多份 `probe_material.sh`，再合并。
#
# 为什么是一个新文件而不是改 probe_material.sh：那个脚本是现在所有路由判决的
# 唯一量具，它的记录构造在一段内嵌 python 里（`OUTF="$OUT"`），要并行就得把
# 150 行的循环体改成函数。量具坏了的代价比慢一点大得多，所以在**驱动层**分片 ——
# 每个分片是一份独立的 probe_material.sh，它自己那份逻辑一个字没动。
#
# 为什么要并行：实测 96 张串行约 6 分钟（平均 3.4 秒/张，但 node_modules 多的
# 镜像单张要几分钟）。几百张就是半小时起，而 155 实测能跑 500/500 并发容器。
#
# 判据：合并后的记录数必须等于镜像数。分片必须是一个**划分** —— 不重不漏，
# 跑之前先验证，否则「少探了几张」和「那几张本来就不在」外观相同。
set -uo pipefail

OUT=${1:?用法: probe_fanout.sh <输出 jsonl> <并发数> [镜像筛选正则]}
JOBS=${2:?用法: probe_fanout.sh <输出 jsonl> <并发数> [镜像筛选正则]}
FILTER=${3:-.}

case "$JOBS" in
  ''|*[!0-9]*) echo "并发数要是正整数，给的是：$JOBS" >&2; exit 2 ;;
esac
[ "$JOBS" -lt 1 ] && { echo "并发数至少 1" >&2; exit 2; }

HERE=$(cd "$(dirname "$0")" && pwd)
PROBE="$HERE/probe_material.sh"
[ -x "$PROBE" ] || [ -f "$PROBE" ] || { echo "找不到 $PROBE" >&2; exit 2; }

TMPD=$(mktemp -d "${TMPDIR:-/tmp}/loomfanout.XXXXXX")
trap 'rm -rf "$TMPD"' EXIT

mapfile -t IMGS < <(docker images --format '{{.Repository}}:{{.Tag}}' 2>/dev/null \
                      | grep -E "$FILTER" | sort -u)
N=${#IMGS[@]}
if [ "$N" -eq 0 ]; then
  echo "没有镜像匹配 $FILTER —— 先确认这个正则匹配得到东西，空结果和「真的没有」同形" >&2
  : > "$OUT"
  exit 0
fi
[ "$JOBS" -gt "$N" ] && JOBS=$N
echo "镜像 $N 张，分 $JOBS 片"

# ---- 分片：第 i 张进第 (i % JOBS) 片 -----------------------------------------
# 轮转而不是按块切：慢镜像（node_modules 几百个包的那种）在列表里往往挨着，
# 按块切会让一片扛下全部慢的。
for ((i = 0; i < N; i++)); do
  printf '%s\n' "${IMGS[$i]}" >> "$TMPD/shard.$((i % JOBS))"
done

# ---- 先证明分片是个划分（不重不漏）------------------------------------------
_sum=$(cat "$TMPD"/shard.* 2>/dev/null | wc -l)
_uniq=$(cat "$TMPD"/shard.* 2>/dev/null | sort -u | wc -l)
if [ "$_sum" != "$N" ] || [ "$_uniq" != "$N" ]; then
  echo "分片不是划分：合计 $_sum、去重 $_uniq、应为 $N" >&2
  exit 3
fi

# ---- 每片一个 probe_material.sh ----------------------------------------------
# 分片正则：把镜像名逐字转义后做锚定的 alternation —— 不转义的话 `.` 会匹配任意字符，
# 一片可能吃掉别片的镜像，而合并后的总数仍然对得上，看不出来。
_t0=$(date +%s)
for ((s = 0; s < JOBS; s++)); do
  f="$TMPD/shard.$s"
  [ -s "$f" ] || continue
  re=$(sed 's/[].[^$\\*\/+?(){}|]/\\&/g' "$f" | paste -sd'|' -)
  ( "${BASH:-bash}" "$PROBE" "$TMPD/out.$s" "^($re)\$" > "$TMPD/log.$s" 2>&1 ) &
done
wait
_el=$(( $(date +%s) - _t0 ))

# ---- 合并 + 核对 --------------------------------------------------------------
: > "$OUT"
cat "$TMPD"/out.* >> "$OUT" 2>/dev/null
got=$(grep -c . "$OUT" 2>/dev/null || echo 0)
echo "并发 $JOBS，墙钟 ${_el}s，记录 $got / 镜像 $N"
if [ "$got" != "$N" ]; then
  echo "**记录数对不上**（$got ≠ $N）—— 下面是各片的尾部日志：" >&2
  for ((s = 0; s < JOBS; s++)); do
    [ -f "$TMPD/log.$s" ] && { echo "--- 片 $s ---" >&2; tail -3 "$TMPD/log.$s" >&2; }
  done
  exit 3
fi
echo "写到 $OUT"
