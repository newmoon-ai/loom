#!/usr/bin/env python3
"""Two checks, both of which exist because three pipelines forked instead of sharing:

  1. the adapter is complete: every file ADAPTER.toml points at exists, every slot the engine will ask for is
     filled, and the five parts of the paper's §3.5 are all accounted for;
  2. the engine stays clean: core/ must not name a task format, a gate, an arm or a host. Anything it needs about
     a category has to arrive through ADAPTER.toml. The grep list below is the enforcement.

Exit 0 for help or all PASS, 1 for any FAIL, 2 for missing adapter directory.
"""
import os
import re
import subprocess
import sys

if __name__ == "__main__":
    usage = "Usage: check_adapter.py ADAPTER_DIR [--core CORE_DIR]"
    if sys.argv[1:] == ["--help"]:
        print(usage)
        print("  ADAPTER_DIR      Adapter directory containing ADAPTER.toml")
        print("  --core CORE_DIR  Core directory to check (defaults to the repository's core/)")
        sys.exit(0)
    if len(sys.argv) == 1 or sys.argv[1] == "--core":
        print(usage, file=sys.stderr)
        sys.exit(2)

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

A = os.path.abspath(sys.argv[1])
CORE = os.path.abspath(sys.argv[sys.argv.index("--core") + 1]) if "--core" in sys.argv else \
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core")
bad = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        bad.append(msg)
    return cond


def note(cond, msg):
    """建议性的：不过不算 FAIL。用来记「应该有但不挡门」的东西。"""
    print(("PASS " if cond else "note ") + msg)
    return cond


man = os.path.join(A, "ADAPTER.toml")
if not ok(os.path.exists(man), "%s/ADAPTER.toml exists" % os.path.basename(A)):
    sys.exit(1)
M = tomllib.load(open(man, "rb"))


def dig(key, d=None):
    cur = M
    for p in key.split("."):
        if not isinstance(cur, dict) or p not in cur:
            return d
        cur = cur[p]
    return cur


# --- 1. the manifest's required keys (what the engine reads at runtime)
for k in ["id", "category", "judge", "artifact.candidate", "artifact.package",
          "report.candidate", "report.implement", "existence.arms", "delivery.deliver"]:
    ok(dig(k) not in (None, "", []), "manifest has %s" % k)

# 提示词有两种合法配置：十类共用的四份基础提示词 + 这一类的 CARD.md（现在的做法），
# 或者这一类自己写四份（04 就是这样，它的 21 道包是按自己那四份做出来的）。两者都接受。
# 引擎（compose_round.py / cand_round.sh / impl_round.sh）读的是 `prompts.<角色>` 这四个键，
# 没有默认值 —— 少一个就在 `ad("prompts.implement_author")` 上直接退出。
# 所以这四个是**硬要求**，不能用「有 base_* 就算配置完整」替代：
# 实测九个类别只写了 base_*，这里报 PASS，而第二阶段**从来没能开起来**。
# 检查器放过引擎跑不动的配置，比没有检查器更糟。
missing = [k for k in ("candidate_author", "candidate_reviewer", "implement_author", "implement_auditor")
           if not dig("prompts.%s" % k)]
ok(not missing, "引擎要读的四份提示词都声明了（prompts.<角色>，缺：%s）" % (missing or "无"))
has_base = all(dig("prompts.base_%s" % k) for k in
               ("candidate_author", "candidate_reviewer", "implement_author", "implement_auditor")) and dig("prompts.card")
note(bool(has_base), "记了出处（base_* 四份 + CARD.md）—— 渲染产物是从它们生成的")
ok(bool(dig("prompts.standing")), "manifest has prompts.standing")

ok(dig("judge") in ("binary", "ratio"), "judge is binary|ratio (got %r)" % dig("judge"))
# 统一输入只有一种形状：一个超集 docker 镜像（docs/MATERIAL.md 的裁定）。
# 原料有两种形状，就要有两套载入、两套扫描、两套交付 —— 那正是三条产线各自分叉的起点。
ok(dig("material.kind") == "superset_image",
   "material.kind = superset_image（统一输入只有超集 docker 一种，got %r）" % dig("material.kind"))

# --- 2. every path it names exists
# superdoc / solver 是可选的：共用文档（FORMAT.md / CATEGORIES.md）加 CARD.md 已经是权威输入，
# 某一类需要额外规格时再加一份自己的 SUPERDOC。
for k in ["prompts.base_candidate_author", "prompts.base_candidate_reviewer", "prompts.base_implement_author",
          "prompts.base_implement_auditor", "prompts.card",
          "prompts.candidate_author", "prompts.candidate_reviewer", "prompts.implement_author",
          "prompts.implement_auditor", "prompts.standing", "prompts.superdoc", "prompts.solver",
          "delivery.deliver", "grade.grader", "env.leakscan", "env.load_material"]:
    v = dig(k)
    if v:
        ok(os.path.exists(os.path.join(A, v)), "file for %s: %s" % (k, v))

# --- 3. gates: a command, a pass pattern, and the script it calls
for stage in ("candidate", "implement"):
    gs = dig("gates.%s" % stage, []) or []
    ok(len(gs) >= 1, "at least one %s gate" % stage)
    for g in gs:
        n = g.get("name", "?")
        ok(bool(g.get("cmd")), "gate %s.%s has a cmd" % (stage, n))
        ok(bool(g.get("pass_re")), "gate %s.%s has a pass_re" % (stage, n))
        m = re.search(r"\{adapter\}/(\S+)", g.get("cmd", ""))
        if m:
            ok(os.path.exists(os.path.join(A, m.group(1))), "gate %s.%s script %s exists" % (stage, n, m.group(1)))

# --- 4. the existence proof must say what every arm is expected to score
arms = dig("existence.arms", []) or []
exp = dig("existence.expect", {}) or {}
# 2026-11-30：条目可以是别名组 `a|b|c`（同一条臂的历史名字），任一在 expect 里即可。
# 这里和 core/tools/official_rollout.sh 的交付闸门必须是**同一套语义** ——
# 我第一次只改了闸门，校验器照旧死认全名，于是本地 141 个测试里这一个变红。
for arm in arms:
    ok(any(alt in exp for alt in arm.split("|")),
       "existence.expect names arm %s" % arm)
ok(len(arms) >= 2, "at least two existence arms (reference must pass, something must fail)")

# --- 5. the engine stays category-agnostic
# 引擎可以提**统一契约**的名字（task.toml、instruction.md、reward.txt、candidate.json、
# solution/empty 这两条共用的臂）—— 那是十类共享的词汇。不许提的是**某一类特有**的格式、闸门、臂、基准。
LEAK = [
    (r"tests\.json|task\.yaml|results\.xml|compile\.sh", "a category-specific task-format file"),
    (r"check_package\.py|grade_fresh\.py|pb_arms\.sh", "a category-specific gate script"),
    # `wrapper` 2026-11-27 起不再是某一类特有的臂：它成了十类通用的必挂臂之一（判据自带参考实现时，
    # 候选现场找到并转调它 —— 03/pcstat 与 ProgramBench 各被这么拿过满分），所以从这个名单里拿掉。
    # 其余几个仍然是类特有的，引擎里不许出现。
    (r"\boracle\b|\bdummy\b|\bcheat\b|\bmutant\b", "a category-specific arm name"),
    # harbor 不在列：它是统一交付格式的名字，十类共用（见 docs/FORMAT.md），不是某一类的基准
    (r"programbench|repoqa|terminal-bench|swe-bench|nl2repo", "a benchmark name"),
    (r"/mnt/|/nvm[e]/|10\.\d+\.\d+\.\d+|h\.[a-z]+\.org|127\.0\.0\.1:\d+", "a host or absolute path"),
]
for root, _, files in os.walk(os.path.join(CORE, "tools")):
    for f in sorted(files):
        if not f.endswith((".py", ".sh")):
            continue
        p = os.path.join(root, f)
        txt = open(p, encoding="utf-8", errors="replace").read()
        # comments and docstrings may discuss anything; only live code is checked
        code = "\n".join(l for l in txt.splitlines()
                         if not re.match(r"\s*#", l) and not re.match(r'\s*(""")', l))
        for pat, what in LEAK:
            m = re.search(pat, code, re.I)
            if m:
                ok(False, "core/tools/%s names %s: %r" % (f, what, m.group(0)))

# --- 6. subtypes: quotas and their optional prompt modules
subs = dig("subtypes", []) or []
if subs:
    tot = 0
    for s in subs:
        n = s.get("id", "?")
        ok(bool(s.get("name")), "subtype %s has a name" % n)
        q = s.get("quota")
        ok(isinstance(q, int) and q >= 0, "subtype %s has an integer quota" % n)
        tot += q if isinstance(q, int) else 0
        if s.get("prompt"):
            ok(os.path.exists(os.path.join(A, s["prompt"])), "subtype %s prompt module %s exists" % (n, s["prompt"]))
    print("note  subtype quota total = %d" % tot)

print()
if bad:
    print("OVERALL FAIL (%d)" % len(bad))
    sys.exit(1)
print("OVERALL PASS")
