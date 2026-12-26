#!/usr/bin/env python3
"""adapter.py get <dotted.key> | gates <candidate|implement|deliver> | path <slot.key> | show

Reads $LOOM_ADAPTER/ADAPTER.toml -- the only thing the engine knows about a task category.

`gates` prints one tab-separated row per gate (name, cmd, pass_re, json, required, fix) with the placeholders
already substituted, so a shell round script can loop over them without parsing TOML.

Placeholders: {py} {adapter} {core} {line} {work} {cand} {pkg} {gatedir} {tag} {pool} {loom_org} {repo}
{repo_lower}
"""
import os
import sys

try:
    import tomllib
except ModuleNotFoundError:  # py<3.11
    import tomli as tomllib

A = os.environ.get("LOOM_ADAPTER") or sys.exit("LOOM_ADAPTER is not set")
MAN = os.path.join(A, "ADAPTER.toml")
if not os.path.exists(MAN):
    sys.exit("no ADAPTER.toml in %s" % A)
M = tomllib.load(open(MAN, "rb"))


def dig(key, default=None):
    cur = M
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def _need(key):
    sys.exit("ADAPTER.toml is missing required key %s" % key)


def subst(s, **kw):
    line = kw.get("line", "")
    repo = kw.get("repo", "")
    vals = {
        "py": os.environ.get("LOOM_PY", "python3"),
        "adapter": A,
        "core": os.environ.get("CODE", ""),
        "line": line,
        "work": os.path.join(line, "work") if line else "",
        "cand": os.path.join(line, "work", dig("artifact.candidate") or _need("artifact.candidate")) if line else "",
        "pkg": os.path.join(line, "work", dig("artifact.package") or _need("artifact.package")) if line else "",
        "gatedir": os.path.join(line, "gates") if line else "",
        "tag": kw.get("tag", ""),
        # 原料池（战役根下的 superset/）。哪一类都可能要它：04 的转换器要从池里解析
        # 「这个任务镜像是从哪个超集派生的」，不给它就只能在闸门命令里写死绝对路径。
        "pool": os.path.join(os.environ.get("P", ""), "superset") if os.environ.get("P") else "",
        "loom_org": os.environ.get("LOOM_ORG", "Loom"),
        "repo": repo,
        "repo_lower": repo.lower(),
    }
    for k, v in vals.items():
        s = s.replace("{%s}" % k, str(v))
    return s


cmd = sys.argv[1] if len(sys.argv) > 1 else "show"

if cmd == "get":
    v = dig(sys.argv[2])
    print("" if v is None else (" ".join(map(str, v)) if isinstance(v, list) else v))
elif cmd == "path":
    v = dig(sys.argv[2])
    print(os.path.join(A, v) if v else "")
elif cmd == "gates":
    stage = sys.argv[2]
    line = sys.argv[3] if len(sys.argv) > 3 else ""
    tag = sys.argv[4] if len(sys.argv) > 4 else ""
    repo = ""
    if line:
        try:
            repo = open(os.path.join(line, "REPO_ID")).read().strip()
        except OSError:
            pass
    # "-" marks an absent field on purpose: tab is IFS whitespace, so a shell `read` collapses two tabs into one
    # and every field after an empty one shifts left. That cost one wrong gate verdict before it was caught.
    for g in dig("gates.%s" % stage, []) or []:
        print("\t".join([
            g.get("name", "?"),
            subst(g.get("cmd", ""), line=line, tag=tag, repo=repo) or "-",
            g.get("pass_re", "^OVERALL PASS"),
            subst(g.get("json", ""), line=line, tag=tag, repo=repo) or "-",
            "1" if g.get("required", True) else "0",
            subst(g.get("fix", ""), line=line, tag=tag, repo=repo) or "-",
        ]))
elif cmd == "show":
    print("%s  %s  anchor=%s  judge=%s" % (dig("id"), dig("category"), dig("anchor"), dig("judge")))
    for st in ("candidate", "implement", "deliver"):
        gs = dig("gates.%s" % st, []) or []
        print("  gates.%-10s %s" % (st, ", ".join(g.get("name", "?") for g in gs) or "(none)"))
    print("  arms            %s" % ", ".join(dig("existence.arms", []) or []))
else:
    sys.exit(__doc__)
