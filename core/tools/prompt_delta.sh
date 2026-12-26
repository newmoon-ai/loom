#!/bin/bash
# prompt_delta.sh <线目录> <角色> <提示词文件...>
#
# 提示词**内容变了就重发**，没变就什么都不输出。
#
# 为什么需要它：四个角色原先都是「只在第一轮发一次」——
#   候选作者：开线时写进 in/d1.txt，一次；
#   复核方：`if [ ! -s session.reviewer ]`；
#   审计方：`if [ ! -e .audit-brief-sent ]`；
#   实现作者：每轮拿 STANDING（compose_round 加的），但**从不拿本类的 JUDGING**。
# 于是 2026-11-28 把判据契约与常设规则内联进提示词之后，**它们只到达全新开的线** ——
# 103 条已存在的线一条都读不到（实测：一个 70 版启动的审计轮，输入里三样都是 0 处）。
# 一轮轮沉淀的东西到不了正在跑的线，等于没沉淀。
#
# 口径：**一轮之内规则不变**（版本在轮启动时钉死，这条不动）；
# 变的是「新一轮开始时，如果提示词和上次发给这个角色的不一样，就把新版重发一遍」。
# 重发时带一行说明，让 agent 知道这是更新而不是重复。
set -u
L=$1; ROLE=$2; shift 2
[ $# -gt 0 ] || exit 0

SUMF=$L/.prompt-$ROLE.sha
NEW=$(cat "$@" 2>/dev/null | sha256sum | cut -d' ' -f1)
OLD=$(cat "$SUMF" 2>/dev/null || true)
[ "$NEW" = "$OLD" ] && exit 0

if [ -n "$OLD" ]; then
  echo "# ⚠ 提示词更新了（$ROLE）"
  echo
  echo "下面这份是**最新版**，取代你之前收到的那份。改动通常来自对抗审计的实测结论 ——"
  echo "特别注意「这一类的判据契约」和「常设规则」两节，它们每一条都有实测来处。"
  echo
  echo "---"
  echo
fi
cat "$@"
echo
echo "---"
echo
mkdir -p "$(dirname "$SUMF")"
printf '%s\n' "$NEW" > "$SUMF"
