#!/bin/bash
# verify.sh <题包> <产物目录> [--out 目录] [--tag 名字]
#
# 判一次分。10 类共用这一个，因为它只做三件事：起干净容器、把产物放进去、跑题包自带的 tests/test.sh。
# 它不知道这题在考什么，也不读 tests/ 里的任何东西。
#
# 和 Harbor 的关系：这是同一套启动方式的本地版本。
#   别人接手用       harbor run -p <题包> -a <agent>
#   我们自己用       verify.sh（合成期跑作弊臂、rollout 判分、交付前复验都走它）
# 两者必须给出同一个分数。`selftest/` 下有一道玩具题，两边各跑一次做对照。
#
# 为什么不是 harbor 直接用：合成期要对同一个题包反复判十几次（四条臂 + 3 次确定性），
# 每次都让 harbor 重建镜像太慢；而且臂的产物是我们现成的目录，不是一次 agent 跑出来的。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"

PKG=$(readlink -f "$1"); SUB=$(readlink -f "$2"); shift 2
OUT=""; TAG=""
while [ $# -gt 0 ]; do
  case $1 in
    --out) OUT=$2; shift 2 ;;
    --tag) TAG=$2; shift 2 ;;
    *) echo "unknown arg $1"; exit 2 ;;
  esac
done
OUT=${OUT:-$PKG/.verify-$(date +%s)}
mkdir -p "$OUT"
# 复用同一个 --out 时先清掉上一次的结果：有效性只看「有没有 reward.txt」，旧的留着就会被当成这一次的分。
rm -rf "$OUT/logs" "$OUT/invalid.json" "$OUT/exec.log" "$OUT/build.log" "$OUT/refscan.json"

# 题包声明的东西都从 task.toml 和 environment/IMAGE.json 读。镜像用 id 不用 tag：
# tag 是可变标签，比 tag 会让判分跑在「此刻占着这个名字」的镜像上（我们为此误判过一整包）。
read -r IMAGE JUDGE DROP WS TMO CPUS MEM NET <<EOF
$("$LOOM_PY" - "$PKG" <<'PY'
import json, os, sys
try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib
pkg = sys.argv[1]
t = tomllib.load(open(os.path.join(pkg, "task.toml"), "rb"))
img = json.load(open(os.path.join(pkg, "environment", "IMAGE.json")))
v = t.get("verifier", {})
ve = v.get("environment", {}) or t.get("environment", {})
loom = t.get("loom", {})
print(" ".join(str(x) for x in [
    img.get("id") or img.get("image_id") or "MISSING",
    loom.get("judge", "ratio"),
    1 if v.get("drop_privileges") else 0,
    loom.get("workspace", "/workspace"),
    int(float(v.get("timeout_sec", 1800))),
    ve.get("cpus", min(32, len(os.sched_getaffinity(0)) if hasattr(os,"sched_getaffinity") else os.cpu_count() or 1)),
    ve.get("memory_mb", 4096),
    ve.get("network_mode", "no-network"),
]))
PY
)
EOF
[ "$IMAGE" = MISSING ] && { echo "environment/IMAGE.json has no image id"; exit 2; }
# 成品镜像随包交付：第一次在一台新机器上跑要先装进来，并核对 id
# 判分优先用闸门专用的 daemon（配了 LOOM_GATE_DOCKER_HOST 的话），**作者在轮内自跑也一样**：
# 2026-11-30 实测，同一块 ext4 上所有容器排一把 rename 锁，`rm -rf /workspace` 8 千个文件要 90 秒以上，
# 内存盘上的 daemon 是 0.54 秒；实现轮 2–8 小时大半耗在这种等待上。
# 镜像装不进去（包里还没有归档、只在车道 daemon 里有）就退回车道 daemon，行为和原来一样。
if [ -z "${LOOM_IN_GATE:-}" ] && [ -n "${LOOM_GATE_DOCKER_HOST:-}" ] \
   && LOOM_IN_GATE=1 bash "$CODE/tools/ensure_image.sh" "$PKG" >/dev/null 2>&1; then
  export LOOM_IN_GATE=1 DOCKER_HOST=$LOOM_GATE_DOCKER_HOST
fi
ENS=$(bash "$CODE/tools/ensure_image.sh" "$PKG") || {
  echo "$ENS"
  printf '{"invalid_reason":"image_missing","detail":"ensure_image failed"}\n' > "$OUT/invalid.json"
  echo "reward= valid=0 reason=image_missing"; exit 3; }
echo "$ENS" | grep -v '^RESOLVED '
RESOLVED=$(echo "$ENS" | sed -n 's/^RESOLVED //p' | tail -1)
# 仓库名必须小写。臂名可以带大写（01/wasmtime 的 partial-fix-A），从外面传进来的 --tag 也要过这一道：
# 2026-11-30 实测那两条臂报 invalid tag … repository name must be lowercase，被记成 image_missing。
TAG=${TAG:-$(basename "$PKG")}
TAG=$(printf '%s' "$TAG" | tr 'A-Z' 'a-z' | tr -c 'a-z0-9._-' '-' | sed -E 's/^[^a-z0-9]+//; s/[^a-z0-9]+$//')
# 镜像标签和容器名都带进程号和随机数：只到秒的标签在两条线同一秒判分时会互相覆盖（判据镜像被换成别人的）。
VIMG=$LOOM_ORG/verifier-$TAG:$(date +%s)-$$-$RANDOM
C=$LOOM_CPREFIX-verify-$TAG-$$-$RANDOM

# 1. 判据镜像 = 任务镜像 + 一层（装判据依赖 + 把 tests/ 拷进去）。
#    Harbor 的 separate 模式不会把 tests/ 传进容器，判据镜像必须自己拥有 /tests —— 所以这一层是必需的，
#    而不是我们多造一个镜像。FROM 必须是**任务镜像本身**：从母版派生会把原实现留在里面兜底给分。
#
# FROM 用**本地标签**引用任务镜像，不用裸 id。
#
# 2026-11-30 实测（containerd 镜像存储的 dockerd，29.1.3，出不了网）：
#     FROM loom-task:<前 12 位>      1.4 秒，成功
#     FROM sha256:<id>               每条线都 >25 秒：BuildKit 把它当 docker.io/library/sha256 去远端解析，
#                                    等拨号超时；有的最后回落到本地（慢），有的直接失败
# 后果：每条臂白等几分钟（25 条臂串行就是几个小时），而解析失败的那些整轮判成 image_missing ——
# 01/apache__flink 连续两轮 25/25、01/prisma 24/24、10/django 25/25，题包本身没有问题。
# 标签由 ensure_image.sh 按 id 前 12 位打，这里在构建前**再核一次它指向的就是这个 id**，
# 所以「镜像用 id 不用 tag」那条保证没有放松：对不上就退回裸 id（慢，但不会判错镜像）。
BREF="loom-task:$(echo "$IMAGE" | cut -c8-19)"
BID=$(docker image inspect --format '{{.Id}}' "$BREF" 2>/dev/null)
{ [ -n "$BID" ] && [ "$BID" = "$RESOLVED" ]; } || BREF=$IMAGE
# 判据镜像离线构建（--network=none）：判分环境本来就断网，构建期能联网只会让「在我们这儿能装上、在对方那儿装不上」
# 的判据混过去；而且闸门专用的 daemon 可以不建网桥 —— 不写这一条，带 RUN 步的判据会报 network bridge not found
# （2026-11-30，09/rust-lang__cargo 的交付门 26 条臂因此全部「没量到」）。
docker build -q --network=none --build-arg "SOLVER_IMAGE=$BREF" -t "$VIMG" "$PKG/tests" > "$OUT/build.log" 2>&1 || {
  echo "verifier image build failed, see $OUT/build.log"
  printf '{"invalid_reason":"image_missing","detail":"verifier build failed"}\n' > "$OUT/invalid.json"
  echo "reward= valid=0 reason=image_missing"; exit 3; }

# 2. /logs/verifier 是宿主目录挂进去的（Harbor 也是这么做的），所以判据里**不许断言它的归属、不许设 umask**：
#    umask 077 会让 reward 在宿主上读不出来，分数就凭空消失。
# 原来是 chmod -R 0777：判分时以 nobody 跑的候选代码因此能改写 reward.txt（07/etcd-io__raft-smoke 的审计实测拿到 1 分）。
# 宿主这边以 root 跑，0755 足够让我们读分，又让容器里的 nobody 写不进来。判据自己不许动 /logs 的权限（见下）。
mkdir -p "$OUT/logs/verifier"; chmod 0755 "$OUT/logs" "$OUT/logs/verifier"
# /logs 是宿主目录挂进去的、而且必须对跑批账号可写，所以**它对容器里的候选代码也是可写的**。
# 判据执行候选代码时（测试工程那一类最典型），候选代码能往里写假 reward，也能从逐 case 的文件名
# 读出 case 身份。所以：中间产物一律落容器内 root-only 的 $OUTDIR，/logs 只接最终三件。
NETARG=--network=none; [ "$NET" = public ] && NETARG=--network=bridge
# 从**判据镜像**起容器，不是从任务镜像：判据镜像 FROM 任务镜像、多装了判据依赖、/tests 已经在里面。
# 之前从任务镜像起、再把 /tests 拷进去，结果判据层装的依赖一个都没生效（那一层就白叠了）。
docker run -d --init --name "$C" $NETARG --cpus "$CPUS" --memory "${MEM}m" \
  -v "$OUT/logs:/logs" --entrypoint sleep "$VIMG" infinity > /dev/null || {
  printf '{"invalid_reason":"image_missing","detail":"task image will not start"}\n' > "$OUT/invalid.json"
  echo "reward= valid=0 reason=image_missing"; exit 3; }
# --no-prune 是承重的：判据镜像 FROM 任务镜像，任务镜像按 id 从归档载入时**没有标签**，而 `docker rmi` 默认会把
# 不再被引用的无标签父镜像一起删掉。实测（2026-11-26，07/etcd-io__raft-smoke）：参考解那条臂判完，任务镜像跟着
# 判据镜像一起没了，后面每条臂、两次确定性复跑都起不来容器 —— 一次全红的臂闸门，原因在我们这边。
# 收尾放后台、不等它：分数在 trap 之前就读完了，没有任何一步依赖「容器已经删掉」。
# 2026-11-30 实测：一个 daemon 上堆了八百多个已退出容器时，单次 `docker rm` 要 28–78 秒，
# 每条臂白等两三分钟。容器名和镜像标签都带进程号和随机数，所以后台删不会碰到别人的。
trap '( nohup sh -c "docker rm -f $C; docker rmi -f --no-prune $VIMG" >/dev/null 2>&1 </dev/null & )' EXIT

# 这里一律用 `bash --noprofile --norc`，不用 `bash -lc`：官方的判分模型是「求解者会话结束后在**同一个容器**里判分」，
# 所以 /root/.bashrc、/root/.profile 可能已经被求解者改过（实测 2026-11-27，10/steinbergmedia__vstgui 的任务镜像
# /root = 2770 root:agent、dotfile 664 root:agent —— 组可写）。登录 shell 会 source 它们，而这几步跑在 root 下，
# 等于拿 root 执行求解者写的代码。任务镜像那一侧由 derive_image 第 4c 步统一锁成 700 root:root。

# 3. 产物进去。注意是**覆盖**进工作区，而不是「合并到原实现上面」—— 先清空工作区再放，
#    否则求解者没写出来的文件会用镜像里的原版，白送分（NL2Repo 用一次错分换来的）。
docker exec "$C" bash --noprofile --norc -c "rm -rf $WS && mkdir -p $WS" || true
if [ -d "$SUB" ]; then
  tar -C "$SUB" -cf - . | docker cp - "$C:$WS"
else
  # 归档（可以是 gzip 的）原样喂进去：不在容器里留一份 /tmp/sub.tar，也不要求判据镜像里有 tar。
  docker cp - "$C:$WS" < "$SUB"
fi

# 4. 跑 test.sh（/tests 本来就在判据镜像里）。超时按 task.toml 的 [verifier].timeout_sec。
docker exec "$C" bash --noprofile --norc -c 'mkdir -p /run/out && chmod 0700 /run/out' >/dev/null 2>&1
# test.sh 固定以 root 运行（它负责只把候选代码降权）。任务镜像的默认用户不一定是 root，不能靠它。
docker exec -u 0 -e JUDGE="$JUDGE" -e DROP="$DROP" -e WS="$WS" -e OUTDIR=/run/out "$C" \
  timeout "$TMO" bash /tests/test.sh > "$OUT/exec.log" 2>&1
RC=$?

# 4b. 参考实现扫描（LOOM_REFSCAN=1 时做一次）：判分期候选代码能读到的文件里，不许有和 `/tests` 里任一文件
#     内容相同的东西。来处 —— 2026-11-27 外部质检在 03/tobert__pcstat 上发现 `tests/engine.py` 把
#     `/tests/oracle.py` 拷到候选可读的 `/run/work/pub/oracle.py`（0644，父目录 0755），
#     于是一个「转调 oracle」的几行脚本就能吃下 g3 的 97 条判据；ProgramBench 那次参考解留在
#     `/opt/*-reference`、exec wrapper 拿到 108/108 是同一个机制。静态文本检查看不出这个，必须在容器里比内容。
#     先比大小（便宜），只对大小撞上的算哈希。
if [ "${LOOM_REFSCAN:-0}" = 1 ]; then
  docker cp "$CODE/tools/refscan_in.sh" "$C:/run/refscan_in.sh" >/dev/null 2>&1 &&
  docker exec -u 0 -e WS="$WS" "$C" bash --noprofile --norc /run/refscan_in.sh > "$OUT/refscan.json" 2>/dev/null ||
    echo '{"hits": -1, "paths": [], "note": "refscan 没跑起来"}' > "$OUT/refscan.json"
fi

# 4c. 分析用：把判据自己的内部报告（/run/out，root 专属，平时随容器一起删）留一份到宿主机。
#     只在显式给了目录时做。要回答「这次没得分到底挂在哪」就靠它 —— reward.txt 只有一个数。
if [ -n "${LOOM_KEEP_OUT:-}" ]; then
  mkdir -p "$LOOM_KEEP_OUT" && docker cp "$C:/run/out/." "$LOOM_KEEP_OUT/" >/dev/null 2>&1 || true
fi

# 5. 读结果。**不以退出码为准**：Harbor 不看退出码，缺 reward 文件就按 0 分并标原因，
#    所以有效性一律看「有没有 reward 文件」和 invalid.json，和 Harbor 对齐。
R=$OUT/logs/verifier
# 5a. 分数写了、但宿主账号读不进去（2026-12-02）：上面那句「宿主这边以 root 跑」不总成立 ——
#     156 的盲解以普通账号跑，而有的判据把 /logs/verifier 改成了 root 0700（实测 09/umka：reward.txt=1，
#     宿主读不到 ⇒ 落到下面的 else ⇒ 被记成 missing_reward，一道被解出的题在账上成了「没量到」）。
#     先用判据容器里的 root 把这棵目录还给宿主账号（容器还活着，删容器在 EXIT trap 里）；
#     还不回去就记 reward_unreadable —— 这是权限/路径问题，不是题，不许和 missing_reward 混。
#     判据改 /logs 的归属本身违反判分契约（RUN.md），所以还回来之后也在行尾标 access=root_only 留痕。
ACCESS=host
if [ -d "$R" ] && { [ ! -r "$R" ] || [ ! -x "$R" ]; }; then
  ACCESS=unreadable
  docker exec -u 0 "$C" chown -R "$(id -u):$(id -g)" /logs/verifier >/dev/null 2>&1 \
    && [ -r "$R" ] && [ -x "$R" ] && ACCESS=root_only
fi
if [ "$ACCESS" = unreadable ]; then
  printf '{"invalid_reason":"reward_unreadable","rc":%s,"detail":"/logs/verifier 对宿主账号 %s 不可读，且没能经容器还回来"}\n' \
    "$RC" "$(id -un 2>/dev/null || id -u)" > "$OUT/invalid.json"
  echo "reward= valid=0 reason=reward_unreadable rc=$RC"
elif [ -s "$R/reward.txt" ]; then
  if [ "$ACCESS" = root_only ]; then
    echo "reward=$(tr -d ' \n' < "$R/reward.txt") valid=1 reason= rc=$RC access=root_only"
  else
    echo "reward=$(tr -d ' \n' < "$R/reward.txt") valid=1 reason= rc=$RC"
  fi
else
  REASON=$("$LOOM_PY" -c 'import json,sys
try: print(json.load(open(sys.argv[1]))["invalid_reason"])
except Exception: print("missing_reward")' "$R/invalid.json" 2>/dev/null)
  [ "$RC" = 124 ] && REASON=verifier_timeout
  # rc=137 = SIGKILL。绝大多数情况是**判据容器撞了自己声明的 memory_mb**（cgroup OOM），不是判据有 bug ——
  # 实测（2026-11-27，07/etcd-io__raft-smoke）：task.toml 写 memory_mb=4096，而这道题的判据要重新生成 protobuf
  # 并编译隐藏测试，4 GB 不够，于是参考解臂报 missing_reward。笼统的 missing_reward 会让作者去查错方向，
  # 所以这里把真正的原因说出来，并把该调的字段名直接写进去。
  if [ "$RC" = 137 ]; then
    OOMK=$(docker inspect --format '{{.State.OOMKilled}}' "$C" 2>/dev/null)
    if [ "$OOMK" = true ]; then
      REASON=verifier_oom
      echo "判据容器被 OOM 杀掉（rc=137，OOMKilled=true）：task.toml 的 [verifier.environment].memory_mb=${MEM} 不够这道题的判据用，调大它" >> "$R/verifier.log"
    else
      REASON=verifier_killed
      echo "判据被 SIGKILL（rc=137，OOMKilled=false）：可能是外部 kill 或容器被停掉；若反复出现先把 memory_mb 调大试一次" >> "$R/verifier.log"
    fi
  fi
  printf '{"invalid_reason":"%s","rc":%s,"memory_mb":%s}\n' "$REASON" "$RC" "${MEM:-0}" > "$R/invalid.json"
  echo "reward= valid=0 reason=$REASON rc=$RC"
fi
