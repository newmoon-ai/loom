#!/usr/bin/env python3
"""peek.py [line_id ...] [-n N]: what the latest round of each line is doing -- turns, tool calls, last N commands."""
import glob
import json
import os
import sys

P = os.environ["P"]
args = [a for a in sys.argv[1:] if not a.startswith("-")]
n = int(sys.argv[sys.argv.index("-n") + 1]) if "-n" in sys.argv else 4
lines = [os.path.join(P, "lines", x) for x in args if x != str(n)] or sorted(glob.glob(os.path.join(P, "lines", "*")))
for L in lines:
    rs = sorted(glob.glob(os.path.join(L, "rounds", "*-r*.jsonl")), key=os.path.getmtime)
    if not rs:
        continue
    f = rs[-1]
    turns_without_id = tools = 0
    response_ids = set()
    last, text, result = [], "", None
    for ln in open(f, errors="replace"):
        try:
            e = json.loads(ln)
        except Exception:
            continue
        if e.get("type") == "assistant":
            message = e.get("message", {})
            response_id = message.get("id")
            if isinstance(response_id, str) and response_id:
                response_ids.add(response_id)
            else:
                turns_without_id += 1
            for c in message.get("content", []):
                if c.get("type") == "tool_use":
                    tools += 1
                    inp = c.get("input", {})
                    last.append("%s: %s" % (c.get("name"), (inp.get("command") or inp.get("file_path") or json.dumps(inp))[:160].replace("\n", " ")))
                elif c.get("type") == "text" and c.get("text", "").strip():
                    text = c["text"].strip().replace("\n", " ")[:240]
        elif e.get("type") == "result":
            result = "%s turns=%s" % (e.get("subtype"), e.get("num_turns"))
    turns = len(response_ids) + turns_without_id
    age = int(os.path.getmtime(f) and (__import__("time").time() - os.path.getmtime(f)))
    print("== %s  %s  assistant=%d tools=%d  last-write %ds ago  %s" % (os.path.basename(L), os.path.basename(f), turns, tools, age, result or "running"))
    for x in last[-n:]:
        print("   ", x)
    if text:
        print("    text:", text)
