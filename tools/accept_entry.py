#!/usr/bin/env python3
"""accept_entry.py <题包> [--line <类/线名>]

把一个题包里**已经写死的事实**抽成验收条目的骨架：题面要点、规模、臂的实测、难度记录、闸门版本。
留下 `预计解法` 和 `难点` 两处让协调方自己写 —— 那两项要判断，抽不出来。

为什么要这个：验收索引里每道题都要写「背景 / 题目 / 预计解法 / 难点 / 闸门与臂的结论」，
2026-11-26 那一批是手写的，十条线的 READY 一起下来就来不及；而且手写容易漏掉「难度是测过的还是没测的」
这种必须如实标注的区别（外部质检专门盯过这一点）。

只读，不改题包。
"""
import argparse
import json
import os
import re
import sys


def first_para(txt, n=3):
    """题面的前几段（跳过标题行与空行），每段压成一行。"""
    out, cur = [], []
    for ln in txt.splitlines():
        s = ln.strip()
        if s.startswith("#") or s.startswith("canary") or s.startswith("<!--"):
            continue   # canary 写在 HTML 注释里，不要进验收条目
        if not s:
            if cur:
                out.append(" ".join(cur))
                cur = []
            if len(out) >= n:
                break
            continue
        cur.append(s)
    if cur and len(out) < n:
        out.append(" ".join(cur))
    return out


def section(txt, pat, lines=6):
    """README 里某一节的前几行（标题用正则匹配）。"""
    ls = txt.splitlines()
    for i, ln in enumerate(ls):
        # 必须是**标题行**：只用 re.search 会命中正文里随便提到「难度」的句子
        # （实测 2026-11-27：bjoern 的难度一节抽出了 tests/ 目录说明）
        if ln.startswith("#") and re.search(pat, ln, re.I):
            body = []
            for s in ls[i + 1:]:
                if s.startswith("## "):
                    break
                if s.strip():
                    body.append(s.strip())
                if len(body) >= lines:
                    break
            return body
    return []


ap = argparse.ArgumentParser()
ap.add_argument("pkg")
ap.add_argument("--line", default="")
a = ap.parse_args()
P = os.path.abspath(a.pkg)
rd = lambda *p: open(os.path.join(P, *p), encoding="utf-8", errors="replace").read()

try:
    inst = rd("instruction.md")
except OSError:
    sys.exit("读不到 instruction.md：%s" % P)
readme = ""
try:
    readme = rd("README.md")
except OSError:
    pass
meta = {}
try:
    meta = json.load(open(os.path.join(P, "meta.json")))
except Exception:
    pass

title = next((l.lstrip("# ").strip() for l in inst.splitlines() if l.startswith("#")), os.path.basename(P))
name = a.line or os.path.basename(P)

# 臂：优先用 evidence/arms.json（跑臂器写的，带实测值），退回 EXPECTED.json（只有期望）
arms, det, refscan = {}, None, None
try:
    j = json.load(open(os.path.join(P, "evidence", "arms.json")))
    arms = {k: v.get("reward") for k, v in (j.get("arms") or {}).items()}
    det = j.get("determinism")
    refscan = (j.get("refscan") or {}).get("hits")
except Exception:
    try:
        arms = {k: ("期望 %s" % v) for k, v in json.load(open(os.path.join(P, "arms", "EXPECTED.json"))).items()}
    except Exception:
        pass

# judge 的类型写在 task.toml 的 [loom] 里，不在 meta.json
_judge = meta.get("judge")
if not _judge:
    try:
        _judge = re.search(r'^\s*judge\s*=\s*"([^"]+)"', rd("task.toml"), re.M).group(1)
    except Exception:
        _judge = "—"
meta.setdefault("judge", _judge)
g = lambda k, dv="—": meta.get(k, dv)
print("### %s · %s" % (name, title))
print()
print("- **背景与题目**（题面原话压缩）：")
for p in first_para(inst, 3):
    print("  - %s" % p[:300])
print("- **预计解法**：<协调方写：解题者大概要做哪几步>")
print("- **难点**：<协调方写：判据是怎么挡住不劳而获的 —— 从下面的臂里挑最能说明问题的一两条>")
es = g("env_skipped", [])
es = len(es) if isinstance(es, list) else es
print("- **规模**：计分 %s 项 · 判据 `%s` · 剔除 %s · 环境性跳过 %s" %
      (g("active_tests"), g("judge"), g("drop_share"), es))
if det:
    # 包内 evidence 的 determinism 可能少记一次：loom-20261127-11 之前的跑臂器不把第一次写进去。
    # 真实次数以**协调方闸门**那次的 `determinism N 次: [...]` 为准（gates/i<K>-arms.txt）。
    print("- **确定性**：包内证据记了 %d 次 = %s%s"
          % (len(det), det,
             "  ⚠️ 少于 3 次 —— 去 `gates/i<K>-arms.txt` 看闸门那次的真实次数（旧版跑臂器会漏记第一次）"
             if len(det) < 3 else ""))
if refscan is not None:
    print("- **参考实现扫描**：%s 处命中%s" % (refscan, "（0 = 判分期候选读不到判据自己的参考实现）" if refscan == 0 else " ⚠️"))
if arms:
    print("- **臂（%d 条）**：" % len(arms))
    for k, v in sorted(arms.items(), key=lambda kv: (kv[0] != "solution", kv[0])):
        print("  - `%s` = %s" % (k, v))
dif = section(readme, r"难度|Difficulty|认真读者|serious.reader", 4)
print("- **难度**：%s" % (" ".join(dif)[:400] if dif else "README 里没写 —— 必须补：已测量就给数字和材料哈希，没测就写「未测量」并说明原因"))
lim = section(readme, r"已知局限|known residual|known gap|limitation|残余|未收敛", 4)
if lim:
    print("- **已知局限**：%s" % " ".join(lim)[:300])
print("- **闸门版本**：<把 check_delivery 输出开头的「闸门版本」那一行贴进来；没有就是没按新版重跑过>")
