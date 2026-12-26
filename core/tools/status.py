#!/usr/bin/env python3
"""status.py: one row per line -- state, rounds, last verdicts, last arms, author/reviewer round counts."""
import glob
import json
import math
import os
import re

P = os.environ["P"]


def rd(p, d=""):
    try:
        return open(p).read().strip()
    except OSError:
        return d


def round_key(name):
    tag = name.split("-", 1)[0]
    return tag[0], int(tag[1:]), name


def measured_score(result, marked_never_ran):
    # Evaluator failures can carry a placeholder zero in the receipt.
    if result.get("valid") is False or result.get("error_code") in (
        "evaluator_error", "image_missing", "evaluator_timeout"
    ):
        return None
    score = result.get("score", result.get("reward"))
    # A rounded zero can still include passing tests.
    if marked_never_ran and score == 0 and not result.get("passed"):
        return None
    if type(score) is int or (type(score) is float and math.isfinite(score)):
        return score
    return None


def latest_arms(line):
    gates = os.path.join(line, "gates")
    receipts = [
        os.path.basename(path)
        for path in glob.glob(os.path.join(gates, "i*-arms.json"))
        if re.fullmatch(r"i[0-9]+-arms\.json", os.path.basename(path))
    ]
    for name in sorted(receipts, key=round_key, reverse=True):
        try:
            with open(os.path.join(gates, name), encoding="utf-8") as receipt:
                data = json.load(receipt)
        except (OSError, ValueError, RecursionError):
            continue
        arms = data.get("arms") if isinstance(data, dict) else None
        if not isinstance(arms, dict) or not all(isinstance(arm, dict) for arm in arms.values()):
            continue
        never_ran = data.get("arms_never_ran")
        if not isinstance(never_ran, list):
            never_ran = ()
        scores = {
            arm: measured_score(result, arm in never_ran)
            for arm, result in arms.items()
        }
        if any(score is not None for score in scores.values()):
            return " ".join("%s=%s" % (arm, score) for arm, score in scores.items())
    return "?" if receipts else ""


rows = []
for L in sorted(glob.glob(os.path.join(P, "lines", "*"))):
    lid = os.path.basename(L)
    marks = [
        os.path.basename(path)
        for path in glob.glob(os.path.join(L, "review", "[di]*-*"))
        if re.fullmatch(r"[di][0-9]+-(CONVERGED|REVISE|ABANDON|READY)", os.path.basename(path))
    ]
    marks.sort(key=round_key)
    arms = latest_arms(L)
    na = len(glob.glob(os.path.join(L, "rounds", "author-r*.jsonl")))
    nr = len(glob.glob(os.path.join(L, "rounds", "reviewer-r*.jsonl")))
    flag = "STOP" if os.path.exists(os.path.join(L, "STOP")) else ("READY" if os.path.exists(os.path.join(L, "READY")) else "")
    rows.append((lid, rd(os.path.join(L, "STATE"))[:70], "a%d/r%d" % (na, nr), ",".join(marks[-3:]), arms, flag))
# Preserve the legacy six-field interface for projects without intake records.
has_intake = any(os.path.exists(os.path.join(P, "lines", row[0], "intake.json")) for row in rows)
if has_intake:
    import runpy
    show = runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ready_source.py"))["display"]
    rows = [row + ("publishable=" + show(os.path.join(P, "lines",row[0])),) for row in rows]
w = [max(len(r[i]) for r in rows) if rows else 4 for i in range(7 if has_intake else 6)]
for r in rows:
    print("  ".join(c.ljust(w[i]) for i, c in enumerate(r)))
print("%d lines" % len(rows))
