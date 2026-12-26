#!/bin/bash
# derive_image.sh <超集镜像 id 或 tag> <题包目录> [--extra-rm <路径>]... [--keep-git] [--tag <标签>]
#
# 从超集镜像派生**任务镜像**，十类共用：做共用要求里那几步派生清理、拍平成一层、
# 存进题包、写好 `environment/{IMAGE.json,load.sh,Dockerfile}`。
#
# 为什么这一份要在引擎里：派生清理是**十类共用要求**（`docs/CATEGORIES.md` 开头那一节），
# 而 `leakscan.sh` 正是照着它卡的 —— 单层、工作区无上游 git 历史、求解者层里没有判据、
# 没有 repo2env 残留、解题者没有免密 sudo。让每一类的实现阶段各自把这套 docker 操作重写一遍，
# 结果只会是：七条线同时在 reinvent 同一段脚本，然后被 leakscan 卡在同样几条上，
# 每条再烧掉一轮。清理项是共用的，所以清理脚本也该是共用的。
#
# 它**不**决定题目内容：要往镜像里放什么、删什么额外的东西，由调用方用 `--extra-rm` 指明。
# 候选阶段先跑 `leaksweep.sh` 拿到这条线的泄漏源清单，把其中不属于标准项的用 `--extra-rm` 传进来。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"

SRC=${1:?用法: derive_image.sh <超集镜像> <题包目录> [--extra-rm <路径>]...}
PKG=${2:?缺题包目录}
shift 2
EXTRA=(); KEEP_GIT=0; TAG=""
while [ $# -gt 0 ]; do
  case $1 in
    --extra-rm) EXTRA+=("$2"); shift 2 ;;
    --keep-git) KEEP_GIT=1; shift ;;          # 需要上游历史的类别（极少）显式要
    --tag) TAG=$2; shift 2 ;;
    *) echo "不认识的参数：$1"; exit 2 ;;
  esac
done

docker image inspect "$SRC" >/dev/null 2>&1 || { echo "本地没有这个镜像：$SRC"; exit 2; }
SUP=$(docker image inspect "$SRC" --format '{{.Id}}')
WS=$(docker image inspect "$SRC" --format '{{.Config.WorkingDir}}'); [ -n "$WS" ] || WS=/workspace
mkdir -p "$PKG/environment"

C=$LOOM_CPREFIX-derive-$$
docker rm -f "$C" >/dev/null 2>&1
docker run -d --init --name "$C" --network none --entrypoint sleep "$SRC" infinity >/dev/null || {
  echo "镜像起不来：$SRC"; exit 1; }
trap 'docker rm -f "$C" >/dev/null 2>&1' EXIT
x() { docker exec "$C" bash -lc "$1"; }

echo "== 从 $SUP 派生（工作区 $WS）"
echo "-- 1 去掉免密 sudo（超集里实测是开着的；这条红线不能靠继承）"
for u in agent solver nonroot; do
  x "id $u >/dev/null 2>&1" || continue
  x "rm -f /etc/sudoers.d/$u; sed -i '/^$u[[:space:]].*NOPASSWD/d' /etc/sudoers 2>/dev/null; true"
  if docker exec -u "$u" "$C" bash -lc 'sudo -n true 2>/dev/null' ; then
    echo "   FAIL $u 还能免密 sudo —— 不要交付这个镜像"; exit 1
  fi
  echo "   $u: sudo -n 已失效"
done

echo "-- 3 删掉建环境那条线的残留"
for d in /repo2env /opt/repo2env /etc/repo2env "$WS/.repo2env" "$WS/.repo2env.bak"; do
  x "test -e $d" 2>/dev/null && { x "rm -rf $d"; echo "   rm -rf $d"; }
done
x "rm -f /repo2env*.patch $WS/*.orig $WS/*.rej 2>/dev/null; true"

echo "-- 4 清 /tmp 的构建残留与仓库副本"
x "find /tmp -mindepth 1 -maxdepth 1 -exec rm -rf {} + 2>/dev/null; true"
x "rm -rf /var/tmp/* 2>/dev/null; true"

echo "-- 4b 清编译缓存（Go build cache / ccache / sccache / Go telemetry）"
# 编译缓存里是**编译过的代码**：挖空的原实现、或者作者在镜像里编过的参考解，都可能以对象文件的形式留在里面。
# 实测（2026-11-26，07/etcd-io__raft 主线）：/home/agent/.cache/go-build 2383 个文件 160 MB 在镜像层里，
# 其中 17 个是迁移之后的编译产物 —— 审计判了 MUST-FIX，而 leakscan 不查家目录，闸门是绿的。
# 依赖缓存（GOMODCACHE、cargo registry、pip/npm 缓存）**不动**：离线构建靠它们。
x 'for h in /root /home/*; do rm -rf "$h/.cache/go-build" "$h/.cache/ccache" "$h/.ccache" "$h/.cache/sccache" "$h/.config/go/telemetry"; done 2>/dev/null
   # GOCACHE 删的是**编译缓存**（原实现的目标文件）。但它可能被设成模块缓存/GOPATH 里的路径，
   # 那样删下去会连离线构建要用的依赖一起带走（2026-11-27，03/probonopd__go-appimage 报）。
   # 所以：路径落在 GOMODCACHE / GOPATH/pkg/mod 之内就不动；删完把空目录建回去并保持归属，别让构建因为目录不存在而失败。
   if command -v go >/dev/null 2>&1; then
     gc=$(go env GOCACHE 2>/dev/null); mc=$(go env GOMODCACHE 2>/dev/null); gp=$(go env GOPATH 2>/dev/null)
     if [ -n "$gc" ] && [ "$gc" != off ]; then
       skip=0
       case "$gc" in ${mc:-/nonexistent}*|${gp:-/nonexistent}/pkg/mod*) skip=1 ;; esac
       if [ "$skip" = 0 ]; then
         own=$(stat -c "%u:%g" "$gc" 2>/dev/null)
         rm -rf "$gc"; mkdir -p "$gc"
         [ -n "$own" ] && chown "$own" "$gc" 2>/dev/null
       else
         echo "   跳过 GOCACHE=$gc（落在模块缓存里，删了会带走离线依赖）"
       fi
     fi
   fi; true'

echo "-- 4c 锁 /root，清 repo2env 的 apt 痕迹"
# 实测（2026-11-27 泄漏闸门）：5 条线的 /root 是 2770 root:agent —— 解题者的账号在 agent 组里，
# 于是 root 的家目录对它可读可写（还带 setgid）。3 条线留着 repo2env 的 apt 配置与本地 deb 池：
# /etc/apt/apt.conf.d/99repo2env、/etc/apt/sources.list.d/repo2env-local.list、/var/log/repo2env-apt-missing.txt、
# /opt/debs —— 它们直接告诉解题者这个环境是怎么搭的、哪些依赖是关键。都是共同来源，在这里统一清。
x 'chown root:root /root 2>/dev/null; chmod 700 /root 2>/dev/null
   rm -rf /etc/apt/apt.conf.d/99repo2env /etc/apt/sources.list.d/repo2env-local.list \
          /var/log/repo2env-apt-missing.txt /opt/debs 2>/dev/null; true'

if [ ${#EXTRA[@]} -gt 0 ]; then
  echo "-- 5 调用方点名要删的（来自 leaksweep.sh 的清单）"
  for d in ${EXTRA[@]+"${EXTRA[@]}"}; do x "rm -rf '$d'" && echo "   rm -rf $d"; done
fi

# 2（放在所有清理之后）：压成一次 Initial commit。原先这一步排在第 3–5 步前面，提交的是**清理之前**的工作区 ——
# 实测（2026-11-26，02/alexellis__derek 主线审计 MUST-FIX）：工作区里的 .repo2env 删了，可它早就进了 Initial commit，
# `git show HEAD:.repo2env/…` 照样翻得出来；--extra-rm 点名删的工作区路径同理。所以先清、后提交。
if [ "$KEEP_GIT" = 0 ]; then
  echo "-- 2 去掉上游 git 历史（只留一次 Initial commit，不留远端/tag；在清理之后提交）"
  x "cd $WS && rm -rf .git && git init -q . && git config user.email loom@local && git config user.name loom \
     && git add -A >/dev/null 2>&1; git commit -qm 'Initial commit' >/dev/null 2>&1; \
     git remote 2>/dev/null | xargs -r -n1 git remote remove; true"
  N=$(x "cd $WS && git rev-list --count HEAD 2>/dev/null" | tr -d '\r')
  echo "   提交数 ${N:-0}（leakscan 只许 0 或 1）"
  LEFT=$(x "cd $WS && git ls-tree -r --name-only HEAD 2>/dev/null | grep -E '(^|/)\.repo2env|\.orig$|\.rej$' | head -3" | tr -d '\r')
  [ -z "$LEFT" ] || { echo "   FAIL Initial commit 里还有残留：$LEFT"; exit 1; }
else
  echo "-- 2 跳过（--keep-git）"
fi

echo "-- 6 工作区归解题者"
SOLVER=""
for u in agent solver nonroot; do x "id $u >/dev/null 2>&1" && { SOLVER=$u; break; }; done
[ -n "$SOLVER" ] || { echo "   FAIL 镜像里没有非 root 的解题者账号"; exit 1; }
x "chown -R $SOLVER $WS && chmod -R u+rwX $WS"
echo "   chown -R $SOLVER $WS"

echo "-- 7 拍平成一层"
# `docker commit` 只会再加一层，层数照旧；`--squash` 要 experimental。
# 所以走 export|import：它把文件系统拍成一层，**但会丢掉镜像配置** ——
# WorkingDir / User / Env / Entrypoint / Cmd 必须逐项用 --change 带回来，
# 否则任务镜像起来就不在工作区、不是解题者身份，而 rollout 那边看不出是配置丢了。
CFG=$("$LOOM_PY" - "$SRC" <<'PY'
import json, os, subprocess, shlex, sys
out = subprocess.run(["docker", "image", "inspect", sys.argv[1]], capture_output=True, text=True,
                     env=dict(os.environ)).stdout
c = (json.loads(out)[0].get("Config") or {})
ch = []
if c.get("WorkingDir"):
    ch.append("WORKDIR " + c["WorkingDir"])
if c.get("User"):
    ch.append("USER " + c["User"])
for e in (c.get("Env") or []):
    # 环境构建工具留下的变量不带进任务镜像：REPO2ENV_*（仓库身份与工作区）、指向 /etc/repo2env 的 BASH_ENV ——
    # 后者指向的文件第 3 步已经删了，留着它每个非交互 bash 都会去找那个文件。
    # 实测（2026-11-26，03/opsengine__cpulimit-smoke 审计 COORD-NOTE）：任务镜像的 env 里五个 REPO2ENV_* 加一个 BASH_ENV。
    # 空值的构建期变量也要去掉：`GOFLAGS=`、`REPO2ENV_*=` 这类空壳是 repo2env 的残留，
    # 而共用 leakscan 的「镜像 Env 里没有环境构建工具的变量」那条按**前缀**命中，空值照样算。
    # 实测（2026-11-28，03/probonopd__go-appimage）：superset 的 Config.Env 带着三个空 REPO2ENV_*
    # 加一个空 GOFLAGS，只清文件系统不够 —— 那条线为此把镜像 export/import 拍平了一遍。
    if e in ("GOFLAGS=", "CGO_CFLAGS=", "CGO_LDFLAGS=", "RUSTFLAGS=") :
        continue
    if e.startswith("REPO2ENV_") or (e.startswith("BASH_ENV=") and "repo2env" in e):
        continue
    # 值里有空格的要加引号：`--change "ENV K=a b c"` 会被 docker 按空白拆成多个 name=value，
    # 于是报 `can't find = in "attempts:1"` —— 实测超集镜像里就有这样的 Env。
    k, _, v = e.partition("=")
    ch.append('ENV %s="%s"' % (k, v.replace("\\", "\\\\").replace('"', '\\"')))
if c.get("Entrypoint"):
    ch.append("ENTRYPOINT " + json.dumps(c["Entrypoint"]))
if c.get("Cmd"):
    ch.append("CMD " + json.dumps(c["Cmd"]))
print("\n".join(ch))
PY
)
ARGS=()
while IFS= read -r line; do [ -n "$line" ] && ARGS+=(--change "$line"); done <<< "$CFG"
NEWTAG=${TAG:-$LOOM_ORG-task/$(basename "$PKG" | tr 'A-Z' 'a-z'):v1}
docker export "$C" | docker import ${ARGS[@]+"${ARGS[@]}"} - "$NEWTAG" >/dev/null || { echo "拍平失败"; exit 1; }
NEWID=$(docker image inspect "$NEWTAG" --format '{{.Id}}')
LAYERS=$(docker image inspect "$NEWTAG" --format '{{len .RootFS.Layers}}')
echo "   $NEWTAG = ${NEWID:0:19}，层数 $LAYERS"
[ "$LAYERS" = 1 ] || { echo "   FAIL 层数不是 1"; exit 1; }

echo "-- 8 存进题包"
ARCH=$PKG/environment/image.tar.gz
docker save "$NEWID" | gzip -1 > "$ARCH" || { echo "save 失败"; exit 1; }
SZ=$(stat -c %s "$ARCH" 2>/dev/null || stat -f %z "$ARCH")
SHA=$(sha256sum "$ARCH" | cut -d" " -f1)
"$LOOM_PY" - "$PKG" "$NEWID" "$SUP" "$SZ" "$SHA" "$CODE/tools" <<'PY'
import json, os, sys
pkg, nid, sup, sz, sha, tools = sys.argv[1:7]
sys.path.insert(0, tools)
from image_digests import digests
g = digests(os.path.join(pkg, "environment", "image.tar.gz"))
json.dump({"id": nid, "derived_from": sup, "archive": "environment/image.tar.gz",
           "archive_bytes": int(sz), "archive_sha256": sha,
           "config_digest": g["config"], "manifest_digest": (g["manifests"] or [None])[0],
           "note": "从超集镜像派生并拍平成一层；derived_from 是那个超集的不可变 id。"
                   "id 是派生那台机器上的镜像 id；换一种镜像存储装进来会是 config_digest 或 manifest_digest"},
          open(os.path.join(pkg, "environment", "IMAGE.json"), "w"), indent=1)
PY
cat > "$PKG/environment/load.sh" <<'LOAD'
#!/bin/bash
# 把随包的成品镜像装进本地 docker，并核对 id（比 id 不比 tag —— tag 会被覆盖）。
# 经典存储里镜像 id 是 config digest，containerd 存储里是 manifest digest，所以三个都认。
set -eu
D=$(cd "$(dirname "$0")" && pwd)
IDS=$(python3 -c 'import json,sys
d = json.load(open(sys.argv[1]))
print(" ".join(x for x in (d.get("id"), d.get("config_digest"), d.get("manifest_digest")) if x))' "$D/IMAGE.json")
find_it() { local x; for x in $IDS; do docker image inspect "$x" >/dev/null 2>&1 && { echo "$x"; return 0; }; done; return 1; }
if X=$(find_it); then echo "已在本地：${X:0:19}"; exit 0; fi
gunzip -c "$D/image.tar.gz" | docker load
X=$(find_it) || { echo "装进来的不是 $IDS"; exit 1; }
echo "装好：${X:0:19}"
LOAD
chmod +x "$PKG/environment/load.sh"
printf 'ARG BASE\nFROM ${BASE}\n' > "$PKG/environment/Dockerfile"
echo "   environment/image.tar.gz $(echo "scale=2; $SZ/1000000000" | bc 2>/dev/null || echo "$((SZ/1000000)) MB") / IMAGE.json / load.sh / Dockerfile"
echo
echo "DERIVE OK id=$NEWID derived_from=$SUP layers=$LAYERS"
echo "接着跑：bash $CODE/tools/leakscan.sh $PKG"
