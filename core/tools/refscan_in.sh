#!/bin/bash
# 在判据容器里跑（root）：判分期候选代码能读到的文件里，有没有和 /tests 里任一文件内容相同的。
#
# 来处：2026-11-27 外部质检在 03/tobert__pcstat 上发现 tests/engine.py 把 /tests/oracle.py 拷到候选可读的
# /run/work/pub/oracle.py（0644、父目录 0755），于是一个「转调 oracle」的几行脚本能吃下 g3 的 97 条判据；
# ProgramBench 那次参考解留在 /opt/*-reference、exec wrapper 拿到 108/108 是同一个机制。
# 静态文本检查看不出这个 —— 必须在容器里比内容。先比大小（便宜），只对撞上大小的算哈希。
set -u
WS=${WS:-/workspace}
SZ=/run/.refsizes; CAND=/run/.cands; HASH=/run/.refhash; HITS=/run/.refhits; REF=/run/.reffiles
# 参考集**不是** /tests 全部文件：`/tests/tests/` 下是**本来就公开**的上游测试套件，工作区里当然有同样的内容
# （实测 2026-11-27 首次上线即误报：01/jinzhu__copier 的 9 个上游 *_test.go 被当成泄漏）。
# 真正要找的是「判据自己的东西被拷到候选读得到的地方」：顶层的判据脚本（oracle.py / judge.py / engine.py /
# score.py / count.py / test.sh）、frozen 表，以及 hidden/ 下的全部。
{ find /tests -maxdepth 1 -type f 2>/dev/null
  find /tests/hidden -type f 2>/dev/null; } | sort -u > "$REF"
[ -s "$REF" ] || { printf '{"hits": 0, "paths": [], "note": "参考集为空（/tests 顶层与 hidden 下都没有文件）"}\n'; exit 0; }
xargs -r stat -c '%s' < "$REF" 2>/dev/null | sort -u > "$SZ"
: > "$CAND"; : > "$HITS"
while read -r sz; do
  [ "${sz:-0}" -gt 64 ] 2>/dev/null || continue     # 太小的文件撞大小没有意义（空文件、一行标记）
  # 工作区是候选自己的树（公开），命中那里不算判据泄漏 —— 而且候选自己也可以往那儿拷东西。
  setpriv --reuid=nobody --regid=nogroup --clear-groups \
    find / -xdev -type f -size "${sz}c" -readable \
      -not -path '/tests/*' -not -path '/proc/*' -not -path '/sys/*' -not -path "$WS/*" 2>/dev/null
done < "$SZ" | sort -u > "$CAND"
# 工作区里**本来就公开**的内容会出现在第二个可读路径上，那不是泄漏：
#   · 01/jinzhu__copier：上游 *_test.go 同时在 /workspace 和 /tests/tests 下（第一次误报）；
#   · 10/tamasfe__aide-smoke：判据把仓库源码拷到 /run/suite-ws 以 nobody 跑套件，83 处命中全是仓库自己的文件。
# 所以不能只按**路径**排除工作区，要按**内容**排除：凡哈希在工作区里也能找到的，一律不算命中。
# pcstat 那个真实案例不受影响 —— 判据的 oracle.py 内容并不在工作区里。
WSH=/run/.wshash
if [ -s "$CAND" ]; then
  xargs -r sha256sum < "$REF" 2>/dev/null | cut -d' ' -f1 | sort -u > "$HASH"
  : > "$WSH"
  while read -r sz; do
    [ "${sz:-0}" -gt 64 ] 2>/dev/null || continue
    find "$WS" -xdev -type f -size "${sz}c" 2>/dev/null
  done < "$SZ" | sort -u | xargs -r sha256sum 2>/dev/null | cut -d' ' -f1 | sort -u > "$WSH"
  while read -r f; do
    h=$(sha256sum "$f" 2>/dev/null | cut -d' ' -f1)
    [ -n "$h" ] || continue
    grep -qxF "$h" "$HASH" 2>/dev/null || continue
    grep -qxF "$h" "$WSH" 2>/dev/null && continue      # 工作区里也有这份内容 → 公开材料，不算泄漏
    printf '%s\n' "$f" >> "$HITS"
  done < "$CAND"
fi
# 顺手把「隐藏数据对 nobody 到底可不可读」**实测**一遍。
# 为什么要在这里测：`/tests` 的真实权限由 `tests/Dockerfile` 的 COPY 和构建期的 chmod 共同决定，
# 而闸门只能读脚本文本 —— 实测 2026-11-27（07/makew0rld__amfora 审计）：闸门的
# 「/tests 不对候选开放读权限」打了 PASS，而构建后的判据镜像里 /tests 755、/tests/hidden 755、
# expected.json 644，`setpriv --reuid=nobody` 能直接读出 5460 字节的期望值。文字启发式查不出这个，必须在容器里试。
HR=/run/.hidden_readable
: > "$HR"
for d in /tests/hidden /tests; do
  [ -d "$d" ] || continue
  for f in $(find "$d" -maxdepth 2 -type f \
              \( -name 'expect*' -o -name 'cases*' -o -name 'frozen*' -o -name 'labels*' -o -name '*.tsv' \) \
              2>/dev/null | head -20); do
    setpriv --reuid=nobody --regid=nogroup --clear-groups head -c 1 "$f" >/dev/null 2>&1 && printf '%s\n' "$f" >> "$HR"
  done
done
# 目录本身能不能列出来也算（能列目录就能从文件名读出用例身份）
setpriv --reuid=nobody --regid=nogroup --clear-groups ls /tests/hidden >/dev/null 2>&1 && printf '%s\n' "/tests/hidden (可列目录)" >> "$HR"
hn=$(wc -l < "$HR" 2>/dev/null | tr -d ' ')

n=$(wc -l < "$HITS" 2>/dev/null | tr -d ' ')
printf '{"hits": %s, "paths": [' "${n:-0}"
sed 's/.*/"&"/' "$HITS" 2>/dev/null | paste -sd, -
printf '], "hidden_readable_n": %s, "hidden_readable": [' "${hn:-0}"
sed 's/.*/"&"/' "$HR" 2>/dev/null | paste -sd, -
printf ']}\n'
