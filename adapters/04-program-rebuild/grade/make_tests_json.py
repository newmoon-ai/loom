#!/usr/bin/env python3
"""make_tests_json.py <pkg_dir> [--dummy-eval <iid.eval.json>]

Write tasks/<iid>/tests.json from evidence/determinism.json (gold runs of every branch):
  every test seen goes to `tests`; failed on the reference in every run -> ignored gold_fail;
  mixed results -> ignored gold_flaky. With --dummy-eval, tests that PASSED in the dummy arm are added as
  ignored dummy_pass (official practice). Existing ignored_manual entries are kept.
"""
import json
import os
import sys

pkg = sys.argv[1]
dummy = sys.argv[sys.argv.index("--dummy-eval") + 1] if "--dummy-eval" in sys.argv else None
iid = sorted(os.listdir(os.path.join(pkg, "tasks")))[0]
tj_path = os.path.join(pkg, "tasks", iid, "tests.json")
old = json.load(open(tj_path)) if os.path.exists(tj_path) else {"branches": {}}
det = json.load(open(os.path.join(pkg, "evidence", "determinism.json")))
dummy_pass = set()
if dummy:
    for r in json.load(open(dummy)).get("test_results", []):
        if r.get("status") == "passed":
            dummy_pass.add((r.get("branch"), r.get("name")))
out = {"branches": {}}
for b in sorted(det):
    tests = det[b]["tests"]
    ign = {}
    for prev in old.get("branches", {}).get(b, {}).get("ignored_tests", []):
        for rsn in prev.get("reasons", []):
            if rsn.get("id") == "ignored_manual":
                ign.setdefault(prev["name"], []).append(rsn)
    for name, sts in tests.items():
        if all(s != "passed" for s in sts):
            ign.setdefault(name, []).append({"id": "gold_fail"})
        elif any(s != "passed" for s in sts):
            ign.setdefault(name, []).append({"id": "gold_flaky"})
        if (b, name) in dummy_pass:
            ign.setdefault(name, []).append({"id": "dummy_pass"})
    out["branches"][b] = {"ignored": False, "ignore_reason": "", "tests": sorted(tests),
                          "ignored_tests": [{"name": n, "reasons": r} for n, r in sorted(ign.items())]}
open(tj_path, "w").write(json.dumps(out, indent=2) + "\n")
act = sum(len(v["tests"]) - len(v["ignored_tests"]) for v in out["branches"].values())
print("%s: %d branches, %d tests, %d active" % (tj_path, len(out["branches"]),
      sum(len(v["tests"]) for v in out["branches"].values()), act))
