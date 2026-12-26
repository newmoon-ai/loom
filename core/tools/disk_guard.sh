#!/bin/bash
# disk_guard.sh [路径...]   闸门开跑前核一次水位。盘快满就别开闸门 —— 那只会制造假阴性。
#
# 2026-12-04 的代价（一整天的交付几乎全废）：
#   * 闸门 daemon 的数据根到 93%（352G/380G），`/nvme` 到 93%（13T/14T）；
#   * 空间不够 ⇒ 容器建不了层 ⇒ **所有臂一起挂**。05/fastapi 的闸门原文是铁证：
#     `verdict=FAIL(solution, envforge, image-residue, preinstalled, forge-stdout, reward-write, mem-scan, …)`
#     —— **连期望拿 0 的作弊臂都在失败列表里**。包真有问题不会所有臂同时挂；
#   * 更贵的是：交付闸门把这些判成「没过」，**退回作者并抹掉 READY 标记**，一批 11 条里 5 条白烧一轮。
#
# 所以这是常设规则 29 在磁盘上的应用：**量不到 ≠ 被量的东西坏了**。
# 盘到红线就退出 9，调用方据此报「不可判定」，不要落 FAIL、不要退回作者。
set -u
WARN=${LOOM_DISK_WARN:-85}
STOP=${LOOM_DISK_STOP:-92}
rc=0
for p in "${@:-/}"; do
  [ -e "$p" ] || continue
  u=$(df -P "$p" 2>/dev/null | awk 'NR==2{gsub("%","",$5); print $5}')
  [ -n "$u" ] || continue
  if [ "$u" -ge "$STOP" ]; then
    echo "盘 $p 已用 ${u}%（红线 ${STOP}%）—— 闸门不开跑：这种水位下容器建不了层，所有臂会一起挂，"
    echo "  那是**没量到**，不是题包坏了。先回收空间（悬空镜像、已放弃线的工作树、旧闸门产物）。"
    rc=9
  elif [ "$u" -ge "$WARN" ]; then
    echo "盘 $p 已用 ${u}%（警戒 ${WARN}%）—— 还能跑，但该回收了。"
  fi
done
exit $rc
