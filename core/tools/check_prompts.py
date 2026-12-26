#!/usr/bin/env python3
"""check_prompts.py: the version in each prompt's own first line must match the table in docs/PROMPTS.md,
and every version in the table must have a git tag. Two edit passes once bumped the table without the file
headers, so the repo said v3 while the agents were still being handed v1.
"""
import os
import re
import subprocess
import sys

# the prompts and their version table are the adapter's; this check is the engine's
B = os.environ.get("LOOM_ADAPTER") or sys.exit("LOOM_ADAPTER is not set")
TABLE = os.path.join(B, "docs", "PROMPTS.md")
FILES = {"s1-prompt": "prompts/candidate/AUTHOR.md", "s1-review": "prompts/candidate/REVIEWER.md",
         "s2-prompt": "prompts/implement/AUTHOR.md", "s2-audit": "prompts/implement/AUDITOR.md",
         "superdoc": "docs/SUPERDOC.md"}
tbl = {}
for line in open(TABLE, encoding="utf-8"):
    m = re.search(r"`(s1-prompt|s1-review|s2-prompt|s2-audit)-vN`\s*\|\s*v(\d+)", line)
    if m:
        tbl[m.group(1)] = int(m.group(2))
head = {}
for k, rel in FILES.items():
    first = open(os.path.join(B, rel), encoding="utf-8").readline() + open(os.path.join(B, rel), encoding="utf-8").read(400)
    m = re.search(re.escape(k) + r"-v(\d+)", first) or re.search(r"版本 " + re.escape(k) + r"-v(\d+)", first)
    head[k] = int(m.group(1)) if m else None
tags = set(subprocess.run(["git", "-C", B, "tag"], capture_output=True, text=True).stdout.split())
bad = []
for k in FILES:
    h = head.get(k)
    if h is None:
        bad.append("%s: 文件第一行没有版本号 (%s)" % (k, FILES[k]))
        continue
    if k in tbl and tbl[k] != h:
        bad.append("%s: 文件写 v%d,PROMPTS.md 表写 v%d" % (k, h, tbl[k]))
    if "%s-v%d" % (k, h) not in tags:
        bad.append("%s-v%d 没有 git tag" % (k, h))
for k, v in sorted(head.items()):
    print("  %-10s 文件 v%s  表 v%s  tag %s" % (k, v, tbl.get(k, "-"),
          "有" if "%s-v%s" % (k, v) in tags else "缺"))
if bad:
    print("\n不一致:")
    for b in bad:
        print("  FAIL " + b)
    sys.exit(1)
print("\nOVERALL PASS 版本一致")
