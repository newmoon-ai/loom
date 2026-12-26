#!/bin/bash
# bump_version.sh ["<这一版改了什么>"] [#12 ...]
#
# main 上的版本轴是 `V1` `V2` `V3` … 单调递增。**发布线已经在自动打这个号了**：
# 落到 main 的每一个提交都会得到下一个 V，标签注释是 `main release`。
# 所以这个脚本的默认职责**不是打号，是验号** —— 在执行机上真跑那七道闸门，
# 然后把结论记成 `gates-V<N>`。
#
#   ./tools/bump_version.sh                      # 验 HEAD 上那个 V
#   ./tools/bump_version.sh "改了什么" '#12'      # HEAD 还没有号时才用得上这两个参数
#
# 为什么要分开：V1–V5 以及 V16–V19 都是在**没有任何检查跑过**的情况下打上的
# （那几天这个账号的 Actions job 拿不到 runner：runner_name 空、零个步骤、
# 两秒就 failure，所以 CI 永远红，`tools/release.sh` 卡着的 `CI=success`
# 也永远不成立）。一个号本身只说明"它合进了 main"，不说明"它过了闸门"。
# `gates-V<N>` 就是补上后半句的那个记录，两个命名空间互不干扰：
#   `^V[0-9]+$`         版本轴，发布线打
#   `^gates-V[0-9]+$`   闸门记录，这个脚本打
#   `loom-<8位日期>-<n>` 发布标签（tools/release.sh）
#   `loom-<类>-v<N>`     每条管线自己的类版本（tools/class_version.py）
#
# **什么时候跑 / 顺序不能反**：七道一绿 ⇒ **先把提交推上 main，再跑这个脚本**。
# 它只认 main 上的号（见上面「默认职责是验号」），HEAD 和 `origin/main` 不一致时直接退出。
# 所以「先打标、后推 main」是不可能的 —— 2026-12-12 我一度把这条写反，照着做立刻撞上：
#     [bump] HEAD 和 origin/main 不一致：这个脚本只验/只打 main 上的号
#
# **而凭据会丢的真因不是顺序，是「没接上」**：那天 5 个提交没拿到 `gates-V<N>`
# （`97f198d` / `abb3728` / `29c5a41` / `03d2c30` / `d29e730`，代码都真的过了七道），
# 原因是驱动命令在 `git push` 失败后只起了后台重试就结束，**打标那一支永远走不到**。
# 正确做法是把打标**接在重试成功之后**，并且在接上之前核对 HEAD 仍是那个被验的提交 ——
# 不是那个提交就别追认（和下面「被验的提交」那条核对同一个口径）。
# 事后也补不了：HEAD 一移走，那条核对就会（正确地）拒绝。
#
# 幂等：`gates-V<N>` 已经在了就只打印、不重打。
# 抢号：HEAD 没有 V 号时才会打一个，而且先问远端这个号被人占了没 —— 占了就退回
# 重算（发布线比这个脚本快，实测撞过一次：它在同一分钟里把 V16 打到了同一棵树上）。
#
# 选项（放在消息前面）：
#   --no-fetch   不问远端（出网不稳的机器上用）；此时不校验 HEAD == origin/main、不推标签，
#                **并且不铸新号** —— 铸号要先知道远端占了哪些号。只能验 HEAD 上已有的号。
#                （2026-12-13：少了这一条，两个人同时发布时会推出一个指向错提交的
#                 gates-V<N>，而那个假凭据会让后续打号跳过七道验证。）
#   --dry-run    跑完闸门就停，不打标、不推
set -eu

NO_FETCH=0
DRY_RUN=0
while [ $# -gt 0 ]; do
  case "$1" in
    --no-fetch) NO_FETCH=1; shift ;;
    --dry-run)  DRY_RUN=1; shift ;;
    *) break ;;
  esac
done

MSG=${1:-}
shift || true
ISSUES="$*"

cd "$(dirname "$(readlink -f "$0")")/.."

say() { echo "[bump] $*"; }
die() { echo "[bump] $*" >&2; exit 2; }
push_with_retry() {   # 156 到 github 是抖动的：通了又断。短退避重试，不要只试一次。
  local ref=$1 i
  for i in 1 2 3 4 5 6; do
    if git push -q origin "$ref" 2>/dev/null; then say "已推 $ref"; return 0; fi
    sleep 10
  done
  say "推不上去（出网抖动）：$ref 只在本地，稍后重试 git push origin $ref"
  return 1
}

# ---- 1. 工作区和位置 ----------------------------------------------------------
[ -z "$(git status --porcelain)" ] || { git status --short | head; die "工作区有未提交的改动"; }

if [ "$NO_FETCH" = 0 ]; then
  # `--tags` 不能省：不取标签就会按本地那份过期的标签表算号，然后在推的时候被拒。
  # 有界重试（issue #177）。实测 156 到 GitHub 的通路以**分钟为单位**时好时坏：
  # 同一棵树上 push 成功、两分钟后 fetch 连续 5 次失败（每次卡在 19–20 秒的连接
  # 超时）。连续三轮出现「七道全绿、凭据铸不出来」。
  #
  # 重试**不削弱任何判据**：--no-fetch 下仍然不许铸号、HEAD == origin/main 仍然
  # 要校验。它只是多试几次。默认 3 次 / 间隔 20 秒（最坏多等 ~40 秒）——
  # 默认值要让一次闸门跑不至于失控；窗口更长时用 LOOM_FETCH_TRIES 调大。
  _ft=${LOOM_FETCH_TRIES:-3}
  _fw=${LOOM_FETCH_WAIT:-20}
  _fi=1
  while : ; do
    git fetch -q --tags origin && break
    if [ "$_fi" -ge "$_ft" ]; then
      die "取不到远端（试了 $_ft 次，每次间隔 ${_fw}s）；出网不稳的机器上加 --no-fetch"
    fi
    say "取远端失败（第 $_fi/$_ft 次），等 ${_fw}s 再试"
    sleep "$_fw"
    _fi=$((_fi+1))
  done
  [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] \
    || die "HEAD 和 origin/main 不一致：这个脚本只验/只打 main 上的号"
fi

VER=$(git tag --points-at HEAD | grep -E '^V[0-9]+$' | sort -V | tail -1 || true)
if [ -n "$VER" ] && git rev-parse -q --verify "refs/tags/gates-${VER}" >/dev/null; then
  # 幂等检查要**按指向核对**，不能只按名字。
  #
  # 原先这里只问「`gates-$VER` 这个 ref 存不存在」。存在就跳过七道。
  # 2026-12-13 实测出这个洞的代价：远端的 `V50` 指向维护者的提交 B，
  # 而我误推的 `gates-V50` 指向我的提交 A。于是在 B 上打号时，
  # 这个检查看到「gates-V50 存在」就打印「不重跑」并**整个跳过七道** ——
  # **B 永远验不了，因为一个指着别人提交的凭据挡在那里。**
  # 把那个错标签从本地删掉再跑，B 立刻跑完而且全绿（797 passed）——
  # 所以 B 本身没问题，是假凭据在压制验证。
  #
  # 一个会说谎的凭据比没有凭据更坏；一个还能关掉「会抓出它」的那道闸门的，更坏。
  # 所以：指向不对就**报错停下**，不要「不重跑」。
  _gc=$(git rev-parse -q --verify "refs/tags/gates-${VER}^{commit}" 2>/dev/null || true)
  _hc=$(git rev-parse HEAD)
  if [ "$_gc" != "$_hc" ]; then
    die "凭据 gates-${VER} 指向 ${_gc:-（解析不出）}，而要验的提交是 ${_hc} —— 这两个必须是同一个。
     这通常意味着 ${VER} 这个号被别处占了，而 gates-${VER} 是误推上去的（两个人同时发布会这样）。
     **不要把它当成「已经验过」**：这个状态下七道从没在当前提交上跑过。
     处置：先核清 ${VER} 到底该归谁（git ls-remote --tags origin 'refs/tags/${VER}*'），
     把误推的那个凭据撤掉之后再重跑；或者给当前提交另取一个没被占用的号。"
  fi
  say "$VER 已经有闸门记录 gates-${VER}（已核对：都指向 ${_hc}），不重跑"
  echo "$VER"
  exit 0
fi

# ---- 2. 七道闸门，和 ci.yml 声明的同一套 --------------------------------------
: "${TMPDIR:=/tmp}"
export TMPDIR
say "闸门 1/7 语法"
# 在册的**每个** .py，不是定深 glob（issue #171）。三条件对照实测，旧写法：
#   基线无语法错                      rc=0 过
#   语法错在 core/tools（窄+宽都覆盖）  rc=1 拦住
#   语法错只在 adapters（只有宽覆盖）   rc=0 **放行**
# 旧写法第一条失败后 `|| 窄范围` 兜底会成功，整个 || 列表返回 0，set -eu 不触发
# —— 那个兜底恰好遮住了宽 glob 专门为之而加的那批文件。另外定深 glob 本身
# 覆盖 188 个在册 .py 里的 56 个；tools/*.py 只有一层，tools/official/ 整个漏掉。
# 不再吞 stderr：py_compile 自己把文件名和行号写在那里。
git ls-files -z '*.py' | xargs -0 python3 -m py_compile \
  || die "语法闸门红 —— 上面那行 SyntaxError 里有文件名和行号"
# `.sh` 这一半同理（issue #172）。旧写法六个定深 glob，实测在册 179 个 .sh 里
# 覆盖 166、漏 13，漏的里面有三个会发出去：
#   core/delivery/templates/run.sh                       ← 进每一个交付包
#   adapters/04-program-rebuild/grade/templates/run.sh   ← 随题包发出去
#   adapters/04-program-rebuild/grade/templates/tamper/compile.sh
# `-n1` 不能省：`bash -n f1 f2` 把 f2 当位置参数，只检查 f1。
git ls-files -z '*.sh' | xargs -0 -n1 bash -n \
  || die "shell 语法闸门红 —— 上面有文件名和行号"

say "闸门 2/7 适配器完整性 + 引擎干净度"
rc=0
for a in adapters/*/; do
  [ "$(basename "$a")" = TEMPLATE ] && continue
  LOOM_ADAPTER=$PWD/$a python3 tools/check_adapter.py "$a" || rc=1
done
[ "$rc" = 0 ] || die "适配器闸门红"

say "闸门 3/7 承重源码在册"
python3 tools/check_tracked.py

say "闸门 4/7 脱敏"
python3 tools/check_desensitized.py

say "闸门 5/7 依赖清单与实际 import 一致"
python3 tools/check_deps.py

say "闸门 6/7 渲染是最新的"
python3 tools/render_prompts.py --force
# pathspec 要落到**文件**上。git 的 wildmatch 默认让 `*` 跨 `/`，所以
# `adapters/*/prompts` 要求路径以 `/prompts` 结尾 —— 而渲染产物是
# `adapters/<类>/prompts/implement/AUDITOR.md`，于是它**匹配 0 个文件**，
# 这道门从写出来那天起没抓过任何东西（issue #170）。代价：提交 ff94c96 带着
# 十份头还写 loom-s2-audit-v18 的陈旧产物，而同一次调用报「七道全绿」。
git diff --exit-code -- 'adapters/*/prompts/*' \
  || die "提示词渲染产物过期，跑 tools/render_prompts.py --force 再提交"

# 凭据要钉在**被验的那个提交**上。这里先记下来，打标前再核对它没动过 ——
# 2026-12-12：一次真打标的运行跑到 pytest 40% 时我在同一棵树上提交了新文件，
# 而 `git tag -a` 不带提交参数钉的是当时的 HEAD，差一点造出一张
# 「说这个提交七道全绿」而它从没被验过的 gates-V40。凭据说谎比没有凭据更坏。
_HEAD0=$(git rev-parse HEAD)
say "被验的提交：$(git rev-parse --short "$_HEAD0")"

say "闸门 7/7 单测 + 十类端到端"
python3 -m pytest tests -q
python3 tools/selftest_adapter.py
# 上面那句的判词自己点名了它证明不了什么（issue #87）：它只造「刚好达标」的
# 夹具，所以「门槛卡住了」和「门槛根本没被检查」在它眼里都是绿的。
# 不跑这一句，gates-V<N> 证明的就只是「刚好达标的包不会被误拒」。
# 实测：咬得住 39 / 没卡住 0 / 量不到 7（共 46 条门槛），rc=0；耗时 52 秒。
python3 tools/selftest_adapter.py --probe-thresholds

say "七道全绿"

# 跑闸门期间 HEAD 不许动过 —— 动过说明被验的树和要打标的提交不是一个。
[ "$(git rev-parse HEAD)" = "$_HEAD0" ] || die "闸门跑的是 $(git rev-parse --short "$_HEAD0")，
而现在 HEAD 已经是 $(git rev-parse --short HEAD) —— 不给没验过的提交发凭据。
要么重跑，要么用 git worktree 另开一棵树干活。"
[ "$DRY_RUN" = 1 ] && { say "--dry-run，不打标"; echo "${VER:-未编号}"; exit 0; }

# ---- 3. HEAD 还没有版本号时才打一个（正常情况下发布线已经打过了）-------------
if [ -z "$VER" ]; then
  # `--no-fetch` 下**不许铸新号**：铸号要知道远端已经占了哪些号，而这个标志的意思就是不问远端。
  #
  # 下面那句占用检查写着 `[ "$NO_FETCH" = 0 ] && …`，所以 `--no-fetch` 会把它整个关掉。
  # 而用法头只说这个标志「不校验 HEAD == origin/main，也不推标签」——
  # **没说它还会关掉版号占用检查**。一个标志关掉了它没有声明要关的东西。
  #
  # 2026-12-13 实测代价：另一位维护者在我的提交之上又推了一个提交并把 `V50` 打在那上面；
  # 我用 `--no-fetch` 算号，只看本地标签，于是把自己的提交也打成 `V50`。
  # `git push origin V50 gates-V50` 里 `V50` 被拒（远端已存在且不同），
  # 而 **`gates-V50` 推上去了** —— 于是远端有了一个指向错提交的凭据。
  #
  # 后果比「号重了」重得多：下一次在 main 的 tip 上打号时，幂等检查看到
  # `gates-V50` 存在就打印「V50 已经有闸门记录，不重跑」并**整个跳过七道** ——
  # 假凭据把能发现它的那道闸门关掉了。
  #
  # 所以这里直接拒绝。`--no-fetch` 仍然可以**验已有的号**（上面那段逻辑不受影响），
  # 只是不能**铸新号**。想铸号就别加这个标志。
  if [ "$NO_FETCH" = 1 ]; then
    die "--no-fetch 下不铸新号：铸号要先知道远端占了哪些号，而这个标志就是不问远端。
     实测代价：另一位维护者占了同一个号，于是 V<N> 被拒而 gates-V<N> 推上去了 ——
     远端留下一个指向错提交的凭据，并且让后续打号跳过七道验证。
     去掉 --no-fetch 重跑；只想验已有的号就先给 HEAD 打上 V<N>，或者加 --dry-run。"
  fi
  for attempt in 1 2 3; do
    NEXT=$(( $(git tag -l 'V*' | grep -E '^V[0-9]+$' | sed 's/^V//' | sort -n | tail -1 | grep -E '^[0-9]+$' || echo 0) + 1 ))
    CAND="V${NEXT}"
    # 空输出在「这个号没被占」和「问不到远端」时是同一个样子（issue #179）。
    # 出网不稳的机器上，查询失败 ⇒ 输出空 ⇒ 判成「没被占」⇒ 可能把远端已占的号
    # 再铸一次，而那正是上面第 225-226 行记着的那次事故。
    # 所以**退出码和输出分开看**，而且退出码不经管道取。
    if [ "$NO_FETCH" = 0 ]; then
      _rem=$(git ls-remote --tags origin "refs/tags/${CAND}" 2>/dev/null)
      _lsrc=$?
      if [ "$_lsrc" != 0 ]; then
        die "问不到远端 ${CAND} 占没占（git ls-remote 退 $_lsrc）—— 空输出在「没被占」和
「问不到」时一样，不能当成没被占。等出网恢复再跑；铸错号的代价是一个指向错提交的凭据。"
      fi
      if [ -n "$_rem" ]; then
        say "$CAND 已被远端占用（发布线比这里快），重新取标签再算"
        git fetch -q --tags origin || true
        continue
      fi
    fi
    git rev-parse -q --verify "refs/tags/${CAND}" >/dev/null && { git fetch -q --tags origin || true; continue; }
    BODY="${MSG:-gates-verified release}"
    [ -n "$ISSUES" ] && BODY="$BODY

issue: $ISSUES"
    git tag -a "$CAND" "$_HEAD0" -m "$BODY

闸门：七道全绿（语法/适配器/在册/脱敏/依赖/渲染/单测+十类），在执行机上实跑。"
    VER=$CAND
    say "打上 $VER"
    [ "$NO_FETCH" = 0 ] && { push_with_retry "$VER" || { git tag -d "$VER" >/dev/null; VER=""; continue; }; }
    break
  done
  [ -n "$VER" ] || die "三次都被抢号，稍后重跑"
fi

# ---- 4. 记下"这个号过了闸门" --------------------------------------------------
git tag -a "gates-${VER}" "$_HEAD0" -m "七道闸门在执行机上实跑全绿：语法、适配器完整性、承重源码在册、脱敏、依赖清单、渲染最新、单测 + 十类端到端。

被验的提交：$_HEAD0
${MSG:+这一版：$MSG}"
say "打上 gates-${VER}"
[ "$NO_FETCH" = 0 ] && push_with_retry "gates-${VER}" || true

# ---- 5. 这个提交引入的类版本，顺手打上标签（#88）------------------------------
# 为什么放在这里而不是 class_version.py 里：升版时内容还没提交，那时打标会指向上一个
# 提交 —— 标签说谎比没有标签更坏。这里的 HEAD 正是刚被七道验过的那棵树。
#
# 只打**这个提交引入的**版本（看 git show HEAD 里台账的 class-version 那行有没有被改），
# 不碰积压的那 30 个 —— 裁定 loom-20261212-2：旧标签轴作废、不补历史，
# 把积压的打在当前 HEAD 上就是让标签说谎。
for _led in adapters/*/docs/PROMPTS.md; do
  [ -f "$_led" ] || continue
  _cat=$(basename "$(dirname "$(dirname "$_led")")")
  _added=$(git show --format= HEAD -- "$_led" 2>/dev/null \
             | sed -n 's/^+.*class-version:[[:space:]]*v\([0-9]\+\).*/\1/p' | tail -1)
  [ -n "$_added" ] || continue                      # 这个提交没动这一类的版本行
  _tag="loom-${_cat}-v${_added}"
  if git rev-parse -q --verify "refs/tags/${_tag}" >/dev/null; then
    say "${_tag} 已存在，不动"
    continue
  fi
  git tag -a "$_tag" "$_HEAD0" -m "${_cat} v${_added}

被验的提交：$(git rev-parse HEAD)
闸门：七道全绿（在执行机上实跑）。"
  say "打上 ${_tag}"
  [ "$NO_FETCH" = 0 ] && { push_with_retry "$_tag" || say "${_tag} 推不上去，本地留着"; }
done

echo "$VER"
