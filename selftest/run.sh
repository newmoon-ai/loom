#!/bin/bash
# 验证启动方式本身：拿 selftest/minipack 这道玩具题，跑一遍「摆工作区 → 收产物 → 判分 → 对表」。
#
# 它只测这条链路，不测任何真题。几十秒跑完，断网机器上也能跑（判据层只做 COPY，pytest 来自任务镜像）。
# 任务镜像用本机现有的一个任务镜像 —— 本仓不负责造镜像，所以这里只是借一个来当底。
set -eu
. "$(dirname "$(readlink -f "$0")")/../core/tools/env.sh"
M=$(dirname "$(readlink -f "$0")")/minipack
IMG=${1:-$(docker images --format '{{.Repository}}:{{.Tag}}' | grep -v '^<none>' | head -1)}
ID=$(docker image inspect "$IMG" --format '{{.Id}}')
[ -n "$ID" ] || { echo "no local image to borrow; pass one as \$1"; exit 2; }
echo "借用镜像 $IMG -> $ID"
"$LOOM_PY" - "$M/environment/IMAGE.json" "$ID" <<'PY'
import json, sys
p, i = sys.argv[1], sys.argv[2]
d = json.load(open(p)); d["id"] = i; json.dump(d, open(p, "w"), indent=1)
PY
rm -rf "$M/evidence"
"$LOOM_PY" "$CODE/tools/run_arms.py" "$M" --runs 2
