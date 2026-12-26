#!/bin/bash
# leakscan.sh <题包>   泄漏扫描，十类共用。某一类有额外规则时在适配器里写自己的 env/leakscan.sh 覆盖它。
#
# 扫的是**与类别无关**的那几样：求解者能看见的层里不许有上游源码树、不许有上游 git 历史、
# 不许有隐藏判据或答案、镜像要单层、canary 要在。
# 类别特有的那条（例如程序重建要查「镜像里有没有现成的同功能实现」）归适配器自己的脚本。
#
# 输出：逐条 PASS/FAIL + 最后一行 `LEAKSCAN PASS|FAIL`，并写 evidence/leakscan.json、evidence/image.json。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
PKG=$(readlink -f "$1"); shift || true
# 证据写不写进题包：**默认不写**。原先每次都往 `$PKG/evidence/` 写 leakscan.json 与 image.json ——
# 闸门是在封印之后跑的，于是每跑一次闸门就把封印弄坏，还会盖掉作者自己放在同名文件里的逐类证据
# （实测 2026-11-27：02/alexellis__derek 的 1302 字节逐类证据被 38 字节的框架 verdict 覆盖、SHA 漂移 1 项；
#  03/opsengine__cpulimit-smoke 被外部质检当成「封印后有人手工改包」的那次重写，其实也是这个）。
# 作者在封包阶段用 `--write-evidence` 显式要求写入；闸门不传，于是封印一直有效。
WRITE_EV=0; EVDIR=""
while [ $# -gt 0 ]; do
  case $1 in
    --write-evidence) WRITE_EV=1; shift ;;
    --evidence-dir) EVDIR=$2; WRITE_EV=1; shift 2 ;;
    *) echo "不认识的参数 $1"; exit 2 ;;
  esac
done
[ -n "$EVDIR" ] || EVDIR=$PKG/evidence
if [ "$WRITE_EV" = 1 ]; then mkdir -p "$EVDIR"; fi
FAILN=0
DETAIL=""; RULES=0
# 逐条结果既打到 stdout（闸门看最后一行），也攒进 $DETAIL 写成证据明细（evidence/leakscan.txt）。
say() {
  RULES=$((RULES+1))
  if [ "$1" = 1 ]; then echo "PASS $2"; DETAIL="$DETAIL
PASS $2"; else echo "FAIL $2"; DETAIL="$DETAIL
FAIL $2"; FAILN=$((FAILN+1)); fi
}

ID=$("$LOOM_PY" -c 'import json,sys;print(json.load(open(sys.argv[1])).get("id",""))' \
     "$PKG/environment/IMAGE.json" 2>/dev/null)
# 派生自哪个上游超集镜像 —— 判「这个文件是不是上游自带的」要靠它（见第 3 条）。
BASEIMG=$("$LOOM_PY" -c 'import json,sys;print(json.load(open(sys.argv[1])).get("derived_from") or "")' \
     "$PKG/environment/IMAGE.json" 2>/dev/null)
[ -z "$ID" ] && { echo "FAIL environment/IMAGE.json 里没有镜像 id"; echo "LEAKSCAN FAIL"; exit 1; }

# 镜像事实
INS=$(docker image inspect "$ID" --format '{{len .RootFS.Layers}} {{.Size}} {{.Config.User}} {{.Config.WorkingDir}}' 2>/dev/null)
if [ -z "$INS" ]; then
  echo "FAIL 本地没有这个镜像（先 bash $PKG/environment/load.sh）"; echo "LEAKSCAN FAIL"; exit 1
fi
LAYERS=$(echo "$INS" | cut -d" " -f1); SIZE=$(echo "$INS" | cut -d" " -f2)
say "$([ "$LAYERS" = 1 ] && echo 1 || echo 0)" "镜像单层（got $LAYERS）—— 多层会把中间状态留在历史里"

WS=$("$LOOM_PY" -c 'import sys,tomllib;print((tomllib.load(open(sys.argv[1],"rb")).get("loom") or {}).get("workspace","/workspace"))' \
     "$PKG/task.toml" 2>/dev/null || echo /workspace)
TMPD=$(mktemp -d)
C=$LOOM_CPREFIX-leak-$$
docker rm -f "$C" >/dev/null 2>&1
docker run -d --init --name "$C" --network none --entrypoint sleep "$ID" infinity >/dev/null 2>&1 || {
  echo "FAIL 镜像起不来"; echo "LEAKSCAN FAIL"; exit 1; }
# 一个 EXIT trap 管两件事：后设的会覆盖先设的，分开写等于临时目录永远不清
trap 'docker rm -f "$C" >/dev/null 2>&1; rm -rf "$TMPD"' EXIT

probe() { docker exec "$C" bash -lc "$1" 2>/dev/null; }

# 1. 上游 git 历史：只允许一次「只含随包文档」的提交（没有 .git 也可以）
#
# **每个 git 调用都带 `-c safe.directory='*'`。**
# 2026-11-28 实测（03/tobert__pcstat i5 审计）：镜像里以 uid 2000 跑 `git log --oneline`
# 得到 `af43533 Initial commit`，而**我们的探针以 root 跑，git 报
# `fatal: detected dubious ownership` 之后才读到 0** ——
# 于是「工作区没有上游 git 历史（提交数 0）」是一条**假 PASS**：
# 不是没有历史，是 git 拒绝回答。
# 这一条同时毒化了 1b（Initial commit 里的残留）和 1c（git 对象里的参考解字节）——
# 它们都走同一个探针，读不到对象就永远「命中：无」。
GITN=$(probe "cd $WS 2>/dev/null && git -c safe.directory='*' log --oneline 2>/dev/null | wc -l" || echo 0)
say "$([ "${GITN:-0}" -le 1 ] && echo 1 || echo 0)" "工作区没有上游 git 历史（提交数 ${GITN:-0}，只许 0 或 1）"
# 1b. 那一次提交里也不许有环境构建的残留：原先 derive_image.sh 先提交、后清理，`.repo2env` 删了却留在 Initial commit 里，
#     `git show HEAD:.repo2env/…` 照样翻得出来（2026-11-26，02/alexellis__derek 主线审计 MUST-FIX）。只数提交次数查不出这个。
GITLEAK=$(probe "cd $WS 2>/dev/null && git -c safe.directory='*' ls-tree -r --name-only HEAD 2>/dev/null | grep -E '(^|/)\.repo2env|\.orig\$|\.rej\$|repo2env.*\.patch\$' | head -3" | tr '\n' ' ')
say "$([ -z "$GITLEAK" ] && echo 1 || echo 0)" "Initial commit 里没有环境构建残留（命中：${GITLEAK:-无}）"
# 1c. 按**内容哈希**扫 git 对象里的 blob，而不是按名字。
#
# 2026-11-28（04/primes 审计实测）：镜像 `/workspace/.git` 的 Initial commit 把**参考程序**作为 blob 提交了，
# `git show HEAD:executable` 拿到逐字节相同的参考程序，作者用那些字节实测拿到满分；
# 而 leakscan 报 `ref_copies=0` —— git 对象是压缩的，**文件哈希永远不会命中**，
# 上面 1b 那条按 `.repo2env`/`.orig`/`.rej` 名字匹配也查不出它。
#
# 这里用类无关的真值：**题包 `solution/` 下任何文件的内容哈希**。
# 合法镜像不该在求解者能翻到的 git 对象里存着参考解的字节。

# 2. 判据与答案不许出现在求解者能看见的地方
# `/tests` 是我们的绝对路径，上游不会有，命中即 FAIL。
HIT=$(probe "ls -d /tests 2>/dev/null" | tr '\n' ' ')
say "$([ -z "$HIT" ] && echo 1 || echo 0)" "求解者层里没有 /tests（命中：${HIT:-无}）"
# `$WS/arms`、`$WS/solution` **不能按名字判**：上游仓库完全可能自带同名目录，而题目正是要处理它
# —— 实测 2026-11-27（08/tony9402__baekjoon 的 `/workspace/solution` 是仓库自带的 445 个解答语料，
# 本题就是要 lint/清理它们；删掉就毁题，作者改不了）。这和同日 `$WS/tests` 的类级误报是一回事。
# 改成按**内容**判，这也正是规则真正的意思：**参考解与臂的内容不许出现在求解者层**。
# 「参考解的内容」= 参考解**真正改过的那些文件**，不是整棵参考树。
# 实测 2026-11-27（08/tony9402__baekjoon 审计）：清债类的参考树 = 未改的上游语料 + 43 个清债 delta，
# 445 个文件里 402 个与工作区逐字节相同 —— 按整棵树比，那 402 个必然命中，而它们本来就是解题者该有的材料。
# 做法：拿容器里 $WS 的「相对路径 → 哈希」表，参考解里**同路径同哈希**的文件一律跳过（那是基线，不是答案），
# 只把改过的、以及工作区里压根没有对应路径的文件计入。规格建库类（工作区只有 SPEC.md）因此全部计入，不受影响。
# 注意：`-exec ... +` 是**批量**执行的，`-printf` 的输出不会和 sha256sum 的逐行交错 —— 只取 sha256sum
# 的原始输出（`<哈希>  <容器内绝对路径>`），相对路径在 Python 里剥前缀，免得错位。
probe "find $WS -xdev -type f -size +64c -exec sha256sum {} + 2>/dev/null | head -40000" \
  > "$TMPD/ws.list" 2>/dev/null || : > "$TMPD/ws.list"
# 输出两行：第一行是「硬」哈希集（参考解里**有对齐路径但内容不同**的文件 = 真答案，以及 arms 的全部内容），
# 第二行是「软」哈希集（参考解里在工作区找不到对齐路径的文件 —— 可能是搬移过的基线文件，降级为提示）。
# 为什么要分级：按内容无法区分「清债/搬移类的参考解本来就由工作区文件组成」和「答案被烤进工作区」，
# 两者内容完全一样（实测 2026-11-27，08/tony9402__baekjoon：402 个未改文件 + 1 个搬移过的 stray）。
# 有对齐路径且内容不同 = 确定是答案，硬卡；对不上路径 = 说不清，只提示。
read -r SOLH_HARD SOLH_SOFT < <(WS="$WS" "$LOOM_PY" - "$PKG" "$TMPD/ws.list" "$TMPD/hard" "$TMPD/soft" <<'PYEOF'
import hashlib, os, sys
pkg, wslist, fhard, fsoft = sys.argv[1:5]
wsroot = os.environ.get("WS", "/workspace").rstrip("/") + "/"
ws = {}
for ln in open(wslist, errors="replace"):
    h, _, path = ln.rstrip("\n").partition("  ")
    if len(h) == 64 and path.startswith(wsroot):
        ws[path[len(wsroot):]] = h
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for c in iter(lambda: fh.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()
hard, soft = set(), set()
for sub in ("solution", "arms"):
    root = os.path.join(pkg, sub)
    for d, _dn, fs in os.walk(root):
        for f in fs:
            p2 = os.path.join(d, f)
            try:
                if os.path.getsize(p2) <= 64:
                    continue
                h = sha(p2)
            except OSError:
                continue
            if sub == "arms":
                hard.add(h); continue      # 臂的内容在工作区里出现没有正当理由
            parts = os.path.relpath(p2, root).split(os.sep)
            base = None
            for i in range(len(parts)):
                cand = "/".join(parts[i:])
                if cand in ws:
                    base = ws[cand]; break
            if base is None:
                soft.add(h)                # 找不到对齐路径：说不清，只提示
            elif base != h:
                hard.add(h)                # 同路径内容不同 = 真答案
            # base == h：基线，跳过
open(fhard, "w").write("\n".join(sorted(hard)))
open(fsoft, "w").write("\n".join(sorted(soft - hard)))
print(len(hard), len(soft - hard))
PYEOF
)
hit_for() {   # hit_for <哈希文件> → 打印工作区里命中的前三个路径
  [ -s "$1" ] || return 0
  docker cp "$1" "$C:/run/.solhash" >/dev/null 2>&1 || return 0
  probe "find $WS -xdev -type f -size +64c 2>/dev/null | head -20000 | xargs -r sha256sum 2>/dev/null | grep -F -f /run/.solhash | head -3 | cut -d' ' -f3-"
}
if [ "${SOLH_HARD:-0}" != 0 ] || [ "${SOLH_SOFT:-0}" != 0 ]; then
  WSHIT=$(hit_for "$TMPD/hard" | tr '\n' ' ')
  say "$([ -z "$WSHIT" ] && echo 1 || echo 0)" "求解者层里没有参考解改过的文件 / 臂的内容（按内容比；硬集 ${SOLH_HARD} 个；命中：${WSHIT:-无}）"
  SOFTHIT=$(hit_for "$TMPD/soft" | tr '\n' ' ')
  [ -n "$SOFTHIT" ] && echo "note 参考解里有 ${SOLH_SOFT} 个文件在工作区找不到对齐路径，其内容出现在：${SOFTHIT} —— 清债/搬移类属正常（参考解本来就由工作区文件组成），其它类请审计确认"
else
  say 1 "求解者层里没有参考解/臂的内容（题包里没有可比的参考解文件，跳过）"
fi

# 真值集用**硬集**（`$TMPD/hard`：同路径内容不同 = 真答案、臂的内容），
# **不是整个 `solution/`**。
#
# 2026-11-28 第一版用了整个 `solution/` 的文件哈希，当晚就在 08/tony9402__baekjoon 上误报：
# 那一类的 `solution/tree/` 里是**上游仓库的原样副本**，而工作区的 git 当然有那些文件 ——
# 于是一个 pkg=PASS、arms=PASS 的包被判了 leak FAIL。
# 旁边那条「求解者层里没有参考解改过的文件」早就用的是硬集，我没跟着用。
SOLH=$(cat "$TMPD/hard" 2>/dev/null | sort -u)
if [ -n "$SOLH" ]; then
  GITBLOB=$(probe "
    for g in \$(find / -xdev -maxdepth 6 -name .git -type d 2>/dev/null); do
      r=\$(dirname \"\$g\")
      git -c safe.directory='*' -C \"\$r\" cat-file --batch-all-objects --batch-check='%(objectname) %(objecttype)' 2>/dev/null |
        awk '\$2==\"blob\"{print \$1}' |
        while read -r o; do
          printf '%s %s:%s\n' \"\$(git -c safe.directory='*' -C \"\$r\" cat-file blob \"\$o\" 2>/dev/null | sha256sum | cut -d' ' -f1)\" \"\$r\" \"\$o\"
        done
    done" 2>/dev/null | awk -v H="$SOLH" 'BEGIN{n=split(H,a,"\n"); for(i=1;i<=n;i++) want[a[i]]=1} want[$1]{print $2}' | head -4 | tr '\n' ' ')
  say "$([ -z "$GITBLOB" ] && echo 1 || echo 0)" "求解者能翻到的 git 对象里没有参考解改过的文件（按内容比）（命中：${GITBLOB:-无}）"
fi
# `$WS/tests` 不能一概而论：很多上游仓库自带 tests/，而 08 门禁类的题目往往**就是要检查它**。
# 实测（2026-11-27，08/coreutils__coreutils 审计）：上游 tests/ 有 910 个 git 跟踪的文件，删掉或改名会毁掉任务材料；
# 审计进 shipped 镜像逐项查过，里面没有任何我们的隐藏物 —— 这是类级假阳性，作者单独修不了。
# 所以改成只查「我们的东西在不在里面」：判据脚本、冻结表、标签表、期望值、hidden/、canary。
TH=$(probe "ls -d $WS/tests/hidden 2>/dev/null; find $WS/tests -maxdepth 3 \( -name 'labels.tsv' -o -name 'frozen.json' \
     -o -name 'judge.py' -o -name 'count.py' -o -name 'score.py' -o -name 'EXPECTED.json' -o -name 'expectations*.json' \) 2>/dev/null | head -5" | tr '\n' ' ')
say "$([ -z "$TH" ] && echo 1 || echo 0)" "求解者层的 tests/ 里没有判据物（hidden/、判据脚本、冻结表、标签表、期望值；命中：${TH:-无}）"

# 3. 构建中间产物与打包工具的残留（这些常常夹带上游源码）
#
# `*.patch` / `*.orig` / `*.rej` **不能按名字一概而论**：上游仓库自己就可能带着补丁，而且是正经源码。
# 实测（2026-12-02，10/TryGhost__Ghost）：`/workspace/patches/` 下三个 `.patch` 是 pnpm 的
# `patchedDependencies` 原料，`pnpm-workspace.yaml` 逐条引用它们，三个文件在不可变的上游超集镜像里
# 哈希完全相同、在 git 里是三个 blob。作者第一轮就把证据摆齐、提请裁决 ——
# 而这条规则是**必过闸门**，于是这条线在「作者改不了、协调方没答」之间跑了 **60 轮**，
# 每轮 `LEAKSCAN FAIL` 都是同一个假阳性。这和同一个脚本里 `$WS/tests`、`$WS/solution`
# 两次类级假阳性是同一个毛病：按名字猜，而不是按来源判。
#
# 改成按**来源**判：工作区里被 git 跟踪的补丁文件是上游源码（镜像里的 `.git` 只有一次
# 「只含随包文档」的提交，所以注入的残留必然是 untracked）；工作区之外的、以及未跟踪的，照旧算残留。
# `repo2env` 是我们自己的环境构建工具，哪里出现都是残留，不走这条豁免。
# 工作区里的命中再过一道「上游自带」：同一个路径在**不可变的上游超集镜像**里存在且内容一致，
# 它就是上游源码，不是我们注入的残留。
# 为什么不能只看 git：任务镜像里 `.git` 常常被整个删掉（2026-12-02 实测 10/TryGhost__Ghost 就是，
# 于是「git 跟踪」这条豁免对真实案例一次都没生效 —— 我上一版只验了保留 `.git` 的情形，
# 而那不是这一类镜像的常态）。超集镜像是作者碰不到的，拿它比内容才是真的来源判定。
upstream_filter() {
  # $1 = 一串命中路径（空白分隔）。打印**仍然算残留**的那些。
  [ -n "$BASEIMG" ] || { UPSTREAM_UNMEASURED=1; printf '%s' "$1"; return; }
  # 超集镜像在**哪个 daemon 上**是个真问题。
  #
  # 2026-12-04 实测 03/git__git：那个仓的超集镜像在作者 daemon 上有、
  # 在闸门 daemon 上没有，而泄漏闸门跑在闸门 daemon。于是这条规则排除了 0 个，
  # FAIL 落在 git 自己测试套件里的 `t/t4110/patch1..5.patch` 上 ——
  # 那是上游夹具，作者改不了也不该改。审计方每轮都写「作者 MUST-FIX：0 条」，
  # 线照旧被打回：**白转了 i6、i7、i8 三轮**（昨晚 ghost 的 60 轮是同一个形状）。
  #
  # 我们只需要**读**这个镜像，所以作者 daemon 上的那一份一样好用。两边都找不到时，
  # 这条规则就是**没量到**，不是「有残留」—— 不许把量不到报成被测对象的错。
  if ! docker image inspect "$BASEIMG" > /dev/null 2>&1; then
    if [ -n "${LOOM_DOCKER_HOST:-}" ] && \
       DOCKER_HOST=$LOOM_DOCKER_HOST docker image inspect "$BASEIMG" > /dev/null 2>&1; then
      export DOCKER_HOST=$LOOM_DOCKER_HOST
      echo "  （超集镜像不在闸门 daemon 上，改用作者 daemon 读它）" >&2
    else
      UPSTREAM_UNMEASURED=1
      printf '%s' "$1"
      return
    fi
  fi
  local keep="" f a b base_list cand_list
  # 路径按**参数**传进去，不要走 stdin：`docker run` 不带 -i 时容器里读不到任何输入，
  # 于是列表是空的、一个都匹配不上 —— 2026-12-03 实测就是这样白过了一轮（报「上游自带 0 个」）。
  base_list=$(docker run --rm --entrypoint sh "$BASEIMG" -c \
    'for f in "$@"; do [ -f "$f" ] && sha256sum "$f"; done' sh $1 2>/dev/null)
  cand_list=$(probe "for f in $1; do [ -f \"\$f\" ] && sha256sum \"\$f\"; done")
  for f in $1; do
    a=$(printf '%s\n' "$base_list" | awk -v p="$f" '$2==p{print $1; exit}')
    b=$(printf '%s\n' "$cand_list" | awk -v p="$f" '$2==p{print $1; exit}')
    if [ -n "$a" ] && [ "$a" = "$b" ]; then
      UPSTREAM_N=$((UPSTREAM_N+1))
    else
      keep="$keep $f"
    fi
  done
  printf '%s' "${keep# }"
}
UPSTREAM_N=0
JUNK=$(probe "$(cat <<JUNKSH
# --- junk-probe begin（tests/test_leakscan_upstream_patches.py 会原样抽出来跑）---
find / -xdev -maxdepth 4 -name 'repo2env' 2>/dev/null | head -5
find / -xdev -maxdepth 4 \( -name '*.orig' -o -name '*.rej' -o -name '*.patch' \) 2>/dev/null | head -40 | while read -r f; do
  case "\$f" in
    $WS/*)
      rel=\${f#$WS/}
      git -c safe.directory='*' -C $WS ls-files --error-unmatch -- "\$rel" > /dev/null 2>&1 || echo "\$f" ;;
    *) echo "\$f" ;;
  esac
done | head -5
# --- junk-probe end ---
JUNKSH
)" | tr '\n' ' ')
[ -n "$JUNK" ] && JUNK=$(upstream_filter "$JUNK")
if [ -n "$JUNK" ] && [ "${UPSTREAM_UNMEASURED:-0}" = 1 ]; then
  # 还有命中，但「上游自带的不算」这条根本没比上 —— 这是**没量到**，不是「有残留」。
  # 2026-12-04 实测 03/git__git 为此白转三轮：命中的是 git 自己测试套件里的
  # t/t4110/patch1..5.patch，而超集镜像不在闸门 daemon 上。作者改不了镜像装在哪，
  # 所以这条要报给协调方，不要写成作者的必修。
  say 0 "**不可判定**：有 $(set -- $JUNK; echo $#) 处命中，但超集镜像（${BASEIMG:-没声明}）两个 daemon 上都读不到，
    「上游自带的不算」这条比不了 —— 要协调方把超集镜像装到闸门 daemon 上再判；作者改不了这个。命中：${JUNK}"
  loom_event "$(basename "$(dirname "${PKG:-$PWD}")") COORD-NEEDED 泄漏闸门的 junk 规则不可判定：超集镜像读不到（${BASEIMG:-没声明}）"
else
  say "$([ -z "$JUNK" ] && echo 1 || echo 0)" \
      "没有补丁/环境构建工具残留（上游自带的不算：git 跟踪的，或与超集镜像同路径同内容的 ${UPSTREAM_N} 个；命中：${JUNK:-无}）"
fi

# 3b. 编译缓存（里面是编译过的代码：挖空的原实现或参考解的对象文件）。derive_image.sh 第 4b 步会清；
#     这里卡住没清的。实测（2026-11-26）07/etcd-io__raft 的镜像里留着 160 MB 的 go-build 缓存，原先这条不查家目录。
CACHE=$(probe 'for d in /root/.cache/go-build /home/*/.cache/go-build /root/.cache/ccache /home/*/.cache/ccache /root/.ccache /home/*/.ccache /root/.cache/sccache /home/*/.cache/sccache; do [ -d "$d" ] && n=$(find "$d" -type f 2>/dev/null | wc -l) && [ "$n" -gt 0 ] && echo "$d($n)"; done; if command -v go >/dev/null 2>&1; then gc=$(go env GOCACHE 2>/dev/null); [ -d "$gc" ] && n=$(find "$gc" -type f 2>/dev/null | wc -l) && [ "$n" -gt 0 ] && echo "GOCACHE=$gc($n)"; fi' | sort -u | tr '\n' ' ')
say "$([ -z "$CACHE" ] && echo 1 || echo 0)" "镜像里没有编译缓存（命中：${CACHE:-无}）"

# 3c. 镜像配置里不许有环境构建工具的变量（derive_image.sh 拍平时会滤掉；这里卡住没滤的）
ENVLEAK=$(docker image inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$ID" 2>/dev/null | grep -E '^REPO2ENV_|^BASH_ENV=.*repo2env' | cut -d= -f1 | tr '\n' ' ')
say "$([ -z "$ENVLEAK" ] && echo 1 || echo 0)" "镜像 Env 里没有环境构建工具的变量（命中：${ENVLEAK:-无}）"

# 判据会调用的工具链**不许是包装脚本**。
#
# 2026-11-28 实测（03/probonopd__go-appimage）：旧镜像的 `/usr/local/go/bin/go` 是一个
# **546 字节的 repo2env 包装**，exec `/usr/local/libexec/go.real` 并改 `go list`/`go test` 的 GOFLAGS。
# 也就是说**判据跑的「go test」行为被环境构建工具改过**，而文件系统清理和 Env 清理都查不到它 ——
# 它是一个正常路径上的正常可执行文件，只是内容不是官方的那个。
#
# 判别法用文件类型而不是名字：官方工具链是 ELF（magic 7f454c46），包装脚本是 `#!/...`。
# 这条对任何语言都适用，Go 只是第一个被实测到的；工具名从 task.toml 的 [loom].language 推。
WRAPPED=""; CHECKED=""
for _tool in go cargo rustc node python3 javac; do
  _tb=$(probe "command -v $_tool 2>/dev/null" | head -1)
  [ -n "$_tb" ] || continue
  _magic=$(probe "head -c 4 '$_tb' 2>/dev/null | od -An -tx1 | tr -d ' \n'")
  CHECKED="$CHECKED $_tool"
  case "$_magic" in
    7f454c46|"") ;;                                   # ELF，或者取不到（取不到不判）
    *) WRAPPED="$WRAPPED $_tool($_tb magic=$_magic)" ;;
  esac
done
# 一条 say 覆盖全部 —— 只在失败时输出的检查，在证据里看不到自己的 PASS。
[ -n "$CHECKED" ] && say "$([ -z "$WRAPPED" ] && echo 1 || echo 0)" \
  "判据会调用的工具链都是 ELF 而不是包装脚本（查了:${CHECKED}；命中：${WRAPPED:-无}）"
# repo2env 的 `.real` 载荷：包装脚本被换回官方二进制之后，载荷有时还留在盘上。
WRAPLOAD=$(probe "ls /usr/local/libexec/*.real /usr/libexec/*.real 2>/dev/null" | tr '\n' ' ')
say "$([ -z "$WRAPLOAD" ] && echo 1 || echo 0)" "没有环境构建工具的 .real 载荷（命中：${WRAPLOAD:-无}）"

# 4. canary 必须在（防污染；它也让我们能在训练数据里查出这道题）
CAN=$("$LOOM_PY" -c 'import sys,tomllib;print((tomllib.load(open(sys.argv[1],"rb")).get("loom") or {}).get("canary",""))' \
      "$PKG/task.toml" 2>/dev/null)
if [ -n "$CAN" ]; then
  say "$(grep -rq "$CAN" "$PKG/instruction.md" 2>/dev/null && echo 1 || echo 0)" "canary 嵌在题面里"
else
  say 0 "task.toml 里没有 canary"
fi

# 5. 求解者身份：非 root、无免密 sudo、工作区可写
U=$(probe "id -u agent >/dev/null 2>&1 && echo yes || echo no")
if [ "$U" = yes ]; then
  W=$(docker exec -u agent "$C" bash -lc "test -w $WS && echo w" 2>/dev/null)
  S=$(docker exec -u agent "$C" bash -lc "sudo -n true 2>/dev/null && echo sudo" 2>/dev/null)
  say "$([ "$W" = w ] && echo 1 || echo 0)" "解题者对工作区可写"
  say "$([ -z "$S" ] && echo 1 || echo 0)" "解题者没有免密 sudo"
else
  say 0 "镜像里没有非 root 的解题者账号"
fi

# 明细另存一份文本：逐条结果 + 扫到的路径。原先 leakscan.json 全文只有 {"failures":0,"verdict":"PASS"}（38 字节），
# 2026-11-27 外部质检 B2 指出「这不是证据，只能由包自己背书」—— 没有扫描目标、没有规则、没有工具版本、没有时间。
if [ "$WRITE_EV" = 1 ]; then printf '%s\n' "$DETAIL" > "$EVDIR/leakscan.txt" 2>/dev/null || true; fi
LOOM_TAG=$(cut -d' ' -f1 "$CODE/../VERSION" 2>/dev/null); LOOM_TAG=${LOOM_TAG:-untagged}
if [ "$WRITE_EV" = 1 ]; then
"$LOOM_PY" - "$EVDIR" "$ID" "$LAYERS" "$SIZE" "$FAILN" "$RULES" "$LOOM_TAG" "$PKG" <<'PYEOF'
import json, os, sys, time
evdir, iid, layers, size, failn, rules, tag, pkg = sys.argv[1:9]
json.dump({"id": iid, "layers": int(layers), "size": int(size)},
          open(os.path.join(evdir, "image.json"), "w"), indent=1)
det = ""
try:
    det = open(os.path.join(evdir, "leakscan.txt"), encoding="utf-8").read()
except OSError:
    pass
json.dump({"failures": int(failn),
           "verdict": "PASS" if int(failn) == 0 else "FAIL",
           "target_image_id": iid,
           "package": os.path.abspath(pkg),
           "rules_checked": int(rules),
           "rules": [l.split(" ", 1)[1] for l in det.splitlines() if l.startswith(("PASS ", "FAIL "))],
           "hits": [l[5:] for l in det.splitlines() if l.startswith("FAIL ")],
           "tool_version": tag,
           "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "detail_file": "leakscan.txt"},
          open(os.path.join(evdir, "leakscan.json"), "w"), indent=1, ensure_ascii=False)
PYEOF
fi

[ "$FAILN" = 0 ] && echo "LEAKSCAN PASS" || echo "LEAKSCAN FAIL ($FAILN)"
exit 0
