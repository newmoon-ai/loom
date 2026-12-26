#!/bin/bash
# load_superset.sh <repo_id>
# docker-load the repo2env superset image of <repo_id> into the Loom daemon (once), tag it
# loom-src/<lowercase repo_id>:v1 and print the repo2env manifest summary. Safe to call concurrently.
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
RID=$1
TAG=loom-src/$(echo "$RID" | tr 'A-Z' 'a-z'):v1
# 目标标签已经在本地了就什么都不用做 —— 归档只是**产出这个标签的一种手段**，不是前提。
#
# 2026-11-29：接一批**预先装好环境镜像**的料源时发现这里的顺序是反的。那种料源的镜像
# 已经在本地 docker 里（自己的仓库名和标签），只需要 `docker tag` 成 `loom-src/<仓>:v1`，
# 根本没有 `image.tar.gz`。而这一行在「标签存在吗」之前就 `exit 2`，
# 于是任何**预先装好镜像**的料源都用不了这套引擎 —— 而 BRIEF 里偏偏写着让作者跑这个脚本。
if docker image inspect "$TAG" >/dev/null 2>&1; then
  echo "image: $TAG（本地已有，不需要载入归档）"
  docker image inspect "$TAG" --format 'size={{.Size}} workdir={{.Config.WorkingDir}} user={{.Config.User}}'
  exit 0
fi
TAR=$(ls "$P"/superset/"$RID"/*/images/sha256-*/image.tar.gz 2>/dev/null | head -1)
[ -n "$TAR" ] || { echo "no superset archive for $RID under $P/superset（本地也没有 $TAG）"; exit 2; }
SEALED=$(dirname "$TAR")/sealed.json
CFG=$("$LOOM_PY" -c 'import json,sys; print(json.load(open(sys.argv[1]))["config_digest"])' "$SEALED")
exec 9>"$P/.load-$RID.lock"; flock 9
if ! docker image inspect "$TAG" >/dev/null 2>&1; then
  if ! docker image inspect "$CFG" >/dev/null 2>&1; then
    echo "loading $TAR ($(du -h "$TAR" | cut -f1)) ..."
    docker load -q -i "$TAR" >/dev/null || { echo "docker load failed"; exit 1; }
  fi
  docker tag "$CFG" "$TAG"
fi
flock -u 9
echo "image: $TAG ($CFG)"
docker image inspect "$TAG" --format 'size={{.Size}} workdir={{.Config.WorkingDir}} user={{.Config.User}}'
docker run --rm --network none --entrypoint python3 "$TAG" -c '
import json
m = json.load(open("/repo2env/manifest.json"))
for k in ("upstream_repo", "head_sha", "languages", "test_cmd", "test_runner", "workdir"):
    print("%s: %s" % (k, m.get(k)))
print("offline:", json.dumps(m.get("offline")))
' 2>/dev/null || echo "(manifest not readable with python3 in image)"
