"""Cross-check declared measurements against individual scored cases."""
import argparse
import json
import math
import os
import re
import tempfile
from pathlib import Path


def regular(path):
    return path.resolve(strict=False) == path and path.is_file()


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def compare_summary(results, cases):
    # Some prior adapters only emit per-test outcomes. Never synthesize a summary.
    if "summary" not in results:
        return None
    summary = results["summary"]
    if not isinstance(summary, dict):
        return "invalid CTRF summary"
    passed = sum(status == "passed" for status in cases.values())
    counts = dict(tests=len(cases), passed=passed, failed=len(cases)-passed,
                  skipped=0, pending=0, other=0)
    for name, count in counts.items():
        if name in summary and (type(summary[name]) is not int or summary[name] != count):
            return f"CTRF summary.{name} disagrees with per-test counts (expected {count})"
    return None


def scored_cases(path):
    """Match the case shape required by author_trial.case_results."""
    if not regular(path) or not path.stat().st_size:
        return None, "missing or empty ctrf.json"
    return parsed_cases(path.read_bytes())


def parsed_cases(data):
    try:
        results = json.loads(data, object_pairs_hook=unique_fields)["results"]
        cases = results["tests"]
        if not isinstance(cases, list) or not cases:
            return None, "empty CTRF case list"
        indexed = {}
        for case in cases:
            key, status = case["name"], case["status"]
            if not isinstance(key, str) or not key.strip() or key in indexed:
                return None, "missing or duplicate CTRF test ID "+(re.sub("[^0-9A-Za-z_./:-]","?",key)[:90] if isinstance(key,str) else "(invalid)")
            if status not in ("passed", "failed"):
                return None, "incomplete CTRF status"
            indexed[key] = status
        issue = compare_summary(results, indexed)
        if issue:
            return None, issue
        return indexed, None
    except (ValueError, KeyError, TypeError, RecursionError):
        return None, "invalid CTRF structure"


def reward_contract(directory, score):
    """Harbor reads JSON first even if the native score file is valid."""
    path = directory / "reward.json"
    if not os.path.lexists(path):
        return []
    try:
        if not regular(path) or not 0 < path.stat().st_size <= 16*1024**2:
            return ["unsafe, empty or oversized reward.json"]
        def unique(items):
            result = dict(items)
            if len(result) != len(items):
                raise ValueError("duplicate key")
            return result
        data = json.loads(path.read_bytes(), object_pairs_hook=unique)
        if not isinstance(data, dict) or type(data.get("reward")) not in (int, float):
            return ["Harbor reward.json needs a numeric reward key"]
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in data.values()):
            return ["Harbor reads reward.json before reward.txt: numeric fields only; move details to verifier.log and ctrf.json"]
        if data["reward"] != score:
            return ["Harbor reward.json and native reward.txt disagree"]
    except (ValueError, TypeError, OSError, OverflowError, RecursionError):
        return ["invalid or unreadable reward.json"]
    return []


def inspect_control(root):
    receipt = root / "verify.line"
    if not regular(receipt):
        return None, ["missing verify.line"]
    words = receipt.read_text(errors="replace").split()
    if "valid=1" not in words:
        return None, ["native control was not valid"]
    directory = root / "verifier/logs/verifier"
    log = directory / "verifier.log"
    reward = directory / "reward.txt"
    issues = []
    if not regular(log) or not log.stat().st_size:
        issues.append("missing or empty verifier.log")
    if (directory / "invalid.json").exists():
        issues.append("invalid.json present")
    if not regular(reward) or not (0 < reward.stat().st_size < 128):
        issues.append("missing or invalid reward.txt")
    else:
        try:
            actual = float(reward.read_text())
            if not math.isfinite(actual) or not 0 <= actual <= 1:
                issues.append("invalid reward.txt value")
            else:
                issues.extend(reward_contract(directory, actual))
        except ValueError:
            issues.append("invalid reward.txt value")
    cases, reason = scored_cases(directory / "ctrf.json")
    if reason:
        issues.append(reason)
    return cases, issues


def declared_metrics(root, want, score):
    """Compare only machine-readable expected fields. Reward is checked separately."""
    if not isinstance(want, dict):
        return {}, []
    fields = [k for k in ("accept", "reject", "K") if k in want]
    if not fields:
        return {}, []
    def well_typed(key, value):
        if key == "K":
            return type(value) is int and value >= 0
        return type(value) is bool
    if not all(well_typed(k, want[k]) for k in fields):
        return {}, ["invalid expected accept/reject/K type"]
    path = Path(root) / "verifier/logs/verifier/verifier.log"
    if not regular(path) or not path.stat().st_size:
        return {}, ["missing verifier log for declared metrics"]
    try:
        log = path.read_text(encoding="utf-8").strip()
        if log.startswith("{"):
            raw = json.loads(log, object_pairs_hook=unique_fields)
            metrics = raw.get("summary", raw)
            if not isinstance(metrics, dict) or (metrics is not raw and any(k in raw for k in fields)):
                raise ValueError
        else:
            rows = [s for s in log.splitlines() if s.strip().split(None, 1)[:1] == ["summary"]]
            if len(rows) != 1 or rows[0] != log.splitlines()[-1]:
                raise ValueError
            metrics = {}
            for token in rows[0].split()[1:]:
                key, sep, word = token.partition("=")
                if key not in ("accept", "reject", "K", "reward"):
                    continue
                if key in metrics or not sep:
                    raise ValueError
                if key in ("accept", "reject"):
                    if word not in ("True", "true", "False", "false"):
                        raise ValueError
                    metrics[key] = word.lower() == "true"
                elif key == "K":
                    if not re.fullmatch(r"[0-9]+", word):
                        raise ValueError
                    metrics[key] = int(word)
                else:
                    metrics[key] = float(word)
        observed = {k:metrics[k] for k in fields if k in metrics and well_typed(k, metrics[k])}
        errors = [k for k in fields if k not in observed or observed[k] != want[k]]
        if "reward" in metrics:
            number = metrics["reward"]
            if (type(number) not in (int, float) or not math.isfinite(number)
                    or type(score) not in (int, float) or not math.isfinite(score)
                    or abs(number-score) > 1e-6):
                errors.append("reward")
        return observed, ["verifier summary mismatch: " + k for k in errors]
    except (OSError, ValueError, RecursionError, TypeError, OverflowError):
        return {}, ["missing, malformed or ambiguous verifier metrics"]

