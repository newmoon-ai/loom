#!/bin/bash
# ensure_image.sh <题包>   保证题包声明的那个任务镜像在本地 docker 里，并且 id 对得上。
#
# 为什么需要这一步：成品镜像是随包交付的（`environment/image.tar.gz`），拿到包的机器上第一次跑时本地还没有它。
# 官方 Terminal-Bench 是让 harbor 现场从 Dockerfile build，我们不能那样——任务镜像从超集 docker 派生，
# 离线重建不出来，而且四条臂是对这一个确定的 id 验过的。
#
# 核对 **id**，不核对 tag：tag 是可变标签。装完 id 不一致就直接失败，不要带着一个「名字对、内容不对」的镜像
# 继续判分（我们为此把一整包的结论说错过一次）。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
PKG=$(readlink -f "$1")
J=$PKG/environment/IMAGE.json
[ -f "$J" ] || { echo "no $J"; exit 2; }

INFO=$("$LOOM_PY" -c 'import json,sys
d = json.load(open(sys.argv[1]))
print(d.get("id") or "-", d.get("archive") or "-", d.get("archive_sha256") or "-")' "$J")
WANT=$(echo "$INFO" | cut -d" " -f1)
ARCH=$(echo "$INFO" | cut -d" " -f2)
SHA=$(echo "$INFO" | cut -d" " -f3)
[ "$WANT" = "-" ] && { echo "IMAGE.json 没有 id"; exit 2; }

# 任务镜像一律挂一个固定标签：按 id 载入的镜像没有标签，没有标签的父镜像会在删子镜像（判据镜像）时被
# `docker rmi` 顺带删掉，也会被当成悬空镜像清理（见 verify.sh 的 --no-prune 那条）。挂了标签两条都不会发生。
TAG="loom-task:$(echo "$WANT" | cut -c8-19)"
# 本地那个镜像叫什么 id 取决于**镜像存储**：经典存储给 config digest，containerd 存储给 manifest digest。
# 声明的 id 是派生那台机器上的，换一种存储的机器装进来 id 就是另一个 —— 内容是同一个镜像。
# 所以三个都找：声明的 id、IMAGE.json 里记的两种 digest（derive_image.sh 会写）。
# 最后一行固定打 `RESOLVED <本地 id>`，verify.sh 靠它核对标签没有被挪走。
CANDS=$("$LOOM_PY" -c 'import json,sys
d = json.load(open(sys.argv[1]))
print(" ".join(x for x in (d.get("id"), d.get("config_digest"), d.get("manifest_digest")) if x))' "$J")
resolve() {
  local x
  for x in $CANDS; do
    docker image inspect "$x" >/dev/null 2>&1 && { echo "$x"; return 0; }
  done
  return 1
}
settle() {   # $1 = 本地能解析的引用：挂固定标签，打印 RESOLVED
  docker tag "$1" "$TAG" >/dev/null 2>&1
  echo "RESOLVED $(docker image inspect --format '{{.Id}}' "$1" 2>/dev/null)"
}
if R=$(resolve); then
  echo "image present: $(echo "$WANT" | cut -c8-19)"
  settle "$R"
  exit 0
fi
[ "$ARCH" = "-" ] && { echo "本地没有这个镜像，包里也没带归档（--no-image 的包只能在已有该镜像的机器上跑）"; exit 3; }
A=$PKG/$ARCH
[ -f "$A" ] || { echo "包里声明了 $ARCH 但文件不在"; exit 3; }
if [ "$SHA" != "-" ]; then
  GOT=$(sha256sum "$A" | cut -d" " -f1)
  [ "$GOT" = "$SHA" ] || { echo "镜像归档 sha256 不符：$GOT != $SHA"; exit 3; }
fi
echo "docker load < $ARCH ($(du -h "$A" | cut -f1))"
gzip -dc "$A" | docker load || { echo "docker load 失败"; exit 3; }
if ! R=$(resolve); then
  # IMAGE.json 没记两种 digest（老包）：从归档**内容**里算。声明的 id 必须是其中之一，否则就是装错了镜像。
  DIG=$("$LOOM_PY" "$CODE/tools/image_digests.py" "$A" | awk '$1=="config"||$1=="manifest"{print $2}')
  case " $(echo $DIG) " in *" $WANT "*) CANDS="$CANDS $(echo $DIG)" ;; esac
  R=$(resolve) || { echo "装完还是找不到 $WANT —— 归档里不是这个镜像（归档里是：$(echo $DIG)）"; exit 3; }
fi
echo "loaded: $(echo "$WANT" | cut -c8-19)"
settle "$R"
