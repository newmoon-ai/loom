#!/usr/bin/env python3
"""reindex.py <batch_dir>: rebuild index.jsonl from the attempt directories.

The index is derived data -- meta.json and grade.json inside each attempt directory are the source. So a batch
written by an older rollout.py, or interrupted mid-write, can be repaired without re-running a single agent, which
matters when one attempt is four agent-hours. It also re-parses the transcript, so a fix to the token accounting
applies to batches that already exist.
"""
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rollout import parse_transcript  # noqa: E402

KEYS = ("batch", "instance_id", "model", "attempt", "score", "passed", "active_tests", "n_branches", "steps",
        "tool_calls", "api_calls", "input_tokens", "output_tokens", "cache_read_tokens", "assistant_chars",
        "secs", "ended",
        "timeout_hit", "has_compile_sh", "compile_rc", "image", "pkg_sha256", "grader", "solver_user",
        "reference_readable_by_solver")
batch = os.path.abspath(sys.argv[1])
PKG = sys.argv[2] if len(sys.argv) > 2 else ""   # optional: fill active_tests for rows graded by an older runner
rows = []
for meta_path in sorted(glob.glob(os.path.join(batch, "*", "*", "attempt*", "meta.json"))):
    d = os.path.dirname(meta_path)
    m = json.load(open(meta_path))
    t = os.path.join(d, "transcript.jsonl")
    if os.path.exists(t):
        for k, v in parse_transcript(t).items():
            if k == "ended" and m.get("ended") in ("timeout", "image_unfit"):
                continue  # how the attempt was stopped is known by the runner, not by the transcript
            m[k] = v
    g = os.path.join(d, "grade.json")
    if os.path.exists(g):
        gj = json.load(open(g))
        m["score"] = gj.get("score")
        m["passed"] = gj.get("passed")
        m["active_tests"] = gj.get("active_tests") or m.get("active_tests")
        m["n_branches"] = len(gj.get("branches") or {}) or m.get("n_branches")
        m["compile_rc"] = next((s.get("returncode") for s in gj.get("log", []) if s.get("step") == "compile"),
                               m.get("compile_rc"))
    if not m.get("active_tests") and PKG:
        _iid = sorted(os.listdir(os.path.join(PKG, "tasks")))[0]
        _tj = json.load(open(os.path.join(PKG, "tasks", _iid, "tests.json")))["branches"]
        m["active_tests"] = sum(len(v["tests"]) - len(v.get("ignored_tests") or [])
                                for v in _tj.values() if not v.get("ignored"))
        m["n_branches"] = sum(1 for v in _tj.values() if not v.get("ignored"))
    m["batch"] = m.get("batch") or os.path.basename(batch)
    json.dump(m, open(meta_path, "w"), indent=1)
    row = {k: m.get(k) for k in KEYS}
    row["dir"] = os.path.relpath(d, batch)
    rows.append(row)
out = os.path.join(batch, "index.jsonl")
with open(out, "w") as fh:
    for r in sorted(rows, key=lambda r: (r["instance_id"] or "", r["model"] or "", r["attempt"] or 0)):
        fh.write(json.dumps(r) + "\n")
print("%s: %d 行" % (out, len(rows)))
for r in rows:
    print("  attempt%s score=%s passed=%s/%s steps=%s tools=%s in=%s out=%s secs=%s ended=%s compile=%s" % (
        r["attempt"], r["score"], r["passed"], r["active_tests"], r["steps"], r["tool_calls"],
        r["input_tokens"], r["output_tokens"], r["secs"], r["ended"], r["has_compile_sh"]))
