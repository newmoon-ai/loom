#!/bin/bash
# release.sh "<这一版沉淀了什么，一两句>"
#
# 发一版：打 tag → 推 GitHub → 把这个 tag 的代码树释放到合成机 → 原子地把 current 指过去。
#
#   合成机上的布局（$LOOM_DEPLOY_DIR，例如 <战役父目录>/tmp/Loom-deploy）：
#     releases/<tag>/        每一版一个目录，释放后不再改（含 VERSION：tag、commit、时间）
#     current -> releases/<最新 tag>
#   引擎的代码目录（战役里的 $CODE 的上一级，例如 <战役父目录>/tmp/Loom）是指向 current 的符号链接。
#
# 为什么这样做：
# - **每一轮自动用最新的 tag 启动。** 守护进程每派一轮都经这条链接找脚本，新版一释放，下一轮就用上；不用重启任何东西。
# - **一轮之内版本不变。** env.sh 用 readlink -f 把 $CODE 解析成物理路径 releases/<tag>/core，
#   一轮中途发了新版，这一轮剩下的调用仍然落在它启动时那一版。
# - **查得出哪一轮是哪一版。** run_agent.sh 把 VERSION 里的 tag 记进每一轮的 meta（loom=<tag>）。
# - **沉淀有记录。** tag 的注释写这一版沉淀了什么，docs/RELEASES.md 逐版列出四份提示词的版本号。
#   原先是 tar 同步、原地覆盖，没有版本，事后说不清某一轮用的是哪一版提示词（2026-11-27 用户要求改成这样）。
#
# 环境变量：
#   LOOM_REMOTE      在合成机上执行一条命令的前缀，命令作为一个字符串参数接在后面（例如 "ssh <合成机>"）
#   LOOM_DEPLOY_DIR  合成机上放发布的目录
set -eu
MSG=${1:?用法: release.sh "<这一版沉淀了什么>"}
: "${LOOM_REMOTE:?设 LOOM_REMOTE（在合成机上执行命令的前缀）}"
: "${LOOM_DEPLOY_DIR:?设 LOOM_DEPLOY_DIR（合成机上放发布的目录）}"
cd "$(dirname "$(readlink -f "$0")")/.."

[ -z "$(git status --porcelain)" ] || { echo "工作区有未提交的改动，先提交再发版"; git status --short | head; exit 2; }
git fetch -q origin
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || { echo "HEAD 和 origin/main 不一致，先 push"; exit 2; }
# 只发 CI 绿的提交：CI 里卡着单测、十类 selftest、脱敏、渲染产物是否最新 —— 发出去的提示词就是渲染产物。
# （控制机上不跑项目代码，所以不在这里重跑那些检查，直接问 CI。）
REPO=$(git remote get-url origin | sed -E 's#.*github.com[:/]##; s#\.git$##')
CI=$(gh run list -R "$REPO" --commit "$(git rev-parse HEAD)" --json conclusion -q '.[0].conclusion' 2>/dev/null || true)
[ "$CI" = success ] || { echo "HEAD 的 CI 不是绿的（${CI:-还没跑完或查不到}），不发版"; exit 2; }

# HEAD 已经有 loom-* tag 就复用它、只做释放（重跑安全）；没有才打新的。
# 发布标签只认**日期系列** `loom-<YYYYMMDD>-<n>`。
#
# 2026-11-30：原先是 `-l 'loom-*'`，它会把**管线自己的类标签**也捞进来 ——
# 每条管线现在会打 `loom-<类名>-v<N>`（比如 `loom-04-program-rebuild-v6`），
# 而那种标签常常就在 HEAD 上。结果 current 被指到 `releases/loom-04-program-rebuild-v6`，
# 两套命名空间撞在一起，发布序列断档。
# 过滤成「loom- 后面紧跟 8 位日期」，类标签不可能匹配。
TAG=$(git tag --points-at HEAD -l 'loom-*' | grep -E '^loom-[0-9]{8}-[0-9]+$' | sort -t- -k3 -n | tail -1)
NEW=0
if [ -z "$TAG" ]; then
  DAY=$(date -u +%Y%m%d)
  N=$(( $(git tag -l "loom-${DAY}-*" | wc -l) + 1 ))
  TAG=loom-${DAY}-${N}
  NEW=1
fi
VERS=$(for f in candidate-author candidate-reviewer implement-author implement-auditor; do head -1 "prompts/base/$f.md"; done \
       | grep -oE 'loom-[a-z0-9-]+-v[0-9]+' | tr '\n' ' ')
if [ "$NEW" = 1 ]; then
  git tag -a "${TAG}" -m "${MSG}

提示词：${VERS}"
fi
git push -q origin "${TAG}"
COMMIT=$(git rev-parse --short HEAD)
# 注意：变量后面紧跟全角标点时必须加花括号 —— set -u 下 bash 会把「（」当成变量名的一部分（实测报「未绑定的变量」）
echo "tag ${TAG}（${COMMIT}）已推送；提示词 ${VERS}"

# 发版前先看**当前部署树有没有被原地改过** —— 发布目录本该不可变。
# 2026-11-27 实测：loom-20261127-51 和 -55 的 core/tools/{check_delivery,run_arms}.py 在它们成为
# current 之后几分钟被改过（多了 38 行真·有用的检查）。后果有两面：
# 一是「闸门」跑的不是仓库里的代码，CI 管不到；二是我下一次发版会把它悄悄覆盖掉。
# 所以这里只报告、不阻断：把差异打出来，让人决定是收进仓库还是丢弃。
if [ -n "${LOOM_DEPLOY_DIR:-}" ]; then
  CUR=$($LOOM_REMOTE "readlink -f '$LOOM_DEPLOY_DIR/current' 2>/dev/null" || true)
  CURTAG=$(basename "${CUR:-}")
  case "$CURTAG" in
    loom-*)
      if git rev-parse -q --verify "$CURTAG" >/dev/null; then
        DRIFT=$(git archive --format=tar "$CURTAG" | $LOOM_REMOTE "cd '$CUR' && tar -df - 2>&1 | grep -vE 'Mod time|Uid|Gid|Mode' | head -8" || true)
        [ -n "$DRIFT" ] && { echo "!! 当前部署树 $CURTAG 被原地改过（发布目录本该不可变）："; echo "$DRIFT" | sed "s/^/   /"; echo "   —— 决定是收进仓库还是丢弃；这次发版会覆盖它。"; }
      fi
      ;;
  esac
fi

git archive --format=tar "$TAG" | gzip | $LOOM_REMOTE "set -e
R=$LOOM_DEPLOY_DIR/releases/$TAG
[ -e \$R ] && { echo \"\$R 已存在，不覆盖\"; exit 3; }
mkdir -p \$R && tar xzf - -C \$R
printf '%s %s %s\n' $TAG $COMMIT $(date -u +%FT%TZ) > \$R/VERSION
chmod +x \$R/core/tools/*.sh \$R/tools/*.sh 2>/dev/null || true
ln -sfn releases/$TAG $LOOM_DEPLOY_DIR/current.new && mv -T $LOOM_DEPLOY_DIR/current.new $LOOM_DEPLOY_DIR/current
echo \"current -> \$(readlink $LOOM_DEPLOY_DIR/current)\""
