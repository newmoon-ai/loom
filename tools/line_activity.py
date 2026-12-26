#!/usr/bin/env python3
"""line_activity.py [分钟]   每条在跑的线最近 N 分钟在做什么：步数、工具调用说明、失败、压缩、在跑的子 agent、最后一句话。只读。

从会话文件（带时间戳）里抽，回答「这几十条线都健康吗、轨迹质量怎么样」。
LOOM_CAMPAIGNS=<放各类战役根的目录> python3 tools/line_activity.py 10
"""
import glob
import json
import os
import re
import sys
import time
from datetime import datetime

ROOT = os.environ.get("LOOM_CAMPAIGNS") or sys.exit("要环境变量 LOOM_CAMPAIGNS（放各类战役根的目录）")
WIN = float(sys.argv[1]) if len(sys.argv) > 1 else 10
now = time.time()


def ts(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def brief(name, inp):
    if not isinstance(inp, dict):
        return name
    if inp.get("description"):
        return inp["description"][:70]
    for k in ("file_path", "path", "pattern", "url"):
        if inp.get(k):
            v = str(inp[k])
            return "%s %s" % (name, v.split("/")[-1][:55] if "/" in v else v[:55])
    if inp.get("command"):
        return "$ " + re.sub(r"\s+", " ", inp["command"])[:65]
    if inp.get("prompt"):
        return "子agent: " + re.sub(r"\s+", " ", inp["prompt"])[:60]
    return name


for L in sorted(glob.glob(ROOT + "/*/lines/*")):
    pid = open(L + "/.running").read().split(" ")[0] if os.path.exists(L + "/.running") else ""
    if not (pid.isdigit() and os.path.isdir("/proc/" + pid)):
        continue
    try:
        with open(L + "/STATE") as state:
            st = state.read().split()
    except FileNotFoundError:
        # 开线时 .running 可能先于 STATE 就绪。
        continue
    # 审计轮的 STATE 写的是 auditor，跑在复核方的会话里（.cc-reviewer）—— 只认 reviewer 会把 14 个审计轮误报成「没动」
    role = "reviewer" if ("reviewer" in st or "auditor" in st) else "author"
    sess = [f for f in glob.glob(L + "/.cc-%s/projects/*/*.jsonl" % role) if "/subagents/" not in f]
    if not sess:
        continue
    f = max(sess, key=os.path.getmtime)
    calls, errs, comps, last_text, steps = [], 0, 0, "", set()
    sub_active = len([s for s in glob.glob(L + "/.cc-%s/projects/*/*/subagents/*.jsonl" % role)
                      if now - os.path.getmtime(s) < WIN * 60])
    for ln in open(f, errors="replace"):
        try:
            o = json.loads(ln)
        except Exception:
            continue
        t = ts(o.get("timestamp", "")) if o.get("timestamp") else None
        if t is None or now - t > WIN * 60:
            continue
        if o.get("type") == "system" and "compact" in json.dumps(o)[:300].lower():
            comps += 1
        m = o.get("message") or {}
        if o.get("type") == "assistant":
            steps.add(m.get("id"))
            for c in m.get("content") or []:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "tool_use":
                    calls.append(brief(c.get("name"), c.get("input")))
                elif c.get("type") == "text" and (c.get("text") or "").strip():
                    last_text = re.sub(r"\s+", " ", c["text"])[-160:]
        if o.get("type") == "user":
            for c in m.get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("is_error"):
                    errs += 1
    idle = (now - os.path.getmtime(f)) / 60
    cat = os.path.relpath(L, ROOT).split("/")[0]
    stage = ("实现" if st[1].startswith("i") else "候选") + "第%s轮·%s" % (st[1][1:], "复核" if role == "reviewer" else "作者")
    print("### %s/%s  %s" % (cat.split("-")[0], os.path.basename(L), stage))
    print("    %d 分钟内：%d 步、%d 次工具调用、%d 次失败、压缩 %d 次、在跑的子 agent %d 个；最后写入 %.1f 分钟前"
          % (WIN, len(steps), len(calls), errs, comps, sub_active, idle))
    for c in calls[-7:]:
        print("      · " + c)
    if last_text:
        print("    最后说：" + last_text)
