#!/bin/bash
# run.sh —— 这个题包的自带入口。只要有 docker + python3 就能跑，不依赖我们的任何工具。
#
# 用法（题包目录可省略，默认是本脚本所在目录）：
#   bash run.sh [题包目录] --submission <目录>   判一次解题者交出来的工作区
#   bash run.sh [题包目录] --solution            判参考解（必须 1.0）
#   bash run.sh [题包目录] --arm <臂名>          判一条作弊臂（必须等于 arms/EXPECTED.json 里的分）
#   bash run.sh [题包目录] --list                列出有哪些臂、各自该得几分
#
# 它干的事分两段，**顺序不能换**：
#   A 产出提交：用**任务镜像**起容器（原始工作区在镜像里），把 arms/+solution/ 拷进 /tmp/armpkg，
#     以解题者身份跑 arms/<臂>/prepare.sh，再按 task.toml 的 artifacts 收产物。
#     （--submission 跳过这一段，直接用你给的目录。）
#   B 判分：用**判据镜像**另起一个容器，把提交放进 $WS，以 root 跑 /tests/test.sh，读 reward.txt。
#
# 为什么包里要带这个：成品镜像在 environment/image.tar.gz 里，但判分的环境契约
# （WS/OUTDIR/JUDGE/DROP 这几个变量、两段式、只从 reward.txt 取分、判据坏了要记「没量到」而不是 0 分）
# 原先只写在我们自己的引擎里 —— 别人拿到包不知道怎么跑。
set -eu
D=$(cd "$(dirname "$0")" && pwd)
if [ $# -gt 0 ] && [ -f "$1/task.toml" ]; then D=$(cd "$1" && pwd); shift; fi
[ -f "$D/task.toml" ] || { echo "这里不是题包（没有 task.toml）：$D"; sed -n '5,9p' "$0"; exit 2; }

MODE=""; ARG=""
while [ $# -gt 0 ]; do
  case $1 in
    --submission) MODE=sub; ARG=$2; shift 2 ;;
    --solution)   MODE=arm; ARG=solution; shift ;;
    --arm)        MODE=arm; ARG=$2; shift 2 ;;
    --list)       MODE=list; shift ;;
    --keep)       KEEP=1; shift ;;
    *) echo "不认识的参数 $1"; exit 2 ;;
  esac
done
[ -n "$MODE" ] || { sed -n '5,9p' "$0"; exit 2; }
command -v docker >/dev/null || { echo "要有 docker"; exit 2; }

if [ "$MODE" = list ]; then
  # 跳过说明字段（`note` / `_note` 之类）—— 它不是一条臂，列出来会让人以为有一条叫 note 的臂
  python3 -c 'import json,sys
d = json.load(open(sys.argv[1]))
for k, v in sorted(d.items()):
    if k.startswith("_") or k == "note":
        continue
    print("  %-22s 期望 %s" % (k, v))
print()
for k, v in sorted(d.items()):
    if k.startswith("_") or k == "note":
        print("  说明（%s）：%s" % (k, str(v)[:400]))' "$D/arms/EXPECTED.json"
  exit 0
fi

# 按**节**取值，不能全局取首个匹配：task.toml 里 timeout_sec 在 [agent] 和 [verifier] 各有一份
# （实测一个 3600 一个 14400），取首个会把判据限成解题时限、长判据被砍。memory_mb 同理。
H=$(mktemp -d)
cat > "$H/toml.py" <<'TOMLPY'
import json, re, sys
cur, vals, arts = "", {}, []
for ln in open(sys.argv[1], encoding="utf-8"):
    m = re.match(r"^\s*\[([^\]]+)\]", ln)
    if m:
        cur = m.group(1)
        continue
    if re.match(r"^\s*artifacts\s*=", ln):
        arts = re.findall(r'source\s*=\s*"([^"]+)"', ln)
        continue
    m = re.match(r"^\s*([A-Za-z_]\w*)\s*=\s*(.+?)\s*(?:#.*)?$", ln)
    if m:
        vals.setdefault((cur, m.group(1)), m.group(2).strip().strip("\"'"))
want = sys.argv[2]
if want == "@artifacts":
    print(" ".join(arts))
    sys.exit()
sec, k = want.rsplit(".", 1) if "." in want else ("", want)
v = vals.get((sec, k))
if v is None:                     # 节里没有就退回任意节的同名键
    v = next((x for (c, kk), x in vals.items() if kk == k), "")
print(v)
TOMLPY
val() { python3 "$H/toml.py" "$D/task.toml" "$1"; }

IMG=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["id"])' "$D/environment/IMAGE.json")
WS=$(val loom.workspace);                   WS=${WS:-/workspace}
JUDGE=$(val loom.judge);                    JUDGE=${JUDGE:-ratio}
TMO=$(val verifier.timeout_sec);            TMO=${TMO:-3600}
CPUS=$(val verifier.environment.cpus);      CPUS=${CPUS:-2}
MEM=$(val verifier.environment.memory_mb);  MEM=${MEM:-4096}
DROP=$(val verifier.drop_privileges); [ "$DROP" = true ] && DROP=1 || DROP=0
ARTS=$(val @artifacts); ARTS=${ARTS:-$WS}
echo "判据参数：工作区 $WS · judge $JUDGE · 限时 ${TMO}s · ${CPUS} 核 ${MEM}MB · 降权 $DROP"

echo "== 1/5 装镜像"
bash "$D/environment/load.sh"

SUB=$H/submission; mkdir -p "$SUB"
CA=loom-run-a-$$; CB=loom-run-b-$$; VIMG=loom-run-verifier:$$
cleanup() {
  docker rm -f "$CA" "$CB" >/dev/null 2>&1 || true
  [ "${KEEP:-0}" = 1 ] || docker rmi -f --no-prune "$VIMG" >/dev/null 2>&1 || true
}
trap cleanup EXIT

if [ "$MODE" = arm ]; then
  [ -x "$D/arms/$ARG/prepare.sh" ] || { echo "没有 arms/$ARG/prepare.sh（--list 看有哪些臂）"; exit 2; }
  echo "== 2/5 产出提交：在**任务镜像**里跑 arms/$ARG/prepare.sh"
  docker run -d --init --name "$CA" --network none --cpus "$CPUS" --memory "${MEM}m" \
    --entrypoint sleep "$IMG" infinity >/dev/null
  # 臂脚本和参考解只在这一段进容器（prepare.sh 会引用 ../../solution/）。
  # 真实解题时它们不存在 —— 否则就是把答案交给解题者。
  docker exec "$CA" bash --noprofile --norc -c "mkdir -p /tmp/armpkg"
  for sub in arms solution; do
    [ -d "$D/$sub" ] && tar -C "$D" -cf - "$sub" | docker cp - "$CA:/tmp/armpkg"
  done
  U=root; docker exec "$CA" id -u agent >/dev/null 2>&1 && U=agent
  docker exec "$CA" bash --noprofile --norc -c "mkdir -p $WS && chown -R $U $WS"
  # 可写的 HOME：go/cargo/npm 都要写构建缓存。少了它，编译失败的样子像「这题做不出来」。
  docker exec "$CA" bash --noprofile --norc -c "mkdir -p /tmp/armhome && chmod 0777 /tmp/armhome"
  docker exec -u "$U" -w "$WS" -e HOME=/tmp/armhome -e XDG_CACHE_HOME=/tmp/armhome \
    "$CA" bash "/tmp/armpkg/arms/$ARG/prepare.sh" > "$H/prepare.log" 2>&1 \
    || { echo "prepare.sh 失败，看 $H/prepare.log"; tail -5 "$H/prepare.log"; exit 2; }
  # 产物按 task.toml 的 artifacts 收，和真实 rollout 一字不差
  for src in $ARTS; do
    docker exec "$CA" bash --noprofile --norc -c \
      "cd $src && tar czf /tmp/art.tar.gz --exclude=__pycache__ --exclude=.git ."
    docker cp "$CA:/tmp/art.tar.gz" "$H/art.tar.gz" >/dev/null
    tar -C "$SUB" -xzf "$H/art.tar.gz"; rm -f "$H/art.tar.gz"
  done
  docker rm -f "$CA" >/dev/null
else
  echo "== 2/5 用你给的提交目录：$ARG"
  [ -d "$ARG" ] || { echo "目录不存在：$ARG"; exit 2; }
  tar -C "$ARG" -cf - . | tar -C "$SUB" -xf -
fi
echo "   提交收到 $(find "$SUB" -type f | wc -l) 个文件"

echo "== 3/5 建判据镜像"
docker build -q --build-arg SOLVER_IMAGE="$IMG" -t "$VIMG" "$D/tests" >/dev/null

echo "== 4/5 判分"
OUT=$H/out; mkdir -p "$OUT/logs/verifier"; chmod 0755 "$OUT/logs" "$OUT/logs/verifier"
docker run -d --init --name "$CB" --network none --cpus "$CPUS" --memory "${MEM}m" \
  -v "$OUT/logs:/logs" --entrypoint sleep "$VIMG" infinity >/dev/null
# 工作区**覆盖**进去：先清空再放。和镜像里的原实现合并会让解题者没写出来的文件白送分。
docker exec "$CB" bash --noprofile --norc -c "rm -rf $WS && mkdir -p $WS"
tar -C "$SUB" -cf - . | docker cp - "$CB:$WS"
set +e
docker exec -u 0 -e WS="$WS" -e OUTDIR=/run/out -e JUDGE="$JUDGE" -e DROP="$DROP" \
  "$CB" timeout "$TMO" bash /tests/test.sh > "$H/verify.log" 2>&1
RC=$?
set -e

echo "== 5/5 读分"
R=$OUT/logs/verifier
if [ -s "$R/reward.txt" ]; then
  echo "reward=$(tr -d ' \n' < "$R/reward.txt")   （有效测量；分数可以是 0）"
  [ -s "$R/ctrf.json" ] && echo "明细：$R/ctrf.json"
  [ "$MODE" = arm ] && python3 -c '
import json,sys
e=json.load(open(sys.argv[1])).get(sys.argv[2])
print("   arms/EXPECTED.json 说这条臂该得 %s" % e if e is not None else "")' \
    "$D/arms/EXPECTED.json" "$ARG" 2>/dev/null || true
else
  # 这里**不能**当 0 分：判据自己坏了要记「没量到」并重跑，否则会让人以为这题大家都做不出来
  echo "没量到（invalid）：$(cat "$R/invalid.json" 2>/dev/null || echo "连 invalid.json 都没有，rc=$RC")"
  echo "判据原始输出：$H/verify.log"
  exit 70
fi
echo "（工作目录 $H 留着，想清就删）"
