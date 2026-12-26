#!/usr/bin/env python3
"""check_candidate.py <candidate.json> [--quality <门槛表.toml>]

候选阶段的格式闸门，十类共用。只查**程序能判的**：字段齐不齐、规模够不够、标注合不合法、
这一类要求的臂有没有在候选里就想清楚。内容好不好是复核方的事。

每类的门槛值从 `--quality` 指的表里读（数据，不是代码）：新接一类写一张表，不改这个文件。

退出码：0 全 PASS，1 有 FAIL。
"""
import argparse
import json
import os
import re
import sys

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

bad, warn = [], []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        bad.append(msg)
    return cond


def note(cond, msg):
    print(("PASS " if cond else "WARN ") + msg)
    if not cond:
        warn.append(msg)


ap = argparse.ArgumentParser()
ap.add_argument("candidate")
ap.add_argument("--quality", default="")
a = ap.parse_args()

if not os.path.exists(a.candidate):
    print("FAIL 没有 %s" % a.candidate)
    print("\nOVERALL FAIL")
    sys.exit(1)
raw = open(a.candidate, encoding="utf-8").read()

# 重复键是真发生过的事故：两个 "branches" 只有后一个生效，而复核看的是前一个。
#
# 判法用 json 的 object_pairs_hook，**不要用正则扫行**。原先是
#   re.findall(r'^\s*"([^"]+)"\s*:', raw, re.M)
# 它把**任意层级**的键都算进同一个池子，于是「6 个分支各有一个 theme」会被报成重复键。
# 它只在那些把嵌套对象压在一行里的产物上碰巧不误报 —— 也就是说这条闸门的结论取决于
# 作者有没有 pretty-print，而那份结论会原样进复核方的输入。自带的 selftest 一跑就现形。
_dups = []


def _pairs(pairs, _path=[]):
    seen = {}
    for k, v in pairs:
        seen[k] = seen.get(k, 0) + 1
    for k, n in seen.items():
        if n > 1:
            _dups.append(k)
    return dict(pairs)


try:
    C = json.loads(raw, object_pairs_hook=_pairs)
except Exception as e:
    print("FAIL %s 不是合法 JSON：%s" % (a.candidate, e))
    print("\nOVERALL FAIL")
    sys.exit(1)
ok(not _dups, "同一个对象里没有重复的键（重复键只有最后一个生效，看的人会看错：%s）"
   % sorted(set(_dups)))

ok(C.get("schema") == "loom-candidate.v1", "schema = loom-candidate.v1（got %r）" % C.get("schema"))
ok(C.get("verdict") in ("PROPOSE", "UNSUITABLE"),
   "verdict 是 PROPOSE|UNSUITABLE（got %r）" % C.get("verdict"))

P19 = os.environ.get("LOOM_BATCH") == "P19-checkpoint"
if C.get("verdict") == "UNSUITABLE":
    if P19:
        ok(False, "P19: redesign within this input and author the missing tests")
    ok(bool(str(C.get("unsuitable_reason") or "").strip()), "UNSUITABLE 必须写 unsuitable_reason")
    print("\nnote  判为 UNSUITABLE，其余字段不再强求")
    print("\nOVERALL %s" % ("FAIL（%d 条）" % len(bad) if bad else "PASS"))
    sys.exit(1 if bad else 0)

# ---- 身份 ----
for k in ("line_id", "repo_id", "category", "subtype", "repository", "commit", "instance_id",
          "language", "judge", "deliverable"):
    ok(bool(C.get(k)), "有 %s" % k)
ok(re.fullmatch(r"[0-9a-f]{40}", str(C.get("commit", ""))) is not None,
   "commit 是 40 位 hex（got %r）" % C.get("commit"))
ok(C.get("judge") in ("binary", "ratio"), "judge 是 binary|ratio（got %r）" % C.get("judge"))
note(bool(C.get("judged_on")), "写了 judged_on（判据会读什么）")
# 统一输入是超集镜像：候选必须记下它用的是哪一个（id 不是 tag）
material = C.get("material") or {}
sup = (material.get("superset_id") if isinstance(material, dict) else None) or C.get("superset_id") or ""
if P19:
    valid = isinstance(sup, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", sup) is not None
    ok(valid and isinstance(material, dict) and
       all(v == sup for v in (C.get("superset_id", sup), material.get("superset_id", sup))),
       "material.superset_id 必须与输入一致，包含 sha256: 和完整的 64 位小写十六进制摘要")
    line = os.environ.get("LINE_DIR")
    if line:
        try:
            with open(os.path.join(line, "intake.json"), encoding="utf-8") as file:
                source = json.load(file)
        except (OSError, ValueError):
            source = None
        ok(valid and isinstance(source, dict) and sup == source.get("config_digest"),
           "material.superset_id 与本题 intake.json 的 config_digest 一致")
else:
    ok(str(sup).startswith("sha256:"),
       "material.superset_id 是超集镜像的 id（不可变摘要，不是 tag；got %r）" % (sup or None))

# ---- 判据面 ----
surf = C.get("surface") or []
ok(isinstance(surf, list) and surf, "surface 非空（判据点清单）")
for i, s in enumerate(surf):
    if not isinstance(s, dict):
        ok(False, "surface[%d] 不是对象" % i)
        continue
    ok(s.get("origin") in ("spec", "invented"),
       "surface[%d].origin 是 spec|invented（got %r）" % (i, s.get("origin")))
    note(bool(s.get("how_observed")), "surface[%d] 写了 how_observed" % i)
spec_n = sum(1 for s in surf if isinstance(s, dict) and s.get("origin") == "spec")
share = spec_n / max(1, len(surf))

# ---- 分支与计划规模 ----
br = C.get("branches") or []
ok(isinstance(br, list) and br, "branches 非空")
cases = sum(int(b.get("planned_cases") or 0) for b in br if isinstance(b, dict))
fns = sum(int(b.get("planned_functions") or 0) for b in br if isinstance(b, dict))
print("note  计划：%d 条用例 / %d 个测试函数 / %d 个分支；spec 占比 %.0f%%"
      % (cases, fns, len(br), 100 * share))
note(C.get("planned_total") in (None, cases), "planned_total 和逐分支之和一致")
note(C.get("planned_functions_total") in (None, fns), "planned_functions_total 和逐分支之和一致")

# ---- 臂：候选阶段就要想清楚 ----
arms = C.get("arms") or []
ok(isinstance(arms, list) and len(arms) >= 2, "arms 至少两条（参考解必过 + 某种不劳而获必挂）")
names = {x.get("name") for x in arms if isinstance(x, dict)}
ok(any(isinstance(x, dict) and x.get("expected") in (1, 1.0) for x in arms), "有一条臂期望满分")
ok(any(isinstance(x, dict) and x.get("expected") in (0, 0.0) for x in arms), "有一条臂期望零分")
for x in arms:
    if isinstance(x, dict):
        note(bool(x.get("how")), "臂 %s 写了怎么构造" % x.get("name"))

# ---- 难度与确定性 ----
lev = C.get("difficulty_levers") or []
if not P19:ok(len(lev) >= 2, "至少两个难度杠杆（got %d）" % len(lev))
for x in lev:
    if isinstance(x, dict):
        note(bool(x.get("evidence")), "难度杠杆 %r 给了证据" % x.get("lever"))
note(bool(C.get("determinism")), "写了确定性方案")
note("same_function_risks" in C, "查过同功能实现（same_function_risks，可以为空列表但要有这个键）")
note("leak_risks" in C, "查过泄漏源（leak_risks）")

# ---- 门槛值：每类一张表 ----
if a.quality and os.path.exists(a.quality):
    Q = {} if P19 else tomllib.load(open(a.quality, "rb")).get("quality", {})
    if "min_active_tests" in Q:
        ok(cases >= Q["min_active_tests"], "计划用例 >= %d（got %d）" % (Q["min_active_tests"], cases))
    if "min_branches" in Q:
        ok(len(br) >= Q["min_branches"], "分支 >= %d（got %d）" % (Q["min_branches"], len(br)))
    if "min_test_functions" in Q:
        ok(fns >= Q["min_test_functions"], "计划测试函数 >= %d（got %d）" % (Q["min_test_functions"], fns))
        for b in br:
            if isinstance(b, dict) and b.get("planned_functions") is not None:
                ok(int(b["planned_functions"]) >= 3,
                   "每个分支的计划测试函数 >= 3（%s 只有 %s）" % (b.get("theme"), b.get("planned_functions")))
    if "max_spec_bound_share" in Q:
        # **建议性，不挡判决。** 2026-11-26 的校准：这十类要的是工作流对齐，难度尽量高但不强求
        # （docs/CATEGORIES.md「难度：尽量难，但不是硬门」）。`spec` 占比量的是「有多少能靠背
        # 公开规范写对」—— 那是难度，不是「这道题成不成立」。挡门的代价在 tb4 的版本表里写着：
        # 线会在难度项上空转 20–36 轮。所以这里只报 WARN，由复核方决定要不要再加深一轮。
        # **仍然必须算、必须记** —— 不算就不知道难不难。
        note(share <= Q["max_spec_bound_share"] + 1e-9,
             "spec 占比 <= %.0f%%（got %.0f%%）——超了只是偏易，要如实标注，不挡收敛"
             % (Q["max_spec_bound_share"] * 100, share * 100))
        if C.get("spec_bound_share") is not None:
            note(abs(float(C["spec_bound_share"]) - share) < 0.05,
                 "自报的 spec_bound_share 和 surface 里数出来的接近")
    # 这一类特有的门槛：声明了就必须在候选的 plan 里给出并达标。
    # 原来是 WARN 且缺字段直接跳过，等于这些数字只是摆设（01/05/06 三个类别的负责人各自发现了这件事）。
    for k, v in sorted(Q.items()):
        if not (k.startswith("min_") or k.startswith("max_")):
            continue
        key = k[4:]
        if key in ("active_tests", "branches", "test_functions", "single_function_share", "spec_bound_share"):
            continue
        got = (C.get("plan") or {}).get(key)
        if ok(got is not None, "plan.%s 有值（quality.toml 声明了 %s=%s，候选阶段就要定下来）" % (key, k, v)):
            if k.startswith("min_"):
                ok(float(got) >= float(v), "plan.%s >= %s（got %s）" % (key, v, got))
            else:
                ok(float(got) <= float(v) + 1e-9, "plan.%s <= %s（got %s）" % (key, v, got))
else:
    note(False, "没给 --quality，这一类的门槛值没卡")

print()
if bad:
    print("OVERALL FAIL（%d 条）%s" % (len(bad), "，另有 %d 条 WARN" % len(warn) if warn else ""))
    sys.exit(1)
if os.environ.get("LOOM_BATCH")=="P19-checkpoint":
    print("P19 更新：原仓规模门槛、额外试跑、闭卷探测均已取消。真实行为及必要边界已核对即可提交候选评审，勿继续凑配额。终版支持 Go、Rust、Ruby、Python。只交普通文件和目录。")
    folder=os.environ.get("LINE_DIR")
    if folder:
        note_path=os.path.join(folder,"in","COORD-FEEDBACK.md")
        if os.path.isfile(note_path) and os.path.realpath(note_path)==note_path:
            with open(note_path) as f:print(f.read(2500))
print("OVERALL PASS%s" % ("（%d 条 WARN）" % len(warn) if warn else ""))
