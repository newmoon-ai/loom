#!/bin/bash
# slot.sh <名字> <几个槽> <命令...>   拿到一个槽再跑命令；满了就等。
#
# 为什么需要它（2026-12-04 实测）：harbor 段的 verify 和交付门一样重 ——
# 一次要在重建出来的镜像上跑 12–29 条臂，每条一个容器，容器里还并行编译。
# 当晚 9 个 harbor 轮同时跑到 verify：**853 个容器、2082 个进程在运行态 / 256 核**，
# 负载 2275。后果不是「慢一点」，而是**判决会变**：
# 03/rust-lang__cargo 的 solution 臂在那个负载下 reward=0.0（交付门因此判 FAIL、把线退回作者），
# 同一个包、同一套判据、同一个镜像，负载降下来之后重跑 **reward=1.0 PASS**。
# 也就是说超额并发直接制造假阴性，每一个假阴性烧掉作者一轮。
#
# 实现用目录当锁（mkdir 是原子的），不依赖 flock —— 闸门容器里不一定有它。
# 槽是**进程级**的：拿到就 trap EXIT 还回去，被 kill -9 也有陈旧清理兜着。
set -u
NAME=${1:?用法: slot.sh <名字> <几个槽> <命令...>}
MAX=${2:?}
shift 2
# 155: station-level test slots retired. A lane can explicitly opt back in.
case "$NAME" in
 solve|verify|deliver)
  if [[ "${LOOM_ENFORCE_SLOTS:-0}" == 0 ]]; then
    [[ $# -gt 0 ]] || exit 64
    exec "$@"
  fi ;;
esac
D=${LOOM_SLOT_DIR:-${TMPDIR:-/tmp}}/loom-slots/$NAME
mkdir -p "$D"
WAITED=0
MINE=""
while :; do
  # 陈旧槽回收：持有者进程没了就把槽还回来（30 秒内不碰新建的，避免和刚拿到槽的进程抢）
  for s in "$D"/*; do
    [ -d "$s" ] || continue
    pid=$(cat "$s/pid" 2> /dev/null || echo)
    if [ -n "$pid" ] && [ ! -d "/proc/$pid" ]; then rmdir "$s" 2> /dev/null || rm -rf "$s"; fi
  done
  n=$(ls -1 "$D" 2> /dev/null | wc -l)
  if [ "$n" -lt "$MAX" ]; then
    MINE=$D/$$-$(date +%s%N)
    if mkdir "$MINE" 2> /dev/null; then
      echo $$ > "$MINE/pid"
      break
    fi
  fi
  WAITED=$((WAITED + 10))
  # 等太久就让它跑 —— 卡住比慢更坏，而且上游还有轮数上限兜着。
  if [ "$WAITED" -ge "${LOOM_SLOT_MAX_WAIT:-5400}" ]; then
    echo "slot($NAME)：等了 $((WAITED / 60)) 分钟还没槽，照样开跑（宁可慢，不要卡死）" >&2
    break
  fi
  sleep 10
done
[ -n "$MINE" ] && trap 'rm -rf "$MINE" 2> /dev/null || true' EXIT INT TERM
"$@"
