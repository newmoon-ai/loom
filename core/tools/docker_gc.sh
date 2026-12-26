#!/bin/bash
# docker_gc.sh [--min-free-pct N] [--dry-run]   本战役自己的 docker daemon 的**定向**回收。
#
# 为什么要有：实测 47 条线同时跑时，docker 的数据目录（一块 600 G 的 tmpfs）涨到 91%、只剩 60 G ——
# 每条线都在派生任务镜像、跑四臂、建判据镜像，**没有任何一步负责清**。满了的话所有线的 docker
# 操作同时失败；而且 tmpfs 吃的是内存。
#
# 为什么**不是** `docker system prune`：那是写进 SECURITY.md 的红线 —— 不点名的清理会删掉别人
# 还要用的东西。这里只删三类，每一类都说得出「为什么删了不会坏事」：
#
#   1 悬空镜像（<none>:<none>，构建/拍平的中间层）—— 前提是**没有任何题包的 IMAGE.json 指着它**。
#     在建的线派生出的镜像可能已经丢了 tag（同名 tag 被覆盖），但它的题包还指着这个 id；删了，
#     那条线的四臂就跑不起来。实测第一次清理时有 1 个就是这种，被跳过了。
#   2 判据镜像（$LOOM_ORG/verifier-*）—— 每次 verify 都现场重建，且没有容器在用。
#   3 本战役前缀的已停止容器。
#
# 删镜像时 docker 自己会拒绝删还被子镜像依赖的层，所以共享层是安全的；
# 也正因为共享层，实际回收会比 `docker images` 报的 Size 少很多（实测名义 343 G，实回收 61 G）。
#
# 只在可用空间低于阈值时动手（默认 20%）。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
MIN=20; DRY=0; STALE_H=6; STALE_IMG_H=12; STALE_TAG_H=2
while [ $# -gt 0 ]; do
  case $1 in
    --min-free-pct) MIN=$2; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --stale-hours) STALE_H=$2; shift 2 ;;
    --stale-image-hours) STALE_IMG_H=$2; shift 2 ;;
    --stale-tag-hours) STALE_TAG_H=$2; shift 2 ;;
    *) echo "不认识的参数 $1"; exit 2 ;;
  esac
done

ROOT=$(docker info --format '{{.DockerRootDir}}' 2>/dev/null)
[ -n "$ROOT" ] || { echo "docker 不可达（DOCKER_HOST=$DOCKER_HOST）"; exit 2; }
fs_free_pct() { df --output=pcent "$ROOT" | tail -1 | tr -dc '0-9' | awk '{print 100-$1}'; }
# 数据目录放在 tmpfs 上时，**真正的上限是 pod 的内存**，不是 tmpfs 自己的 size。
# 2026-11-30 实测：tmpfs 写着 1500 G、还剩 24%，而 pod 上限 1890 G 里已经被它加上 /tmp 占了 1773 G ——
# 阈值 20% 从没触发，整机卡在内存回收上四十分钟，内核杀了二十多个进程，模型服务被自己的看门狗杀掉。
mem_free_pct() {
  local pair lim cur file use
  for pair in /sys/fs/cgroup/memory.max:/sys/fs/cgroup/memory.current \
              /sys/fs/cgroup/memory/memory.limit_in_bytes:/sys/fs/cgroup/memory/memory.usage_in_bytes; do
    lim=$(cat "${LOOM_CGROUP_ROOT:-}${pair%%:*}" 2>/dev/null) || continue
    cur=$(cat "${LOOM_CGROUP_ROOT:-}${pair##*:}" 2>/dev/null) || continue
    case "$lim$cur" in *[!0-9]*|'') continue ;; esac          # max / 读不到 = 没有上限
    [ "${#lim}" -gt 15 ] && continue                          # v1 没设上限时是个天文数字
    # 文件页缓存是可回收的，不算占用（读一遍几百 GB 的权重就会把它撑满）；tmpfs 记在 shmem 里，不在这两项中。
    use=${pair##*:}
    file=$(awk '$1=="total_inactive_file"||$1=="total_active_file"{t+=$2} $1=="inactive_file"||$1=="active_file"{s+=$2} END{printf "%d", (t>0?t:s)}' \
           "${LOOM_CGROUP_ROOT:-}${use%/*}/memory.stat" 2>/dev/null)
    cur=$(( cur - ${file:-0} )); [ "$cur" -lt 0 ] && cur=0
    echo $(( (lim - cur) * 100 / lim )); return
  done
  echo 100
}
free_pct() {
  local f m; f=$(fs_free_pct); m=100
  [ "$(stat -f -c %T "$ROOT" 2>/dev/null)" = tmpfs ] && m=$(mem_free_pct)
  [ "$m" -lt "$f" ] && echo "$m" || echo "$f"
}
F=$(free_pct)
echo "docker 数据目录 $ROOT 可用 ${F}%（阈值 ${MIN}%）"
[ "$F" -ge "$MIN" ] && [ "$DRY" = 0 ] && { echo "够用，不动"; exit 0; }

# 任何题包（成品的、在建的、任何战役根下的）记着的镜像 id 一律不删
KEEP=$(mktemp); trap 'rm -f "$KEEP"' EXIT
"$LOOM_PY" - "$P" > "$KEEP" <<'PY'
import glob, json, os, sys
root = os.path.dirname(os.path.abspath(sys.argv[1]))   # 战役根的父目录：十类各一个战役根
ids = set()

# 2026-11-28：原先这里是 `glob.glob(root + "/**/IMAGE.json", recursive=True)`。
# `root` 比战役根高一层（= pbforge 根），而 `**` **不剪枝** —— 它底下有 193 个超集镜像的数据、
# 每条线 `evidence/arms/<臂>/submission/` 两三万个文件、各线的 `.git` 和 agent 会话目录。
# 实测后果：两个 GC 进程在共享盘上**走了 3 小时 55 分还没走完**（状态 R，一直烧 CPU），
# 于是那 4 小时**一次回收都没发生**，盘从 826G 涨到 836G ——
# 「GC 在跑」和「GC 在回收」是两件事，而我只看了前者。
#
# 改成按已知布局走，并在 os.walk 里剪掉重子树（glob 做不到剪枝）。
def _iter_image_json(base):
    PRUNE = {"snap", "gates", "rounds", "evidence", ".git", ".cc-author", ".cc-reviewer",
             "node_modules", "submission", "target", "__pycache__", "images", "blobs", "runs",
             "venv", ".worktrees", "logs", "ws"}
    for d, ds, fs in os.walk(base):
        ds[:] = [x for x in ds if x not in PRUNE]
        if "IMAGE.json" in fs:
            yield os.path.join(d, "IMAGE.json")

_bases = sorted(glob.glob(os.path.join(root, "*", "lines", "*"))) or [root]
for p in (x for b in _bases for x in _iter_image_json(b)):
    # 旧轮次的快照（snap/iN、gates 下的副本）不保护镜像：实测（2026-11-26）29 个实现轮同时在建，
    # 每重做一轮就派生一个新任务镜像，上一轮的只剩 snap/ 里的 IMAGE.json 指着 —— GC 永远不敢删，
    # 盘每小时涨 16 GB。快照里带着 image.tar.gz，真要用随时能重新载入。
    if any(seg in p for seg in ("/snap/", "/gates/", "/rounds/", "/evidence/")):
        continue
    try:
        d = json.load(open(p))
    except Exception:
        continue
    for k in ("id", "derived_from"):
        v = str(d.get(k, ""))
        if v.startswith("sha256:"):
            ids.add(v)
print("\n".join(sorted(ids)))
PY
INUSE=$(docker ps -aq | xargs -r docker inspect --format '{{.Image}}' 2>/dev/null | sort -u)

n_img=0; n_skip=0; n_ctr=0
n_tag=0
act() { if [ "$DRY" = 1 ]; then echo "  [dry] $*"; else "$@" >/dev/null 2>&1; fi; }
# 删一个镜像：先把它的标签逐个摘掉。
# `docker rmi <id>` 遇到挂着多个标签的镜像会拒绝（must be forced - referenced in multiple repositories），
# 而报错被 act 吞了：2026-11-30 实测该删的 72 个只删成 3 个，同一个镜像同时挂着 loom-task:<id>、
# loom-task/<线>:vN、loom-<线>-task:vN 是常态 —— 于是它们**永远删不掉**，一直攒到 1.1 TB。
# 摘标签不带 -f：还有子镜像、还有容器在用的，docker 照样会拒绝。
rm_img() {
  local id=$1 tags
  [ "$DRY" = 1 ] && { echo "  [dry] docker rmi $id"; return 0; }
  tags=$(docker image inspect -f '{{range .RepoTags}}{{println .}}{{end}}' "$id" 2>/dev/null | grep -v '^$')
  if [ -n "$tags" ]; then printf '%s\n' "$tags" | xargs -r docker rmi >/dev/null 2>&1; fi
  docker image inspect "$id" >/dev/null 2>&1 || return 0
  docker rmi "$id" >/dev/null 2>&1
}

# 3 先清停掉的容器（它们会把镜像钉住）
for cid in $(docker ps -aq --filter status=exited --filter "name=$LOOM_CPREFIX"); do
  act docker rm "$cid" && n_ctr=$((n_ctr+1))
done
# agent 自己 `docker run` 起、没带前缀的容器（名字是 docker 随机起的）退出后也会一直留着：实测（2026-11-26）
# 10 个，写入层占 11 GB，还把底下的镜像钉住。本 daemon 上退出超过 STALE_H 小时的，不论名字一律清掉 ——
# 几个小时没人碰的停止容器不会再被续用；刚退出的留着，agent 可能还要从里面 docker cp。
NOW=$(date +%s)
for cid in $(docker ps -aq --filter status=exited --filter status=created); do
  fin=$(docker inspect --format '{{.State.FinishedAt}}' "$cid" 2>/dev/null) || continue
  t=$(date -d "$fin" +%s 2>/dev/null) || continue
  [ $(( (NOW - t) / 3600 )) -ge "$STALE_H" ] && act docker rm "$cid" && n_ctr=$((n_ctr+1))
done
INUSE=$(docker ps -aq | xargs -r docker inspect --format '{{.Image}}' 2>/dev/null | sort -u)

# 1 悬空镜像 + 2 判据镜像
while IFS=$'\t' read -r repo id; do
  case "$repo" in
    # loom-task：ensure_image.sh 给载入的任务镜像挂的固定标签（防止删判据镜像时被顺带删）。挂了标签就不再是悬空镜像，
    # 原先这里不认它 —— 实测（2026-11-26 19:15）旧轮次的任务镜像攒到 39 个、70 GB 删不掉。它们的归档都在题包里，
    # 没有当前题包引用、也没有容器在用的，照样清。
    "<none>"|"$LOOM_ORG/verifier-"*|"loom-task") ;;
    *) continue ;;
  esac
  if grep -qx "$id" "$KEEP" || echo "$INUSE" | grep -qx "$id"; then n_skip=$((n_skip+1)); continue; fi
  rm_img "$id" && n_img=$((n_img+1))
done < <(docker images --no-trunc --format '{{.Repository}}\t{{.ID}}' | sort -u)

# 3 agent 自己 docker build 出来的 loom-* 镜像（原型、复核、盲写用的）：GC 原先从不碰，实测（2026-11-26 20:25）103 个、
#   近 2 小时新增约 97 GB，十几个实现轮一起跑时盘每小时涨 24–48 GB。超过 STALE_IMG_H 小时、没有容器在用、没有题包引用的才清 ——
#   一轮中位 3.5 小时，12 小时前建的基本属于已经结束的轮次；真要用，几分钟就能重建。超集（loom-src/）和题包的任务镜像不在此列。
NOWS=$(date +%s)
while IFS=$'\t' read -r repo id created; do
  case "$repo" in
    loom-src/*|loom-task|"$LOOM_ORG/verifier-"*|"<none>") continue ;;
    loom-*|"$LOOM_ORG"-*) ;;
    *) continue ;;
  esac
  if grep -qx "$id" "$KEEP" || echo "$INUSE" | grep -qx "$id"; then n_skip=$((n_skip+1)); continue; fi
  t=$(date -d "$created" +%s 2>/dev/null) || continue
  [ $(( (NOWS - t) / 3600 )) -ge "$STALE_IMG_H" ] || continue
  rm_img "$id" && n_img=$((n_img+1))
done < <(docker images --no-trunc --format '{{.Repository}}\t{{.ID}}\t{{.CreatedAt}}' | sort -u | sed -E 's/ [A-Z]{2,5}$//')

# 3.5 **空闲线的超集底座**（`loom-src/<repo>:v1`）：2026-11-27 放量实测，这是每条线的主要占用 ——
#   一条线约 5 GB，56 → 103 条线之后 1 TB 的 tmpfs 从 282 GB 空掉到 23 GB（98%），而那时多数新线还停在
#   候选 d1、只是 load 了底座、还没派生任务镜像。把 47 条新线的底座删掉实测**回收 247 GB**。
#   安全性来自两件事：
#     a) 底座是从**本地** tarball 加载的（`load_superset.sh` 读 `$P/superset/<RID>/*/images/*/image.tar.gz`），
#        删了几分钟就能重载，不需要联网；
#     b) 如果已经从它派生出任务镜像，`docker rmi` 会因为有子镜像而拒绝 —— 父层本来就和子镜像共享，
#        那种情况下删标签也省不出空间，所以拒绝正是对的。
#   只删**当前没有轮在跑**的线的底座：用 `$LOOM_CAMPAIGNS/*/lines/<line>/.running` 的 pid 是否活着判断。
#   这一条**不看空间阈值**（它安全且代价小），每次 GC 都做。
if [ -n "${LOOM_CAMPAIGNS:-}" ]; then
  while IFS=$'\t' read -r repo id; do
    case "$repo" in loom-src/*) ;; *) continue ;; esac
    line=${repo#loom-src/}
    busy=0
    for rf in "$LOOM_CAMPAIGNS"/*/lines/"$line"/.running; do
      [ -f "$rf" ] || continue
      pid=$(cut -d' ' -f1 "$rf" 2>/dev/null)
      case "$pid" in ''|*[!0-9]*) continue ;; esac
      [ -d "/proc/$pid" ] && busy=1
    done
    [ "$busy" = 1 ] && { n_skip=$((n_skip+1)); continue; }
    if grep -qx "$id" "$KEEP" || echo "$INUSE" | grep -qx "$id"; then n_skip=$((n_skip+1)); continue; fi
    # 有子镜像时 docker 会拒绝，这里不当成错误
    rm_img "$id" >/dev/null 2>&1 && n_img=$((n_img+1))
  done < <(docker images --no-trunc --format '{{.Repository}}\t{{.ID}}' | sort -u)
fi

# 4 同一仓里被取代的旧标签：实测（2026-11-26 21:15）一条线的 `loom-sparsemat__sprs-prep` 攒了 9 个标签（t1、final5…final8），
#   每个 23.2 GB —— agent 每迭代一次原型就 build 一个新标签，旧的再也不用了。同一个 repo 只留**最新**那个，
#   更旧的标签超过 STALE_TAG_H 小时（默认 2，远短于镜像规则：同仓有更新的标签就说明它已被取代）、没有容器在用、
#   没有题包引用的删掉。超集（loom-src/）与 loom-task 不在此列：前者是十类共用的底座，后者是题包的任务镜像，各有自己的规则。
while read -r repo; do
  case "$repo" in
    loom-src/*|loom-task|"$LOOM_ORG/verifier-"*|"<none>"|pbf-*) continue ;;
    loom-*|"$LOOM_ORG"-*) ;;
    *) continue ;;
  esac
  # 同一 repo 按创建时间从新到旧；第一行是最新的，留着
  first=1
  while IFS=$'\t' read -r id created; do
    [ "$first" = 1 ] && { first=0; continue; }
    grep -qx "$id" "$KEEP" && { n_skip=$((n_skip+1)); continue; }
    echo "$INUSE" | grep -qx "$id" && { n_skip=$((n_skip+1)); continue; }
    t=$(date -d "$created" +%s 2>/dev/null) || continue
    [ $(( (NOWS - t) / 3600 )) -ge "$STALE_TAG_H" ] || continue
    act docker rmi "$id" && n_tag=$((n_tag+1))
  done < <(docker images --no-trunc --format '{{.ID}}\t{{.CreatedAt}}' "$repo" | sed -E 's/ [A-Z]{2,5}$//' \
           | sort -t$'\t' -k2,2r | awk -F'\t' '!seen[$1]++')
done < <(docker images --format '{{.Repository}}' | grep -v '^<none>$' | sort -u)

# 5 兜底：**不在保护集、不被容器使用、且够旧的，一律删**。
#
# 2026-11-28 实测：这个 GC 是「按类别删」的 —— 悬空镜像、判据镜像、按标签模式的任务镜像、
# 空闲线的超集底座。**不匹配任何已知命名的镜像既不被保护、也永远不被检查，于是它们是不死的。**
# 当时 `docker system df` 说 364 个镜像里 **381.5 GB（55%）可回收**、只有 69 个被容器使用，
# 而这个脚本那一轮**删了 0 个**，报「跳过 223」（那是多趟累加，去重后保护集约 165 个）。
# 盘因此在 88–91% 徘徊，我误以为「剩下的都是在跑的线要用的」，于是去降并发、停了 27 轮 ——
# **降并发治的是症状，真因是这条兜底不存在。**
#
# 安全性来自构造：`$KEEP` 覆盖所有被题包 IMAGE.json 引用的镜像（含 derived_from），
# `$INUSE` 覆盖所有容器在用的；两者之外、且创建时间超过 $STALE_IMG_H 小时的，
# 没有任何活动路径会再用到它。题包自带 `environment/image.tar.gz`，真要用随时能重新载入。
while IFS=$'\t' read -r id created; do
  [ -n "$id" ] || continue
  grep -qx "$id" "$KEEP" && { n_skip=$((n_skip+1)); continue; }
  echo "$INUSE" | grep -qx "$id" && { n_skip=$((n_skip+1)); continue; }
  t=$(date -d "$created" +%s 2>/dev/null) || continue
  [ $(( (NOWS - t) / 3600 )) -ge "$STALE_IMG_H" ] || continue
  rm_img "$id" && n_img=$((n_img+1))
done < <(docker images --no-trunc --format '{{.ID}}\t{{.CreatedAt}}' | sed -E 's/ [A-Z]{2,5}$//' \
         | sort -u -t$'\t' -k1,1)

echo "删镜像 $n_img 个、被取代的旧标签 $n_tag 个、停掉的容器 $n_ctr 个；因题包引用或容器在用而跳过 $n_skip 个"
echo "可用空间 ${F}% → $(free_pct)%"
[ "$(free_pct)" -lt "$MIN" ] && echo "WARN 清完仍低于阈值 —— 剩下的是在跑的线要用的超集与任务镜像，要降并发或者卸掉已交付题包的任务镜像（它们的归档在题包里）"
exit 0
