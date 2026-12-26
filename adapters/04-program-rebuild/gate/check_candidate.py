#!/usr/bin/env python3
"""check_candidate.py <candidate.json>: format gate for Loom-candidate.v1. Prints PASS/FAIL lines and OVERALL."""
import json
import os
import re
import sys

path = sys.argv[1]
res = []


def ok(cond, what):
    res.append(("PASS" if cond else "FAIL", what))
    return cond


def dup_keys(pairs):
    seen = set()
    for k, _ in pairs:
        if k in seen:
            raise ValueError("duplicate key %r" % k)
        seen.add(k)
    return dict(pairs)


try:
    c = json.load(open(path), object_pairs_hook=dup_keys)
except Exception as e:  # noqa: BLE001
    print("FAIL candidate.json unreadable: %s" % e)
    print("OVERALL FAIL")
    sys.exit(1)

# 2026-11-30：这里原先写 `"Loom-candidate.v1"`（大写 L），而引擎的
# `core/tools/check_candidate.py` 要的是 `"loom-candidate.v1"`（小写）——
# **同一份 candidate.json 无法同时过两个候选闸门**，这条管线的候选阶段因此堵死。
# 裁决：以引擎的拼法为准（schema 标识符是共用契约，不是这一类自己的东西）。
# 来处：pluveto__upgit 的审计方发 COORD-NEEDED 指出这个矛盾。
ok(c.get("schema") == "loom-candidate.v1", "schema == loom-candidate.v1")
v = c.get("verdict")
ok(v in ("PROPOSE", "UNSUITABLE"), "verdict in PROPOSE|UNSUITABLE (got %r)" % v)
for k in ("line_id", "repo_id", "repository", "commit"):
    ok(isinstance(c.get(k), str) and c.get(k), "%s present" % k)
if v == "UNSUITABLE":
    ok(len(str(c.get("unsuitable_reason", ""))) >= 40, "unsuitable_reason explains why (>= 40 chars)")
else:
    commit = c.get("commit", "")
    ok(bool(re.fullmatch(r"[0-9a-f]{40}", commit)), "commit is 40 hex")
    repo = c.get("repository", "")
    ok(bool(re.fullmatch(r"[^/\s]+/[^/\s]+", repo)), "repository is owner/repo")
    want = "%s.%s" % (repo.lower().replace("/", "__"), commit[:7])
    ok(c.get("instance_id") == want, "instance_id == %s (got %r)" % (want, c.get("instance_id")))
    ok(c.get("language") in ("c", "cpp", "rs", "go", "hs", "java", "zig", "nim", "ocaml", "swift", "d", "pascal", "fortran"),
       "language is a compiled-language code (got %r)" % c.get("language"))
    ex = c.get("executable") or {}
    for k in ("name", "build_cmd", "artifact"):
        ok(isinstance(ex.get(k), str) and ex.get(k), "executable.%s present" % k)
    ok(ex.get("runs_offline") is True, "executable.runs_offline is true")
    docs = c.get("docs") or []
    ok(isinstance(docs, list) and len(docs) >= 1, "docs lists at least one public document")
    bad = [d for d in docs if re.search(r"\.(c|h|cc|cpp|hpp|rs|go|java|py|js|ts)$", d)]
    ok(not bad, "docs contain no source files (%s)" % bad)
    bs = c.get("behavior_surface") or []
    ok(len(bs) >= 8, "behavior_surface has >= 8 areas (got %d)" % len(bs))
    ok(all(isinstance(b, dict) and b.get("area") and b.get("how_observed") for b in bs), "each behavior has area + how_observed")
    br = c.get("branches") or []
    ok(len(br) >= 3, "branches >= 3 (got %d)" % len(br))
    themes = [b.get("theme") for b in br]
    ok(len(set(themes)) == len(themes), "branch themes unique")
    tot = c.get("planned_total") or 0
    ok(tot >= 200, "planned_total >= 200 (got %s)" % tot)
    ok(sum(int(b.get("planned_cases") or 0) for b in br) >= 200, "sum of planned_cases >= 200")
    # Behaviour points, not case counts (D21): 30 points x 10 parametrized cases is right, 3 x 100 is not.
    # Measured on our first 21 packages: median 13 test functions for 319 cases, worst 1 function for 342.
    pf = [int(b.get("planned_functions") or 0) for b in br]
    ok(sum(pf) >= 30, "planned_functions across branches >= 30 (got %d)" % sum(pf))
    ok(all(n >= 3 for n in pf), "every branch plans >= 3 test functions (got %s)" % pf)
    # Where the marks sit (D22): a published standard is in the model's memory (argon2 measured 5/5 full marks).
    orig = [b.get("origin") for b in bs]
    ok(all(o in ("spec", "invented") for o in orig),
       "every behaviour_surface entry has origin spec|invented (got %s)" % sorted({str(o) for o in orig}))
    share = c.get("spec_bound_share")
    ok(isinstance(share, (int, float)) and not isinstance(share, bool) and share <= 0.3,
       "spec_bound_share <= 0.30 (got %r)" % (share,))
    ok(c.get("difficulty") in ("easy", "medium", "hard"), "difficulty in easy|medium|hard")
    ok(isinstance(c.get("determinism"), list) and c.get("determinism"), "determinism plan present")
probe_dir = os.path.join(os.path.dirname(os.path.abspath(path)), "probes")
n = len([f for f in os.listdir(probe_dir)]) if os.path.isdir(probe_dir) else 0
ok(n >= 1, "probes/ has evidence files (got %d)" % n)
md = os.path.join(os.path.dirname(os.path.abspath(path)), "CANDIDATE.md")
ok(os.path.isfile(md) and os.path.getsize(md) > 500, "CANDIDATE.md present (> 500 bytes)")
for s, w in res:
    print("%s %s" % (s, w))
print("OVERALL %s" % ("PASS" if all(s == "PASS" for s, _ in res) else "FAIL"))
