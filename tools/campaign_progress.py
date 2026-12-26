#!/usr/bin/env python3
"""campaign_progress.py   按类的进度快照：每条线在哪个阶段第几轮、谁在做、已跑多久、判决历史。只读。

LOOM_CAMPAIGNS=<放各类战役根的目录> python3 tools/campaign_progress.py
"""
import glob, os, re, sys, time, collections
ROOT = os.environ.get("LOOM_CAMPAIGNS") or sys.exit("要环境变量 LOOM_CAMPAIGNS（放各类战役根的目录）")
now = time.time()
NAME = {"01": "缺陷修复", "02": "功能开发", "03": "终端操作", "04": "程序重建", "05": "规格建库", "06": "重构", "07": "迁移",
        "08": "CI 质量门", "09": "测试工程", "10": "环境构建"}
tot = collections.Counter()
for C in sorted(glob.glob(ROOT + "/*")):
    c = os.path.basename(C)[:2]
    if c not in NAME:
        continue
    rows = []
    for L in sorted(glob.glob(C + "/lines/*")):
        st = open(L + "/STATE").read().split() if os.path.exists(L + "/STATE") else ["?"]
        vs = sorted((os.path.basename(p) for p in glob.glob(L + "/review/[di][0-9]*-*")
                     if re.search(r"-(CONVERGED|REVISE|ABANDON|READY)$", p)), key=lambda x: (x[0] == "i", int(re.search(r"\d+", x).group())))
        hist = " ".join(v.replace("REVISE", "R").replace("CONVERGED", "收敛").replace("ABANDON", "弃").replace("READY", "READY") for v in vs)
        smoke = L.endswith("-smoke")
        if os.path.exists(L + "/READY"):
            where = "READY"; tot["READY"] += 1
        elif any(v.endswith("ABANDON") for v in vs):
            where = "ABANDON"; tot["ABANDON"] += 1
        elif os.path.exists(L + "/STOP"):
            where = "停止"; tot["停线"] += 1
        else:
            r = st[1] if len(st) > 1 else "?"
            stage = "实现" if r.startswith("i") else "候选"
            who = {"author": "作者", "reviewer": "复核", "auditor": "审计"}.get(st[2] if len(st) > 2 else "", "")
            if stage == "实现" and who == "复核":
                who = "审计"
            age = ""
            m = re.search(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", " ".join(st))
            if m and st[0] == "RUNNING":
                age = "%.1fh" % ((now - time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))) / 3600)
            where = "%s第%s轮·%s %s" % (stage, r[1:], who, age)
            tot[("smoke·" if smoke else "主线·") + stage] += 1
        rows.append("    %-30s %-22s %s" % (os.path.basename(L) + (" ⚙" if smoke else ""), where, hist))
    print("%s %s" % (c, NAME[c]))
    print("\n".join(rows))
print("\n合计：", dict(tot))
