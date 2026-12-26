#!/bin/bash
# msg_line.sh <line_id|all> <author|reviewer> <message_file>   append a coordinator message to the role's inbox;
# it is prepended to that role's next round (run_agent.sh) and then kept as INBOX-<role>-delivered-rN.md.
set -eu
. "$(dirname "$(readlink -f "$0")")/env.sh"
WHO=$1; ROLE=$2; MSG=$(readlink -f "$3")
if [ "$WHO" = all ]; then LINES=$(ls "$P/lines"); else LINES=$WHO; fi
for id in $LINES; do
  [ -d "$P/lines/$id/in" ] || continue
  { [ -s "$P/lines/$id/in/INBOX-$ROLE.md" ] && echo; cat "$MSG"; } >> "$P/lines/$id/in/INBOX-$ROLE.md"
  echo "queued for $id/$ROLE"
done
loom_event "MSG $WHO $ROLE $("$LOOM_PY" -IB -c 'import codecs,sys; print(codecs.getincrementaldecoder("utf-8")("replace").decode(sys.stdin.buffer.read(80)).replace("\n"," ").replace("\r"," "),end="")' < "$MSG")"
