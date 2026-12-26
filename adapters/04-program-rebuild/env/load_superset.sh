#!/bin/bash
# load_superset.sh <repo_id>
# docker-load the repo2env superset image of <repo_id> into the Loom daemon (once), tag it
# loom-src/<lowercase repo_id>:v1 and print the repo2env manifest summary. Safe to call concurrently.
set -u
# env.sh 在**引擎**里（core/tools/），不在本脚本的目录里。
# 2026-11-28（04/primes i4 审计发现）：原先写的是同目录的 env.sh，那个文件不存在 ——
# `.` 失败后脚本没有 set -e，于是继续用**调用方继承来的环境**跑，并且照样打 PASS。
# 报错只出现在闸门输出的第一行（`.../arms/env.sh: No such file or directory`），很容易被当成噪声。
# 直接跑这个脚本（不经 run_gates.sh）时，它会在没有 $P/$CODE/$ADAPTER 的情况下运行。
. "${LOOM_CORE:-$(dirname "$(readlink -f "$0")")/../../../core}/tools/env.sh"
RID=$1
TAG=loom-src/$(echo "$RID" | tr 'A-Z' 'a-z'):v1
# 目标标签已经在本地了就什么都不用做 —— 归档只是**产出这个标签的一种手段**，不是前提。
#
# 2026-11-29 引擎侧（core/tools/load_superset.sh）修过这一处，这一类的副本漏了，
# 12-11 对齐时补上。接**预先装好环境镜像**的料源时顺序是反的：那种料源的镜像已经在
# 本地 docker 里（自己的仓库名和标签），只需要 docker tag 成目标标签，根本没有
# image.tar.gz。而找归档那一行在「标签存在吗」之前就 exit 2，于是任何预先装好镜像的
# 料源都用不了 —— 而 BRIEF 里偏偏写着让作者跑这个脚本。
# 下面的 flock 段里也判了标签，但它在 exit 2 之后，永远到不了。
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
