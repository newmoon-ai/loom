#!/bin/bash
# reopen.sh <line_id> <reason_file>   hand a READY line back to its author for one more implement round.
#
# Why this exists: the daemon skips any line whose `READY` marker is present (Loomd.step), and a round only
# starts from an input file the line has not consumed (D15). So reopening is exactly two moves: rename the marker
# and drop in/i<IROUND+1>.txt. Doing it by hand got the order wrong once and parked the line on
# "audited without a verdict marker" for 100 minutes.
#
# The input file IS the prompt for that round (run_agent.sh feeds it on stdin, with the role's INBOX prepended if
# one is queued), so it carries the reason plus the adapter's standing rules -- read from the same file
# compose_round.py reads, so a reopened round and a normal round cannot drift apart.
set -eu
. "$(dirname "$(readlink -f "$0")")/env.sh"
ID=$1
REASON=$(readlink -f "$2")
L=$P/lines/$ID
[ -d "$L" ] || { echo "no such line: $L"; exit 2; }
N=$(cat "$L/IROUND" 2>/dev/null || echo 0)
M=$((N + 1))
IN=$L/in/i$M.txt
# 输入已经在了 ⇒ 重开的「两个动作」里有一个别人做过了（通常是审计方拼好了下一轮）。
#
# 2026-11-30：这里原先整体 `exit 3` 拒绝执行。后果是**线被楔死**：
# 输入在、`READY` 标记也在，而 `loomd.step()` 见到 `READY`+`audited=READY` 就直接返回 None，
# 于是那份输入永远不会被跑；想重开又被这一行挡住。
# 实测两条线（09/prettier、10/torrent-file-editor，都是 READY 但交付挂在 score-channel）
# 就是这么停住的。
# 本文件开头写的是「reopening is exactly two moves: rename the marker and drop in/i<N+1>.txt」——
# 一个动作已经做了，就把**另一个**做完，而不是什么都不做。
if [ -e "$IN" ]; then
  echo "$IN 已存在（通常是审计方拼好了下一轮）—— 只做另一半：把 READY 标记挪开"
  if [ -f "$L/READY" ]; then
    mv "$L/READY" "$L/READY-reopened-$(date +%Y%m%d%H%M)"
    echo "reopened $ID: 复用已有的 $IN（i$M），READY 标记已挪开"
  else
    echo "$ID 没有 READY 标记，而输入已在 —— 这条线本来就该被派发，不需要重开"
  fi
  exit 0
fi

# 常设规则 = 共用的那份 + 本类的附加（和 compose_round.py 同一个口径；
# 只读共用的那份会让本类自己的闸门路径在重开的轮次里消失）
STANDING=$(cat "$ADAPTER/$("$LOOM_PY" "$CODE/tools/adapter.py" get prompts.standing)")
XRA=$("$LOOM_PY" "$CODE/tools/adapter.py" get prompts.standing_extra)
XRA=${XRA:-prompts/STANDING-EXTRA.md}
[ -f "$ADAPTER/$XRA" ] && STANDING="$STANDING

$(cat "$ADAPTER/$XRA")"

{
  echo "# 实现第 $M 轮 · $ID(协调方重开)"
  echo
  cat "$REASON"
  echo
  echo "$STANDING"
} > "$IN"

if [ -f "$L/READY" ]; then
  mv "$L/READY" "$L/READY-reopened-$(date +%Y%m%d%H%M)"
fi
loom_event "$ID REOPEN i$M $("$LOOM_PY" -IB -c 'import codecs,sys; print(codecs.getincrementaldecoder("utf-8")("replace").decode(sys.stdin.buffer.read(60)).replace("\n"," ").replace("\r"," "),end="")' < "$REASON")"
echo "reopened $ID: wrote $IN (i$M), READY marker renamed"
