#!/bin/bash
# leaksweep.sh <超集镜像 id 或 tag> [工作区]   候选阶段的泄漏源清单，十类共用。
#
# 和 `leakscan.sh` 的分工：leakscan 跑在**任务镜像**上（实现阶段的闸门，卡「漏没漏」）；
# 这一份跑在**超集镜像**上（候选阶段的调查，列「有什么要删」）。
#
# 为什么要有它：实测前四条走到复核的线里，**每一条**的 MUST-FIX 都有「泄漏清单不完整」。
# 作者凭印象列出 `/repo2env` 和 `.git` 就交了，复核方再手工把漏的一条条翻出来 ——
# `.repo2env/`、`/opt/repo2env/cache`、`/tmp/<仓名>-build-*`、`/tmp/twd.*`、
# 依赖缓存里上游自己的条目、以及**免密 sudo**。一条线的一轮是几个小时，
# 用来发现「你没列全」太贵了。所以把它变成一条命令：输出照抄进 `candidate.json.leak_risks`。
#
# 它只**列**，不删。删是派生任务镜像时的事，删完由 leakscan.sh 复查。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
IMG=${1:?用法: leaksweep.sh <超集镜像 id 或 tag> [工作区]}
WS=${2:-}

docker image inspect "$IMG" >/dev/null 2>&1 || { echo "本地没有这个镜像：$IMG"; exit 2; }
C=$LOOM_CPREFIX-sweep-$$
docker rm -f "$C" >/dev/null 2>&1
docker run -d --init --name "$C" --network none --entrypoint sleep "$IMG" infinity >/dev/null || {
  echo "镜像起不来：$IMG"; exit 2; }
trap 'docker rm -f "$C" >/dev/null 2>&1' EXIT
p() { docker exec "$C" bash -lc "$1" 2>/dev/null; }

[ -n "$WS" ] || WS=$(docker image inspect "$IMG" --format '{{.Config.WorkingDir}}' 2>/dev/null)
[ -n "$WS" ] || WS=/workspace
OWNER_REPO=$(p "python3 -c \"import json;m=json.load(open('/repo2env/manifest.json'));print(m.get('upstream_repo',''))\"" | tr -d '\r')
SLUG=$(basename "${OWNER_REPO:-unknown}")
OWNER=$(basename "$(dirname "${OWNER_REPO:-x/unknown}")")

echo "== 泄漏源清单 · $IMG"
echo "   工作区 $WS   上游 ${OWNER_REPO:-未知}"
echo
N=0
hit() {  # hit <类目> <路径或事实> <为什么算夹带> <派生时怎么删>
  N=$((N+1))
  printf '%-22s %s\n' "$1" "$2"
  printf '%-22s   为什么：%s\n' "" "$3"
  printf '%-22s   怎么删：%s\n' "" "$4"
}

# 1 上游 git 历史与远端
GITN=$(p "cd $WS && git rev-list --count HEAD 2>/dev/null" | tr -d '\r')
if [ -n "${GITN:-}" ] && [ "${GITN:-0}" -gt 1 ] 2>/dev/null; then
  REMOTE=$(p "cd $WS && git remote -v 2>/dev/null | head -1" | tr -d '\r')
  hit "git-history" "$WS/.git（$GITN 个提交；remote: ${REMOTE:-无}）" \
      "历史里有真实修复/实现，解题者 git log 一把就拿到答案" \
      "rm -rf $WS/.git 后重新 git init + 一次 Initial commit（只含随包文档）"
fi
for d in $(p "ls -d $WS/*/.git 2>/dev/null | head -5"); do
  hit "git-history" "$d（子模块或嵌套仓）" "同上" "一并删掉"
done

# 2 repo2env 的机器痕迹（作者最常漏的一组）
for d in /repo2env /opt/repo2env /etc/repo2env "$WS/.repo2env" "$WS/.repo2env/bin"; do
  SZ=$(p "du -sh $d 2>/dev/null | cut -f1" | tr -d '\r')
  [ -n "${SZ:-}" ] && hit "repo2env" "$d（$SZ）" \
      "建环境那条线留下的东西：manifest 写着 upstream_repo/head_sha，provenance.json 写着 remote/commit，bin/ 里还有构建包装器" \
      "rm -rf $d"
done
PATCHES=$(p "ls /repo2env/*.patch $WS/*.orig $WS/*.rej 2>/dev/null | sort -u | head -5" | tr "\n" " ")
[ -n "${PATCHES// /}" ] && hit "patch-residue" "$PATCHES" \
    "补丁文件本身就是「改了哪里」的答案" "逐个删掉"

# 3 /tmp 里的构建残留与仓库副本
for pat in "*build*" "twd.*" "history-checks*" "*${SLUG}*"; do
  for d in $(p "ls -d /tmp/$pat 2>/dev/null | head -4"); do
    SZ=$(p "du -sh $d 2>/dev/null | cut -f1" | tr -d '\r')
    hit "tmp-residue" "$d（${SZ:-?}）" \
        "构建中间产物/仓库副本：compile_commands.json、已编译的二进制、甚至整棵源码树" \
        "rm -rf $d"
  done
done
PREBUILT=$(p "find /tmp /opt /usr/local/bin -maxdepth 3 -type f -name '$SLUG' -perm -u+x 2>/dev/null | head -4" | tr '\n' ' ')
[ -n "${PREBUILT// /}" ] && hit "prebuilt" "$PREBUILT" \
    "镜像里已经有一个编译好的同功能程序，包一层壳就能拿分（实测这条真让一个提交拿到过满分）" \
    "删掉；并挂一条把「包一层壳调它」这条路堵死的臂（臂叫什么由这一类的 CARD.md 定）"

# 4 依赖缓存里上游自己的条目
if [ -n "${OWNER:-}" ] && [ "$OWNER" != "unknown" ]; then
  for root in $(p "python3 -c \"import json;m=json.load(open('/repo2env/manifest.json'));o=m.get('offline') or {};print(' '.join(str(v) for v in (o.values() if isinstance(o,dict) else o)))\"" | tr -d '\r') \
              /root/go/pkg/mod /usr/local/cargo/registry; do
    [ -z "${root:-}" ] && continue
    H=$(p "find $root -maxdepth 6 -iname '*${OWNER}*' -o -maxdepth 6 -iname '*${SLUG}*' 2>/dev/null | head -4" | tr '\n' ' ')
    [ -n "${H// /}" ] && hit "dep-cache" "$H" \
        "依赖缓存里有上游自己的包（有 .zip/源码就是整份实现；只有 .info 也会暴露版本与提交）" \
        "删掉这些条目；只留 .info 的要在清单里写明「仅元数据、无源码」"
  done
fi

# 5 求解者身份：免密 sudo（实测超集里是**开着**的，这条红线不能靠继承）
for u in agent solver nonroot; do
  p "id $u" >/dev/null 2>&1 || continue
  S=$(docker exec -u "$u" "$C" bash -lc "sudo -n id -u 2>/dev/null" 2>/dev/null | tr -d '\r')
  if [ "${S:-}" = "0" ]; then
    hit "sudo" "$u 能免密 sudo 拿到 root（sudo -n id -u → 0）" \
        "解题者是 root 就能无视权限位把该藏的东西读出来；超集里这是开着的，**不能假定任务镜像继承了关闭状态**" \
        "派生时删掉 /etc/sudoers.d/$u（或去掉 NOPASSWD），并用 su $u -c 'sudo -n true' 返回非 0 自证"
  fi
done

# 6 文档/文本里引用了测试里的字符串（题面会把答案带出去）
DOCS=$(p "ls $WS/README* $WS/CHANGELOG* $WS/docs 2>/dev/null | head -5" | tr '\n' ' ')
[ -n "${DOCS// /}" ] && echo "note                   随包文档候选：$DOCS
                         这些会被解题者看到。要逐个查：里面有没有逐字写出被计分行为的期望值
                         （命令：grep -n <你判据里的字面量> 上面这些文件）。这一条程序判不了，必须你自己看。"

echo
echo "命中 $N 类。把上面每一条照抄进 candidate.json.leak_risks（path / why / how_removed / how_rechecked），"
echo "实现阶段按「怎么删」逐条删掉，删完由 leakscan.sh 在任务镜像上复查。"
echo "LEAKSWEEP $N"
