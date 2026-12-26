#!/usr/bin/env python3
"""qc_index.py --root <战役根的父目录> [--out QC-INDEX.md]

把一场战役的现状整理成**一份可以逐条走的质检清单**。

为什么要有它：质检的人要回答的是「这一类有什么、哪些绿、哪些已知是坏的、东西在哪」。
这些事实散在每条线的 STATE / review/<轮>-<判决> / gates/ 里，和每个题包的 meta.json /
arms.json / 格式闸门输出里。不汇总就只能一个目录一个目录地翻，翻一遍要半小时，
于是没人会在改完东西之后再翻第二遍。

它**不重跑任何东西**，只读盘上已有的结论。所以它不会把「还没量」说成「量过了」：
没有闸门产物就写「没跑」，不写 PASS。

目录形状：`<root>/<类别>/lines/<线>/…` 和 `<root>/<类别>/packages/<题包>/…`
（单个战役根也可以：`--root` 指它的父目录即可）。
"""
import argparse
import glob
import json
import math
import os
import re
import sys
import time
from collections import Counter
from typing import NamedTuple

VERDICTS = ("CONVERGED", "REVISE", "ABANDON", "READY")
ARM_LABELS = {"FAIL": "失败", "UNDECIDABLE": "未测量", "PASS": "通过"}
ARM_STATES = tuple(ARM_LABELS)
ARM_RECEIPTS = ("evidence/arms.json", "evidence/arms/arms.json")
# 平铺兼容回执可以同时包含臂结果和已知的回执元数据。
RECEIPT_FIELDS = {
    "verdict", "run_id", "requested", "ran", "all_declared", "declared", "not_run",
    "unmeasured", "mismatched", "determinism", "determinism_invalid", "refscan",
    "arms_run", "arms_missing", "arms_wrong", "arms_never_ran", "expect_source",
    "active_tests", "iid", "dropped_foreign_arms", "why", "never_ran",
}
# run_arms.py 的逐臂初测、重测和终判；expected 也可能是含空格的对象。
ARM_CHECK = re.compile(r"(.+?)\s+reward=(\S+)\s+expected=.+?\s+(OK|MISMATCH)(?P<missing>\s+\(没量到:.*\))?")
ARM_RETRY = re.compile(r"(.+?)\s+重测 reward=(\S+)\s+(OK|还是 MISMATCH)")
ARM_VERDICT = re.compile(
    r"verdict=(?P<status>PASS|FAIL|UNDECIDABLE)(?:\((.*?)\))?"
    r"(?:(?P<warning> WARN\(access-root-only:(?P<warning_count>\d+)\))|(?P<gate>（判决取自 .+；stdout .+）))?"
)
# 04 类跑臂器把具名分数和本轮终判写在同一行。
SCORE_VERDICT = re.compile(r"(\{.*\}) active=\d+ verdict=(?P<status>PASS|FAIL)")
SCORE_FALLBACK = "注意：包里没有可用的 arms/EXPECTED.json，退回旧的四条臂"
SCORE_FALLBACK_EXPECTED = {"oracle": 1.0, "dummy": 0.0, "wrapper": 0.0, "cheat": 0.0}
SCORE_UNMEASURED = "注意：这些臂的程序在官方评测器里根本没跑起来，这里的 0 分不是证据，以 harbor-arms 闸门为准："
SCORE_NO_RESULT_CODES = ("evaluator_error", "evaluator_timeout", "image_missing")
SCORE_INVALID = re.compile(
    rf"(\S+): (?:(?P<evaluation>官方评测器没出结果（(?:{'|'.join(SCORE_NO_RESULT_CODES)})）："
    r"|这个 0 分不算证据)|prepare\.sh (?:失败 rc=|在任务镜像里什么都没改)"
    r"|提交里没有任何文件（.*prepare 没产出东西)"
)
ARM_START = re.compile(
    r"== arm (?P<arm>\S+) (?:\d{2}:\d{2}:\d{2}|(?P<reuse>复用本轮已有的结果)"
    r"(?: \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})?)"
)
ARM_EXIT = re.compile(r"(?P<arm>\S+) rc=\d+ \d{2}:\d{2}:\d{2}(?: .*)?")
REFERENCE_ARMS = ("solution", "oracle")
REFERENCE_NO_SUBMISSION = re.compile(r"(?P<arm>solution|oracle): no .+/submission\.tar\.gz")
ARM_ABORT = ("ARMS 不可判定：任务镜像不在这个 daemon 上", "镜像装不进来，停止：")
GATE_FAILURE = re.compile(r"verdict=FAIL（判决取自 .+；stdout 看着像过了，结构化结果说没过）")
ARM_RUN_ID = re.compile(r"(?:==\s+)?run_id[=:]\s*(\S+)")
ARM_SCOPE = re.compile(r"这次只跑请求的 (\d+) 条（EXPECTED\.json 共 (\d+) 条）.*")
ARM_DETERMINISM = re.compile(r"determinism (?P<runs>\d+) 次: (?P<scores>\[.*\]) (?P<status>OK|DRIFT)$")
ARM_UNMEASURED_NOTICE = "判决 UNDECIDABLE："
ARM_UNMEASURED_COUNT = re.compile(ARM_UNMEASURED_NOTICE + r"(\d+) 条都是没量到")
ARM_INVALID_REPEAT_NOTICE = re.compile(r"其中 ([1-9][0-9]*) 次没量到（每次已重试一次）：")
ARM_DETERMINISM_MISSING = re.compile(r"(?:其中 [1-9][0-9]* 次没量到（每次已重试一次）：|一次有效的复跑都没有)")
ARM_SCAN_FAILURES = {
    "hidden-readable": re.compile(r"隐藏数据对 nobody 可读（A 类，实测）："),
    "refscan": re.compile(r"refscan 命中 [1-9][0-9]* 个："),
}
ARM_OWNER_WARNING = re.compile("WARN 判据改了 /logs/verifier 的归属")
# run_arms.py 的收尾按此顺序输出。每项至多一次，扫描命中与扫描未运行共用一个位置。
ARM_FINISH_MARKERS = (
    ARM_DETERMINISM,
    ARM_INVALID_REPEAT_NOTICE,
    re.compile("一次有效的复跑都没有"),
    re.compile("隐藏数据对 nobody 可读"),
    re.compile("refscan (?:命中 |没跑起来)"),
    re.compile(r"EXPECTED\.json 里缺这一类的存在性臂 "),
    re.compile("一条臂都没跑起来"),
    re.compile(r"--arms 里有 EXPECTED\.json 不认识的臂 "),
    ARM_SCOPE,
    re.compile("声明了但没跑的臂 "),
    re.compile(ARM_UNMEASURED_NOTICE),
    re.compile("证据树整体拷贝失败（"),
    re.compile(r"\d+ 条臂的 submission 太大，没有拷进题包证据"),
    re.compile(r"写 evidence/determinism\.json 失败："),
    re.compile("证据已写进包："),
    ARM_OWNER_WARNING,
)
UNMEASURED_CHECKS = {"determinism-not-measured", "no-arm-ran"}
UNMEASURED_PREFIXES = ("没量到:", "determinism-invalid:")
COVERAGE_CHECKS = ("not-run:", "unknown-arm:", "missing-existence-arm:")


class DeterminismSummary(NamedTuple):
    line: int
    text: str
    status: str
    measured_drift: bool
    has_valid_repeat: bool
    invalid_repeats: int | None


class ArmResult(NamedTuple):
    state: str
    basis: str
    complete: bool = False
    required_arms: frozenset[str] = frozenset()
    observed_arms: frozenset[str] = frozenset()
    passed_arms: frozenset[str] = frozenset()
    verdict: str | None = None
    partial: bool = False
    blocks_pass: bool = False
    explicit_unmeasured: bool = False
    truncated: bool = False
    initial_mismatches: frozenset[str] = frozenset()
    text_only_unmeasured: bool = False


def rd(p, default="", *, strip=True):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            text = f.read()
        return text.strip() if strip else text
    except OSError:
        return default


def jload(p):
    try:
        return json.load(open(p, encoding="utf-8", errors="replace"))
    except Exception:
        return {}


def du(path):
    n = 0
    for base, _, files in os.walk(path):
        for f in files:
            try:
                n += os.path.getsize(os.path.join(base, f))
            except OSError:
                pass
    return n


def line_facts(L):
    st = rd(os.path.join(L, "STATE")).split()
    vs = []
    for p in sorted(glob.glob(os.path.join(L, "review", "*-*"))):
        b = os.path.basename(p)
        if "-" in b and b.rsplit("-", 1)[1] in VERDICTS and os.path.isfile(p):
            vs.append(b)
    rounds = sorted(os.path.basename(x) for x in glob.glob(os.path.join(L, "rounds", "*-r*.jsonl")))
    gates = sorted(os.path.basename(x) for x in glob.glob(os.path.join(L, "gates", "*")))
    paused = os.path.exists(os.path.join(L, "PAUSED"))
    stopped = os.path.exists(os.path.join(L, "STOP"))
    return {
        "line": os.path.basename(L.rstrip("/")),
        "state": st[0] if st else "?",
        "detail": " ".join(st[1:4]) if len(st) > 1 else "",
        "paused": paused, "stopped": stopped,
        "round": rd(os.path.join(L, "ROUND"), "0"), "iround": rd(os.path.join(L, "IROUND"), "0"),
        "verdicts": vs, "n_rounds": len(rounds), "gates": gates,
        "transcript_mb": round(du(os.path.join(L, "rounds")) / 1e6, 1),
        "path": L,
    }


def names(values):
    return {v for v in values if isinstance(v, str)} if isinstance(values, list) else set()


def arm_expectations(d):
    try:
        with open(os.path.join(d, "arms", "EXPECTED.json"), encoding="utf-8") as file:
            expectations = json.load(file)
    except (OSError, ValueError):
        return {}, False
    if not isinstance(expectations, dict):
        return {}, False
    # 评分器读取成功的空表仍是有效来源。普通臂可用数值、相对断言或 reward 对象声明。
    expected = {arm: value for arm, value in expectations.items() if arm != "note" and (
        isinstance(value, (int, float))
        or isinstance(value, str) and value.strip().startswith(("<", ">"))
        or isinstance(value, dict) and isinstance(value.get("reward"), (int, float, str))
    )}
    return expected, True


def complete_coverage(required, observed):
    """覆盖要求有具名结果或明确缺测，空条目和无法核实的结果都不计入。"""
    return bool(observed) and required <= observed


def is_compat_record(value):
    return isinstance(value, dict) and (
        isinstance(value.get("ok"), bool) or isinstance(value.get("valid"), bool)
    )


def receipt_parts(receipt, expected):
    """拆出具名结果与回执元数据，每个顶层键只按一种用途解释。"""
    arms_field = receipt.get("arms")
    if "arms" in receipt and not is_compat_record(arms_field):
        nested = isinstance(arms_field, dict) and bool(arms_field) and all(
            value is None or isinstance(value, dict) for value in arms_field.values()
        )
        # 不完整的 arms 臂也可能由平铺的同级结果或臂名清单确认。
        listed = expected | set().union(*(names(receipt.get(field)) for field in (
            "all_declared", "declared", "requested", "ran", "arms_run", "not_run",
            "unmeasured", "arms_missing", "arms_never_ran",
        )))
        sibling_record = any(arm != "arms" and is_compat_record(value) for arm, value in receipt.items())
        flat_result = "arms" in listed or sibling_record
        if nested:
            # 不完整的逐臂记录也可能只剩期望或重测字段，须结合平铺证据消歧。
            flat_result = (
                flat_result
                and arms_field.keys() <= {
                    "reward", "expected", "reason", "ok", "valid", "retry_reward",
                    "retry_ok", "retry_valid", "retry_reason", "note", "unmeasured",
                    "score", "error", "error_code", "passed", "branch_errors",
                    "executable_hash", "passed_names_sample",
                }
                and ("arms" in listed or not (arms_field.keys() & listed))
                and not any(isinstance(value, dict) and isinstance(value.get("ok"), bool)
                            for value in arms_field.values())
            )
        if receipt.get("verdict") in ARM_STATES or not flat_result:
            return arms_field if isinstance(arms_field, dict) else {}, receipt

    entries = {
        arm: value for arm, value in receipt.items()
        if arm not in RECEIPT_FIELDS or is_compat_record(value)
        or (arm in expected and (value is None or isinstance(value, dict)))
    }
    return entries, {key: value for key, value in receipt.items() if key not in entries}


def receipt_result(source, receipt, expected):
    entries, metadata = receipt_parts(receipt, expected.keys())
    verdict = metadata.get("verdict")
    formal = verdict in ARM_STATES
    score_receipt = formal and "arms_run" in metadata
    expectation_source = metadata.get("expect_source")
    # 04 回执的执行名单可能来自四臂回退，评分表仍由独立的期望来源决定。
    no_scoring_scope = (score_receipt and expectation_source == "EXPECTED.json"
                        and not any(isinstance(want, (int, float)) for want in expected.values()))
    declared = SCORE_FALLBACK_EXPECTED.keys() if score_receipt and expectation_source == "fallback-4" else expected.keys()
    expected = declared | names(metadata.get("all_declared")) | names(metadata.get("declared"))
    requested = metadata.get("requested")
    executed = metadata.get("ran", metadata.get("arms_run"))
    records = {arm: value for arm, value in entries.items() if isinstance(value, dict)}

    required = expected | names(requested) | entries.keys()
    known_arms = required | names(executed)
    unmeasured = {missing_arm_name(item, known_arms, {}) for item in names(metadata.get("unmeasured"))}
    unmeasured |= names(metadata.get("arms_never_ran"))
    ran = names(executed) if isinstance(executed, list) else records.keys() | (unmeasured & required)
    missing = names(metadata.get("not_run")) | names(metadata.get("arms_missing"))
    missing |= (entries.keys() - records.keys()) - unmeasured
    if isinstance(executed, list):
        missing |= required - ran
    partial = bool(missing)
    if isinstance(requested, list):
        partial |= bool(expected - names(requested))

    checks = {}
    for arm, record in records.items():
        ok = record.get("ok")
        # 04 汇总可能把占位零分算为达标，缺测错误码仍记录在具名结果里。
        if (arm in unmeasured or record.get("error_code") in SCORE_NO_RESULT_CODES
                or record.get("unmeasured") is True or (ok is not True and record.get("valid") is False)):
            checks[arm] = "UNDECIDABLE"
        elif ok is False:
            checks[arm] = "FAIL"
        elif ok is True or (score_receipt and not no_scoring_scope and isinstance(record.get("score"), (int, float))):
            checks[arm] = "PASS"

    failed = {arm for arm, state in checks.items() if arm in ran and state == "FAIL"} - missing
    needed = required | ran
    observed = (checks.keys() | (unmeasured & needed)) - missing
    complete = not partial and complete_coverage(needed, observed)
    explicit_unmeasured = (verdict == "UNDECIDABLE" or bool(metadata.get("unmeasured"))
                           or bool(unmeasured) or "UNDECIDABLE" in checks.values())
    blocks_pass = (no_scoring_scope or partial or explicit_unmeasured or bool(metadata.get("mismatched"))
                   or bool(metadata.get("arms_wrong"))
                   or any(state != "PASS" for state in checks.values()))

    if verdict == "FAIL" or (not formal and failed):
        failed = sorted(names(metadata.get("mismatched")) or names(metadata.get("arms_wrong")) or failed)
        state = "FAIL"
        reason = "失败" + ("（%s）" % "、".join(failed) if failed else "")
    elif complete and not blocks_pass:
        state, reason = "PASS", "完整通过"
    else:
        state = "UNDECIDABLE"
        reason = {"UNDECIDABLE": "UNDECIDABLE", "PASS": "PASS（回执缺少完整臂证据）"}.get(
            verdict if formal else None, "缺少完整臂证据")
        unmeasured |= missing | {arm for arm, state in checks.items() if state == "UNDECIDABLE"}
        if unmeasured:
            reason += "；未测量：" + "、".join(sorted(unmeasured))

    return ArmResult(
        state, source + "：" + reason,
        complete and (state != "UNDECIDABLE" or explicit_unmeasured),
        required_arms=frozenset(needed),
        observed_arms=frozenset(observed),
        passed_arms=frozenset(arm for arm in observed if checks.get(arm) == "PASS"),
        verdict=verdict if formal else None,
        partial=partial,
        blocks_pass=blocks_pass,
        explicit_unmeasured=explicit_unmeasured,
    )


def is_unmeasured_check(item):
    return item in UNMEASURED_CHECKS or item.startswith(UNMEASURED_PREFIXES)


def coverage_target_possible(prefix, target, expected, checks):
    if prefix == "not-run":
        return target in expected and target not in checks
    if prefix == "unknown-arm":
        return target not in expected or isinstance(expected[target], str)
    return not any(alias in expected for alias in target.split("|"))


class NoticeSplit(NamedTuple):
    rank: tuple[int, int]
    certain: Counter
    ambiguous: bool = False

    def merge(self, other):
        if self.rank != other.rank:
            return max(self, other, key=lambda split: split.rank)
        return NoticeSplit(self.rank, self.certain & other.certain,
                           self.ambiguous or other.ambiguous or self.certain != other.certain)


def matches_verdict_parts(items, start, parts, named_items):
    # 允许条目外侧的空白，保留完整名称内部（逗号两侧）的原始文本。
    span = items[start:start + len(parts)]
    if len(span) != len(parts):
        return False
    if span == parts:
        return True
    if ",".join(span) in named_items:
        return False
    span[0] = span[0].lstrip()
    if span == parts:
        return True
    if ",".join(span) in named_items:
        return False
    span[-1] = span[-1].rstrip()
    return span == parts


def notice_verdict_items(items, arms, checks, count, reserved, named_items):
    """按缺测条数及同轮证据切分，只返回等证据解释中共通的项目。"""
    if not 0 < count <= len(items):
        return None

    names_by_start = {}
    for arm in sorted(arms, key=len, reverse=True):
        if checks.get(arm) != "PASS":
            parts = ("没量到:" + arm).split(",")
            names_by_start.setdefault(parts[0].strip(), []).append((arm, parts))

    candidates = []
    last_start = {}
    for start, raw_item in enumerate(items):
        item = raw_item.strip()
        options = []
        for arm, parts in names_by_start.get(item, ()):
            end = start + len(parts)
            if matches_verdict_parts(items, start, parts, named_items) and reserved.isdisjoint(range(start, end)):
                options.append((end, arm, ",".join(parts)))
                last_start[arm] = start
        if is_unmeasured_check(item) and (not item.startswith("没量到:") or not arms):
            options.append((start + 1, None, item))
        candidates.append(options)

    # 具名缺测证据和覆盖各按不同臂计一次，只需追踪还能再匹配的臂名。
    paths = {(0, frozenset()): NoticeSplit((0, 0), Counter())}
    for _ in range(count):
        next_paths = {}
        for (start, seen), path in paths.items():
            if start == len(items):
                continue
            for end, arm, item in candidates[start]:
                new_arm = arm is not None and arm not in seen
                seen_after = frozenset(name for name in seen | {arm} if last_start.get(name, -1) >= end)
                key = (end, seen_after)
                support, distinct = path.rank
                found = NoticeSplit((support + (new_arm and checks.get(arm) == "UNDECIDABLE"),
                                     distinct + new_arm), path.certain + Counter([item]), path.ambiguous)
                next_paths[key] = next_paths[key].merge(found) if key in next_paths else found
        paths = next_paths
        if not paths:
            return None
    return paths.get((len(items), frozenset()))


def verdict_items(detail, expected, checks, unmeasured_count=None, independent=()):
    items = detail.split(",") if detail else []
    arms = expected.keys() | checks.keys()
    named_items = arms | {"没量到:" + arm for arm in arms}
    # 跑臂器在具名结果之后追加独立复跑诊断，保留终判中最后一个对应片段。
    diagnostics = {item.strip(): i for i, item in enumerate(items) if item.strip() in independent}
    reserved = set(diagnostics.values())
    if unmeasured_count is not None:
        joined = notice_verdict_items(items, arms, checks, unmeasured_count, reserved, named_items)
        if joined is not None:
            return list(joined.certain.elements()), joined.ambiguous
    # 生产者用逗号连接原始臂名和诊断，先恢复能确认的完整名字，再解释各项。
    candidates = []
    for arm in arms:
        if "," not in arm:
            continue
        for name in (arm, "没量到:" + arm):
            prefix, _, _ = name.partition(":")
            parts = name.split(",")
            if name.startswith(COVERAGE_CHECKS):
                targets = name.split(":", 1)[1].split(",")
                if all(coverage_target_possible(prefix, target, expected, checks) for target in targets):
                    continue
            elif name != "没量到:" + arm or checks.get(arm) != "UNDECIDABLE":
                missing = parts[0].removeprefix("没量到:")
                if parts[0].startswith("没量到:") and (missing in expected or missing in checks):
                    continue
                if any((part in expected or part in checks) and checks.get(part) != "PASS"
                       or is_unmeasured_check(part) for part in parts if not part.startswith("没量到:")):
                    continue
            for i in range(len(items) - len(parts) + 1):
                span = range(i, i + len(parts))
                if matches_verdict_parts(items, i, parts, named_items) and reserved.isdisjoint(span):
                    candidates.append((name, span))
    uses = Counter(i for _, span in candidates for i in span)
    for name, span in sorted(candidates, key=lambda item: item[1].start, reverse=True):
        if all(uses[i] == 1 for i in span):
            items[span.start:span.stop] = [name]
    normalized = []
    for item in items:
        if item not in named_items:
            item = item.lstrip()
        if item not in named_items:
            item = item.rstrip()
        if item:
            normalized.append(item)
    return normalized, False


def is_declared_arm_with_diagnostic_name(item, expected, checks):
    """完整名称已声明，且同轮证据排除了该项作为诊断的条件。"""
    if item not in expected:
        return False
    prefix, _, target = item.partition(":")
    if item.startswith(COVERAGE_CHECKS):
        return not all(coverage_target_possible(prefix, name, expected, checks) for name in target.split(","))
    return prefix == "没量到" and checks.get(target) == "PASS"


def verdict_diagnostic_positions(items, expected, checks):
    """同名时保留普通臂项，诊断至多占用生产者最后追加的一个位置。"""
    positions = {}
    for i, item in enumerate(items):
        if item.startswith((*COVERAGE_CHECKS, "没量到:")) and not is_declared_arm_with_diagnostic_name(
            item, expected, checks
        ):
            positions[item if item in expected else i] = i
    return set(positions.values())


class TerminalEvidence(NamedTuple):
    items: set[str]
    failed: set[str]
    unmeasured: set[str]
    partial: bool
    ambiguous: bool
    unconfirmed_drift: bool
    only_unmeasured: bool


def terminal_evidence(detail, status, expected, checks, count, independent, determinism, scan_names):
    terminal, ambiguous = verdict_items(detail, expected, checks, count, independent)
    diagnostics = verdict_diagnostic_positions(terminal, expected, checks)
    missing_at = next((i for i, item in enumerate(terminal)
                       if i in diagnostics and item.startswith(COVERAGE_CHECKS)), len(terminal))
    failure_items = terminal[:missing_at]
    named_checks = {item for i, item in enumerate(failure_items) if i not in diagnostics and item.startswith("没量到:")}
    unmeasured = {missing_arm_name(item, expected, checks) for i, item in enumerate(failure_items)
                  if i in diagnostics and item.startswith("没量到:")}
    # 具名检查和成功的复跑可排除独立缺测标签的来源。
    if checks and "no-arm-ran" in expected:
        named_checks.add("no-arm-ran")
    missing_repeat = "determinism-not-measured"
    valid_repeat = determinism is not None and determinism.has_valid_repeat
    # 独立缺测诊断只在没有有效复跑时追加，并且最多占用一个同名项。
    if missing_repeat in expected and failure_items.count(missing_repeat) > int(not valid_repeat):
        named_checks.add(missing_repeat)
    invalid_count = determinism.invalid_repeats if determinism is not None else None
    for item in expected.keys() & set(failure_items):
        if item.startswith("determinism-invalid:"):
            could_be_diagnostic = invalid_count is None or item == f"determinism-invalid:{invalid_count}"
            if failure_items.count(item) > int(could_be_diagnostic):
                named_checks.add(item)
    # 扫描诊断只解释一个同名项，重复项仍可证明已声明的普通臂有实测结果。
    scan_arm_failures = {name for name in scan_names & expected.keys() if failure_items.count(name) > 1}
    drift = determinism is not None and determinism.measured_drift
    # 独立检查至多占用一个裸名。摘要为 OK 或复跑全缺测时，独立检查不追加裸名。
    independent_failure = (
        determinism is not None and determinism.status == "DRIFT"
        and (valid_repeat or missing_repeat not in failure_items)
    )
    bare_count = failure_items.count("determinism")
    named_determinism = determinism is None or (
        "determinism" in expected and bare_count > int(independent_failure)
    )
    unconfirmed_drift = not drift and bool(bare_count) and (independent_failure or not named_determinism)
    # 跑臂器把覆盖诊断放在具名失败之后，诊断本身也可能包含逗号分隔的臂名。
    # 旧式终判可能仍按初测标记没量到，具名实测结果能确认该臂最终失败。
    failed = {arm for arm, state in checks.items() if state == "FAIL"}
    if status == "FAIL":
        failed.update(item for i, item in enumerate(failure_items)
                      if i not in diagnostics
                      and (item not in scan_names or item in scan_arm_failures)
                      and (item in named_checks or not is_unmeasured_check(item))
                      and (item != "determinism" or named_determinism)
                      and checks.get(item, "FAIL") == "FAIL")
    only_unmeasured = (bool(terminal) or ambiguous) and all(
        (is_unmeasured_check(item) and item not in named_checks)
        or (item == "determinism" and unconfirmed_drift)
        for item in terminal
    )
    return TerminalEvidence(set(terminal), failed, unmeasured, missing_at != len(terminal), ambiguous,
                            unconfirmed_drift, only_unmeasured)


def log_result(source, line, text, status, details, checks, expected, partial,
               *, unverified=(), scored=frozenset(), ordinary_verdict=False, determinism=None,
               scan_failures=(), unmeasured_count=None, independent=None):
    independent = independent or {}
    scan_names = {name for name, _, _ in scan_failures}
    readings = [terminal_evidence(detail, status, expected, checks, unmeasured_count, independent,
                                  determinism, scan_names) for detail in details]
    # 每种解释先按相同规则归类，只采用它们共同支持的实测失败与具名缺测。
    failed = set.intersection(*(reading.failed for reading in readings))
    unmeasured = set.intersection(*(reading.unmeasured for reading in readings))
    terminal = set.intersection(*(reading.items for reading in readings))
    partial = partial or any(reading.partial for reading in readings)
    ambiguous = any(reading.ambiguous for reading in readings)
    ambiguous_warning = len(readings) > 1
    drift = determinism is not None and determinism.measured_drift
    unconfirmed_drift = any(reading.unconfirmed_drift for reading in readings)
    basis = "%s:%d（%s）" % (source, line, text)
    if drift or unconfirmed_drift:
        basis += "；%s:%d（%s）" % (source, determinism.line, determinism.text)
    for _, scan_line, scan_text in scan_failures:
        basis += "；%s:%d（%s）" % (source, scan_line, scan_text)
    for item, (notice_line, notice) in independent.items():
        if item in terminal:
            basis += f"；{source}:{notice_line}（{notice}）"
    observed = checks.keys() | unmeasured | failed | scored
    complete = bool(expected) and complete_coverage(expected.keys(), observed) and not partial
    warning_note = "；终判告警后缀与臂名同形，具体臂名无法确认" if ambiguous_warning else ""
    if scan_names or drift or (failed and status != "UNDECIDABLE"):
        failure_labels = failed | scan_names
        if drift:
            failure_labels.add("determinism")
        return ArmResult("FAIL", basis + "；实测失败：" + "、".join(sorted(failure_labels)) + warning_note, complete,
                         observed_arms=frozenset(observed), partial=partial, blocks_pass=True)
    if status == "PASS" and complete and all(checks.get(arm) == "PASS" for arm in expected):
        passed_arms = frozenset(arm for arm, state in checks.items() if state == "PASS")
        return ArmResult("PASS", basis + "；完整通过", True, observed_arms=frozenset(observed),
                         passed_arms=passed_arms)
    explicit_unmeasured = (
        status == "UNDECIDABLE" or bool(terminal) or ambiguous or ambiguous_warning or "UNDECIDABLE" in checks.values()
    )
    missing = unmeasured | {arm for arm, state in checks.items() if state == "UNDECIDABLE"}
    reason = "；未测量：" + "、".join(sorted(missing)) if missing else "；缺少完整通过的臂证据"
    if ambiguous:
        reason += f"；{unmeasured_count} 项缺测，具体臂名无法确认"
    reason += warning_note
    if unconfirmed_drift:
        reason += "；未取得足以确认确定性漂移的分数"
    if unverified:
        reason += "；复用零分无法核实：" + "、".join(sorted(unverified))
    return ArmResult(
        "UNDECIDABLE", basis + reason, complete and explicit_unmeasured,
        observed_arms=frozenset(observed),
        passed_arms=frozenset(arm for arm, state in checks.items() if state == "PASS"),
        partial=partial,
        blocks_pass=partial or explicit_unmeasured or status != "PASS",
        explicit_unmeasured=explicit_unmeasured and not partial,
        text_only_unmeasured=ordinary_verdict and (
            status == "UNDECIDABLE"
            or (status == "FAIL" and not ambiguous_warning and readings[0].only_unmeasured)
        ),
    )


def score_checks(scores, expected, unmeasured, unverified):
    checks = {}
    for arm, score in scores.items():
        want = expected.get(arm)
        if arm in unmeasured or score is None:
            checks[arm] = "UNDECIDABLE"
        elif arm not in unverified and isinstance(score, (int, float)) and isinstance(want, (int, float)):
            checks[arm] = "PASS" if score == want else "FAIL"
    return checks


def logged_check_state(reward, status, *, missing=False, previous=None):
    if status == "OK":
        return "PASS"
    if reward == "None" or missing:
        return previous or "UNDECIDABLE"
    return "FAIL"


def determinism_missing_items(body):
    diagnostics = {}
    for line, entry in body:
        if invalid := ARM_INVALID_REPEAT_NOTICE.match(entry):
            diagnostics[f"determinism-invalid:{invalid[1]}"] = (line, entry)
        elif entry.startswith("一次有效的复跑都没有"):
            diagnostics["determinism-not-measured"] = (line, entry)
    return diagnostics


def missing_arm_name(item, expected, checks):
    arm = item.removeprefix("没量到:")
    return arm if arm in expected or arm in checks else arm.strip()


def verdict_arm_hints(expected, detail):
    if not any(arm != arm.strip() for arm in expected):
        return None
    items, _ = verdict_items(detail, expected, {})
    return {missing_arm_name(item, expected, {}) for item in items}


def logged_arm_name(entry, match, expected, hints, *, retry):
    if hints is None:
        return match[1].strip()
    delimiter = " 重测 reward=" if retry else " reward="
    field = entry[:match.start(2)].removesuffix(delimiter)
    # 初测有两格缩进并按十字符填充，重测有四格缩进而不填充。
    # 若两个声明键的填充列一样，可用终判排除与当前检查不符的候选。
    candidates = [arm for arm in expected if field == ("    " + arm if retry else "  " + arm.ljust(10))]
    if not candidates:
        return field if field in expected else match[1].strip()
    if len(candidates) > 1:
        candidates = [arm for arm in candidates if (arm in hints) != (match[3] == "OK")]
    return candidates[0] if len(candidates) == 1 else None


def verdict_details(match, expected, body):
    """按同轮证据确定 WARN 是单独后缀还是臂名原文。"""
    if match is None:
        return (None,)
    detail, warning = match[2], match["warning"]
    if detail is None or warning is None or any(ARM_OWNER_WARNING.match(entry) for _, entry in body):
        return (detail,)
    literal = detail + ")" + warning[:-1]
    observed = {}
    count = None
    for _, entry in body:
        if notice := ARM_UNMEASURED_COUNT.match(entry):
            count = int(notice[1])
        check = ARM_CHECK.fullmatch(entry)
        retry = ARM_RETRY.fullmatch(entry)
        if check or retry:
            arm, reward, status = (check or retry).group(1, 2, 3)
            arm = arm.strip()
            observed[arm] = logged_check_state(reward, status, missing=bool(check and check["missing"]),
                                               previous=observed.get(arm) if retry else None)

    independent = determinism_missing_items(body)

    def support(candidate):
        items, ambiguous = verdict_items(candidate, expected, observed, count, independent)
        agrees = count is not None and unmeasured_notice_agrees(items, ambiguous, expected, observed, count, independent)
        names = {missing_arm_name(item, expected, observed) for item in items}
        recorded = sum(observed.get(name) in ("FAIL", "UNDECIDABLE") for name in names)
        return agrees, recorded, len(names & expected.keys())

    ordinary_support, literal_support = support(detail), support(literal)
    if literal_support > ordinary_support:
        return (literal,)
    if literal_support == ordinary_support and any(literal_support):
        return detail, literal
    return (detail,)


def matches_unmeasured_notice(detail, expected, body):
    checks = {}
    count = None
    hints = verdict_arm_hints(expected, detail)
    for _, entry in body:
        if notice := ARM_UNMEASURED_COUNT.match(entry):
            count = int(notice[1])
        check = ARM_CHECK.fullmatch(entry)
        retry = ARM_RETRY.fullmatch(entry)
        if check or retry:
            match = check or retry
            arm = logged_arm_name(entry, match, expected, hints, retry=retry is not None)
            if arm is None:
                continue
            reward, status = match.group(2, 3)
            checks[arm] = logged_check_state(reward, status, missing=bool(check and check["missing"]),
                                             previous=checks.get(arm) if retry else None)
    independent = determinism_missing_items(body)
    items, ambiguous = verdict_items(detail, expected, checks, count, independent)
    return unmeasured_notice_agrees(items, ambiguous, expected, checks, count, independent)


def unmeasured_notice_agrees(items, ambiguous, expected, checks, count, independent):
    reported_missing = {missing_arm_name(item, expected, checks) for item in items if item.startswith("没量到:")}
    known_missing = {arm for arm, state in checks.items() if state == "UNDECIDABLE"}
    if independent.keys() - set(items) or known_missing - reported_missing:
        return False
    if any(checks.get(arm) == "PASS" for arm in reported_missing):
        return False
    return ambiguous or ((count is None or len(items) == count) and all(is_unmeasured_check(item) for item in items))


def owner_warning_matches(entry, verdict, expected, body):
    count = verdict["warning_count"]
    if count is None:
        return False
    _, separator, names = entry.partition("）：")
    if not separator:
        return True
    names = names.removesuffix(" —— 判分契约不许动分数通道的归属，交付前修掉")
    parts = names.split(",")
    supported = set(expected)
    hints = verdict_arm_hints(expected, None)
    for _, line in body:
        retry = ARM_RETRY.fullmatch(line)
        match = retry or ARM_CHECK.fullmatch(line)
        if match:
            arm = logged_arm_name(line, match, expected, hints, retry=retry is not None)
            if arm is not None:
                supported.add(arm)

    # 跑臂器直接拼接名称。只有声明或具名记录支持的完整名称才算一条臂。
    by_start = {}
    for arm in supported:
        arm_parts = arm.split(",")
        by_start.setdefault(arm_parts[0], []).append(arm_parts)
    counts = [set() for _ in range(len(parts) + 1)]
    counts[0].add(0)
    for start, part in enumerate(parts):
        for arm_parts in by_start.get(part, ()):
            end = start + len(arm_parts)
            if parts[start:end] == arm_parts:
                counts[end].update(value + 1 for value in counts[start])
    return count in {str(value) for value in counts[-1]}


def log_segments(log, expected):
    """先按生产者的标题、运行标识和终判划分段落，保留截断段的标识。"""
    run_id, header, body = None, False, []
    finish_stage = 0
    unmeasured_declared = determinism_missing = score_finishing = False
    other_arm_started = False
    lines = log.splitlines()
    for line, raw in enumerate(lines, 1):
        text = raw.strip()
        identity = ARM_RUN_ID.fullmatch(text)
        score_verdict = SCORE_VERDICT.fullmatch(text)
        stage = next((position for position, marker in enumerate(ARM_FINISH_MARKERS, 1)
                      if marker.match(text)), 0)
        text_verdict = ARM_VERDICT.fullmatch(text)
        verdict = text_verdict or score_verdict
        title = text.startswith("== 闸门版本 ")
        startup_abort = text.startswith(ARM_ABORT)
        score_fallback = text.startswith(SCORE_FALLBACK)
        arm_event = ARM_START.fullmatch(text) or ARM_EXIT.fullmatch(text)
        logged_check = ARM_CHECK.fullmatch(raw.rstrip()) or ARM_RETRY.fullmatch(raw.rstrip())
        measurement = arm_event or logged_check
        # 04 在普通臂阶段之前完成参考臂，归档也可能只留下参考臂的评测诊断。
        skipped_reference = REFERENCE_NO_SUBMISSION.fullmatch(text)
        invalid = SCORE_INVALID.match(text)
        reference = (skipped_reference or (arm_event and arm_event["arm"] in REFERENCE_ARMS)
                     or (invalid and invalid["evaluation"] and invalid[1] in REFERENCE_ARMS))
        score_warning = text.startswith(SCORE_UNMEASURED)
        score_diagnostic = invalid or skipped_reference or score_warning
        starts_next_run = (
            (identity and (run_id or body))
            or (title and (header or body))
            or ((startup_abort or score_fallback) and body)
            or (finish_stage and (measurement or score_verdict or score_diagnostic))
            or (0 < stage <= finish_stage)
            or (text_verdict and (
                # 属主告警与跑臂器终判成对出现。闸门根据回执补写的判词有自己的格式。
                (body and ARM_OWNER_WARNING.match(body[-1][1])
                 and not text_verdict["gate"]
                 and not owner_warning_matches(body[-1][1], text_verdict, expected, body))
                # 复跑缺测排除本轮 PASS；整轮缺测说明要求终判只有缺测项，且条数一致。
                or (unmeasured_declared or determinism_missing) and text_verdict["status"] == "PASS"
                or unmeasured_declared and text_verdict["status"] == "FAIL"
                and not any(matches_unmeasured_notice(detail, expected, body)
                            for detail in verdict_details(text_verdict, expected, body))
            ))
            or (score_finishing and (measurement or score_diagnostic))
            or (reference and other_arm_started)
        )
        if starts_next_run:
            yield run_id, body, None, bool(finish_stage)
            run_id, header, body = None, False, []
            finish_stage = 0
            unmeasured_declared = determinism_missing = score_finishing = False
            other_arm_started = False

        if identity:
            run_id = identity[1]
        elif title:
            header = True
        elif verdict or startup_abort:
            # 闸门补写的失败行是同段的正式终判，紧接着 stdout 的通过行。
            if verdict and verdict["status"] == "PASS" and line < len(lines) and GATE_FAILURE.fullmatch(lines[line].strip()):
                continue
            yield run_id, body, (line, text), bool(finish_stage)
            run_id, header, body = None, False, []
            finish_stage = 0
            unmeasured_declared = determinism_missing = score_finishing = False
            other_arm_started = False
        elif stage:
            finish_stage = stage
            unmeasured_declared |= text.startswith(ARM_UNMEASURED_NOTICE)
            determinism_missing |= ARM_DETERMINISM_MISSING.match(text) is not None
            body.append((line, text))
        elif measurement or score_diagnostic or score_fallback:
            body.append((line, raw.rstrip() if logged_check else text))
            # 04 在等待所有臂退出后打印缺测汇总，下一行分数终判仍属于该轮。
            score_finishing |= score_warning
            if (arm_event and not reference) or (invalid and invalid[1] not in REFERENCE_ARMS):
                other_arm_started = True

    if run_id or body:
        yield run_id, body, None, bool(finish_stage)


def parse_determinism_summary(line, entry, summary):
    try:
        # 列表的第一项是基准，其余是有效复跑；缺测基准在日志中写为 None。
        scores = json.loads(re.sub(r"\bNone\b", "null", summary["scores"]))
    except ValueError:
        scores = []
    valid = [type(score) is int or isinstance(score, float) and math.isfinite(score) for score in scores]
    measured = [score for score, is_valid in zip(scores, valid) if is_valid]
    status = summary["status"]
    drift = status == "DRIFT" and any(score != measured[0] for score in measured[1:])
    runs = int(summary["runs"])
    invalid_repeats = runs - len(scores) if 1 <= len(scores) <= runs and all(valid[1:]) else None
    return DeterminismSummary(line, entry, status, drift, status == "OK" or any(valid[1:]), invalid_repeats)


def log_segment_result(source, body, terminal, expected, *, measurements_finished, has_expectations):
    checks, unmeasured, partial = {}, set(), False
    fresh_completed, unverified_reuse = {}, set()
    attempt_missing, pending_prepare = set(), set()
    skipped_references = {}
    missing_notice = None
    unmeasured_count = None
    fallback_line = None
    mismatches, confirmed = {}, set()
    current_arm = None
    determinism = None
    verdict = ARM_VERDICT.fullmatch(terminal[1]) if terminal else None
    details = verdict_details(verdict, expected, body)
    ambiguous_warning = len(details) > 1
    hints = verdict_arm_hints(expected, details[0] if not ambiguous_warning else None)
    unnamed_failures = []
    for index, (line, entry) in enumerate(body):
        check = ARM_CHECK.fullmatch(entry)
        retry = ARM_RETRY.fullmatch(entry)
        scope = ARM_SCOPE.fullmatch(entry)
        invalid = SCORE_INVALID.match(entry)
        start = ARM_START.fullmatch(entry)
        if check or retry:
            match = check or retry
            arm = logged_arm_name(entry, match, expected, hints, retry=retry is not None)
            reward, status = match.group(2, 3)
            if arm is None:
                # 填充列不能确认臂名时，有效分数仍能确认实测不匹配。
                if terminal is None and check and logged_check_state(reward, status, missing=bool(check["missing"])) == "FAIL":
                    next_entry = body[index + 1][1] if index + 1 < len(body) else ""
                    next_retry = ARM_RETRY.fullmatch(next_entry)
                    retry_arm = (logged_arm_name(next_entry, next_retry, expected, hints, retry=True)
                                 if next_retry else None)
                    same_retry = (retry_arm is not None
                                  and entry[:match.start(2)] == "  " + retry_arm.ljust(10) + " reward=")
                    # 同段的下一条初测已越过当前检查及其重测，即使两个字段同宽。
                    finished = (same_retry or ARM_CHECK.fullmatch(next_entry) or measurements_finished
                                or not match[1].strip().startswith("solution"))
                    if finished and not (same_retry and next_retry[3] == "OK"):
                        unnamed_failures.append((line, entry.strip()))
                continue
            if arm != current_arm and current_arm in mismatches:
                # 共享跑臂器在进入下一臂前就完成当前臂的重测和对账。
                confirmed.add(current_arm)
            current_arm = arm
        if check:
            mismatches.pop(arm, None)
            confirmed.discard(arm)
            checks[arm] = logged_check_state(reward, status, missing=bool(check["missing"]))
            if checks[arm] == "FAIL":
                mismatches[arm] = (line, entry.strip())
        elif retry:
            confirmed.discard(arm)
            checks[arm] = logged_check_state(reward, status, previous=checks.get(arm))
            if checks[arm] == "PASS":
                mismatches.pop(arm, None)
            elif reward != "None":
                mismatches[arm] = (line, entry.strip())
            if arm in mismatches:
                # 重测仅有一次。无分重测也结束该臂检查，保留实测初测的不匹配。
                confirmed.add(arm)
        elif start:
            arm = start["arm"]
            if start["reuse"]:
                # 新测会清除旧文件，随后复用说明此次留下了非空文件。
                # 缺测与否由诊断和分数摘要确认，退出码只标记评测已结束。
                if not fresh_completed.get(arm):
                    unverified_reuse.add(arm)
            else:
                fresh_completed[arm] = False
                skipped_references.pop(arm, None)
                unverified_reuse.discard(arm)
                # 04 的构造诊断先于启动行，只有紧接本次启动的诊断应随新测保留。
                attempt_missing.discard(arm)
                if arm in pending_prepare:
                    pending_prepare.remove(arm)
                    attempt_missing.add(arm)
        elif exit_line := ARM_EXIT.fullmatch(entry):
            arm = exit_line["arm"]
            if arm in fresh_completed:
                fresh_completed[arm] = True
        elif skipped_reference := REFERENCE_NO_SUBMISSION.fullmatch(entry):
            skipped_references[skipped_reference["arm"]] = (line, entry)
        elif scope:
            partial = int(scope[1]) < int(scope[2])
        elif entry.startswith(SCORE_FALLBACK):
            fallback_line = line
        elif summary := ARM_DETERMINISM.fullmatch(entry):
            determinism = parse_determinism_summary(line, entry, summary)
        elif invalid:
            (attempt_missing if invalid["evaluation"] else pending_prepare).add(invalid[1])
        elif notice := ARM_UNMEASURED_COUNT.match(entry):
            missing_notice = (line, entry)
            unmeasured_count = int(notice[1])
        elif entry.startswith(ARM_UNMEASURED_NOTICE) or ARM_DETERMINISM_MISSING.match(entry):
            missing_notice = (line, entry)
        elif entry.startswith(SCORE_UNMEASURED):
            unmeasured.update(entry.removeprefix(SCORE_UNMEASURED).split())

    unmeasured.update(attempt_missing, pending_prepare, skipped_references)
    reference_basis = "".join(f"；{source}:{line}（{entry}）" for line, entry in skipped_references.values())
    scan_failures = [(name, line, entry) for line, entry in body
                     for name, pattern in ARM_SCAN_FAILURES.items() if pattern.match(entry)]
    if terminal is None:
        passed = frozenset(arm for arm, state in checks.items() if state == "PASS")
        # 逐臂缺测还可能被重测更新。04 的具名诊断则明确标记占位分数。
        measured = {arm for arm, state in checks.items() if state != "UNDECIDABLE"}
        # 实测不符的普通臂无需重测；仍待重测的参考臂不算最终失败。
        failures = [(line, entry) for arm, (line, entry) in mismatches.items()
                    if measurements_finished or arm in confirmed or not arm.startswith("solution")]
        if determinism is not None and determinism.measured_drift:
            failures.append((determinism.line, determinism.text))
        failures.extend((line, entry) for _, line, entry in scan_failures)
        failures.extend(unnamed_failures)
        if failures:
            basis = "；".join("%s:%d（%s）" % (source, line, entry) for line, entry in failures)
            return ArmResult("FAIL", basis + "；实测失败", observed_arms=frozenset(measured | unmeasured),
                             passed_arms=passed, partial=partial, blocks_pass=True,
                             explicit_unmeasured=bool(unmeasured), truncated=True)
        initial_mismatches = frozenset(mismatches)
        notice = missing_notice
        observed = (checks.keys() if notice else measured) | unmeasured
        if notice:
            basis = "%s:%d（%s）" % (source, *notice)
        else:
            basis = source + "：本段缺少臂终判"
        if passed:
            basis += "；具名通过：" + "、".join(sorted(passed))
        if unmeasured:
            basis += "；未测量：" + "、".join(sorted(unmeasured))
        if initial_mismatches:
            basis += "；初测不匹配：" + "、".join(sorted(initial_mismatches))
        if partial:
            basis += "；范围提示确认只运行子集"
        complete = bool(notice and notice[1].startswith(ARM_UNMEASURED_NOTICE)
                        and expected and not partial and complete_coverage(expected.keys(), observed))
        return ArmResult(
            "UNDECIDABLE", basis + reference_basis, complete=complete,
            observed_arms=frozenset(observed), passed_arms=passed, partial=partial,
            blocks_pass=partial or bool(unmeasured or notice),
            explicit_unmeasured=bool(unmeasured or notice), truncated=True,
            text_only_unmeasured=bool(notice) and not unmeasured,
            initial_mismatches=initial_mismatches,
        )

    line, text = terminal
    basis = "%s:%d（%s）" % (source, line, text)
    if text.startswith(ARM_ABORT):
        return ArmResult("UNDECIDABLE", basis)
    if GATE_FAILURE.fullmatch(text):
        return ArmResult("FAIL", basis + "；正式回执失败")

    score_verdict = SCORE_VERDICT.fullmatch(text)
    if score_verdict:
        score_json, status = score_verdict.groups()
        try:
            scores = json.loads(score_json)
        except ValueError:
            return ArmResult("UNDECIDABLE", basis + "；无法读取具名分数")
        # 04 的汇总自带覆盖范围。只有缓存时间的零分可能是未重放诊断的占位分。
        unverified = {arm for arm in unverified_reuse - unmeasured if scores.get(arm) == 0}
        fallback_used = fallback_line is not None and not has_expectations
        if fallback_used:
            expected = SCORE_FALLBACK_EXPECTED
        checks = score_checks(scores, expected, unmeasured, unverified)
        checks.update(dict.fromkeys(skipped_references, "UNDECIDABLE"))
        # 没有本地期望分时，具名实测分数仍能证明该臂有结果。
        scored = {arm for arm, score in scores.items()
                  if arm not in unverified and isinstance(score, (int, float))}
        result = log_result(source, line, text, status, (None,), checks, expected, False,
                            unverified=unverified, scored=scored)
        if fallback_used:
            result = result._replace(basis=f"{result.basis}；{source}:{fallback_line}（旧四臂回退期望）")
        return result._replace(basis=result.basis + reference_basis)

    status = verdict["status"]
    return log_result(source, line, text, status, details, checks, expected, partial,
                      ordinary_verdict=not unmeasured, determinism=determinism, scan_failures=scan_failures,
                      unmeasured_count=unmeasured_count, independent=determinism_missing_items(body))


def unordered_result(results):
    if not results:
        return None
    failed = next((result for result in results if result.state == "FAIL"), None)
    passed = next((result for result in results if result.state == "PASS"), None)
    if failed and passed:
        return ArmResult("FAIL", "证据冲突，跨文件运行顺序无法确认，按明确失败归类；%s；%s"
                         % (failed.basis, passed.basis))
    return failed or passed or next((result for result in results if result.complete), results[0])


def same_run_result(evidence):
    if len(evidence) == 1:
        return evidence[0]

    # 同次运行先核对所有来源的范围和具名证据，再应用正式判词。
    required = set().union(*(item.required_arms for item in evidence))
    observed = set().union(*(item.observed_arms for item in evidence))
    passed = set().union(*(item.passed_arms for item in evidence))
    complete = (bool(required) and complete_coverage(required, observed)
                and not any(item.partial for item in evidence))
    basis = "；同次证据：".join(item.basis for item in evidence)

    if any(item.verdict == "FAIL" for item in evidence):
        if any(item.verdict == "PASS" and item.state == "PASS" for item in evidence):
            basis = "同次运行的正式回执判词冲突，按明确失败归类；" + basis
        return ArmResult("FAIL", basis, complete)
    if any(item.verdict == "UNDECIDABLE" for item in evidence):
        return ArmResult("UNDECIDABLE", basis, complete)

    if complete:
        formal_pass = any(item.verdict == "PASS" and item.state == "PASS" for item in evidence)
        if formal_pass and not any(item.explicit_unmeasured and not item.text_only_unmeasured
                                   for item in evidence):
            if any(item.text_only_unmeasured for item in evidence):
                basis = "采用同次正式回执的完整通过；" + basis
            return ArmResult("PASS", basis, True)
        # 同次回执可以共同确认通过。截断段的通过记录须有正式 PASS 确认。
        concluded_passes = set().union(*(item.passed_arms for item in evidence if not item.truncated))
        pass_conclusion = any(item.verdict == "PASS" for item in evidence) or required <= concluded_passes
        initial_mismatches = set().union(*(item.initial_mismatches for item in evidence))
        # 同次回执的具名 ok:true 已给出最终结果，初测不匹配仍保留在依据中。
        if (pass_conclusion and required <= passed and initial_mismatches <= concluded_passes
                and not any(item.blocks_pass for item in evidence)):
            return ArmResult("PASS", basis, True)

    if any(item.state == "FAIL" for item in evidence):
        if any(item.state == "PASS" for item in evidence):
            basis = "同次证据冲突，按明确失败归类；" + basis
        return ArmResult("FAIL", basis, complete)
    # 具名缺测能否定占位分数，仍需已结束的运行才能替换旧结果。
    conclusion = any(item.complete or item.verdict == "PASS"
                     or (item.explicit_unmeasured and not item.truncated) for item in evidence)
    complete &= conclusion and any(item.explicit_unmeasured or item.complete for item in evidence)
    return ArmResult("UNDECIDABLE", basis, complete)


def arm_result(d, log_name, log):
    expected, has_expectations = arm_expectations(d)
    runs = list(log_segments(log, expected))
    by_id = {}
    unordered = []
    for source in ARM_RECEIPTS:
        receipt = jload(os.path.join(d, source))
        if not isinstance(receipt, dict) or not receipt:
            continue
        saved = receipt_result(source, receipt, expected)
        run_id = receipt.get("run_id")
        if isinstance(run_id, str) and run_id.strip():
            by_id.setdefault(run_id, []).append(saved)
        else:
            unordered.append(saved)

    linked = {}
    for run_id, receipts in by_id.items():
        # 固定路径可能被覆写。共享标识指向同一运行，重复的日志标识则无法定位。
        matches = [i for i, (key, *_) in enumerate(runs) if key == run_id]
        if len(matches) > 1:
            unordered.extend(receipts)
        elif matches:
            linked[matches[0]] = [
                result._replace(basis=result.basis + "（关联 %s，run_id=%s）" % (log_name, run_id))
                for result in receipts
            ]
        else:
            unordered.append(same_run_result(receipts))

    latest = None
    for i, (_, body, terminal, finishing) in enumerate(runs):
        observed = log_segment_result(log_name, body, terminal, expected,
                                      measurements_finished=finishing, has_expectations=has_expectations)
        result = same_run_result([*linked.get(i, []), observed])
        if latest is None or result.complete or result.state == "FAIL":
            latest = result
    if latest:
        unordered.append(latest)
    return unordered_result(unordered) or ArmResult(
        "UNDECIDABLE", log_name + "：缺少可核对的臂证据" if log.strip() else "缺少臂证据")


def pkg_facts(d):
    meta = jload(os.path.join(d, "meta.json"))
    img = jload(os.path.join(d, "environment", "IMAGE.json"))
    name = os.path.basename(d.rstrip("/"))
    gate = rd(os.path.join(os.path.dirname(d.rstrip("/")), name + ".gate.txt"))
    log_name = name + ".arms.txt"
    armtxt = rd(os.path.join(os.path.dirname(d.rstrip("/")), log_name), strip=False)
    arms = arm_result(d, log_name, armtxt)
    gate_ok = ("OVERALL PASS" in gate) if gate else None
    return {
        "pkg": name,
        "task_id": meta.get("task_id") or "",
        "category": meta.get("category") or "",
        "subtype": meta.get("subtype") or "",
        "judge": meta.get("judge") or "",
        "lang": ",".join(meta.get("language") or []),
        "active_tests": meta.get("active_tests"),
        "branches": meta.get("branches"),
        "test_functions": meta.get("test_functions"),
        "max_share": meta.get("max_single_function_share"),
        "image_id": (img.get("id") or meta.get("image_id") or "")[:19],
        "derived_from": (img.get("derived_from") or "")[:19],
        "has_image": os.path.exists(os.path.join(d, "environment", "image.tar.gz")),
        "gate_ok": gate_ok, "arm_status": arms.state, "arm_basis": arms.basis,
        "size_gb": round(du(d) / 1e9, 2),
        "path": d,
    }


def mark(v):
    return {True: "绿", False: "**红**", None: "没跑"}[v]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    root = os.path.abspath(a.root)
    cats = sorted(d for d in os.listdir(root)
                  if os.path.isdir(os.path.join(root, d))
                  and (os.path.isdir(os.path.join(root, d, "lines"))
                       or os.path.isdir(os.path.join(root, d, "packages"))))
    if not cats:
        sys.exit("在 %s 下没找到任何「有 lines/ 或 packages/ 的类别目录」" % root)

    md = ["# 质检清单 · %s" % time.strftime("%F %T"), "",
          "这份是**从盘上已有的结论汇总出来的**，不重跑任何东西。所以「没跑」就是没跑，不是绿。", "",
          "## 两种线，别混着看", "",
          "| | 线名 | 怎么来的 | 出来的东西 |",
          "|---|---|---|---|",
          "| **主线** | 没有后缀 | 候选阶段一轮轮对抗收敛，复核方说 CONVERGED 才进实现阶段 | **可验收**的题 |",
          "| **smoke 线** | `…-smoke` | 协调方拿**还没收敛**的候选直接开实现阶段 | **管线证明**：这一类的第二阶段能不能跑到底 |",
          "",
          "smoke 线存在的理由：九类的第二阶段（实现 → 交付 → 闸门 → 存在性证明）长期没被真 agent 跑过，"
          "而等主线收敛要很多轮。所以分两轨跑。**smoke 线的包闸门过了也不等于题合格** —— "
          "它的候选带着复核方点出来的 MUST-FIX。质检时请按这张表的「线」一列区分。", "",
          "| 类别 | 线 | 已出判决 | 题包 | 格式绿 | 臂失败 | 臂未测量 | 臂通过 |", "|---|---:|---|---:|---:|---:|---:|---:|"]
    detail = []
    tally = []
    for cat in cats:
        lines = [line_facts(x) for x in sorted(glob.glob(os.path.join(root, cat, "lines", "*")))
                 if os.path.isdir(x)]
        pkgs = [pkg_facts(x) for x in sorted(glob.glob(os.path.join(root, cat, "packages", "*")))
                if os.path.isdir(x) and os.path.exists(os.path.join(x, "task.toml"))]
        # 判决只数主线的：smoke 线是主线的克隆，它带着同一份 review/ 历史，
        # 一起数就会把同一个判决记两遍。
        vcount = {}
        for l in lines:
            if l["line"].endswith("-smoke"):
                continue
            for v in l["verdicts"]:
                k = v.rsplit("-", 1)[1]
                vcount[k] = vcount.get(k, 0) + 1
        g = sum(1 for p in pkgs if p["gate_ok"])
        arm_counts = tuple(sum(p["arm_status"] == state for p in pkgs) for state in ARM_STATES)
        md.append("| %s | %d | %s | %d | %d | %d | %d | %d |"
                  % (cat, len(lines),
                     ", ".join("%s×%d" % kv for kv in sorted(vcount.items())) or "—",
                     len(pkgs), g, *arm_counts))
        tally.append((len(lines), len(pkgs), g, *arm_counts))

        detail += ["", "## %s" % cat, ""]
        if lines:
            detail += ["### 线（%d 条）" % len(lines), "",
                       "| 线 | 轨 | 状态 | 轮 | 判决 | 轨迹 MB | 闸门产物 |",
                       "|---|---|---|---:|---|---:|---|"]
            for l in lines:
                flag = "暂停" if l["paused"] else ("停了" if l["stopped"] else l["state"])
                kind = "**smoke**" if l["line"].endswith("-smoke") else "主线"
                detail.append("| `%s` | %s | %s %s | d%s/i%s | %s | %s | %s |"
                              % (l["line"], kind, flag, l["detail"], l["round"], l["iround"],
                                 ", ".join(l["verdicts"]) or "—", l["transcript_mb"],
                                 ", ".join(l["gates"][:3]) or "—"))
        if pkgs:
            detail += ["", "### 题包（%d 个）" % len(pkgs), "",
                       "| 题包 | 语言 | 判定 | 计分用例 | 分支 | 单函数上限 | 成品镜像 | derived_from | 格式 | 臂状态 | 臂依据 | GB |",
                       "|---|---|---|---:|---:|---:|---|---|---|---|---|---:|"]
            for p in pkgs:
                basis = " ".join(p["arm_basis"].splitlines()).replace("|", r"\|")
                detail.append("| `%s` | %s | %s | %s | %s | %s | %s | `%s` | %s | %s | %s | %s |"
                              % (p["pkg"], p["lang"], p["judge"], p["active_tests"], p["branches"],
                                 p["max_share"], "随包" if p["has_image"] else "**缺**",
                                 p["derived_from"] or "**缺**", mark(p["gate_ok"]), ARM_LABELS[p["arm_status"]],
                                 basis, p["size_gb"]))
            bad = [p for p in pkgs if p["gate_ok"] is False]
            if bad:
                detail += ["", "**格式闸门失败：**", ""]
                for p in bad:
                    detail.append("- `%s`：见 `%s.gate.txt`" % (p["pkg"], p["pkg"]))

    totals = tuple(sum(column) for column in zip(*tally))
    md += ["", "合计：%d 类，%d 条线，%d 个题包（格式绿 %d / 臂失败 %d / 臂未测量 %d / 臂通过 %d）"
           % (len(tally), *totals)]
    md += ["", "## 验收一道题，跑这四条", "",
           "下面每一条都**不信任何自报的数字**，全部从题包现场重算或重跑。`$PKG` 换成题包目录。", "",
           "```bash",
           "# 1 格式：Harbor 必需文件、task.toml 字段、隐藏判据有没有泄漏、自报数字能不能重算出来、校验和",
           "python3 core/tools/check_delivery.py $PKG --quality adapters/<类>/quality.toml",
           "",
           "# 2 存在性证明：参考解必须满分、空解必须零分、这一类特有的作弊路径必须零分，",
           "#   并且参考解重复跑分数一样（判据里有时间/随机/并发依赖就会在这里露出来）",
           "python3 core/tools/run_arms.py $PKG --runs 3",
           "",
           "# 3 泄漏：求解者那一层里不许有上游源码树、上游 git 历史、隐藏判据、免密 sudo；镜像要单层",
           "bash core/tools/leakscan.sh $PKG",
           "",
           "# 4 成品镜像真的能装：在一台没有它的机器上先装镜像，再核对 id（比 id 不比 tag）",
           "bash $PKG/environment/load.sh && python3 core/tools/ensure_image.sh $PKG",
           "```", "",
           "**人要看、程序判不了的那几件**（按踩过的坑排）：", "",
           "1. **题面有没有替求解者把题解了** —— 判据点能不能从题面推出来是必须的，"
           "但题面不许直接给答案，也不许复述难度（「这题很难」不是信息）。",
           "2. **分数压在哪里** —— `meta.json` 的 `max_single_function_share` 只管单个函数；"
           "还要看分数是不是压在几个同类行为上（30 个点 × 10 条参数化是对的，3 个点 × 100 条不是）。",
           "3. **`spec` 还是 `invented`** —— 背公开规范就能写对的部分占多少。超了上限的题，"
           "考的是模型记不记得标准，不是能不能做工程。",
           "4. **闭卷探针命中了什么** —— 看周期包里的探针原文，不要只看作者摘出来的「漏掉的那些」。",
           "5. **「认真读者」基线给的材料** —— 必须和交付物一字不差。多给了设计笔记、少给了随包规格，"
           "这个基线就不是测量。",
           ""]
    md += detail
    out = a.out or os.path.join(root, "QC-INDEX.md")
    open(out, "w", encoding="utf-8").write("\n".join(md) + "\n")
    # 终端只打摘要（逐类明细在文件里）。不要按行数切 —— 表头长度一改就会把表切掉半张。
    print("\n".join(md))
    print("\n写了 %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
