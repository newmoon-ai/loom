#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验收索引 v2。v1 有三处要修，第一处是真实的账目陷阱：

1. **同一个题包会同时出现在两个交付批次里**（ACCEPT-20261129 和 -20261130）——
   v1 按目录数数出「33 道」，而去重后的题目数更少。批次条目数 ≠ 题目数，两个都要报。
2. `meta.json` 的 `difficulty` 有时是一个大嵌套字典（里面是盲读者实测记录），
   不是一个标签 —— 直接打出来整张表没法读。取 `label`/`verdict`，并把证据留到详情页。
3. 读不到的字段写「(题包里没有)」，不写「?」—— 后者看着像「未知难度」，
   而事实是「这个题包没记难度」。
"""
import glob, json, os, re, sys

USAGE = (
    f"用法：LOOM_LANES=<车道根> {sys.argv[0]} [输出文件]\n"
    f"      {sys.argv[0]} <车道根> [输出文件]\n"
    "输出文件优先顺序：显式输出路径 > 非空 LOOM_INDEX > <车道根>/ACCEPTANCE-INDEX.md\n"
    "车道根优先使用非空 LOOM_LANES，其次使用位置参数。\n"
    "车道根下面应当是 <类>/delivery/<批次>/<题包>/"
)
arguments = sys.argv[1:]
LANES = os.environ.get("LOOM_LANES")
explicit_output = None
if len(arguments) >= 2:
    LANES = LANES or arguments[0]
    explicit_output = arguments[1]
elif arguments:
    if LANES:
        explicit_output = arguments[0]
    else:
        LANES = arguments[0]
if not LANES:
    raise SystemExit(USAGE)

OUT = explicit_output or os.environ.get("LOOM_INDEX") or os.path.join(LANES, "ACCEPTANCE-INDEX.md")
CLS = {"01-bugfix": "缺陷修复", "02-feature": "功能新增", "03-terminal": "终端操作",
       "04-program-rebuild": "程序重建", "05-spec-to-repo": "规格到实现",
       "06-refactor": "重构", "07-migration": "迁移", "08-ci-gates": "CI 闸门",
       "09-test-eng": "测试工程", "10-env-build": "环境构建"}
NONE = "(题包里没有)"


def diff_label(v):
    """难度可能是字符串、也可能是一大坨实测记录的字典。"""
    if v is None:
        return NONE, ""
    if isinstance(v, str):
        return (v[:26] + ("…" if len(v) > 26 else "")), (v if len(v) > 26 else "")
    if isinstance(v, dict):
        lab = v.get("label") or v.get("verdict") or v.get("class") or "(字典里没有 label)"
        return str(lab)[:26], json.dumps(v, ensure_ascii=False, indent=1)[:1800]
    return str(v)[:26], ""


def sect(txt, name, lim=900):
    m = re.search(r"^#{2,3}\s*%s[^\n]*\n(.*?)(?=\n#{1,3}\s|\Z)" % re.escape(name), txt, re.S | re.M)
    return re.sub(r"\n{3,}", "\n\n", m.group(1).strip())[:lim] if m else ""


def first_para(txt, lim=520):
    body = re.sub(r"^#[^\n]*\n+", "", txt.strip())
    for p in re.split(r"\n\s*\n", body):
        p = p.strip()
        if p and not p.startswith(("|", "-", "*", "#", ">")):
            return p[:lim]
    return body[:lim] or NONE


# 按题名去重，保留最新批次；同时记下它出现在哪些批次
seen, entries = {}, 0
for cls in sorted(CLS):
    for d in sorted(glob.glob(os.path.join(LANES, cls, "delivery", "*", "*"))):
        if not os.path.isdir(d):
            continue
        entries += 1
        name = os.path.basename(d)
        batch = os.path.basename(os.path.dirname(d))
        key = (cls, name)
        prev = seen.get(key)
        if prev is None or batch > prev["batch"]:
            seen[key] = {"dir": d, "batch": batch, "batches": sorted(
                set((prev or {}).get("batches", [])) | {batch})}
        else:
            prev["batches"] = sorted(set(prev["batches"]) | {batch})

rows, pages = [], []
for (cls, name), rec in sorted(seen.items()):
    d = rec["dir"]
    meta = {}
    try:
        meta = json.load(open(os.path.join(d, "meta.json")))
    except Exception:
        pass
    rd = ins = ""
    for fn, var in (("README.md", "rd"), ("instruction.md", "ins")):
        try:
            v = open(os.path.join(d, fn), encoding="utf-8", errors="replace").read()
        except Exception:
            v = ""
        if var == "rd":
            rd = v
        else:
            ins = v
    # 臂记录有**三种存法**，都要认 —— 2026-11-30 第一版只认前一种，
    # 于是 03/anytls 被报成「题包里没有臂记录」，而它其实有，
    # 只是记在 meta["arms"] 里、evidence/arms/ 是目录而没有 arms.json。
    # 索引说「题包里没有」必须是真的没有，否则它会把我自己的读法缺口当成题包的缺陷。
    av, an, abad = meta.get("arms_verdict"), None, []
    a = {}
    try:
        aj = json.load(open(os.path.join(d, "evidence", "arms.json")))
        a = aj.get("arms", {}) or {}
        av = av or aj.get("verdict")
    except Exception:
        pass
    if not a and isinstance(meta.get("arms"), dict):
        a = meta["arms"]
    if not a:
        try:
            a = json.load(open(os.path.join(d, "evidence", "arms", "arms.json"))).get("arms", {}) or {}
        except Exception:
            a = {}
    if a:
        an = len(a)
        exp = {}
        try:
            exp = json.load(open(os.path.join(d, "arms", "EXPECTED.json")))
        except Exception:
            pass
        for k, v in a.items():
            if isinstance(v, dict):
                got, want = v.get("score", v.get("reward")), v.get("expected", exp.get(k))
            else:
                got, want = v, exp.get(k)          # meta["arms"] 是 臂名 -> 分数
            if isinstance(v, dict) and v.get("ok") is False:
                abad.append(k)
            elif got is not None and isinstance(want, (int, float)) and got != want:
                abad.append(k)
        if av is None:
            av = "FAIL" if abad else "PASS"
    lab, evid = diff_label(meta.get("difficulty"))
    rows.append({"cls": cls, "name": name, "diff": lab,
                 "tests": meta.get("active_tests"), "branches": meta.get("branches"),
                 "distinct": meta.get("distinct_expected_outputs_global"),
                 "arms": "%s %s条%s" % (av or NONE, an if an is not None else "?",
                                        "，不过 " + ",".join(abad) if abad else ""),
                 "gate": meta.get("delivery_gate") or NONE,
                 "batches": rec["batches"]})
    pages.append((cls, name, rec, meta, rd, ins, lab, evid))

with open(OUT, "w", encoding="utf-8") as fh:
    fh.write("# Loom 验收索引\n\n")
    fh.write("**%d 道题，覆盖 %d / 10 类**（交付目录里共 %d 条批次记录 —— "
             "同一道题会同时躺在两个批次里，所以条目数比题数多，别把它当产量）。\n\n"
             % (len(rows), len({r["cls"] for r in rows}), entries))
    fh.write("所有字段都来自题包自己的 `meta.json` / `README.md` / `evidence/arms.json`。"
             "读不到就写「%s」—— 那是「这个题包没记」，不是「未知」。\n\n" % NONE)
    cnt = {}
    for r in rows:
        cnt[r["cls"]] = cnt.get(r["cls"], 0) + 1
    fh.write("| 类 | 题数 |\n|---|---|\n")
    for c in sorted(CLS):
        fh.write("| %s `%s` | %d |\n" % (CLS[c], c, cnt.get(c, 0)))
    fh.write("\n## 总表\n\n| # | 类 | 题 | 难度 | 有效用例 | 分支 | 不同期望输出 | 臂 | 交付门 |\n")
    fh.write("|---|---|---|---|---|---|---|---|---|\n")
    for i, r in enumerate(rows, 1):
        fh.write("| %d | %s | `%s` | %s | %s | %s | %s | %s | %s |\n"
                 % (i, CLS[r["cls"]], r["name"][:46], r["diff"],
                    r["tests"] or "-", r["branches"] or "-", r["distinct"] or "-",
                    r["arms"], r["gate"]))
    fh.write("\n---\n\n")
    for i, (cls, name, rec, meta, rd, ins, lab, evid) in enumerate(pages, 1):
        fh.write("## %d. %s · `%s`\n\n" % (i, CLS[cls], name))
        fh.write("| 项 | 值 |\n|---|---|\n| 难度 | %s |\n" % lab)
        for k, l in (("commit", "上游 commit"), ("active_tests", "有效用例"),
                     ("branches", "分支"), ("test_functions", "测试函数"),
                     ("drop_share", "最大单函数占比"),
                     ("distinct_expected_outputs_global", "不同期望输出"),
                     ("determinism_runs", "确定性复跑"), ("determinism_rewards", "复跑分数"),
                     ("arms_verdict", "臂判"), ("delivery_gate", "交付门")):
            if meta.get(k) is not None:
                fh.write("| %s | `%s` |\n" % (l, json.dumps(meta[k], ensure_ascii=False)[:90].strip('"')))
        fh.write("| 所在批次 | %s |\n\n" % ", ".join("`%s`" % b for b in rec["batches"]))
        fh.write("**题目**（`instruction.md` 开头）\n\n> %s\n\n" % first_para(ins).replace("\n", "\n> "))
        for nm, l in (("区分度说明", "难点 / 区分度"), ("认真读者", "难度实测"),
                      ("判据与隔离", "判据与隔离"), ("臂", "臂（存在性证明）"),
                      ("规模与三个数字", "规模")):
            s = sect(rd, nm)
            if s:
                fh.write("**%s**\n\n%s\n\n" % (l, s))
        if evid:
            fh.write("**难度字段原文**（题包记的是一整份实测记录，不是一个标签）\n\n```json\n%s\n```\n\n" % evid)
        fh.write("目录 `loom/%s/delivery/%s/%s`\n\n---\n\n" % (cls, rec["batch"], name))

print("写了 %s（%d 字节）" % (OUT, os.path.getsize(OUT)))
print("题数 %d，批次条目 %d，覆盖 %d 类" % (len(rows), entries, len({r["cls"] for r in rows})))
print()
print("%-10s %-44s %-22s %6s %5s %s" % ("类", "题", "难度", "用例", "分支", "臂"))
print("-" * 118)
for r in rows:
    print("%-10s %-44s %-22s %6s %5s %s" % (CLS[r["cls"]], r["name"][:44], r["diff"],
                                            r["tests"] or "-", r["branches"] or "-", r["arms"][:30]))
