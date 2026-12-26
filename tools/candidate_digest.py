#!/usr/bin/env python3
"""candidate_digest.py --root <战役根的父目录> [--out CANDIDATES.md]

把一批候选产物整理成**可以横向比**的摘要：每条线考什么、规模多大、难度量到了什么、
复核方怎么判的。给人看质量和难度用。

为什么要单独一份：候选阶段的产物是 `candidate.json`（几十个字段）+ `CANDIDATE.md`（几千字）+
`review/dN-findings.md`（几千字）× 几十条线。要回答「这批题质量难度大概怎么样」，
得把每条线压成一行可比的数字，再把复核方自己的判断原文附上。

它**不重跑任何东西**，也**不替复核方下结论**：难度那几栏是作者量到、复核方核过的数字，
照抄；判决一栏是复核方的原话。
"""
import argparse
import glob
import json
import os
import re
import sys
import time

VERDICTS = ("CONVERGED", "REVISE", "ABANDON")


def rd(p, limit=None):
    try:
        s = open(p, encoding="utf-8", errors="replace").read()
    except OSError:
        return ""
    return s if limit is None else s[:limit]


def num(x, default=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def pick(d, *names):
    for n in names:
        if isinstance(d, dict) and d.get(n) is not None:
            return d[n]
    return None


def probe_hits(line, cand):
    """闭卷探针与「认真读者」基线的结论。

    它们是散文，不是字段 —— 作者把原文放在 `probe_dir` 下。所以这里只做两件事：
    指出文件在哪、并从文件里把带结论的那几行抓出来。**不做语义判断**：
    「命中了几个核心点」这种结论要人读原文，程序抓关键词只会给人一个假的确定感。
    """
    out = {"probe_files": [], "closed_book": "", "baseline": ""}
    pd = cand.get("probe_dir") or "out/probes"
    for base in (os.path.join(line, "work", pd), os.path.join(line, "snap")):
        for p in sorted(glob.glob(os.path.join(base, "**", "*"), recursive=True)):
            b = os.path.basename(p).lower()
            if not os.path.isfile(p):
                continue
            if "closed" in b or "closed-book" in b or "闭卷" in b or "probe" in b:
                out["probe_files"].append(os.path.relpath(p, line))
            if "serious" in b or "reader" in b or "baseline" in b or "static-only" in b:
                out["probe_files"].append(os.path.relpath(p, line))
    # 作者通常把结论也写进 difficulty_levers 的 evidence 或 candidate_notes
    blob = json.dumps(cand.get("difficulty_levers") or [], ensure_ascii=False) + \
        str(cand.get("candidate_notes") or "") + str(cand.get("difficulty") or "")
    for key, pat in (("closed_book", r"[^。；\n]{0,70}(闭卷|closed[- ]?book)[^。；\n]{0,90}"),
                     ("baseline", r"[^。；\n]{0,70}(认真读者|fresh 基线|盲写|baseline)[^。；\n]{0,90}")):
        m = re.search(pat, blob)
        if m:
            out[key] = re.sub(r"\s+", " ", m.group(0))[:160]
    return out


def line_rows(root):
    rows = []
    for cat in sorted(os.listdir(root)):
        ld = os.path.join(root, cat, "lines")
        if not os.path.isdir(ld):
            continue
        for line in sorted(glob.glob(os.path.join(ld, "*"))):
            if not os.path.isdir(line):
                continue
            snaps = {}
            for snap in glob.glob(os.path.join(line, "snap", "d*", "candidate.json")):
                match = re.fullmatch(r"d(\d+)", os.path.basename(os.path.dirname(snap)))
                if match:
                    snaps[match.group(1)] = snap
            if snaps:
                rnd = max(snaps, key=int)
                p = snaps[rnd]
            else:
                p = os.path.join(line, "work", "out", "candidate.json")
                if not os.path.exists(p):
                    continue
                rnd = rd(os.path.join(line, "ROUND")).strip() or "?"
            try:
                c = json.load(open(p, encoding="utf-8", errors="replace"))
            except Exception as e:
                rows.append({"cat": cat, "line": os.path.basename(line),
                             "error": "candidate.json 读不出来：%s" % e})
                continue

            br = c.get("branches") or []
            cases = num(c.get("planned_total")) or sum(
                num(b.get("planned_cases"), 0) for b in br if isinstance(b, dict))
            fns = num(c.get("planned_functions_total")) or sum(
                num(b.get("planned_functions"), 0) for b in br if isinstance(b, dict))
            per = [num(b.get("planned_cases"), 0) for b in br if isinstance(b, dict)]
            top = (max(per) / cases) if per and cases else None

            surf = c.get("surface") or []
            spec_n = sum(1 for s in surf if isinstance(s, dict) and s.get("origin") == "spec")
            spec = num(c.get("spec_bound_share"))
            if spec is None and surf:
                spec = spec_n / len(surf)

            arms = c.get("arms") or []
            v = ""
            review_dir = os.path.join(line, "review")
            for name in sorted(os.listdir(review_dir) if os.path.isdir(review_dir) else []):
                m = re.fullmatch(r"d(\d+)-(%s)" % "|".join(VERDICTS), name)
                if m and (not snaps or m.group(1) == rnd):
                    v = "d%s=%s" % (m.group(1), m.group(2))
            f = os.path.join(review_dir, "d%s-findings.md" % rnd)
            summary = ""
            mf = ""
            if os.path.exists(f):
                t = rd(f, 20000)
                ms = re.search(r"SUMMARY[:：]\s*(.+?)(?:\n\n|\nMUST-FIX|\n##)", t, re.S)
                if ms:
                    summary = re.sub(r"\s+", " ", ms.group(1))[:600]
                mm = re.findall(r"^\s*(?:MF|EC|E)\s*-?\s*\d+|^###\s*(?:MF|EC|E)\s*\d+", t, re.M)
                mf = str(len(set(mm))) if mm else ("0" if "MUST-FIX: 无" in t or "MUST-FIX: 0" in t else "")

            gates = []
            for g in sorted(glob.glob(os.path.join(line, "gates", "d%s-*.txt" % rnd))):
                last = [x for x in rd(g).splitlines() if x.startswith("OVERALL")]
                gates.append("%s=%s" % (os.path.basename(g).split("-", 1)[1][:-4],
                                        (last[-1].split()[1] if last else "?")))

            rows.append({
                "cat": cat, "line": os.path.basename(line), "round": rnd,
                "verdict": c.get("verdict"), "review": v,
                "repo": c.get("repo_id") or c.get("repository", ""),
                "commit": str(c.get("commit") or "")[:7],
                "subtype": c.get("subtype"), "judge": c.get("judge"),
                "deliverable": c.get("deliverable"),
                "judged_on": re.sub(r"\s+", " ", str(c.get("judged_on") or ""))[:200],
                "cases": int(cases) if cases else None,
                "fns": int(fns) if fns else None,
                "branches": len(br) or None,
                "top_share": round(top, 3) if top else None,
                "spec": round(spec, 3) if spec is not None else None,
                "levers": len(c.get("difficulty_levers") or []) or None,
                "arms": ",".join(str(a.get("name")) for a in arms if isinstance(a, dict)),
                "leaks": len(c.get("leak_risks") or []),
                "sfr": len(c.get("same_function_risks") or []),
                "unsuitable": re.sub(r"\s+", " ", str(c.get("unsuitable_reason") or ""))[:300],
                "summary": summary, "mustfix": mf, "gates": ", ".join(gates),
                "probes": probe_hits(line, c),
                "path": os.path.relpath(p, root),
            })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    root = os.path.abspath(a.root)
    rows = line_rows(root)
    good = [r for r in rows if not r.get("error")]
    prop = [r for r in good if r.get("verdict") == "PROPOSE"]

    md = ["# 候选批次摘要 · %s" % time.strftime("%F %T"), "",
          "一条线一行。数字是**作者量到、复核方核过**的；判决一栏是复核方的原话。",
          "这份不重跑任何东西，也不替复核方下结论。", "",
          "共 %d 份候选产物：PROPOSE %d / UNSUITABLE %d。"
          % (len(good), len(prop), len(good) - len(prop)), "",
          "## 一览", "",
          "| 类 | 线 | 轮 | 候选 | 复核 | 子类 | 判定 | 计划用例 | 函数 | 分支 | 最大分支占比 | spec 占比 | 杠杆 | 泄漏源 | 协调方闸门 |",
          "|---|---|---:|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|"]
    for r in sorted(good, key=lambda x: (x["cat"], x["line"])):
        md.append("| %s | `%s` | d%s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            r["cat"].split("-")[0], r["line"], r["round"], r["verdict"] or "?",
            r["review"] or "在跑", r["subtype"] or "—", r["judge"] or "—",
            r["cases"] or "—", r["fns"] or "—", r["branches"] or "—",
            r["top_share"] or "—", r["spec"] if r["spec"] is not None else "—",
            r["levers"] or "—", r["leaks"], r["gates"] or "—"))

    md += ["", "## 怎么读这张表", "",
           "- **计划用例 / 函数 / 分支**：规模。门槛在各类 `quality.toml` 里，它卡的是"
           "「这次测量有没有意义」，不是难度。",
           "- **最大分支占比**：分数有没有压在一处。越小越好，共用上限是单函数 20%。",
           "- **spec 占比**：有多少判据点是「背公开规范就能写对」的。**这是难度指标，不挡判决** ——"
           "超了要如实标注（`docs/CATEGORIES.md`「难度：尽量难，但不是硬门」）。",
           "- **杠杆**：作者声明了几个难度杠杆。每个都该有可执行证据，复核方会重跑 1–2 个。",
           "- **协调方闸门**：协调方自己重跑的结果，**不是**作者自报的。",
           "- **闭卷探针与「认真读者」基线**：结论是散文，在下面每条线的明细里给出文件路径和原话；"
           "「命中了几个核心点」这种判断要人读原文 —— 程序抓关键词只会给一个假的确定感。", ""]

    md += ["## 逐条明细", ""]
    for r in sorted(good, key=lambda x: (x["cat"], x["line"])):
        md += ["### %s / `%s`（d%s，%s）" % (r["cat"], r["line"], r["round"], r["verdict"]), "",
               "- 原料：`%s` @ `%s`；子类 `%s`；判定 `%s`；交回来的东西：%s"
               % (r["repo"], r["commit"], r["subtype"], r["judge"], r["deliverable"]),
               "- 判据读什么：%s" % (r["judged_on"] or "（没写）"),
               "- 规模：%s 条用例 / %s 个测试函数 / %s 个分支；最大分支占比 %s；spec 占比 %s"
               % (r["cases"], r["fns"], r["branches"], r["top_share"], r["spec"]),
               "- 臂：%s" % (r["arms"] or "（没写）"),
               "- 泄漏源 %d 条、同功能实现风险 %d 条" % (r["leaks"], r["sfr"]),
               "- 协调方闸门：%s" % (r["gates"] or "（这一轮没有闸门产物）"), ""]
        if r["unsuitable"]:
            md += ["**作者判 UNSUITABLE**：%s" % r["unsuitable"], ""]
        if r["probes"]["closed_book"]:
            md += ["- 闭卷（作者原话摘录）：%s" % r["probes"]["closed_book"]]
        if r["probes"]["baseline"]:
            md += ["- 基线（作者原话摘录）：%s" % r["probes"]["baseline"]]
        if r["probes"]["probe_files"]:
            md += ["- 探针/基线原文：%s" % ", ".join("`%s`" % x for x in r["probes"]["probe_files"][:6])]
        if r["summary"]:
            md += ["", "**复核方 SUMMARY（原话）**：%s" % r["summary"]]
        if r["mustfix"]:
            md += ["", "MUST-FIX 条数：%s" % r["mustfix"]]
        md += ["", "候选产物：`%s`" % r["path"], ""]

    bad = [r for r in rows if r.get("error")]
    if bad:
        md += ["## 读不出来的", ""] + ["- `%s/%s`：%s" % (r["cat"], r["line"], r["error"]) for r in bad]

    out = a.out or os.path.join(root, "CANDIDATES.md")
    open(out, "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md[:9 + len(good)]))
    print("\n写了 %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
