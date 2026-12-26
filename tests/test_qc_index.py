import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "qc_index.py"
EXPECTED = {"solution": 1.0, "empty": 0.0}
PASSED = {"solution": {"ok": True}, "empty": {"ok": True}}
FAILED = {"solution": {"ok": False, "valid": True, "reward": 0.0}, "empty": {"ok": True}}
SOLUTION_OK = "solution reward=1.0 expected=1.0 OK\n"
EMPTY_OK = "empty reward=0.0 expected=0.0 OK\n"
SOLUTION_FAIL = "solution reward=0.0 expected=1.0 MISMATCH\n"
PASS_LOG = SOLUTION_OK + EMPTY_OK + "verdict=PASS\n"
FAIL_LOG = SOLUTION_FAIL + EMPTY_OK + "verdict=FAIL(solution)\n"
UNMEASURED_LOG = (
    "solution reward=None expected=1.0 MISMATCH (没量到: image_missing)\n"
    "    solution 没量到 —— 重测一次（排除负载/环境造成的假阴性）\n"
    "    solution 重测 reward=None     还是 MISMATCH\n"
    + EMPTY_OK
    + "verdict=FAIL(没量到:solution)\n"
)


class QcIndexTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "input"
        self.root.mkdir()
        self.output = Path(temp.name) / "report.md"

    def package(self, name, receipt=None, log="", category="demo", expected=EXPECTED):
        pkg = self.root / category / "packages" / name
        pkg.mkdir(parents=True)
        (pkg / "task.toml").touch()
        if expected is not None:
            (pkg / "arms").mkdir()
            (pkg / "arms/EXPECTED.json").write_text(json.dumps(expected), encoding="utf-8")
        if receipt is not None:
            (pkg / "evidence").mkdir()
            (pkg / "evidence/arms.json").write_text(json.dumps(receipt), encoding="utf-8")
        if log:
            pkg.with_name(name + ".arms.txt").write_text(log, encoding="utf-8")
        return pkg

    def index(self, python_args=None):
        args = [str(SCRIPT)] if python_args is None else [*python_args, str(SCRIPT)]
        subprocess.run([sys.executable, *args, "--root", str(self.root), "--out", str(self.output)],
                       check=True, capture_output=True, text=True)
        return self.output.read_text(encoding="utf-8")

    def row(self, report, title):
        prefix = f"| {title} |"
        rows = [line for line in report.splitlines() if line.startswith(prefix)]
        self.assertEqual(len(rows), 1, (title, report))
        return [field.strip() for field in rows[0].strip("|").split("|")]

    def detail(self, report, name, state, *evidence):
        fields = self.row(report, f"`{name}`")
        self.assertEqual(fields[9], state)
        for item in evidence:
            self.assertIn(item, fields[10])

    def totals(self, report, category_counts, overall):
        for category, counts in category_counts.items():
            fields = self.row(report, category)
            self.assertEqual(tuple(map(int, fields[-3:])), counts)
            self.assertEqual(int(fields[3]), sum(counts))
        match = re.search(r"合计：\d+ 类，\d+ 条线，(\d+) 个题包（格式绿 \d+ / "
                          r"臂失败 (\d+) / 臂未测量 (\d+) / 臂通过 (\d+)）", report)
        self.assertIsNotNone(match, report)
        self.assertEqual(tuple(map(int, match.groups())), (sum(overall), *overall))

    def test_triage_counts_and_receipt_basis(self):
        cases = {
            "compat-fail": ({"solution": {"ok": False}}, "失败", "solution"),
            "native-fail": ({"verdict": "FAIL", "arms": FAILED}, "失败", "solution"),
            "missing": (None, "未测量", "缺少臂证据"),
            "native-unmeasured": ({"verdict": "UNDECIDABLE", "arms": {}}, "未测量", "UNDECIDABLE"),
            "compat-pass": (PASSED, "通过", "evidence/arms.json"),
            "native-pass": ({"verdict": "PASS", "arms": PASSED}, "通过", "evidence/arms.json"),
        }
        for name, (receipt, _, _) in cases.items():
            self.package(name, receipt)
        report = self.index()
        self.totals(report, {"demo": (2, 2, 2)}, (2, 2, 2))
        for name, (_, state, evidence) in cases.items():
            self.detail(report, name, state, evidence)
        for name in list(cases)[3:]:
            pkg = self.root / "demo" / "packages" / name
            dest = self.root / "second" / "packages" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            pkg.rename(dest)
        self.totals(self.index(), {"demo": (2, 1, 0), "second": (0, 1, 2)}, (2, 2, 2))

    def test_partial_and_unmeasured_receipts(self):
        self.package("compat-partial", {"solution": {"ok": True}})
        self.package("compat-empty", {})
        self.package("compat-unmeasured", {"solution": {"ok": False, "valid": False}})
        self.package("compat-standalone", {"solution": {"ok": True}}, expected=None)
        self.package("native-partial", {"verdict": "PASS", "requested": ["solution"],
                                       "all_declared": list(EXPECTED), "arms": {"solution": {"ok": True}}})
        self.package("partial-fail", {"solution": {"ok": False}, "not_run": ["empty"]})
        self.package("missing-record", {"verdict": "PASS", "ran": list(EXPECTED),
                                        "arms": {"solution": {"ok": True}}}, expected=None)
        self.package("empty-pass", {"verdict": "PASS", "arms": {}})
        report = self.index()
        for name in ("compat-partial", "compat-empty", "compat-unmeasured",
                     "native-partial", "empty-pass", "missing-record"):
            self.detail(report, name, "未测量")
        self.detail(report, "compat-standalone", "通过")
        self.detail(report, "partial-fail", "失败", "solution")
        self.totals(report, {"demo": (1, 6, 1)}, (1, 6, 1))

    def test_log_retry_final_results(self):
        self.package("retry-pass", log=SOLUTION_FAIL + "    solution 重测 reward=1.0      OK\n"
                     + EMPTY_OK + "verdict=PASS\n")
        self.package("retry-fail", log=SOLUTION_FAIL + "    solution 重测 reward=0.0      还是 MISMATCH\n"
                     + EMPTY_OK + "verdict=FAIL(solution)\n")
        report = self.index()
        self.detail(report, "retry-pass", "通过", "retry-pass.arms.txt:4")
        self.detail(report, "retry-fail", "失败", "retry-fail.arms.txt:4", "solution")
        self.totals(report, {"demo": (1, 0, 1)}, (1, 0, 1))

    def test_log_unmeasured_and_incomplete(self):
        self.package("unmeasured", log=UNMEASURED_LOG)
        self.package("isolated-pass", log="verdict=PASS\n")
        self.package("partial", log=SOLUTION_OK + "verdict=PASS\n")
        self.package("subset", log=SOLUTION_OK + EMPTY_OK
                     + "  这次只跑请求的 2 条（EXPECTED.json 共 3 条）—— 按请求的那一组对账\n"
                     + "verdict=PASS\n")
        self.package("not-run", log="verdict=FAIL(not-run:solution,empty)\n")
        report = self.index()
        for name in ("unmeasured", "isolated-pass", "partial", "subset", "not-run"):
            self.detail(report, name, "未测量", name + ".arms.txt")
        self.totals(report, {"demo": (0, 5, 0)}, (0, 5, 0))

    def test_ordered_log_runs(self):
        self.package("later-pass", log=FAIL_LOG + PASS_LOG)
        self.package("later-partial", log=FAIL_LOG + SOLUTION_OK + "verdict=PASS\n")
        self.package("later-truncated", log=FAIL_LOG + SOLUTION_OK + EMPTY_OK)
        self.package("split-pass", log=FAIL_LOG + SOLUTION_OK + "verdict=PASS\n"
                     + EMPTY_OK + "verdict=PASS\n")
        self.package("later-fail", log=PASS_LOG + SOLUTION_FAIL + "verdict=FAIL(solution)\n")
        self.package("later-unmeasured", log=PASS_LOG + UNMEASURED_LOG)
        report = self.index()
        self.detail(report, "later-pass", "通过", "later-pass.arms.txt:6")
        for name in ("later-partial", "later-truncated", "split-pass", "later-fail"):
            self.detail(report, name, "失败", name + ".arms.txt", "solution")
        self.detail(report, "later-unmeasured", "未测量", "later-unmeasured.arms.txt")
        self.totals(report, {"demo": (4, 1, 1)}, (4, 1, 1))

    def test_unordered_conflict_uses_failed_receipt_once(self):
        receipt = {"verdict": "FAIL", "arms": FAILED, "mismatched": ["solution"]}
        pkg = self.package("conflict", receipt,
                           log=SOLUTION_FAIL + EMPTY_OK + "证据已写进包：conflict/evidence/arms\n"
                           + "verdict=FAIL(solution)\n" + PASS_LOG)
        current = pkg / "evidence/arms.json"
        log = pkg.with_name("conflict.arms.txt")
        archived_time = (1_600_000_000, 1_600_000_000)
        os.utime(log, archived_time)
        data = current.read_bytes()
        for _ in range(2):
            current.write_bytes(data)
            os.utime(current, archived_time)
            report = self.index()
            self.detail(report, "conflict", "失败", "冲突", "顺序无法确认", "evidence/arms.json：失败",
                        "conflict.arms.txt:7（verdict=PASS）")
            self.totals(report, {"demo": (1, 0, 0)}, (1, 0, 0))

    def test_identified_receipt_replaces_only_its_log_run(self):
        self.package("later-pass", {"verdict": "FAIL", "run_id": "first", "arms": FAILED},
                     log="run_id=first\n" + FAIL_LOG + PASS_LOG)
        self.package("same-unmeasured", {"verdict": "UNDECIDABLE", "run_id": "trial",
                                       "arms": {"solution": {"ok": False, "valid": False}, "empty": {"ok": True}}},
                     log="run_id=trial\n" + UNMEASURED_LOG)
        self.package("duplicate-id", {"verdict": "FAIL", "run_id": "repeat", "arms": FAILED},
                     log="run_id=repeat\n" + FAIL_LOG + "run_id=repeat\n" + PASS_LOG)
        self.package("formal-authority", {"verdict": "UNDECIDABLE", "run_id": "trial",
                                        "arms": {"solution": {"ok": False, "valid": False}, "empty": {"ok": True}}},
                     log="run_id=trial\n" + FAIL_LOG)
        report = self.index()
        self.detail(report, "later-pass", "通过", "later-pass.arms.txt:7")
        self.detail(report, "same-unmeasured", "未测量", "UNDECIDABLE", "run_id=trial")
        self.detail(report, "duplicate-id", "失败", "证据冲突")
        self.detail(report, "formal-authority", "未测量", "UNDECIDABLE", "run_id=trial")
        self.totals(report, {"demo": (1, 2, 1)}, (1, 2, 1))

    def test_run_identity_keeps_colons_and_requires_a_unique_exact_match(self):
        run_id = "2026-12-11T12:00:00Z"
        receipt = {"verdict": "FAIL", "run_id": run_id, "arms": FAILED}
        first = f"run_id={run_id}\n" + FAIL_LOG
        self.package("timestamp-id", receipt, first + PASS_LOG)
        self.package("different-id", receipt, first.replace("00Z", "01Z") + PASS_LOG)
        self.package("duplicate-timestamp", receipt, first + f"== run_id: {run_id}\n" + PASS_LOG)
        self.package("plain-id", {**receipt, "run_id": "run-20261211T120000Z"},
                     first.replace(run_id, "run-20261211T120000Z") + PASS_LOG)
        report = self.index()
        for name in ("timestamp-id", "plain-id"):
            with self.subTest(name=name):
                self.detail(report, name, "通过", f"{name}.arms.txt:7（verdict=PASS）")
        for name in ("different-id", "duplicate-timestamp"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", "证据冲突", "evidence/arms.json", f"{name}.arms.txt")
        self.totals(report, {"demo": (2, 0, 2)}, (2, 0, 2))

    def test_expected_invalid_passes_in_all_formats(self):
        expected = {"solution": 1.0, "force-invalid": {"reward": 0.0, "valid": False}}
        arms = {"solution": {"ok": True, "valid": True, "reward": 1.0},
                "force-invalid": {"ok": True, "valid": False, "reward": None}}
        self.package("compat-expected-invalid", arms, expected=expected)
        self.package("formal-expected-invalid", {"verdict": "PASS", "arms": arms}, expected=expected)
        self.package("log-expected-invalid", expected=expected,
                     log=SOLUTION_OK + "force-invalid reward=None expected={'reward': 0.0, 'valid': False} "
                     "OK (没量到: expected invalid)\nverdict=PASS\n")
        report = self.index()
        self.totals(report, {"demo": (0, 0, 3)}, (0, 0, 3))

    def test_gate_supplied_pass_requires_full_coverage(self):
        terminal = "verdict=PASS（判决取自 gates/i4-arms/arms.json；stdout 被截断，pass_re 没匹配上）\n"
        self.package("gate-pass", log=SOLUTION_OK + EMPTY_OK + terminal)
        self.package("gate-partial", log=FAIL_LOG + SOLUTION_OK + terminal)
        self.package("gate-correction", log=PASS_LOG
                     + "verdict=FAIL（判决取自 gates/i4-arms/arms.json；stdout 看着像过了，结构化结果说没过）\n")
        report = self.index()
        self.detail(report, "gate-pass", "通过", "gate-pass.arms.txt:3")
        self.detail(report, "gate-partial", "失败", "gate-partial.arms.txt:3")
        self.detail(report, "gate-correction", "失败", "gate-correction.arms.txt:4")
        self.totals(report, {"demo": (2, 0, 1)}, (2, 0, 1))

    def test_requested_arm_must_have_run(self):
        receipt = {"solution": {"ok": True}, "requested": ["solution", "empty"], "ran": ["solution"]}
        self.package("requested-missing", receipt, expected=None)
        self.package("requested-failed", {**receipt, "solution": {"ok": False}}, expected=None)
        report = self.index()
        self.detail(report, "requested-missing", "未测量")
        self.detail(report, "requested-failed", "失败", "solution")
        self.totals(report, {"demo": (1, 1, 0)}, (1, 1, 0))

    def test_log_run_headers_and_repeated_checks(self):
        receipt = {"verdict": "UNDECIDABLE", "run_id": "trial",
                   "arms": {"solution": {"ok": False, "valid": False}, "empty": {"ok": True}}}
        header = "== 闸门版本 v1\n"
        self.package("id-before-header", receipt, log="run_id=trial\n" + header + FAIL_LOG)
        self.package("id-after-header", receipt, log=header + "run_id=trial\n" + FAIL_LOG)
        self.package("repeated-arm", log=header + EMPTY_OK + SOLUTION_OK + SOLUTION_OK
                     + "这次只跑请求的 2 条（EXPECTED.json 共 2 条）—— 按请求的那一组对账\n"
                     + "verdict=PASS\n")
        self.package("separate-sections", log=FAIL_LOG + header + EMPTY_OK
                     + header + SOLUTION_OK + "verdict=PASS\n")
        report = self.index()
        for name in ("id-before-header", "id-after-header"):
            self.detail(report, name, "未测量", "run_id=trial")
        self.detail(report, "repeated-arm", "通过", "repeated-arm.arms.txt:6")
        self.detail(report, "separate-sections", "失败", "separate-sections.arms.txt:3")
        self.totals(report, {"demo": (1, 2, 1)}, (1, 2, 1))

    def test_default_receipts_and_unordered_conflicts(self):
        failure = {"verdict": "FAIL", "ran": list(EXPECTED), "mismatched": ["solution"], "arms": FAILED}
        passed = {"verdict": "PASS", "ran": list(EXPECTED), "arms": PASSED}
        for name, receipt, log in (
            ("nested-fail", failure, ""), ("nested-pass", passed, ""),
            ("nested-conflict", failure, PASS_LOG), ("both-receipts", failure, ""),
        ):
            pkg = self.package(name, passed if name == "both-receipts" else None, log)
            nested = pkg / "evidence/arms/arms.json"
            nested.parent.mkdir(parents=True)
            nested.write_text(json.dumps(receipt), encoding="utf-8")
        report = self.index()
        self.detail(report, "nested-fail", "失败", "evidence/arms/arms.json", "solution")
        self.detail(report, "nested-pass", "通过", "evidence/arms/arms.json")
        self.detail(report, "nested-conflict", "失败", "evidence/arms/arms.json",
                    "nested-conflict.arms.txt:3", "顺序无法确认")
        self.detail(report, "both-receipts", "失败", "evidence/arms/arms.json：失败",
                    "evidence/arms.json：完整通过", "顺序无法确认")
        self.totals(report, {"demo": (3, 0, 1)}, (3, 0, 1))

    def test_score_receipts_use_verdict_and_coverage(self):
        receipt = {"arms": {"solution": {"score": 1.0}, "empty": {"score": 0.0}}, "verdict": "PASS",
                   "expect_source": "EXPECTED.json", "arms_run": list(EXPECTED),
                   "arms_missing": [], "arms_wrong": [], "arms_never_ran": []}
        self.package("score-json", receipt)
        self.package("score-never-ran", {**receipt, "arms_never_ran": ["empty"]})
        self.package("score-wrong", {**receipt, "verdict": "FAIL", "arms_wrong": ["solution"]})
        self.package("score-partial", {**receipt, "arms_run": ["solution"]})
        report = self.index()
        self.detail(report, "score-json", "通过", "evidence/arms.json")
        self.detail(report, "score-wrong", "失败", "solution")
        self.detail(report, "score-never-ran", "未测量")
        self.detail(report, "score-partial", "未测量")
        self.totals(report, {"demo": (1, 2, 1)}, (1, 2, 1))

    def test_04_explicit_legacy_fallback_scores_use_four_arms(self):
        category = "04-program-rebuild"
        notice = "注意：包里没有可用的 arms/EXPECTED.json，退回旧的四条臂 —— 这比交付的标准弱\n"
        expected = {"oracle": 1.0, "dummy": 0.0, "wrapper": 0.0, "cheat": 0.0}
        checks = "".join(f"== arm {arm} 12:01:00\n{arm} rc=0 12:01:01 Evaluation complete\n"
                         for arm in expected)
        passed = json.dumps(expected) + " active=1 verdict=PASS\n"
        failed = json.dumps({**expected, "oracle": 0.0}) + " active=1 verdict=FAIL\n"
        incomplete = json.dumps({arm: score for arm, score in expected.items() if arm != "cheat"})
        self.package("legacy-pass", category=category, log=notice + checks + passed, expected=None)
        self.package("legacy-fail", category=category, log=notice + checks + failed, expected=None)
        self.package("legacy-partial", category=category, log=notice + incomplete + " active=1 verdict=FAIL\n",
                     expected=None)
        self.package("no-fallback-notice", category=category, log=checks + passed, expected=None)
        self.package("fallback-only-in-prior-run", category=category, log=notice + checks + failed + checks + passed,
                     expected=None)
        report = self.index()
        self.detail(report, "legacy-pass", "通过", "legacy-pass.arms.txt:10", "legacy-pass.arms.txt:1（旧四臂回退期望）")
        self.detail(report, "legacy-fail", "失败", "legacy-fail.arms.txt:10", "实测失败：oracle")
        self.detail(report, "legacy-partial", "未测量", "legacy-partial.arms.txt:2")
        self.detail(report, "no-fallback-notice", "未测量", "no-fallback-notice.arms.txt:9")
        self.detail(report, "fallback-only-in-prior-run", "失败", "fallback-only-in-prior-run.arms.txt:10")
        self.totals(report, {category: (2, 2, 1)}, (2, 2, 1))

    def test_04_readable_empty_expectations_do_not_use_fallback_scores(self):
        category = "04-program-rebuild"
        notice = "注意：包里没有可用的 arms/EXPECTED.json，退回旧的四条臂 —— 这比交付的标准弱\n"
        scores = dict.fromkeys(("oracle", "dummy", "wrapper", "cheat"), 0.0)
        checks = "".join(f"== arm {arm} 12:01:00\n{arm} rc=0 12:01:01 Evaluation complete\n"
                         for arm in scores)
        summary = json.dumps(scores) + " active=1 verdict="
        self.package("note-only", category=category, expected={"note": "legacy"},
                     log=notice + checks + summary + "PASS\n")
        self.package("empty-object", category=category, expected={}, log=notice + checks + summary + "PASS\n")
        self.package("missing-table", category=category, expected=None, log=notice + checks + summary + "FAIL\n")
        report = self.index()
        for name in ("note-only", "empty-object"):
            self.detail(report, name, "未测量", f"{name}.arms.txt:10", "缺少完整通过的臂证据")
            self.assertNotIn("旧四臂回退期望", self.row(report, f"`{name}`")[10])
        self.detail(report, "missing-table", "失败", "missing-table.arms.txt:10", "实测失败：oracle",
                    "missing-table.arms.txt:1（旧四臂回退期望）")
        self.totals(report, {category: (1, 2, 0)}, (1, 2, 0))

    def test_04_score_receipt_requires_a_scoring_scope(self):
        category = "04-program-rebuild"
        arms = {"oracle": 1.0, "dummy": 0.0, "wrapper": 0.0, "cheat": 0.0}
        receipt = {"verdict": "PASS", "expect_source": "EXPECTED.json", "iid": "t", "active_tests": 1,
                   "arms_run": sorted(arms), "arms_missing": [], "arms_wrong": [], "arms_never_ran": [],
                   "arms": {arm: {"score": 0.0} for arm in arms}}
        for name, table in (("note-only-receipt", {"note": "legacy"}), ("empty-receipt", {})):
            self.package(name, receipt, category=category, expected=table)
        complete = {**receipt, "arms": {arm: {"score": score} for arm, score in arms.items()}}
        self.package("declared-receipt", complete, category=category, expected=arms)
        self.package("fallback-receipt", {**complete, "expect_source": "fallback-4"},
                     category=category, expected=None)
        report = self.index()
        for name in ("note-only-receipt", "empty-receipt"):
            self.detail(report, name, "未测量", "evidence/arms.json", "缺少完整臂证据")
        for name in ("declared-receipt", "fallback-receipt"):
            self.detail(report, name, "通过", "evidence/arms.json：完整通过")
        self.totals(report, {category: (0, 2, 2)}, (0, 2, 2))

    def test_score_log_is_one_run(self):
        passed = '{"solution": 1.0, "empty": 0.0} active=1 verdict=PASS\n'
        self.package("score-log", log=passed)
        self.package("score-ordered", log=FAIL_LOG + "== 闸门版本 example\n" + passed)
        self.package("score-partial", log=FAIL_LOG + EMPTY_OK + '{"solution": 1.0} active=1 verdict=PASS\n')
        self.package("score-no-data", log='{"solution": 1.0, "empty": null} active=1 verdict=FAIL\n')
        self.package("score-failed", log=PASS_LOG + '{"solution": 0.0, "empty": 0.0} active=1 verdict=FAIL\n')
        self.package("score-warning", log=(
            "注意：这些臂的程序在官方评测器里根本没跑起来，这里的 0 分不是证据，以 harbor-arms 闸门为准：empty\n"
            + passed))
        report = self.index()
        self.detail(report, "score-log", "通过", "score-log.arms.txt:1")
        self.detail(report, "score-ordered", "通过", "score-ordered.arms.txt:5")
        self.detail(report, "score-partial", "失败", "score-partial.arms.txt:3")
        self.detail(report, "score-no-data", "未测量")
        self.detail(report, "score-failed", "失败", "solution")
        self.detail(report, "score-warning", "未测量")
        self.totals(report, {"demo": (2, 2, 2)}, (2, 2, 2))

    def test_truncated_identified_run_before_another_header(self):
        first = {"verdict": "FAIL", "run_id": "first", "mismatched": ["solution"], "arms": FAILED}
        first_score = {"verdict": "FAIL", "run_id": "first", "arms_run": list(EXPECTED),
                       "arms_wrong": ["solution"], "arms": {
                           "solution": {"score": 0.0}, "empty": {"score": 0.0}}}
        head = "== 闸门版本 v1\nrun_id=first\n"
        self.package("same-version", first, log=head + "== 闸门版本 v1\n" + PASS_LOG)
        self.package("different-version", first, log=head + "== 闸门版本 v2\n" + PASS_LOG)
        self.package("score-next", first_score, log=head + "== arm solution 11:20:54\n"
                     + '== 闸门版本 v2\n{"solution": 1.0, "empty": 0.0} active=1 verdict=PASS\n')
        self.package("truncated-alone", first, log=head)
        report = self.index()
        for name, terminal in (("same-version", 6), ("different-version", 6), ("score-next", 5)):
            self.detail(report, name, "通过", f"{name}.arms.txt:{terminal}")
        self.detail(report, "truncated-alone", "失败", "evidence/arms.json", "run_id=first")
        self.totals(report, {"demo": (1, 0, 3)}, (1, 0, 3))

    def test_measured_retry_overrides_legacy_unmeasured_suffix(self):
        self.package("retry-measured", log=UNMEASURED_LOG.replace("重测 reward=None", "重测 reward=0.0"))
        self.package("retry-unmeasured", log=UNMEASURED_LOG)
        self.package("retry-passed", log=UNMEASURED_LOG.replace("重测 reward=None     还是 MISMATCH",
                                                                "重测 reward=1.0      OK")
                     .replace("verdict=FAIL(没量到:solution)", "verdict=PASS"))
        report = self.index()
        self.detail(report, "retry-measured", "失败", "retry-measured.arms.txt:5", "实测失败：solution")
        self.detail(report, "retry-unmeasured", "未测量")
        self.detail(report, "retry-passed", "通过")
        self.totals(report, {"demo": (1, 1, 1)}, (1, 1, 1))

    def test_later_score_log_with_full_unmeasured_result(self):
        first = '== 闸门版本 v1\n{"solution": 0.0, "read-hidden": 0.0} active=1 verdict=FAIL\n'
        second = '== 闸门版本 v2\n'
        warning = ("注意：这些臂的程序在官方评测器里根本没跑起来，这里的 0 分不是证据，"
                   "以 harbor-arms 闸门为准：read-hidden\n")
        expected = {"solution": 1.0, "read-hidden": 0.0}
        self.package("score-null", expected=expected, log=first + second
                     + '{"solution": 1.0, "read-hidden": null} active=1 verdict=FAIL\n')
        self.package("score-warning", expected=expected, log=first + second + warning
                     + '{"solution": 1.0, "read-hidden": 0.0} active=1 verdict=PASS\n')
        self.package("score-missing", expected=expected, log=first + second
                     + '{"solution": 1.0} active=1 verdict=PASS\n')
        report = self.index()
        self.detail(report, "score-null", "未测量", "score-null.arms.txt:4")
        self.detail(report, "score-warning", "未测量", "score-warning.arms.txt:5")
        self.detail(report, "score-missing", "失败", "score-missing.arms.txt:2")
        self.totals(report, {"demo": (1, 2, 0)}, (1, 2, 0))

    def test_formal_receipt_controls_an_identified_run(self):
        formal = {"verdict": "UNDECIDABLE", "run_id": "trial",
                  "arms": {"solution": {"ok": False, "valid": False}, "empty": {"ok": True}}}
        compat = {"run_id": "trial", "solution": {"ok": False}, "empty": {"ok": True}}
        for name, flat, nested, log in (
            ("same-run", formal, compat, ""),
            ("swapped-paths", compat, formal, ""),
            ("different-run", formal, {**compat, "run_id": "other"}, ""),
            ("same-run-logged", formal, compat, "run_id=trial\n" + FAIL_LOG + PASS_LOG),
        ):
            pkg = self.package(name, flat, log)
            nested_path = pkg / "evidence/arms/arms.json"
            nested_path.parent.mkdir()
            nested_path.write_text(json.dumps(nested), encoding="utf-8")
        report = self.index()
        self.detail(report, "same-run", "未测量", "evidence/arms.json：UNDECIDABLE")
        self.detail(report, "swapped-paths", "未测量", "evidence/arms/arms.json：UNDECIDABLE")
        self.detail(report, "different-run", "失败", "evidence/arms/arms.json：失败")
        self.detail(report, "same-run-logged", "通过", "same-run-logged.arms.txt:7")
        self.totals(report, {"demo": (1, 2, 1)}, (1, 2, 1))

    def test_started_or_aborted_runs_bound_following_headers(self):
        score_pass = '{"solution":1.0,"empty":0.0} active=1 verdict=PASS\n'
        later = "== 闸门版本 v2\n"
        start = "== arm solution 11:20:54\n"
        stop = "ARMS 不可判定：任务镜像不在这个 daemon 上（example）\n"
        failed = {"run_id": "first", "verdict": "FAIL", "arms": FAILED}
        aborted = {"run_id": "first", "verdict": "UNDECIDABLE", "arms": {}, "never_ran": "all"}
        second = {"run_id": "second", "verdict": "UNDECIDABLE",
                  "arms": {"solution": {"ok": False, "valid": False}, "empty": {"ok": True}}}
        for name, prefix in (("direct", ""), ("wrapped", "== 闸门版本 v1\n")):
            self.package(name + "-started", failed, log=prefix + "run_id=first\n" + start + later + score_pass)
            self.package(name + "-aborted", aborted, log=prefix + "run_id=first\n" + stop + later + score_pass)
        for name, opening in (("id-first", "== run_id=second\n" + later),
                              ("header-first", later + "== run_id=second\n")):
            self.package(name, second, log="== 闸门版本 v1\n" + start + opening + FAIL_LOG)
        report = self.index()
        for name in ("direct-started", "direct-aborted", "wrapped-started", "wrapped-aborted"):
            with self.subTest(name=name):
                line = 4 if name.startswith("direct") else 5
                self.detail(report, name, "通过", f"{name}.arms.txt:{line}")
        for name in ("id-first", "header-first"):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", "evidence/arms.json", "run_id=second")
        self.totals(report, {"demo": (0, 2, 4)}, (0, 2, 4))

    def test_named_retry_without_initial_check(self):
        self.package("retry-only-pass", log="solution 重测 reward=1.0 OK\n" + EMPTY_OK + "verdict=PASS\n")
        self.package("retry-only-fail", log="solution 重测 reward=0.0 还是 MISMATCH\n" + EMPTY_OK
                     + "verdict=FAIL(没量到:solution)\n")
        self.package("retry-only-unmeasured", log="solution 重测 reward=None 还是 MISMATCH\n" + EMPTY_OK
                     + "verdict=FAIL(没量到:solution)\n")
        report = self.index()
        for name, state in (("retry-only-pass", "通过"), ("retry-only-fail", "失败"),
                            ("retry-only-unmeasured", "未测量")):
            with self.subTest(name=name):
                self.detail(report, name, state, f"{name}.arms.txt:3")
        self.totals(report, {"demo": (1, 1, 1)}, (1, 1, 1))

    def test_compat_receipt_with_unique_log_identity(self):
        compat = {"run_id": "first", **FAILED}
        log = "run_id=first\n" + FAIL_LOG + PASS_LOG
        self.package("compat-linked", compat, log)
        self.package("compat-unlinked", {**compat, "run_id": "other"}, log)
        self.package("compat-duplicate-id", compat, "run_id=first\n" + FAIL_LOG + "run_id=first\n" + PASS_LOG)
        self.package("formal-linked", {"run_id": "first", "verdict": "FAIL", "arms": FAILED}, log)
        self.package("compat-linked-truncated", compat, "run_id=first\n== arm solution 11:20:54\n")
        report = self.index()
        for name in ("compat-linked", "formal-linked"):
            with self.subTest(name=name):
                self.detail(report, name, "通过", f"{name}.arms.txt:7")
        for name in ("compat-unlinked", "compat-duplicate-id"):
            self.detail(report, name, "失败", "顺序无法确认", "evidence/arms.json", f"{name}.arms.txt")
        self.detail(report, "compat-linked-truncated", "失败", "evidence/arms.json", "run_id=first")
        self.totals(report, {"demo": (3, 0, 2)}, (3, 0, 2))

    def test_score_log_evaluator_placeholders_are_unmeasured(self):
        for arm, score, verdict in (("solution", 0.0, "FAIL"), ("empty", 1.0, "PASS")):
            diagnostics = (f"{arm}: 官方评测器没出结果（evaluator_timeout）：TimeoutExpired\n"
                           f"{arm}: 这个 0 分不算证据 —— 它说的是「没量到」，"
                           "不是被量的东西坏了（常设规则 29）。\n")
            summary = json.dumps({"solution": score, "empty": 0.0}) + f" active=1 verdict={verdict}\n"
            self.package(f"timeout-{arm}", log=diagnostics + summary)
            self.package(f"measured-{arm}", log=summary)
        report = self.index()
        for arm in EXPECTED:
            with self.subTest(arm=arm):
                self.detail(report, f"timeout-{arm}", "未测量", f"timeout-{arm}.arms.txt:3", arm)
        self.detail(report, "measured-solution", "失败", "solution")
        self.detail(report, "measured-empty", "通过", "measured-empty.arms.txt:1")
        self.totals(report, {"demo": (1, 2, 1)}, (1, 2, 1))

    def test_score_receipt_evaluator_placeholders_are_unmeasured(self):
        receipt = {"run_id": "trial", "verdict": "PASS", "expect_source": "EXPECTED.json",
                   "arms_run": list(EXPECTED), "arms_missing": [], "arms_wrong": [], "arms_never_ran": []}
        log = ('run_id=trial\nempty: 官方评测器没出结果（evaluator_timeout）：TimeoutExpired\n'
               '{"solution": 1.0, "empty": 0.0} active=1 verdict=PASS\n')
        for name, code, sidecar in (
            ("receipt-timeout", "evaluator_timeout", ""), ("linked-timeout", "evaluator_timeout", log),
            ("receipt-error", "evaluator_error", ""), ("receipt-image-missing", "image_missing", ""),
            ("receipt-measured", None, ""),
        ):
            arms = {"solution": {"score": 1.0, "error_code": None},
                    "empty": {"score": 0.0, "error_code": code, "passed": 0}}
            self.package(name, {**receipt, "arms": arms}, sidecar)
        self.package("log-timeout", log=log)
        report = self.index()
        for name in ("receipt-timeout", "linked-timeout", "receipt-error", "receipt-image-missing"):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", "evidence/arms.json", "empty")
        self.detail(report, "log-timeout", "未测量", "log-timeout.arms.txt:3", "empty")
        self.detail(report, "receipt-measured", "通过")
        self.totals(report, {"demo": (0, 5, 1)}, (0, 5, 1))

    def test_reused_arm_starts_truncated_run(self):
        receipt = {"run_id": "first", "verdict": "FAIL", "arms_run": list(EXPECTED),
                   "arms_wrong": ["solution"], "arms": {
                       "solution": {"score": 0.0}, "empty": {"score": 0.0}}}
        for name, start in (
            ("reuse-morning", "复用本轮已有的结果 2026-12-11 06:07:48"),
            ("reuse-later", "复用本轮已有的结果 2026-12-11 10:40:00"),
            ("fresh-start", "11:20:54"),
        ):
            self.package(name, receipt, log=f"run_id=first\n== arm solution {start}\n"
                         '== 闸门版本 v2\n{"solution": 1.0, "empty": 0.0} active=1 verdict=PASS\n')
        report = self.index()
        for name in ("reuse-morning", "reuse-later", "fresh-start"):
            with self.subTest(name=name):
                self.detail(report, name, "通过", f"{name}.arms.txt:4")
        self.totals(report, {"demo": (0, 0, 3)}, (0, 0, 3))

    def test_linked_formal_verdict_uses_log_coverage(self):
        partial = {"run_id": "second", "verdict": "UNDECIDABLE",
                   "arms": {"solution": {"ok": False, "valid": False}}}
        complete = {**partial, "arms": {**partial["arms"], "empty": {"ok": True}}}
        latest = ("run_id=second\nsolution reward=None expected=1.0 MISMATCH (没量到: image_missing)\n"
                  + EMPTY_OK + "verdict=FAIL(没量到:solution)\n")
        self.package("linked-coverage", partial, FAIL_LOG + latest)
        self.package("complete-receipt", complete, FAIL_LOG + latest)
        self.package("only-log", log=FAIL_LOG + latest)
        self.package("partial-log", partial, FAIL_LOG + latest.replace(EMPTY_OK, ""))
        self.package("unlinked-coverage", {**partial, "run_id": "other"}, FAIL_LOG + "run_id=second\n" + FAIL_LOG)
        self.package("formal-authority-later", partial, FAIL_LOG + "run_id=second\n" + FAIL_LOG)
        report = self.index()
        self.detail(report, "linked-coverage", "未测量", "evidence/arms.json：UNDECIDABLE",
                    "linked-coverage.arms.txt:7")
        self.detail(report, "complete-receipt", "未测量", "evidence/arms.json：UNDECIDABLE")
        self.detail(report, "only-log", "未测量", "only-log.arms.txt:7")
        self.detail(report, "partial-log", "失败", "partial-log.arms.txt:3")
        self.detail(report, "unlinked-coverage", "失败", "unlinked-coverage.arms.txt:7")
        self.detail(report, "formal-authority-later", "未测量", "evidence/arms.json：UNDECIDABLE",
                    "formal-authority-later.arms.txt:7")
        self.totals(report, {"demo": (2, 4, 0)}, (2, 4, 0))

    def test_compat_receipt_preserves_empty_named_results(self):
        self.package("empty-result", {"arms": {"solution": {"ok": True}, "empty": None}}, expected=None)
        self.package("omitted-result", {"arms": {"solution": {"ok": True}}}, expected=None)
        self.package("partial-failure", {"arms": {"solution": {"ok": False}, "empty": None}}, expected=None)
        report = self.index()
        self.detail(report, "empty-result", "未测量", "evidence/arms.json", "empty")
        self.detail(report, "omitted-result", "通过")
        self.detail(report, "partial-failure", "失败", "solution")
        self.totals(report, {"demo": (1, 1, 1)}, (1, 1, 1))

    def test_later_complete_score_receipt_with_unmeasured_arm(self):
        first = '{"solution": 0.0, "empty": 0.0} active=1 verdict=FAIL\n'
        later = "== 闸门版本 v2\nrun_id=second\n"
        diagnostic = "empty: 官方评测器没出结果（evaluator_timeout）：TimeoutExpired\n"
        receipt = {"run_id": "second", "verdict": "PASS", "arms_run": list(EXPECTED),
                   "arms_missing": [], "arms_wrong": [], "arms_never_ran": [],
                   "arms": {"solution": {"score": 1.0, "error_code": None},
                            "empty": {"score": 0.0, "error_code": "evaluator_timeout"}}}
        for name, tail in (
            ("starts-only", "== arm solution 11:20:54\n"),
            ("diagnostic-only", diagnostic),
            ("isolated-verdict", "verdict=PASS\n"),
            ("full-log", diagnostic + '{"solution": 1.0, "empty": 0.0} active=1 verdict=PASS\n'),
        ):
            self.package(name, receipt, log=first + later + tail)
        self.package("explicit-unmeasured", {**receipt, "verdict": "UNDECIDABLE"}, log=first + later)
        self.package("incomplete-receipt", {**receipt, "arms": {"empty": receipt["arms"]["empty"]}},
                     log=first + later + diagnostic)
        report = self.index()
        for name in ("starts-only", "diagnostic-only", "isolated-verdict", "full-log", "explicit-unmeasured"):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", "evidence/arms.json", "empty")
        self.detail(report, "incomplete-receipt", "失败", "incomplete-receipt.arms.txt:1")
        self.totals(report, {"demo": (1, 5, 0)}, (1, 5, 0))

    def test_log_reused_zero_needs_measurement_evidence(self):
        prefix = ("== arm solution 复用本轮已有的结果 2020-09-13 12:26:40\n"
                  "== arm empty 复用本轮已有的结果 2020-09-13 12:26:40\n")
        terminal = '{"solution": 1.0, "empty": 0.0} active=1 verdict=PASS\n'
        self.package("reused-log", log=prefix + terminal)
        self.package("fresh-empty", log=prefix.splitlines()[0] + "\n== arm empty 12:26:40\n" + terminal)
        receipt = {"run_id": "same", "verdict": "PASS", "arms_run": list(EXPECTED),
                   "arms": {"solution": {"score": 1.0}, "empty": {"score": 0.0, "error_code": None}}}
        self.package("verified-reuse", receipt, log="run_id=same\n" + prefix + terminal)
        report = self.index()
        self.detail(report, "reused-log", "未测量", "reused-log.arms.txt:3", "empty")
        self.detail(report, "fresh-empty", "通过", "fresh-empty.arms.txt:3")
        self.detail(report, "verified-reuse", "通过", "evidence/arms.json")
        self.totals(report, {"demo": (0, 1, 2)}, (0, 1, 2))

    def test_same_run_evaluation_verifies_reused_zero(self):
        category = "04-program-rebuild"
        solution = "== arm solution 12:01:00\nsolution rc=0 12:01:10\n"
        cases = {}
        for arm, notes in (("probe", " Evaluation complete"), ("read-hidden", "")):
            expected = {"solution": 1.0, arm: 0.0}
            start = f"== arm {arm} 12:02:00\n"
            finish = f"{arm} rc=0 12:02:10{notes}\n"
            reuse = f"== arm {arm} 复用本轮已有的结果 2026-12-11 12:02:10\n"
            invalid = (f"{arm}: 官方评测器没出结果（evaluator_timeout）：TimeoutExpired\n"
                       f"{arm}: 这个 0 分不算证据 —— 它说的是「没量到」\n")
            terminal = json.dumps(expected) + " active=1 verdict=PASS\n"
            earlier_failure = json.dumps({**expected, arm: 0.5}) + " active=1 verdict=FAIL\n"
            examples = {
                "same-run": (start + finish + reuse, "通过", "完整通过"),
                "direct": (start + finish, "通过", "完整通过"),
                "cached": (reuse, "未测量", "复用零分无法核实"),
                "missing-exit": (start + reuse, "未测量", "复用零分无法核实"),
                "missing-start": (finish + reuse, "未测量", "复用零分无法核实"),
                "nonzero": (start + finish.replace("rc=0", "rc=1") + reuse, "通过", "完整通过"),
                "timed-out-after-writing": (start + finish.replace("rc=0", "rc=124") + reuse,
                                            "通过", "完整通过"),
                "diagnosed": (start + finish.replace("rc=0", "rc=124") + invalid + reuse,
                              "未测量", "未测量：" + arm),
                "latest-start-only": (start + finish + start + reuse, "未测量", "复用零分无法核实"),
                "other-run": (start + finish + earlier_failure + "== 闸门版本 v2\n" + solution + reuse,
                              "失败", "实测失败：" + arm),
            }
            for suffix, (body, state, reason) in examples.items():
                name = f"{arm}-{suffix}"
                log = solution + body + terminal
                self.package(name, category=category, expected=expected, log=log)
                line = 5 if suffix == "other-run" else len(log.splitlines())
                cases[name] = (line, state, reason)
        report = self.index()
        for name, (line, state, reason) in cases.items():
            with self.subTest(package=name):
                self.detail(report, name, state, f"{name}.arms.txt:{line}（", reason)
        self.totals(report, {category: (2, 10, 8)}, (2, 10, 8))

    def test_04_missing_reference_submission_invalidates_stale_scores(self):
        category = "04-program-rebuild"
        empty = "== arm empty 12:02:00\nempty rc=0 12:02:05 Evaluation complete\n"
        for arm in ("solution", "oracle"):
            expected = {arm: 1.0, "empty": 0.0}
            diagnostic = f"{arm}: no /tmp/example/runs/oracle/t/submission.tar.gz\n"
            for suffix, score, verdict in (("stale-fail", 0.0, "FAIL"), ("stale-pass", 1.0, "PASS"),
                                          ("no-score", None, "FAIL")):
                summary = json.dumps({arm: score, "empty": 0.0}) + f" active=1 verdict={verdict}\n"
                self.package(f"{arm}-{suffix}", expected=expected, category=category, log=diagnostic + empty + summary)
            fresh = f"== arm {arm} 12:01:00\n{arm} rc=0 12:01:05 Evaluation complete\n"
            passed = json.dumps(expected) + " active=1 verdict=PASS\n"
            self.package(f"{arm}-fresh", expected=expected, category=category, log=diagnostic + fresh + empty + passed)
        report = self.index()
        for arm in ("solution", "oracle"):
            for suffix in ("stale-fail", "stale-pass", "no-score"):
                name = f"{arm}-{suffix}"
                self.detail(report, name, "未测量", f"{name}.arms.txt:4", f"{name}.arms.txt:1（{arm}: no ",
                            f"未测量：{arm}")
            self.detail(report, f"{arm}-fresh", "通过", f"{arm}-fresh.arms.txt:6")
        self.totals(report, {category: (0, 6, 2)}, (0, 6, 2))

    def test_04_reference_timeout_diagnostic_starts_new_run_after_ordinary_arm(self):
        category = "04-program-rebuild"
        earlier_fail = '{"solution":0.0,"empty":0.0} active=1 verdict=FAIL\n'
        fresh_empty = "== arm empty 12:02:00\nempty rc=0 12:02:05 Evaluation complete\n"
        timeout = ("solution: 官方评测器没出结果（evaluator_timeout）：TimeoutExpired\n"
                   "solution: 这个 0 分不算证据 —— 它说的是「没量到」，不是被量的东西坏了（常设规则 29）\n")
        reuse = "== arm empty 复用本轮已有的结果 2020-09-13 12:26:40\n"
        for name, boundary in (("timeout-boundary", ""), ("timeout-with-title", "== 闸门版本 3\n"),
                               ("timeout-with-exit", "solution rc=1 12:04:10 TimeoutExpired\n")):
            self.package(name, category=category, log=earlier_fail + fresh_empty + boundary + timeout + reuse + earlier_fail)
        self.package("fresh-empty-in-timeout-run", category=category,
                     log=earlier_fail + timeout + fresh_empty + reuse + earlier_fail)
        report = self.index()
        for name in ("timeout-boundary", "timeout-with-title", "timeout-with-exit"):
            self.detail(report, name, "失败", f"{name}.arms.txt:1", "实测失败：solution")
        self.detail(report, "fresh-empty-in-timeout-run", "未测量", "fresh-empty-in-timeout-run.arms.txt:7",
                    "未测量：solution")
        self.totals(report, {category: (3, 1, 0)}, (3, 1, 0))

    def test_reference_exit_after_ordinary_arm_starts_new_run(self):
        category = "04-program-rebuild"
        expected = {"solution": 1.0, "probe": 0.0}
        first = '{"solution":0.0,"probe":0.0} active=1 verdict=FAIL\n'
        prior_probe = "== arm probe 12:02:00\nprobe rc=0 12:02:10 Evaluation complete\n"
        reference_exit = "solution rc=0 12:04:10 Evaluation complete\n"
        reuse = "== arm probe 复用本轮已有的结果 2026-12-11 11:00:00\n"
        passed = '{"solution":1.0,"probe":0.0} active=1 verdict=PASS\n'
        prefix = first + prior_probe
        for name, reference in (
            ("reference-exit", reference_exit),
            ("visible-start", "== arm solution 12:04:00\n" + reference_exit),
            ("explicit-title", "== 闸门版本 v2\n" + reference_exit),
        ):
            self.package(name, category=category, expected=expected, log=prefix + reference + reuse + passed)
        fresh_probe = "== arm probe 12:05:00\nprobe rc=0 12:05:10 Evaluation complete\n"
        current_reuse = reuse.replace("11:00:00", "12:05:10")
        self.package("same-run-fresh", category=category, expected=expected,
                     log=prefix + reference_exit + fresh_probe + current_reuse + passed)
        report = self.index()
        for name in ("reference-exit", "visible-start", "explicit-title"):
            self.detail(report, name, "失败", f"{name}.arms.txt:1", "实测失败：solution")
        self.detail(report, "same-run-fresh", "通过", "same-run-fresh.arms.txt:8")
        self.totals(report, {category: (3, 0, 1)}, (3, 0, 1))

    def test_determinism_summary_prevents_cross_run_coverage(self):
        expected = {**EXPECTED, "variant": "<solution"}
        variant = "variant reward=0.0 expected=<solution OK\n"
        first = SOLUTION_OK + "empty reward=0.5 expected=0.0 MISMATCH\n" + variant + "verdict=FAIL(empty)\n"
        full = SOLUTION_OK + EMPTY_OK + variant + "determinism 3 次: [1.0, 1.0, 1.0] OK\n"
        subset = SOLUTION_OK + EMPTY_OK + "这次只跑请求的 2 条（EXPECTED.json 共 2 条）—— 按请求的那一组对账\n"
        self.package("spliced", expected=expected, log=first + full + subset + "verdict=PASS\n")
        self.package("explicit-boundary", expected=expected,
                     log=first + full + "== 闸门版本 v3\n" + subset + "verdict=PASS\n")
        self.package("full-terminal", expected=expected, log=first + full + "verdict=PASS\n")
        report = self.index()
        for name in ("spliced", "explicit-boundary"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:4", "empty")
        self.detail(report, "full-terminal", "通过", "full-terminal.arms.txt:9")
        self.totals(report, {"demo": (2, 0, 1)}, (2, 0, 1))

    def test_flat_compat_receipt_counts_null_arm_but_not_metadata(self):
        receipt = {"solution": {"ok": True}, "run_id": "trial", "requested": None, "refscan": None}
        self.package("flat-null", {**receipt, "empty": None}, expected=None)
        self.package("nested-null", {"arms": {"solution": {"ok": True}, "empty": None}}, expected=None)
        self.package("omitted-arm", receipt, expected=None)
        report = self.index()
        for name in ("flat-null", "nested-null"):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", "evidence/arms.json", "empty")
        self.detail(report, "omitted-arm", "通过")
        self.totals(report, {"demo": (0, 2, 1)}, (0, 2, 1))

    def test_later_compat_receipt_with_explicit_unmeasured_arm(self):
        log = FAIL_LOG + "run_id=second\n"
        missing = {"ok": False, "valid": False}
        receipt = {"run_id": "second", "ran": list(EXPECTED),
                   "arms": {"solution": missing, "empty": {"ok": True}}}
        self.package("compat-complete", receipt, log)
        self.package("formal-complete", {**receipt, "verdict": "UNDECIDABLE"}, log)
        self.package("compat-null", {**receipt, "arms": {"solution": missing, "empty": None}}, log)
        self.package("compat-partial", {**receipt, "ran": ["solution"],
                                      "arms": {"solution": missing}}, log)
        report = self.index()
        for name in ("compat-complete", "formal-complete"):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", "evidence/arms.json", "solution")
        for name in ("compat-null", "compat-partial"):
            self.detail(report, name, "失败", f"{name}.arms.txt:3")
        self.totals(report, {"demo": (2, 2, 0)}, (2, 2, 0))

    def test_later_unverified_reuse_preserves_failure(self):
        first = '== 闸门版本 v1\n{"solution": 0.0, "empty": 0.0} active=1 verdict=FAIL\n'
        later = "== 闸门版本 v2\n"
        fresh = "== arm solution 12:26:40\n"
        reused = "== arm empty 复用本轮已有的结果 2020-09-13 12:26:40\n"
        passed = '{"solution": 1.0, "empty": 0.0} active=1 verdict=PASS\n'
        self.package("mixed-reuse", log=first + later + fresh + reused + passed)
        self.package("all-reused", log=first + later + reused.replace("empty", "solution") + reused + passed)
        self.package("omitted-empty", log=first + later + fresh + '{"solution": 1.0} active=1 verdict=PASS\n')
        self.package("fresh-empty", log=first + later + fresh + "== arm empty 12:26:40\n" + passed)
        self.package("reuse-only", log=later + fresh + reused + passed)
        self.package("confirmed-unmeasured", log=first + later + fresh + reused
                     + "empty: 官方评测器没出结果（evaluator_timeout）：TimeoutExpired\n" + passed)
        report = self.index()
        for name in ("mixed-reuse", "all-reused", "omitted-empty"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:2", "solution")
        self.detail(report, "fresh-empty", "通过", "fresh-empty.arms.txt:6")
        self.detail(report, "reuse-only", "未测量", "reuse-only.arms.txt:4", "empty")
        self.detail(report, "confirmed-unmeasured", "未测量", "confirmed-unmeasured.arms.txt:7", "empty")
        self.totals(report, {"demo": (3, 2, 1)}, (3, 2, 1))

    def test_receipt_written_marks_end_of_measurements(self):
        receipt = {"run_id": "first", "verdict": "FAIL", "arms": FAILED}
        marker = "证据已写进包：case/evidence/arms\n"
        first = "run_id=first\n" + SOLUTION_FAIL + EMPTY_OK + marker
        self.package("after-write", receipt, log=first + PASS_LOG)
        self.package("explicit-header", receipt, log=first + "== 闸门版本 v2\n" + PASS_LOG)
        self.package("ordinary-terminal", log=SOLUTION_OK + EMPTY_OK + marker + "verdict=PASS\n")
        expected = {**EXPECTED, "variant": "<solution"}
        variant = "variant reward=0.0 expected=<solution OK\n"
        failed = SOLUTION_OK + "empty reward=0.5 expected=0.0 MISMATCH\n" + variant + "verdict=FAIL(empty)\n"
        subset = "这次只跑请求的 2 条（EXPECTED.json 共 2 条）—— 按请求的那一组对账\n"
        self.package("after-write-subset", expected=expected,
                     log=failed + SOLUTION_OK + EMPTY_OK + variant + marker + SOLUTION_OK + EMPTY_OK
                     + subset + "verdict=PASS\n")
        report = self.index()
        for name, line in (("after-write", 7), ("explicit-header", 8), ("ordinary-terminal", 4)):
            with self.subTest(name=name):
                self.detail(report, name, "通过", f"{name}.arms.txt:{line}")
        self.detail(report, "after-write-subset", "失败", "after-write-subset.arms.txt:4", "empty")
        self.totals(report, {"demo": (1, 0, 3)}, (1, 0, 3))

    def test_later_receipt_with_top_level_named_unmeasured(self):
        earlier = "== 闸门版本 v1\n" + FAIL_LOG + "== 闸门版本 v2\nrun_id=second\n"
        receipt = {"run_id": "second", "ran": list(EXPECTED),
                   "unmeasured": ["没量到:solution"], "arms": {"empty": {"ok": True}}}
        self.package("compat-named", receipt, earlier)
        self.package("formal-named", {**receipt, "verdict": "UNDECIDABLE",
                                     "unmeasured": ["没量到:empty"], "arms": {"solution": {"ok": True}}}, earlier)
        self.package("formal-repeated", {**receipt, "verdict": "UNDECIDABLE", "arms": {
            "empty": {"ok": True}, "solution": {"ok": False, "valid": False}}}, earlier)
        self.package("missing-named", {**receipt, "unmeasured": []}, earlier)
        report = self.index()
        for name, arm in (("compat-named", "solution"), ("formal-named", "empty"),
                          ("formal-repeated", "solution")):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", "evidence/arms.json", arm)
        self.detail(report, "missing-named", "失败", "missing-named.arms.txt:4")
        self.totals(report, {"demo": (1, 3, 0)}, (1, 3, 0))

    def test_score_summary_starts_run_after_receipt_write(self):
        first = "run_id=first\n" + SOLUTION_FAIL + EMPTY_OK + "证据已写进包：case/evidence/arms\n"
        later = '{"solution": 1.0, "empty": 0.0} active=1 verdict=PASS\n'
        receipt = {"run_id": "first", "verdict": "FAIL", "arms": FAILED}
        self.package("score-only", receipt, first + later)
        self.package("score-with-start", receipt, first + "== arm solution 12:26:40\n" + later)
        self.package("text-terminal", receipt, first + "verdict=FAIL(solution)\n")
        report = self.index()
        for name, line in (("score-only", 5), ("score-with-start", 6)):
            with self.subTest(name=name):
                self.detail(report, name, "通过", f"{name}.arms.txt:{line}")
        self.detail(report, "text-terminal", "失败", "evidence/arms.json")
        self.totals(report, {"demo": (1, 0, 2)}, (1, 0, 2))

    def test_post_measurement_diagnostics_preserve_run_boundaries(self):
        warning = ("WARN 判据改了 /logs/verifier 的归属（分数要借 root 才读得到）："
                   "solution —— 判分契约不许动分数通道的归属，交付前修掉\n")
        receipt = {"run_id": "first", "verdict": "FAIL", "arms": FAILED}
        first = "run_id=first\n" + SOLUTION_FAIL + EMPTY_OK + warning
        self.package("after-warning", receipt, first + PASS_LOG)
        self.package("warning-header", receipt, first + "== 闸门版本 v2\n" + PASS_LOG)
        expected = {**EXPECTED, "variant": "<solution"}
        variant = "variant reward=0.0 expected=<solution OK\n"
        failed = SOLUTION_OK + "empty reward=0.5 expected=0.0 MISMATCH\n" + variant + "verdict=FAIL(empty)\n"
        cutoff = SOLUTION_OK + EMPTY_OK + variant + "refscan 没跑起来（不阻断，但要查）：refscan.json 读不出来\n"
        subset = (SOLUTION_OK + EMPTY_OK + "这次只跑请求的 2 条（EXPECTED.json 共 2 条）"
                  "—— 按请求的那一组对账\nverdict=PASS\n")
        self.package("after-refscan", expected=expected, log=failed + cutoff + subset)
        self.package("refscan-header", expected=expected, log=failed + cutoff + "== 闸门版本 v3\n" + subset)
        self.package("refscan-terminal", expected=expected, log=failed + cutoff + "verdict=PASS\n")
        report = self.index()
        for name, line in (("after-warning", 7), ("warning-header", 8), ("refscan-terminal", 9)):
            with self.subTest(name=name):
                self.detail(report, name, "通过", f"{name}.arms.txt:{line}")
        for name in ("after-refscan", "refscan-header"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:4", "empty")
        self.totals(report, {"demo": (2, 0, 3)}, (2, 0, 3))

    def test_same_run_log_can_confirm_an_incomplete_pass_receipt(self):
        receipt = {"run_id": "second", "verdict": "PASS", "ran": list(EXPECTED),
                   "arms": {"solution": {"ok": True}}}
        log = "run_id=second\n" + PASS_LOG
        self.package("confirmed-pass", receipt, log)
        self.package("log-only-pass", log=log)
        self.package("receipt-only-pass", receipt)
        self.package("explicit-unmeasured", {**receipt, "unmeasured": ["没量到:empty"]}, log)
        self.package("declared-extra", {**receipt, "ran": [*EXPECTED, "extra"]}, log)
        self.package("formal-undecidable", {**receipt, "verdict": "UNDECIDABLE"}, log)
        self.package("formal-conflicting-arm", {**receipt, "arms": {"solution": {"ok": False}}}, log)
        report = self.index()
        self.detail(report, "confirmed-pass", "通过", "evidence/arms.json", "confirmed-pass.arms.txt:4")
        self.detail(report, "log-only-pass", "通过", "log-only-pass.arms.txt:4")
        for name in ("receipt-only-pass", "explicit-unmeasured", "declared-extra", "formal-undecidable",
                     "formal-conflicting-arm"):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", "evidence/arms.json")
        self.totals(report, {"demo": (0, 5, 2)}, (0, 5, 2))

    def test_compat_failure_requires_arm_to_have_run(self):
        receipt = {"solution": {"ok": False}, "empty": {"ok": True}, "requested": list(EXPECTED)}
        self.package("not-ran", {**receipt, "ran": ["empty"]})
        self.package("did-run", {**receipt, "ran": list(EXPECTED)})
        report = self.index()
        self.detail(report, "not-ran", "未测量", "evidence/arms.json")
        self.detail(report, "did-run", "失败", "evidence/arms.json", "solution")
        self.totals(report, {"demo": (1, 1, 0)}, (1, 1, 0))

    def test_score_diagnostics_stay_with_later_summary(self):
        first = "run_id=first\n" + SOLUTION_FAIL + EMPTY_OK + "证据已写进包：case/evidence/arms\n"
        diagnostic = ("empty: 官方评测器没出结果（evaluator_timeout）：TimeoutExpired\n"
                      "empty: 这个 0 分不算证据 —— 它说的是「没量到」\n")
        summary = '{"solution": 1.0, "empty": 0.0} active=1 verdict=PASS\n'
        receipt = {"run_id": "first", "verdict": "FAIL", "arms": FAILED}
        self.package("short-score", receipt, first + diagnostic + summary)
        self.package("score-start", receipt, first + "== arm empty 12:26:40\n" + diagnostic + summary)
        self.package("score-without-diagnostic", receipt, first + summary)
        report = self.index()
        for name, line in (("short-score", 7), ("score-start", 8)):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", f"{name}.arms.txt:{line}", "empty")
        self.detail(report, "score-without-diagnostic", "通过", "score-without-diagnostic.arms.txt:5")
        self.totals(report, {"demo": (0, 2, 1)}, (0, 2, 1))

    def test_complementary_same_run_pass_evidence(self):
        receipt = {"run_id": "second", "verdict": "PASS", "ran": list(EXPECTED),
                   "arms": {"solution": {"ok": True}}}
        prefix = FAIL_LOG + "run_id=second\n"
        self.package("complementary", receipt, prefix + EMPTY_OK + "verdict=PASS\n")
        self.package("no-earlier", receipt, "run_id=second\n" + EMPTY_OK + "verdict=PASS\n")
        self.package("missing", receipt, prefix + SOLUTION_OK + "verdict=PASS\n")
        self.package("unrelated", {**receipt, "run_id": "other"}, prefix + EMPTY_OK + "verdict=PASS\n")
        self.package("no-ran", {k: v for k, v in receipt.items() if k != "ran"}, prefix + PASS_LOG)
        self.package("no-expectations", receipt, prefix + PASS_LOG, expected=None)
        self.package("both-receipts", receipt)
        pkg = self.root / "demo/packages/both-receipts"
        nested = pkg / "evidence/arms/arms.json"
        nested.parent.mkdir()
        nested.write_text(json.dumps({**receipt, "arms": {"empty": {"ok": True}}}), encoding="utf-8")
        report = self.index()
        for name, line in (("complementary", 6), ("no-earlier", 3), ("no-ran", 7), ("no-expectations", 7)):
            with self.subTest(name=name):
                self.detail(report, name, "通过", "evidence/arms.json", f"{name}.arms.txt:{line}")
        self.detail(report, "both-receipts", "通过", "evidence/arms.json", "evidence/arms/arms.json")
        self.detail(report, "missing", "失败", "missing.arms.txt:3")
        self.detail(report, "unrelated", "失败", "unrelated.arms.txt:3")
        self.totals(report, {"demo": (2, 0, 5)}, (2, 0, 5))

    def test_complementary_same_run_unmeasured_evidence(self):
        receipt = {"run_id": "second", "verdict": "PASS", "ran": list(EXPECTED),
                   "arms": {"solution": {"ok": True}}}
        prefix = FAIL_LOG + "run_id=second\n"
        unmeasured = "empty reward=None expected=0.0 MISMATCH (没量到: image_missing)\nverdict=FAIL(没量到:empty)\n"
        self.package("partial-pass-full-log", receipt, prefix + SOLUTION_OK + unmeasured)
        self.package("partial-pass-partial-log", receipt, prefix + unmeasured)
        self.package("formal-undecidable", {**receipt, "verdict": "UNDECIDABLE", "unmeasured": ["determinism-invalid:1"]},
                     prefix + EMPTY_OK + "verdict=FAIL(determinism-invalid:1)\n")
        self.package("unmeasured-log-only", log=prefix + SOLUTION_OK + unmeasured)
        report = self.index()
        for name, line in (("partial-pass-full-log", 7), ("partial-pass-partial-log", 6), ("formal-undecidable", 6)):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", "evidence/arms.json", f"{name}.arms.txt:{line}")
        self.detail(report, "unmeasured-log-only", "未测量", "unmeasured-log-only.arms.txt:7")
        self.totals(report, {"demo": (0, 4, 0)}, (0, 4, 0))

    def test_named_failure_terminal_completes_formal_unmeasured_coverage(self):
        receipt = {"run_id": "second", "verdict": "UNDECIDABLE", "ran": list(EXPECTED),
                   "arms": {"empty": {"ok": True}}}
        prefix = PASS_LOG + "run_id=second\n" + EMPTY_OK
        self.package("named-terminal", receipt, prefix + "verdict=FAIL(solution)\n")
        self.package("matching-arm-row", receipt, prefix + SOLUTION_FAIL + "verdict=FAIL(solution)\n")
        self.package("bare-terminal", receipt, prefix + "verdict=FAIL\n")
        report = self.index()
        for name, line in (("named-terminal", 6), ("matching-arm-row", 7)):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", "evidence/arms.json", f"{name}.arms.txt:{line}", "solution")
        self.detail(report, "bare-terminal", "通过", "bare-terminal.arms.txt:3")
        self.totals(report, {"demo": (0, 2, 1)}, (0, 2, 1))

    def test_confirmed_failure_overrides_an_incomplete_pass(self):
        receipt = {"run_id": "second", "verdict": "PASS", "ran": list(EXPECTED),
                   "arms": {"solution": {"ok": True}}}
        prefix = PASS_LOG + "run_id=second\n"
        failed = "empty reward=0.5 expected=0.0 MISMATCH\nverdict=FAIL(empty)\n"
        self.package("full-log-failure", receipt, prefix + SOLUTION_OK + failed)
        self.package("short-log-failure", receipt, prefix + failed)
        self.package("log-only-failure", log=prefix + failed)
        report = self.index()
        for name, line in (("full-log-failure", 7), ("short-log-failure", 6), ("log-only-failure", 6)):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:{line}", "empty")
        self.totals(report, {"demo": (3, 0, 0)}, (3, 0, 0))

    def test_complete_receipt_does_not_hide_same_run_extra_not_run(self):
        receipt = {"run_id": "trial", "verdict": "PASS", "ran": list(EXPECTED), "arms": PASSED}
        partial = {**receipt, "all_declared": [*EXPECTED, "extra"], "not_run": ["extra"]}
        for name, flat, nested in (("both", receipt, partial), ("reversed", partial, receipt)):
            pkg = self.package(name, flat)
            path = pkg / "evidence/arms/arms.json"
            path.parent.mkdir()
            path.write_text(json.dumps(nested), encoding="utf-8")
        self.package("partial-only", partial)
        self.package("full-only", receipt)
        report = self.index()
        for name in ("both", "reversed"):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", "extra", "evidence/arms.json", "evidence/arms/arms.json")
        self.detail(report, "partial-only", "未测量", "extra")
        self.detail(report, "full-only", "通过")
        self.totals(report, {"demo": (0, 3, 1)}, (0, 3, 1))

    def test_explicit_log_subset_with_unknown_package_scope(self):
        later = ("run_id=second\n" + EMPTY_OK + "这次只跑请求的 1 条（EXPECTED.json 共 2 条）"
                 "—— 按请求的那一组对账\nverdict=PASS\n")
        receipt = {"run_id": "second", "verdict": "UNDECIDABLE", "arms": {}}
        self.package("no-expected", receipt, FAIL_LOG + later, expected=None)
        self.package("with-expected", receipt, FAIL_LOG + later)
        self.package("log-only", log=FAIL_LOG + later, expected=None)
        report = self.index()
        for name in ("no-expected", "with-expected", "log-only"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:3")
        self.totals(report, {"demo": (3, 0, 0)}, (3, 0, 0))

    def test_compatible_sources_supply_same_run_coverage(self):
        base = {"run_id": "second", "ran": list(EXPECTED)}
        compat = {**base, "solution": {"ok": True}}
        formal = {**base, "verdict": "PASS", "arms": {"solution": {"ok": True}}}
        supplement = {**base, "empty": {"ok": True}}
        self.package("compat-log", compat, "run_id=second\n" + EMPTY_OK + "verdict=PASS\n")
        for name, flat, nested, log in (
            ("formal-and-compat", formal, supplement, ""),
            ("both-compat", compat, supplement, ""),
            ("unrelated", formal, {**supplement, "run_id": "other"}, ""),
            ("later-mixed-pass", formal, {"run_id": "second", "empty": {"ok": True}}, FAIL_LOG + "run_id=second\n"),
            ("later-mixed-unknown", {**formal, "verdict": "UNDECIDABLE",
                                     "arms": {"solution": {"ok": False, "valid": False}}},
             {"run_id": "second", "empty": {"ok": True}}, FAIL_LOG + "run_id=second\n"),
            ("later-formal-pass", formal, {**base, "verdict": "PASS", "arms": {"empty": {"ok": True}}},
             FAIL_LOG + "run_id=second\n"),
            ("later-formal-unknown", {**formal, "verdict": "UNDECIDABLE",
                                      "arms": {"solution": {"ok": False, "valid": False}}},
             {**base, "verdict": "UNDECIDABLE", "arms": {"empty": {"ok": True}}}, FAIL_LOG + "run_id=second\n"),
        ):
            pkg = self.package(name, flat, log)
            path = pkg / "evidence/arms/arms.json"
            path.parent.mkdir()
            path.write_text(json.dumps(nested), encoding="utf-8")
        report = self.index()
        self.detail(report, "compat-log", "通过", "evidence/arms.json", "compat-log.arms.txt:3")
        for name in ("formal-and-compat", "both-compat", "later-mixed-pass", "later-formal-pass"):
            with self.subTest(name=name):
                self.detail(report, name, "通过", "evidence/arms.json", "evidence/arms/arms.json")
        self.detail(report, "unrelated", "未测量")
        for name in ("later-mixed-unknown", "later-formal-unknown"):
            self.detail(report, name, "未测量", "evidence/arms.json", "evidence/arms/arms.json")
        self.totals(report, {"demo": (0, 3, 5)}, (0, 3, 5))

    def test_opposing_formal_receipts_explain_same_run_conflict(self):
        passed = {"run_id": "trial", "verdict": "PASS", "arms": PASSED}
        failed = {"run_id": "trial", "verdict": "FAIL", "arms": FAILED}
        for name, flat, nested in (("fail-first", failed, passed), ("pass-first", passed, failed),
                                    ("different-id", failed, {**passed, "run_id": "other"})):
            pkg = self.package(name, flat)
            path = pkg / "evidence/arms/arms.json"
            path.parent.mkdir()
            path.write_text(json.dumps(nested), encoding="utf-8")
        report = self.index()
        for name in ("fail-first", "pass-first"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", "同次运行", "冲突", "按明确失败归类",
                            "evidence/arms.json", "evidence/arms/arms.json", "完整通过", "solution")
        self.detail(report, "different-id", "失败", "跨文件运行顺序无法确认")
        self.totals(report, {"demo": (3, 0, 0)}, (3, 0, 0))

    def test_truncated_log_retains_same_run_results_and_scope(self):
        log = FAIL_LOG + "run_id=second\n" + EMPTY_OK
        subset = log + "这次只跑请求的 1 条（EXPECTED.json 共 2 条）—— 按请求的那一组对账\n"
        complete = {"run_id": "second", "verdict": "PASS", "ran": list(EXPECTED),
                    "arms": {"solution": {"ok": True}}}
        partial = {**complete, "ran": ["empty"], "arms": {"empty": {"ok": True}}}
        self.package("subset-cutoff", partial, subset, expected=None)
        self.package("subset-terminal", partial, subset + "verdict=PASS\n", expected=None)
        self.package("complement-cutoff", complete, log)
        self.package("complement-terminal", complete, log + "verdict=PASS\n")
        self.package("unrelated-cutoff", {**complete, "run_id": "other"}, log)
        self.package("log-only-cutoff", log=FAIL_LOG + SOLUTION_OK + EMPTY_OK)
        report = self.index()
        for name in ("subset-cutoff", "subset-terminal", "unrelated-cutoff", "log-only-cutoff"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:3")
        self.detail(report, "complement-cutoff", "通过", "evidence/arms.json", "complement-cutoff.arms.txt", "empty")
        self.detail(report, "complement-terminal", "通过", "evidence/arms.json", "complement-terminal.arms.txt:6")
        self.totals(report, {"demo": (4, 0, 2)}, (4, 0, 2))

    def test_unknown_arm_notice_marks_end_of_measurements(self):
        expected = {**EXPECTED, "variant": "<solution"}
        variant = "variant reward=0.0 expected=<solution OK\n"
        earlier = SOLUTION_OK + "empty reward=0.5 expected=0.0 MISMATCH\n" + variant + "verdict=FAIL(empty)\n"
        full = SOLUTION_OK + EMPTY_OK + variant + "--arms 里有 EXPECTED.json 不认识的臂 1 条：variant\n"
        subset = SOLUTION_OK + EMPTY_OK + "这次只跑请求的 2 条（EXPECTED.json 共 2 条）—— 按请求的那一组对账\n"
        self.package("after-unknown", expected=expected, log=earlier + full + subset + "verdict=PASS\n")
        self.package("explicit-header", expected=expected, log=earlier + full + "== 闸门版本 v3\n"
                     + subset + "verdict=PASS\n")
        self.package("same-run-terminal", expected=expected, log=earlier + full + "verdict=PASS\n")
        report = self.index()
        for name in ("after-unknown", "explicit-header"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:4", "empty")
        self.detail(report, "same-run-terminal", "通过", "same-run-terminal.arms.txt:9")
        self.totals(report, {"demo": (2, 0, 1)}, (2, 0, 1))

    def test_truncated_diagnostic_blocks_same_run_score_pass(self):
        receipt = {"run_id": "trial", "verdict": "PASS", "arms_run": list(EXPECTED),
                   "arms": {"solution": {"score": 1.0, "error_code": None},
                            "empty": {"score": 0.0, "error_code": None}}}
        prefix = "run_id=trial\n"
        diagnostic = ("empty: 官方评测器没出结果（evaluator_timeout）：TimeoutExpired\n"
                      "empty: 这个 0 分不算证据 —— 它说的是「没量到」\n")
        summary = '{"solution":1.0,"empty":0.0} active=1 verdict=PASS\n'
        self.package("timeout-cutoff", receipt, prefix + diagnostic)
        self.package("timeout-summary", receipt, prefix + diagnostic + summary)
        self.package("id-no-diagnostic", receipt, prefix)
        self.package("unrelated-diagnostic", receipt, "run_id=other\n" + diagnostic)
        report = self.index()
        for name in ("timeout-cutoff", "timeout-summary"):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", "evidence/arms.json", f"{name}.arms.txt", "未测量：empty")
        self.detail(report, "id-no-diagnostic", "通过", "evidence/arms.json")
        self.detail(report, "unrelated-diagnostic", "通过", "evidence/arms.json")
        self.totals(report, {"demo": (0, 2, 2)}, (0, 2, 2))

    def test_compatible_pair_confirms_pass_without_log_terminal(self):
        base = {"run_id": "second", "ran": list(EXPECTED)}
        left = {**base, "solution": {"ok": True}}
        right = {**base, "empty": {"ok": True}}
        for name, flat, nested, log in (
            ("id-only", left, right, "run_id=second\n"),
            ("old-fail", left, right, FAIL_LOG + "run_id=second\n"),
            ("wrapped", {**base, "arms": {"solution": {"ok": True}}}, right, "run_id=second\n"),
            ("no-log", left, right, ""),
            ("with-terminal", left, right, FAIL_LOG + "run_id=second\nverdict=PASS\n"),
            ("confirmed-subset", left, right, FAIL_LOG + "run_id=second\n" + EMPTY_OK
             + "这次只跑请求的 1 条（EXPECTED.json 共 2 条）—— 按请求的那一组对账\n"),
        ):
            pkg = self.package(name, flat, log)
            path = pkg / "evidence/arms/arms.json"
            path.parent.mkdir()
            path.write_text(json.dumps(nested), encoding="utf-8")
        self.package("only-cutoff-supplement", left, FAIL_LOG + "run_id=second\n" + EMPTY_OK)
        report = self.index()
        for name in ("id-only", "old-fail", "wrapped", "no-log", "with-terminal"):
            with self.subTest(name=name):
                self.detail(report, name, "通过", "evidence/arms.json", "evidence/arms/arms.json")
        for name in ("confirmed-subset", "only-cutoff-supplement"):
            self.detail(report, name, "失败", f"{name}.arms.txt:3")
        self.totals(report, {"demo": (2, 0, 5)}, (2, 0, 5))

    def test_initial_unmeasured_in_cutoff_yields_to_formal_retry_result(self):
        receipt = {"run_id": "second", "verdict": "PASS", "ran": list(EXPECTED),
                   "arms": {"solution": {"ok": True, "valid": True, "reward": 1.0, "retry_ok": True},
                            "empty": {"ok": True, "valid": True, "reward": 0.0}}}
        initial = "run_id=second\nsolution reward=None expected=1.0 MISMATCH (没量到: image_missing)\n"
        finished = "solution 重测 reward=1.0 OK\n" + EMPTY_OK + "verdict=PASS\n"
        self.package("formal-after-cutoff", receipt, initial)
        self.package("formal-after-finished", receipt, initial + finished)
        report = self.index()
        self.detail(report, "formal-after-cutoff", "通过", "evidence/arms.json", "formal-after-cutoff.arms.txt")
        self.detail(report, "formal-after-finished", "通过", "evidence/arms.json", "formal-after-finished.arms.txt:5")
        self.totals(report, {"demo": (0, 0, 2)}, (0, 0, 2))

    def test_pending_retry_preserves_earlier_confirmed_failure(self):
        receipt = {"run_id": "second", "ran": list(EXPECTED), "solution": {"ok": True}}
        prefix = FAIL_LOG + "run_id=second\n"
        initial = "empty reward=None expected=0.0 MISMATCH (没量到: judge_incomplete)\n"
        retry_notice = "empty 没量到 —— 重测一次（排除负载/环境造成的假阴性）\n"
        no_reward = "empty 重测 reward=None 还是 MISMATCH\n"
        self.package("initial-cutoff", receipt, prefix + initial)
        self.package("retry-pending", receipt, prefix + initial + retry_notice)
        self.package("retry-cutoff", receipt, prefix + initial + retry_notice + no_reward)
        self.package("pass-row-cutoff", receipt, prefix + EMPTY_OK)
        self.package("initial-terminal", receipt, prefix + initial + "verdict=FAIL(没量到:empty)\n")
        self.package("retry-unmeasured", receipt, prefix + initial + retry_notice + no_reward
                     + "verdict=FAIL(没量到:empty)\n")
        self.package("retry-passed", receipt, prefix + initial + retry_notice
                     + "empty 重测 reward=0.0 OK\nverdict=PASS\n")
        report = self.index()
        for name in ("initial-cutoff", "retry-pending", "retry-cutoff", "pass-row-cutoff"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:3", "solution")
        self.detail(report, "initial-terminal", "未测量", "initial-terminal.arms.txt:6", "empty")
        self.detail(report, "retry-unmeasured", "未测量", "retry-unmeasured.arms.txt:8", "empty")
        self.detail(report, "retry-passed", "通过", "retry-passed.arms.txt:8")
        self.totals(report, {"demo": (4, 2, 1)}, (4, 2, 1))

    def test_cutoff_score_diagnostic_needs_package_conclusion(self):
        receipt = {"run_id": "second", "ran": list(EXPECTED), "solution": {"ok": True}}
        prefix = FAIL_LOG + "run_id=second\n"
        diagnostic = ("empty: 官方评测器没出结果（evaluator_timeout）：TimeoutExpired\n"
                      "empty: 这个 0 分不算证据 —— 它说的是「没量到」\n")
        self.package("diagnostic-cutoff", receipt, prefix + diagnostic)
        self.package("native-cutoff", receipt,
                     prefix + "empty reward=None expected=0.0 MISMATCH (没量到: image_missing)\n")
        self.package("diagnostic-terminal", receipt,
                     prefix + diagnostic + '{"solution":1.0,"empty":0.0} active=1 verdict=PASS\n')
        report = self.index()
        for name in ("diagnostic-cutoff", "native-cutoff"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:3", "solution")
        self.detail(report, "diagnostic-terminal", "未测量", "diagnostic-terminal.arms.txt:7", "empty")
        self.totals(report, {"demo": (2, 1, 0)}, (2, 1, 0))

    def test_scores_show_coverage_without_local_expectations(self):
        receipt = {"run_id": "second", "verdict": "PASS", "expect_source": "EXPECTED.json",
                   "active_tests": 1, "arms_run": list(EXPECTED), "arms_missing": [],
                   "arms_wrong": [], "arms_never_ran": [],
                   "arms": {"empty": {"score": 0.0, "error_code": "evaluator_timeout", "passed": 0}}}
        log = (FAIL_LOG + "run_id=second\nempty: 官方评测器没出结果（evaluator_timeout）：TimeoutExpired\n"
               '{"solution":1.0,"empty":0.0} active=1 verdict=PASS\n')
        self.package("no-expected-scores", receipt, log, expected=None)
        self.package("with-expected-scores", receipt, log)
        self.package("complete-score-receipt", {**receipt, "arms": {
            **receipt["arms"], "solution": {"score": 1.0, "error_code": None}}}, log, expected=None)
        self.package("only-scores", expected=None, log='{"solution":1.0,"empty":0.0} active=1 verdict=PASS\n')
        report = self.index()
        for name in ("no-expected-scores", "with-expected-scores", "complete-score-receipt"):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", "evidence/arms.json", f"{name}.arms.txt:6", "empty")
        self.detail(report, "only-scores", "未测量", "only-scores.arms.txt:1")
        self.totals(report, {"demo": (0, 4, 0)}, (0, 4, 0))

    def test_same_run_compatible_retry_supersedes_initial_mismatch(self):
        solution = {"ok": True, "reward": 1.0, "valid": True, "retry_ok": True,
                    "retry_reward": 1.0, "retry_valid": True}
        empty = {"ok": True, "reward": 0.0, "valid": True}
        receipt = {"run_id": "second", "ran": list(EXPECTED), "solution": solution, "empty": empty}
        log = (FAIL_LOG + "run_id=second\n" + SOLUTION_FAIL
               + "solution 没达期望 —— 重测一次（排除负载/环境造成的假阴性）\n")
        self.package("compat-cutoff", receipt, log)
        self.package("compat-finished", receipt, log + "solution 重测 reward=1.0 OK\n" + EMPTY_OK + "verdict=PASS\n")
        self.package("formal-cutoff", {"run_id": "second", "ran": list(EXPECTED), "verdict": "PASS",
                                      "arms": {"solution": solution, "empty": empty}}, log)
        self.package("retry-not-confirmed", {**receipt, "solution": {}}, log)
        self.package("retry-conflict", receipt, log + "solution 重测 reward=0.0 还是 MISMATCH\n")
        report = self.index()
        for name in ("compat-cutoff", "compat-finished", "formal-cutoff"):
            with self.subTest(name=name):
                self.detail(report, name, "通过", "evidence/arms.json", f"{name}.arms.txt")
        self.detail(report, "retry-not-confirmed", "失败", "retry-not-confirmed.arms.txt:3")
        self.detail(report, "retry-conflict", "失败", "同次证据冲突", "evidence/arms.json",
                    "retry-conflict.arms.txt:7（solution 重测 reward=0.0 还是 MISMATCH）")
        self.totals(report, {"demo": (2, 0, 3)}, (2, 0, 3))

    def test_direct_04_restart_does_not_inherit_previous_diagnostic(self):
        diagnostic = ("empty: 官方评测器没出结果（evaluator_timeout）：TimeoutExpired\n"
                      "empty: 这个 0 分不算证据 —— 它说的是「没量到」\n")
        first = "== arm solution 12:01:00\n== arm empty 12:01:01\n" + diagnostic
        second = ('== arm solution 12:30:00\n== arm empty 12:30:01\n'
                  '{"solution":1.0,"empty":0.0} active=1 verdict=PASS\n')
        self.package("direct-restart", log=first + second)
        self.package("wrapped-restart", log=first + "== 闸门版本 v2\n" + second)
        self.package("second-only", log=second)
        # 显式请求可在参考解阶段重复同一臂，该阶段内的启动都属于同一轮。
        self.package("repeated-reference", log="== arm solution 12:01:00\n"
                     "== arm solution 12:01:01\n== arm empty 12:01:02\n"
                     + diagnostic + '{"solution":1.0,"empty":0.0} active=1 verdict=PASS\n')
        report = self.index()
        for name, line in (("direct-restart", 7), ("wrapped-restart", 8), ("second-only", 3)):
            with self.subTest(name=name):
                self.detail(report, name, "通过", f"{name}.arms.txt:{line}")
        self.detail(report, "repeated-reference", "未测量", "repeated-reference.arms.txt:6", "empty")
        self.totals(report, {"demo": (0, 1, 3)}, (0, 1, 3))

    def test_compatible_final_results_confirm_pass_without_retry_metadata(self):
        base = {"run_id": "second", "ran": list(EXPECTED)}
        left = {**base, "solution": {"ok": True}}
        right = {**base, "empty": {"ok": True}}
        start = "run_id=second\n" + SOLUTION_FAIL
        for name, log in (
            ("cutoff-standalone", start),
            ("cutoff-after-failure", FAIL_LOG + start),
            ("completed-same-run", start + "solution 重测 reward=1.0 OK\n" + EMPTY_OK + "verdict=PASS\n"),
            ("without-log", ""),
        ):
            pkg = self.package(name, left, log)
            path = pkg / "evidence/arms/arms.json"
            path.parent.mkdir()
            path.write_text(json.dumps(right), encoding="utf-8")
        report = self.index()
        for name in ("cutoff-standalone", "cutoff-after-failure", "completed-same-run", "without-log"):
            with self.subTest(name=name):
                self.detail(report, name, "通过", "evidence/arms.json", "evidence/arms/arms.json")
        self.totals(report, {"demo": (0, 0, 4)}, (0, 0, 4))

    def test_flat_compatible_receipt_can_have_arm_named_arms(self):
        expected = {"solution": 1.0, "arms": 0.0}
        passed = {"solution": {"ok": True, "reward": 1.0, "valid": True},
                  "arms": {"ok": True, "reward": 0.0, "valid": True}}
        failed = {**passed, "arms": {"ok": False, "reward": 0.5, "valid": True}}
        self.package("flat-passed", passed, expected=expected)
        self.package("flat-failed", failed, expected=expected)
        self.package("nested-passed", {"arms": passed}, expected=expected)
        self.package("nested-failed", {"arms": failed}, expected=expected)
        report = self.index()
        for name in ("flat-passed", "nested-passed"):
            with self.subTest(name=name):
                self.detail(report, name, "通过", "evidence/arms.json")
        for name in ("flat-failed", "nested-failed"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", "evidence/arms.json：失败（arms）")
        self.totals(report, {"demo": (2, 0, 2)}, (2, 0, 2))

    def test_04_reference_phase_restart_accepts_reuse_and_repeated_time(self):
        new_start = "== arm solution 12:01:00\n"
        reuse_start = "== arm solution 复用本轮已有的结果 2026-12-11 11:55:00\n"
        failed_empty = ("== arm empty 12:01:01\n"
                        "empty: 官方评测器没出结果（evaluator_timeout）：TimeoutExpired\n")
        passed_empty = ('== arm empty 12:30:01\n'
                        '{"solution":1.0,"empty":0.0} active=1 verdict=PASS\n')
        for name, first, second in (
            ("cached-first", reuse_start, "== arm solution 12:30:00\n"),
            ("cached-second", new_start, reuse_start),
            ("same-clock", new_start, new_start),
            ("same-cache", reuse_start, reuse_start),
            ("fresh-starts", new_start, "== arm solution 12:30:00\n"),
            ("version-header", new_start, "== 闸门版本 v2\n" + reuse_start),
        ):
            self.package(name, log=first + failed_empty + second + passed_empty)
        self.package("same-phase", log=new_start + reuse_start + failed_empty + passed_empty.splitlines()[-1] + "\n")
        report = self.index()
        for name in ("cached-first", "cached-second", "same-clock", "same-cache", "fresh-starts", "version-header"):
            with self.subTest(name=name):
                line = 7 if name == "version-header" else 6
                self.detail(report, name, "通过", f"{name}.arms.txt:{line}")
        self.detail(report, "same-phase", "未测量", "same-phase.arms.txt:5", "empty")
        self.totals(report, {"demo": (0, 1, 6)}, (0, 1, 6))

    def test_empty_arms_in_compatible_flat_receipt_keeps_other_result(self):
        expected = {"solution": 1.0, "arms": 0.0}
        failed = {"solution": {"ok": False, "valid": True, "reward": 0.0}, "arms": None}
        self.package("flat-null", failed, expected=expected)
        self.package("ran-only-null", {**failed, "ran": list(expected)}, expected=None)
        self.package("requested-null", {**failed, "requested": list(expected), "ran": list(expected)}, expected=None)
        self.package("flat-empty", {**failed, "arms": {}}, expected=expected)
        self.package("flat-invalid", {**failed, "arms": {"valid": False}}, expected=expected)
        self.package("nested-null", {"arms": failed}, expected=expected)
        self.package("nested-empty", {"arms": {**failed, "arms": {}}}, expected=expected)
        self.package("nested-invalid", {"arms": {**failed, "arms": {"valid": False}}}, expected=expected)
        self.package("explicit-unmeasured", {**failed, "arms": {"ok": False, "valid": False}},
                     expected=expected)
        self.package("only-partial-pass", {**failed, "solution": {"ok": True}}, expected=expected)
        self.package("empty-wrapper", {"arms": None})
        report = self.index()
        for name in ("flat-null", "ran-only-null", "requested-null", "flat-empty", "flat-invalid",
                     "nested-null", "nested-empty", "nested-invalid", "explicit-unmeasured"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", "evidence/arms.json：失败（solution）")
        self.detail(report, "only-partial-pass", "未测量", "未测量：arms")
        self.detail(report, "empty-wrapper", "未测量", "缺少完整臂证据")
        self.totals(report, {"demo": (9, 2, 0)}, (9, 2, 0))

    def test_archived_flat_arms_shape_keeps_sibling_result_without_expectations(self):
        solution = {"ok": False, "valid": True, "reward": 0.0}
        failed = {"solution": solution, "arms": None}
        variants = {
            "archived-null": failed,
            "archived-empty": {**failed, "arms": {}},
            "archived-invalid": {**failed, "arms": {"valid": False}},
            "only-not-run": {**failed, "not_run": ["arms"]},
            "only-unmeasured": {**failed, "unmeasured": ["arms"]},
            "nested-not-run": {"arms": failed, "not_run": ["arms"]},
            "nested-empty": {"arms": {**failed, "arms": {}}},
            "nested-invalid": {"arms": {**failed, "arms": {"valid": False}}},
        }
        for name, receipt in variants.items():
            self.package(name, receipt, expected=None)
        self.package("archived-partial-pass", {**failed, "solution": {"ok": True}}, expected=None)
        report = self.index()
        for name in variants:
            with self.subTest(name=name):
                self.detail(report, name, "失败", "evidence/arms.json：失败（solution）")
        self.detail(report, "archived-partial-pass", "未测量", "未测量：arms")
        self.totals(report, {"demo": (8, 1, 0)}, (8, 1, 0))

    def test_flat_arms_with_empty_reward_keeps_measured_sibling_failure(self):
        expected = {"solution": 1.0, "arms": 0.0}
        failed = {"solution": {"ok": False, "valid": True, "reward": 0.0}, "arms": {"reward": None}}
        with_expectation = {**failed, "arms": {"reward": None, "expected": {"reward": 0.0, "valid": True}}}
        for name, receipt, scope in (
            ("null-reward", failed, expected),
            ("object-expectation", with_expectation, expected),
            ("no-expectations", with_expectation, None),
            ("nested-control", {"arms": with_expectation}, expected),
            ("invalid-control", {**failed, "arms": {"valid": False}}, expected),
        ):
            self.package(name, receipt, expected=scope)
        # reward 也可以是外层映射里的真实臂名。
        self.package("nested-reward-arm", {"arms": {"reward": None, "solution": {"ok": True}}},
                     expected={"solution": 1.0, "reward": 0.0})
        self.package("partial-pass", {**failed, "solution": {"ok": True}}, expected=None)
        report = self.index()
        for name in ("null-reward", "object-expectation", "no-expectations", "nested-control", "invalid-control"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", "evidence/arms.json：失败（solution）")
        self.detail(report, "nested-reward-arm", "未测量", "未测量：reward")
        self.detail(report, "partial-pass", "未测量", "缺少完整臂证据")
        self.totals(report, {"demo": (5, 2, 0)}, (5, 2, 0))

    def test_flat_arms_with_empty_score_keeps_measured_sibling_failure(self):
        failed = {"solution": FAILED["solution"], "arms": {"score": None}}
        expected = {"solution": 1.0, "arms": 0.0}
        for name, receipt, scope in (
            ("null-score", failed, expected),
            ("archived-null-score", failed, None),
            ("score-with-error", {**failed, "arms": {"score": None, "error": "no eval.json"}}, expected),
            ("nested-score-record", {"arms": failed}, expected),
        ):
            self.package(name, receipt, expected=scope)
        self.package("nested-score-arm", {"arms": {"score": None, "solution": {"ok": True}}},
                     expected={"score": 0.0, "solution": 1.0})
        report = self.index()
        for name in ("null-score", "archived-null-score", "score-with-error", "nested-score-record"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", "evidence/arms.json：失败（solution）")
        self.detail(report, "nested-score-arm", "未测量", "未测量：score")
        self.totals(report, {"demo": (4, 1, 0)}, (4, 1, 0))

    def test_flat_arm_records_and_receipt_metadata_are_distinct(self):
        expected = {"solution": 1.0, "mismatched": 0.0, "unmeasured": 0.0}
        records = {arm: {"ok": True, "valid": True, "reward": reward} for arm, reward in expected.items()}
        self.package("flat-collisions", records, expected=expected)
        self.package("flat-no-expectations", records, expected=None)
        self.package("nested-collisions", {"arms": records}, expected=expected)
        self.package("metadata-only", {"solution": records["solution"], "unmeasured": ["没量到:empty"]},
                     expected=EXPECTED)
        self.package("mixed-collision", {"solution": records["solution"], "unmeasured": records["unmeasured"],
                                         "mismatched": ["solution"]},
                     expected={"solution": 1.0, "unmeasured": 0.0})
        report = self.index()
        for name in ("flat-collisions", "flat-no-expectations", "nested-collisions"):
            with self.subTest(name=name):
                self.detail(report, name, "通过", "evidence/arms.json：完整通过")
        for name in ("metadata-only", "mixed-collision"):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", "evidence/arms.json")
        self.totals(report, {"demo": (0, 2, 3)}, (0, 2, 3))

    def test_cutoff_after_measured_retry_failure_replaces_earlier_pass(self):
        first = PASS_LOG + "== 闸门版本 v2\n" + SOLUTION_FAIL
        notice = "solution 没达期望 —— 重测一次（排除负载/环境造成的假阴性）\n"
        failed_retry = "solution 重测 reward=0.0 还是 MISMATCH\n"
        self.package("before-retry", log=first + notice)
        self.package("missing-retry", log=first + notice + "solution 重测 reward=None 还是 MISMATCH\n")
        self.package("failed-retry-only", log=first + notice + failed_retry)
        self.package("measured-retry", log=first + notice + failed_retry + EMPTY_OK)
        self.package("receipt-write-before-cutoff", log=first + notice + failed_retry + EMPTY_OK
                     + "证据已写进包：case/evidence/arms\n")
        self.package("with-terminal", log=first + notice + failed_retry + EMPTY_OK + "verdict=FAIL(solution)\n")
        report = self.index()
        self.detail(report, "before-retry", "通过", "before-retry.arms.txt:3")
        self.detail(report, "missing-retry", "失败", "missing-retry.arms.txt:5（solution reward=0.0")
        for name in ("failed-retry-only", "measured-retry", "receipt-write-before-cutoff"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:7（solution 重测 reward=0.0 还是 MISMATCH）")
        self.detail(report, "with-terminal", "失败", "with-terminal.arms.txt:9", "solution")
        self.totals(report, {"demo": (5, 0, 1)}, (5, 0, 1))

    def test_cutoff_retains_final_measured_mismatches_without_terminal(self):
        prefix = PASS_LOG + "== 闸门版本 v2\n"
        empty_fail = "empty reward=0.5 expected=0.0 MISMATCH\n"
        after_write = "证据已写进包：case/evidence/arms\n"
        determinism = "determinism 2 次: [1.0, 1.0] OK\n"
        no_score = "solution 重测 reward=None 还是 MISMATCH\n"
        failures = (
            ("ordinary-after-write", SOLUTION_OK + empty_fail + after_write, 6, empty_fail.strip()),
            ("ordinary-after-determinism", SOLUTION_OK + empty_fail + determinism, 6, empty_fail.strip()),
            ("ordinary-at-cutoff", SOLUTION_OK + empty_fail, 6, empty_fail.strip()),
            ("ordinary-with-verdict", SOLUTION_OK + empty_fail + after_write + "verdict=FAIL(empty)\n", 8,
             "verdict=FAIL(empty)"),
            ("reference-after-write", SOLUTION_FAIL + no_score + EMPTY_OK + after_write, 5, SOLUTION_FAIL.strip()),
            ("reference-after-determinism", SOLUTION_FAIL + determinism, 5, SOLUTION_FAIL.strip()),
        )
        for name, tail, _, _ in failures:
            self.package(name, log=prefix + tail)
        for name, tail in (
            ("reference-before-retry", SOLUTION_FAIL),
            ("reference-retry-succeeds", SOLUTION_FAIL + "solution 重测 reward=1.0 OK\n" + EMPTY_OK + after_write),
            ("ordinary-unmeasured", SOLUTION_OK
             + "empty reward=None expected=0.0 MISMATCH (没量到: image_missing)\n" + after_write),
        ):
            self.package(name, log=prefix + tail)
        report = self.index()
        for name, _, line, evidence in failures:
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:{line}（{evidence}）")
        for name in ("reference-before-retry", "reference-retry-succeeds", "ordinary-unmeasured"):
            self.detail(report, name, "通过", f"{name}.arms.txt:3")
        self.totals(report, {"demo": (6, 0, 3)}, (6, 0, 3))

    def test_startup_abort_belongs_to_next_run(self):
        failed = SOLUTION_OK + "empty reward=0.5 expected=0.0 MISMATCH\n"
        for kind, abort in (
            ("install", "镜像装不进来，停止：not found\n"),
            ("missing", "ARMS 不可判定：任务镜像不在这个 daemon 上\n"),
        ):
            for suffix, boundary in (
                ("direct", ""), ("written", "证据已写进包：case/evidence/arms\n"),
                ("headline", "== 闸门版本 v2\n"),
            ):
                self.package(f"{kind}-{suffix}", log=failed + boundary + abort)
        self.package("no-abort", log=failed)
        self.package("only-abort", log="镜像装不进来，停止：not found\n")
        report = self.index()
        for name in ("install-direct", "install-written", "install-headline", "missing-direct",
                     "missing-written", "missing-headline", "no-abort"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:2（empty reward=0.5")
        self.detail(report, "only-abort", "未测量", "only-abort.arms.txt:1（镜像装不进来")
        self.totals(report, {"demo": (7, 1, 0)}, (7, 1, 0))

    def test_next_arm_confirms_previous_reference_mismatch(self):
        prefix = PASS_LOG + "== 闸门版本 v2\n"
        notice = "solution 没达期望 —— 重测一次（排除负载/环境造成的假阴性）\n"
        missing_retry = "solution 重测 reward=None 还是 MISMATCH\n"
        self.package("retry-disabled", log=prefix + SOLUTION_FAIL + EMPTY_OK)
        self.package("retry-no-score", log=prefix + SOLUTION_FAIL + notice + missing_retry + EMPTY_OK)
        self.package("retry-pending", log=prefix + SOLUTION_FAIL + notice)
        self.package("retry-succeeded", log=prefix + SOLUTION_FAIL + notice + "solution 重测 reward=1.0 OK\n" + EMPTY_OK)
        self.package("both-unmeasured", log=prefix + "solution reward=None expected=1.0 MISMATCH (没量到: error)\n"
                     + missing_retry + EMPTY_OK)
        report = self.index()
        for name in ("retry-disabled", "retry-no-score"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:5（solution reward=0.0")
        for name in ("retry-pending", "retry-succeeded", "both-unmeasured"):
            self.detail(report, name, "通过", f"{name}.arms.txt:3")
        self.totals(report, {"demo": (2, 0, 3)}, (2, 0, 3))

    def test_truncated_determinism_requires_measured_drift(self):
        prefix = PASS_LOG + "== 闸门版本 v2\n" + SOLUTION_OK + EMPTY_OK
        drift = "determinism 2 次: [1.0, 0.0] DRIFT\n"
        self.package("drift-cutoff", log=prefix + drift)
        self.package("drift-terminal", log=prefix + drift + "verdict=FAIL(determinism)\n")
        self.package("same-score", log=prefix + "determinism 2 次: [1.0, 1.0] OK\n")
        self.package("no-valid-repeat", log=prefix + "determinism 2 次: [1.0] DRIFT\n"
                     "一次有效的复跑都没有 —— 这不是通过，是没量到\n")
        self.package("missing-score", log=prefix + "determinism 2 次: [1.0, null] DRIFT\n")
        self.package("inconsistent-label", log=prefix + "determinism 2 次: [1.0, 1.0] DRIFT\n")
        report = self.index()
        self.detail(report, "drift-cutoff", "失败", "drift-cutoff.arms.txt:7（determinism 2 次: [1.0, 0.0] DRIFT）")
        self.detail(report, "drift-terminal", "失败", "drift-terminal.arms.txt:8（verdict=FAIL(determinism)）")
        for name in ("same-score", "no-valid-repeat", "missing-score", "inconsistent-label"):
            self.detail(report, name, "通过", f"{name}.arms.txt:3")
        self.totals(report, {"demo": (2, 0, 4)}, (2, 0, 4))

    def test_last_arm_no_score_retry_preserves_measured_mismatch(self):
        prefix = PASS_LOG + "== 闸门版本 v2\n" + EMPTY_OK + SOLUTION_FAIL
        notice = "solution 没达期望 —— 重测一次（排除负载/环境造成的假阴性）\n"
        retry = "solution 重测 reward=None 还是 MISMATCH\n"
        expected = {"empty": 0.0, "solution": 1.0}
        self.package("last-no-score", expected=expected, log=prefix + notice + retry)
        self.package("last-with-verdict", expected=expected, log=prefix + notice + retry + "verdict=FAIL(solution)\n")
        self.package("last-pending", expected=expected, log=prefix + notice)
        self.package("last-successful", expected=expected, log=prefix + notice + "solution 重测 reward=1.0 OK\n")
        report = self.index()
        self.detail(report, "last-no-score", "失败", "last-no-score.arms.txt:6（solution reward=0.0")
        self.detail(report, "last-with-verdict", "失败", "last-with-verdict.arms.txt:9（verdict=FAIL(solution)）")
        for name in ("last-pending", "last-successful"):
            self.detail(report, name, "通过", f"{name}.arms.txt:3")
        self.totals(report, {"demo": (2, 0, 2)}, (2, 0, 2))

    def test_determinism_compares_valid_scores_when_base_is_missing(self):
        missing_base = ("solution reward=None expected=1.0 MISMATCH (没量到: image_missing)\n"
                        "solution 没量到 —— 重测一次（排除负载/环境造成的假阴性）\n"
                        "solution 重测 reward=None 还是 MISMATCH\n" + EMPTY_OK)
        verdict = "verdict=FAIL(没量到:solution,determinism)\n"
        drift = "determinism 3 次: [None, 1.0, 0.0] DRIFT\n"
        self.package("measured-cutoff", log=PASS_LOG + missing_base + drift)
        self.package("measured-terminal", log=missing_base + drift + verdict)
        self.package("same-cutoff", log=PASS_LOG + missing_base + "determinism 3 次: [None, 1.0, 1.0] DRIFT\n")
        for name, summary in (
            ("same-terminal", "determinism 3 次: [None, 1.0, 1.0] DRIFT\n"),
            ("single-terminal", "determinism 2 次: [None, 1.0] DRIFT\n"),
        ):
            self.package(name, log=missing_base + summary + verdict)
        ordinary_fail = missing_base.replace(EMPTY_OK, "empty reward=0.5 expected=0.0 MISMATCH\n")
        self.package("ordinary-failure", log=ordinary_fail + "determinism 2 次: [None, 1.0] DRIFT\n"
                     "verdict=FAIL(没量到:solution,empty,determinism)\n")
        report = self.index()
        self.detail(report, "measured-cutoff", "失败", "measured-cutoff.arms.txt:8（determinism 3 次: [None, 1.0, 0.0]")
        self.detail(report, "measured-terminal", "失败", "measured-terminal.arms.txt:5（determinism 3 次: [None, 1.0, 0.0]")
        self.detail(report, "same-cutoff", "通过", "same-cutoff.arms.txt:3")
        for name in ("same-terminal", "single-terminal"):
            self.detail(report, name, "未测量", f"{name}.arms.txt:5", "未测量：solution")
        self.detail(report, "ordinary-failure", "失败", "实测失败：empty")
        self.totals(report, {"demo": (3, 2, 1)}, (3, 2, 1))

    def test_measured_drift_is_independent_of_same_named_arm(self):
        expected = {**EXPECTED, "determinism": 0.0}
        checks = SOLUTION_OK + EMPTY_OK + "determinism reward=0.0 expected=0.0 OK\n"
        drift = "determinism 2 次: [1.0, 0.0] DRIFT\n"
        self.package("collision", expected=expected, log=checks + drift + "verdict=FAIL(determinism)\n")
        self.package("collision-cutoff", expected=expected, log=checks + drift)
        self.package("collision-no-drift", expected=expected,
                     log=checks + "determinism 2 次: [1.0, 1.0] OK\nverdict=PASS\n")
        report = self.index()
        for name in ("collision", "collision-cutoff"):
            self.detail(report, name, "失败", f"{name}.arms.txt:4（determinism 2 次: [1.0, 0.0] DRIFT）")
        self.detail(report, "collision-no-drift", "通过", "collision-no-drift.arms.txt:5")
        self.totals(report, {"demo": (2, 0, 1)}, (2, 0, 1))

    def test_consistent_summary_keeps_declared_same_named_arm_failure(self):
        expected = {**EXPECTED, "determinism": 0.0}
        checks = SOLUTION_OK + EMPTY_OK
        summary = "determinism 2 次: [1.0, 1.0] OK\n"
        verdict = "verdict=FAIL(determinism)\n"
        cases = (
            ("full-log", checks + "determinism reward=0.5 expected=0.0 MISMATCH\n" + summary + verdict, 5),
            ("other-arms-only", checks + summary + verdict, 4),
            ("summary-and-verdict", summary + verdict, 2),
            ("verdict-only", verdict, 1),
        )
        for name, log, _ in cases:
            self.package(name, expected=expected, log=log)
        self.package("undeclared-name", log=checks + summary + verdict)
        report = self.index()
        for name, _, line in cases:
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:{line}（verdict=FAIL(determinism)）",
                            "实测失败：determinism")
        self.detail(report, "undeclared-name", "未测量", "undeclared-name.arms.txt:4")
        self.totals(report, {"demo": (4, 1, 0)}, (4, 1, 0))

    def test_second_determinism_summary_starts_an_independent_run(self):
        checks = SOLUTION_OK + EMPTY_OK
        first = checks + "determinism 2 次: [1.0, 0.0] DRIFT\n"
        summary = "determinism 2 次: [1.0, 1.0] OK\n"
        verdict = "verdict=PASS\n"
        self.package("double-summary", log=first + summary + verdict)
        self.package("double-summary-cutoff", log=first + summary)
        self.package("header-control", log=first + "== 闸门版本 v2\n" + summary + verdict)
        self.package("partial-later", log=first + EMPTY_OK + summary + verdict)
        self.package("complete-later", log=first + checks + summary + verdict)
        report = self.index()
        for name in ("double-summary", "double-summary-cutoff", "header-control", "partial-later"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:3（determinism 2 次: [1.0, 0.0] DRIFT）")
        self.detail(report, "complete-later", "通过", "complete-later.arms.txt:7（verdict=PASS）")
        self.totals(report, {"demo": (4, 0, 1)}, (4, 0, 1))

    def test_unmeasured_determinism_summary_keeps_proven_same_named_arm_failure(self):
        expected = {**EXPECTED, "determinism": 0.0}
        absent_repeat = ("determinism 2 次: [1.0] DRIFT\n"
                         "其中 1 次没量到（每次已重试一次）：第2次 image_missing —— 这不算漂移，单独记 invalid\n"
                         "一次有效的复跑都没有 —— 这不是通过，是没量到\n")
        absent_base = "determinism 2 次: [None, 1.0] DRIFT\n"
        examples = (
            ("no-repeat-tail", absent_repeat, "determinism,determinism-invalid:1,determinism-not-measured"),
            ("two-bare-tail", absent_base, "没量到:solution,determinism,determinism"),
            ("two-bare-with-checks", "solution reward=None expected=1.0 MISMATCH (没量到: image_missing)\n"
             + "solution 重测 reward=None 还是 MISMATCH\n" + EMPTY_OK + absent_base,
             "没量到:solution,determinism,determinism"),
        )
        for name, log, verdict in examples:
            self.package(name, expected=expected, log=log + f"verdict=FAIL({verdict})\n")
        self.package("only-missing-repeat", expected=expected,
                     log=absent_repeat + "verdict=FAIL(determinism-invalid:1,determinism-not-measured)\n")
        self.package("only-one-bare", expected=expected, log=absent_base + "verdict=FAIL(没量到:solution,determinism)\n")
        report = self.index()
        for name, log, verdict in examples:
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:{len(log.splitlines()) + 1}（verdict=FAIL({verdict})）",
                            "实测失败：determinism")
        self.detail(report, "only-missing-repeat", "未测量", "only-missing-repeat.arms.txt:4")
        self.detail(report, "only-one-bare", "未测量", "only-one-bare.arms.txt:2")
        self.totals(report, {"demo": (3, 2, 0)}, (3, 2, 0))

    def test_second_scope_notice_starts_an_independent_run(self):
        scope = "这次只跑请求的 2 条（EXPECTED.json 共 2 条）—— 按请求的那一组对账\n"
        middle = SOLUTION_OK + EMPTY_OK + scope
        tail = scope + "verdict=PASS\n"
        self.package("repeated-scope", log=FAIL_LOG + middle + tail)
        self.package("titled-control", log=FAIL_LOG + middle + "== 闸门版本 v3\n" + tail)
        self.package("partial-later", log=FAIL_LOG + middle + EMPTY_OK + tail)
        self.package("complete-later", log=FAIL_LOG + middle + SOLUTION_OK + EMPTY_OK + tail)
        summary = "determinism 2 次: [1.0, 1.0] OK\n"
        self.package("same-run-summary-and-scope", log=FAIL_LOG + SOLUTION_OK + EMPTY_OK + summary + tail)
        report = self.index()
        for name in ("repeated-scope", "titled-control", "partial-later"):
            self.detail(report, name, "失败", f"{name}.arms.txt:3（verdict=FAIL(solution)）")
        self.detail(report, "complete-later", "通过", "complete-later.arms.txt:10（verdict=PASS）")
        self.detail(report, "same-run-summary-and-scope", "通过", "same-run-summary-and-scope.arms.txt:8（verdict=PASS）")
        self.totals(report, {"demo": (3, 0, 2)}, (3, 0, 2))

    def test_receipt_write_separates_later_scope_or_write_notice(self):
        checks = SOLUTION_OK + EMPTY_OK
        written = "证据已写进包：case/evidence/arms\n"
        scope = "这次只跑请求的 2 条（EXPECTED.json 共 2 条）—— 按请求的那一组对账\n"
        passed = "verdict=PASS\n"
        cutoff = FAIL_LOG + checks + written
        self.package("scope-after-write", log=cutoff + scope + passed)
        self.package("write-after-write", log=cutoff + written + passed)
        self.package("heading-control", log=cutoff + "== 闸门版本 v3\n" + scope + passed)
        self.package("later-full-run", log=cutoff + checks + scope + passed)
        self.package("scope-before-write", log=FAIL_LOG + checks + scope + written + passed)
        report = self.index()
        for name in ("scope-after-write", "write-after-write", "heading-control"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:3（verdict=FAIL(solution)）")
        self.detail(report, "later-full-run", "通过", "later-full-run.arms.txt:10（verdict=PASS）")
        self.detail(report, "scope-before-write", "通过", "scope-before-write.arms.txt:8（verdict=PASS）")
        self.totals(report, {"demo": (3, 0, 2)}, (3, 0, 2))

    def test_evidence_copy_warning_separates_later_scope(self):
        self.assert_evidence_copy_separates_later_scope("证据树整体拷贝失败（Error），已逐个拷；拷不动 0 个：[]\n")

    def test_skipped_large_submission_separates_later_scope(self):
        self.assert_evidence_copy_separates_later_scope("1 条臂的 submission 太大，没有拷进题包证据（原件在 gates/ 下）\n")

    def assert_evidence_copy_separates_later_scope(self, warning):
        expected = {"solution": 1.0, "probe": 0.0}
        checks = SOLUTION_OK + "probe reward=0.0 expected=0.0 OK\n"
        first = SOLUTION_OK + "probe reward=0.5 expected=0.0 MISMATCH\nverdict=FAIL(probe)\n"
        scope = "这次只跑请求的 2 条（EXPECTED.json 共 2 条）—— 按请求的那一组对账\n"
        written = "证据已写进包：case/evidence/arms\n"
        cutoff = first + checks + warning
        for name, log in (
            ("copy-conflation", cutoff + scope),
            ("heading-control", cutoff + "== 闸门版本 3\n" + scope),
            ("later-full", cutoff + checks + scope),
            ("same-run", first + checks + scope + warning + written),
        ):
            self.package(name, expected=expected, log=log + "verdict=PASS\n")
        report = self.index()
        for name, state, line in (("copy-conflation", "失败", 3), ("heading-control", "失败", 3),
                                  ("later-full", "通过", 10), ("same-run", "通过", 9)):
            self.detail(report, name, state, f"{name}.arms.txt:{line}（verdict=")
        self.totals(report, {"demo": (2, 0, 2)}, (2, 0, 2))

    def test_evidence_write_error_separates_later_scope(self):
        expected = {"solution": 1.0, "probe": 0.0}
        probe_ok = "probe reward=0.0 expected=0.0 OK\n"
        checks = SOLUTION_OK + probe_ok
        first = SOLUTION_OK + "probe reward=1.0 expected=0.0 MISMATCH\nverdict=FAIL(probe)\n"
        error = "写 evidence/determinism.json 失败：IsADirectoryError —— 04 的包闸门会因此 FAIL\n"
        scope = "这次只跑请求的 2 条（EXPECTED.json 共 2 条）—— 按请求的那一组对账\n"
        written = "证据已写进包：case/evidence/arms\n"
        cutoff = first + checks + error
        for name, log in (
            ("unheaded", cutoff + scope),
            ("heading-control", cutoff + "== 闸门版本 v2\n" + scope),
            ("later-full", cutoff + checks + scope),
            ("same-run", first + checks + scope + error + written),
        ):
            self.package(name, expected=expected, log=log + "verdict=PASS\n")
        report = self.index()
        for name, state, line in (("unheaded", "失败", 3), ("heading-control", "失败", 3),
                                  ("later-full", "通过", 10), ("same-run", "通过", 9)):
            self.detail(report, name, state, f"{name}.arms.txt:{line}（verdict=")
        self.totals(report, {"demo": (2, 0, 2)}, (2, 0, 2))

    def test_truncated_log_keeps_confirmed_scan_failure(self):
        prefix = PASS_LOG + SOLUTION_OK + EMPTY_OK
        written = "证据已写进包：case/evidence/arms\n"
        scans = {
            "refscan": "refscan 命中 1 个：判分期候选能读到和 /tests 内容相同的文件 /example",
            "hidden-readable": "隐藏数据对 nobody 可读（A 类，实测）：/example",
        }
        for name, scan in scans.items():
            self.package(name, log=prefix + scan + "\n" + written)
            self.package(f"{name}-terminal", log=prefix + scan + "\n" + written + f"verdict=FAIL({name})\n")
        self.package("scan-not-run", log=prefix + "refscan 没跑起来（不阻断，但要查）：没有结果\n" + written)
        self.package("scan-zero", log=prefix + "refscan 命中 0 个：没有匹配\n" + written)
        report = self.index()
        for name, scan in scans.items():
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:6（{scan}）")
                self.detail(report, f"{name}-terminal", "失败", f"{name}-terminal.arms.txt:8")
        for name in ("scan-not-run", "scan-zero"):
            self.detail(report, name, "通过", f"{name}.arms.txt:3")
        self.totals(report, {"demo": (4, 0, 2)}, (4, 0, 2))

    def test_run_arms_finish_order_separates_log_tails(self):
        checks = SOLUTION_OK + EMPTY_OK
        prefix = FAIL_LOG + checks
        summary = "determinism 2 次: [1.0, 1.0] OK\n"
        no_repeat = "一次有效的复跑都没有 —— 这不是通过，是没量到\n"
        scan = "refscan 没跑起来（不阻断，但要查）：读不出来\n"
        scope = "这次只跑请求的 2 条（EXPECTED.json 共 2 条）—— 按请求的那一组对账\n"
        written = "证据已写进包：case/evidence/arms\n"
        warning = ("WARN 判据改了 /logs/verifier 的归属（分数要借 root 才读得到）："
                   "solution —— 判分契约不许动分数通道的归属，交付前修掉\n")
        passed = "verdict=PASS\n"
        warned_pass = "verdict=PASS WARN(access-root-only:1)\n"
        incomplete = {
            "repeated-warning": prefix + warning + warning + warned_pass,
            "repeated-warning-after-write": prefix + written + warning + warning + warned_pass,
            "scan-after-scope": prefix + scope + scan + passed,
            "rerun-after-write": prefix + written + no_repeat + "verdict=FAIL(determinism-invalid:1,determinism-not-measured)\n",
            "write-after-warning": prefix + warning + written + passed,
            "scope-after-warning": prefix + warning + scope + passed,
            "titled-control": prefix + warning + "== 闸门版本 v3\n" + written + passed,
        }
        complete = {
            "single-warning": prefix + warning + warned_pass,
            "ordered-tail": prefix + summary + scan + scope + written + warning + warned_pass,
            "complete-later-run": prefix + warning + checks + written + warning + warned_pass,
        }
        for name, log in {**incomplete, **complete}.items():
            self.package(name, log=log)
        report = self.index()
        for name in incomplete:
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:3（verdict=FAIL(solution)）")
        for name, log in complete.items():
            with self.subTest(name=name):
                self.detail(report, name, "通过", f"{name}.arms.txt:{len(log.splitlines())}（verdict=PASS")
        self.totals(report, {"demo": (7, 0, 3)}, (7, 0, 3))

    def test_independent_scan_failure_survives_passing_same_named_arm(self):
        written = "证据已写进包：case/evidence/arms\n"
        diagnostics = {
            "refscan": "refscan 命中 1 个：判分期候选能读到和 /tests 内容相同的文件 /example",
            "hidden-readable": "隐藏数据对 nobody 可读（A 类，实测）：/example",
        }
        for arm, diagnostic in diagnostics.items():
            checks = SOLUTION_OK + EMPTY_OK + f"{arm} reward=0.0 expected=0.0 OK\n"
            expected = {**EXPECTED, arm: 0.0}
            prefix = checks + diagnostic + "\n" + written
            self.package(f"{arm}-terminated", log=prefix + f"verdict=FAIL({arm})\n", expected=expected)
            self.package(f"{arm}-cutoff", log=prefix, expected=expected)
            self.package(f"{arm}-passes", log=checks + written + "verdict=PASS\n", expected=expected)
        both_scans = diagnostics["hidden-readable"] + "\n" + diagnostics["refscan"] + "\n"
        self.package("both-scan-failures", log=SOLUTION_OK + EMPTY_OK + both_scans + written
                     + "verdict=FAIL(hidden-readable,refscan)\n")
        report = self.index()
        for arm, diagnostic in diagnostics.items():
            for suffix in ("terminated", "cutoff"):
                name = f"{arm}-{suffix}"
                with self.subTest(name=name):
                    self.detail(report, name, "失败", f"{name}.arms.txt:4（{diagnostic}）")
            self.detail(report, f"{arm}-passes", "通过", f"{arm}-passes.arms.txt:5（verdict=PASS）")
        self.detail(report, "both-scan-failures", "失败", "both-scan-failures.arms.txt:3（隐藏数据",
                    "both-scan-failures.arms.txt:4（refscan")
        self.totals(report, {"demo": (5, 0, 2)}, (5, 0, 2))

    def test_named_terminal_uses_exact_missing_diagnostic_names(self):
        arms = ("no-arm-ran-probe", "determinism-not-measured-probe", "variant-probe")
        for arm in arms:
            self.package(arm, expected={**EXPECTED, arm: 0.0}, log=f"verdict=FAIL({arm})\n")
        for diagnosis in ("no-arm-ran", "determinism-not-measured", "determinism-invalid:1"):
            self.package(diagnosis.replace(":", "-"), log=f"verdict=FAIL({diagnosis})\n")
        report = self.index()
        for arm in arms:
            self.detail(report, arm, "失败", f"{arm}.arms.txt:1（verdict=FAIL({arm})）")
        for name in ("no-arm-ran", "determinism-not-measured", "determinism-invalid-1"):
            self.detail(report, name, "未测量", f"{name}.arms.txt:1")
        self.totals(report, {"demo": (3, 3, 0)}, (3, 3, 0))

    def test_log_terminal_preserves_punctuation_in_declared_arm_names(self):
        complete = SOLUTION_OK + EMPTY_OK + "determinism 2 次: [1.0, 1.0] OK\n"
        partial = (SOLUTION_OK + EMPTY_OK + "determinism 3 次: [1.0, 1.0] OK\n"
                   "其中 1 次没量到（每次已重试一次）：第3次 image_missing —— 这不算漂移，单独记 invalid\n")
        invalid = "determinism-invalid:1"
        cases = {
            "parenthesized": ("probe(v2)", complete, "probe(v2)", "", "失败"),
            "with-warning": ("probe(v2)", complete, "probe(v2)", " WARN(access-root-only:1)", "失败"),
            "colon-determinism": (invalid, complete, invalid, "", "失败"),
            "colon-coverage": ("not-run:probe", complete, "not-run:probe", "", "失败"),
            "invalid-repeat": (invalid, partial, invalid, "", "未测量"),
            "invalid-repeat-and-arm": (invalid, partial, f"{invalid},{invalid}", "", "失败"),
            "actual-not-run": ("probe", complete, "not-run:probe", "", "未测量"),
        }
        for name, (arm, body, items, suffix, _) in cases.items():
            self.package(name, expected={**EXPECTED, arm: 0.0}, log=body + f"verdict=FAIL({items}){suffix}\n")
        report = self.index()
        for name, (arm, body, items, suffix, state) in cases.items():
            with self.subTest(package=name):
                terminal = f"{name}.arms.txt:{len(body.splitlines()) + 1}（verdict=FAIL({items}){suffix}）"
                evidence = [terminal]
                if state == "失败":
                    evidence.append("实测失败：" + arm)
                self.detail(report, name, state, *evidence)
        self.totals(report, {"demo": (5, 2, 0)}, (5, 2, 0))

    def test_warning_shaped_suffix_can_belong_to_declared_arm_name(self):
        arm = "a) WARN(access-root-only:1"
        terminal = "verdict=FAIL(没量到:a) WARN(access-root-only:1)\n"
        ending = ("determinism 2 次: [1.0, 1.0] OK\n"
                  "判决 UNDECIDABLE：1 条都是没量到，没有一条是「量到了但不符期望」。\n")
        warning = "WARN 判据改了 /logs/verifier 的归属（分数要借 root 才读得到）：solution\n"
        both = {**EXPECTED, arm: 0.0, "a": 0.0}
        for name, selected, marker in (("arm-full", arm, ""), ("real-warning", "a", warning)):
            checks = (SOLUTION_OK + EMPTY_OK + f"{selected} reward=None expected=0.0 MISMATCH (没量到: image_missing)\n"
                      f"{selected} 重测 reward=None 还是 MISMATCH\n")
            self.package(name, expected=both, log=checks + ending + marker + terminal)
        self.package("arm-tail", expected={**EXPECTED, arm: 0.0}, log=ending + terminal)
        self.package("ambiguous-tail", expected=both, log=ending + terminal)
        report = self.index()
        for name, line, selected in (("arm-full", 7, arm), ("arm-tail", 3, arm), ("real-warning", 8, "a")):
            self.detail(report, name, "未测量", f"{name}.arms.txt:{line}（verdict=FAIL")
            self.assertTrue(self.row(report, f"`{name}`")[10].endswith("未测量：" + selected))
        self.detail(report, "ambiguous-tail", "未测量", "ambiguous-tail.arms.txt:3", "具体臂名无法确认")
        self.assertNotIn("未测量：", self.row(report, "`ambiguous-tail`")[10])
        self.totals(report, {"demo": (0, 4, 0)}, (0, 4, 0))

    def test_owner_warning_suffix_preserves_warn_inside_arm_name(self):
        arm = "a) WARN(access-root-only:1"
        scope = {**EXPECTED, arm: 0.0}
        first = SOLUTION_FAIL + "solution 重测 reward=0.0 还是 MISMATCH\nverdict=FAIL(solution)\n"
        missing = (f"{arm} reward=None expected=0.0 MISMATCH (没量到: image_missing)\n"
                   f"{arm} 重测 reward=None 还是 MISMATCH\n")
        notice = "判决 UNDECIDABLE：1 条都是没量到，没有一条是「量到了但不符期望」。\n"
        summary = "determinism 2 次: [1.0, 1.0] OK\n"
        warning = ("WARN 判据改了 /logs/verifier 的归属（分数要借 root 才读得到）：solution "
                   "—— 判分契约不许动分数通道的归属，交付前修掉\n")
        terminal = f"verdict=FAIL(没量到:{arm}) WARN(access-root-only:1)\n"
        self.package("warn-both", expected=scope, log=first + SOLUTION_OK + EMPTY_OK + notice + warning + terminal)
        self.package("full", expected=scope, log=SOLUTION_OK + EMPTY_OK + missing + summary + notice + warning + terminal)
        self.package("tail", expected=scope, log=summary + notice + warning + terminal)
        self.package("name-only", expected=scope, log=first + SOLUTION_OK + EMPTY_OK + notice + f"verdict=FAIL(没量到:{arm})\n")
        self.package("suffix-only", expected={**EXPECTED, "a": 0.0},
                     log=first + SOLUTION_OK + EMPTY_OK + notice + warning + "verdict=FAIL(没量到:a) WARN(access-root-only:1)\n")
        report = self.index()
        for name, line in (("warn-both", 8), ("full", 8), ("tail", 4), ("name-only", 7), ("suffix-only", 8)):
            self.detail(report, name, "未测量", f"{name}.arms.txt:{line}（verdict=FAIL")
            self.assertTrue(self.row(report, f"`{name}`")[10].endswith("未测量：" + ("a" if name == "suffix-only" else arm)))
        self.totals(report, {"demo": (0, 5, 0)}, (0, 5, 0))

    def test_owner_warning_cannot_complete_a_later_bare_pass(self):
        earlier = SOLUTION_FAIL + "solution 重测 reward=0.0 还是 MISMATCH\nverdict=FAIL(solution)\n"
        warning = "WARN 判据改了 /logs/verifier 的归属（分数要借 root 才读得到）：solution\n"
        checks = earlier + SOLUTION_OK + EMPTY_OK + warning
        self.package("bare-pass", log=checks + "verdict=PASS\n")
        self.package("separate-pass", log=checks + "== 闸门版本 3\nverdict=PASS\n")
        self.package("same-run", log=checks + "verdict=PASS WARN(access-root-only:1)\n")
        report = self.index()
        for name in ("bare-pass", "separate-pass"):
            self.detail(report, name, "失败", f"{name}.arms.txt:3", "实测失败：solution")
        self.detail(report, "same-run", "通过", "same-run.arms.txt:7", "完整通过")
        self.totals(report, {"demo": (2, 0, 1)}, (2, 0, 1))

    def test_owner_warning_count_limits_run_association(self):
        earlier = SOLUTION_FAIL + "solution 重测 reward=0.0 还是 MISMATCH\nverdict=FAIL(solution)\n"
        checks = earlier + SOLUTION_OK + EMPTY_OK
        warning = ("WARN 判据改了 /logs/verifier 的归属（分数要借 root 才读得到）：{} —— "
                   "判分契约不许动分数通道的归属，交付前修掉\n")
        cases = (
            ("warn-count-mismatch", "solution", 2, "", "失败", 3),
            ("separate-count", "solution", 2, "== 闸门版本 3\n", "失败", 3),
            ("same-count", "solution", 1, "", "通过", 7),
            ("two-arms", "empty,solution", 2, "", "通过", 7),
            ("too-few-arms", "empty,solution", 1, "", "失败", 3),
        )
        for name, arms, count, boundary, _, _ in cases:
            self.package(name, log=checks + warning.format(arms) + boundary + f"verdict=PASS WARN(access-root-only:{count})\n")
        for name, count in (("comma-name", 1), ("comma-name-too-many", 3)):
            log = checks + "alpha,beta reward=0.0 expected=0.0 OK\n" + warning.format("alpha,beta")
            self.package(name, expected={**EXPECTED, "alpha,beta": 0.0},
                         log=log + f"verdict=PASS WARN(access-root-only:{count})\n")
        report = self.index()
        for name, _, _, _, state, line in cases:
            with self.subTest(name=name):
                self.detail(report, name, state, f"{name}.arms.txt:{line}",
                            "完整通过" if state == "通过" else "实测失败：solution")
        self.detail(report, "comma-name", "通过", "comma-name.arms.txt:8", "完整通过")
        self.detail(report, "comma-name-too-many", "失败", "comma-name-too-many.arms.txt:3", "实测失败：solution")
        self.totals(report, {"demo": (4, 0, 3)}, (4, 0, 3))

    def test_owner_warning_counts_evidenced_names_instead_of_comma_fragments(self):
        first = SOLUTION_FAIL + "solution 重测 reward=0.0 还是 MISMATCH\nverdict=FAIL(solution)\n"
        passed = SOLUTION_OK + EMPTY_OK
        warning = ("WARN 判据改了 /logs/verifier 的归属（分数要借 root 才读得到）：alpha,beta —— "
                   "判分契约不许动分数通道的归属，交付前修掉\n")
        one_check = "alpha,beta reward=0.0 expected=0.0 OK\n"
        two_checks = "alpha reward=0.0 expected=0.0 OK\nbeta reward=0.0 expected=0.0 OK\n"
        compound = {**EXPECTED, "alpha,beta": 0.0}
        two = {**EXPECTED, "alpha": 0.0, "beta": 0.0}
        one_arm = first + passed + one_check + warning
        pass_two = "verdict=PASS WARN(access-root-only:2)\n"
        self.package("comma-split", expected=compound, log=one_arm + pass_two)
        self.package("comma-split-header", expected=compound,
                     log=first + "== 闸门版本 2\n" + passed + one_check + warning + pass_two)
        self.package("explicit-boundary", expected=compound,
                     log=one_arm + "== 闸门版本 3\n" + pass_two)
        self.package("one-arm", expected=compound, log=one_arm + "verdict=PASS WARN(access-root-only:1)\n")
        self.package("two-declared", expected=two, log=first + passed + two_checks + warning + pass_two)
        self.package("two-observed", log=first + passed + two_checks + warning + pass_two)
        report = self.index()
        for name in ("comma-split", "comma-split-header", "explicit-boundary"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:3", "实测失败：solution")
        for name, line in (("one-arm", 8), ("two-declared", 9), ("two-observed", 9)):
            self.detail(report, name, "通过", f"{name}.arms.txt:{line}", "完整通过")
        self.totals(report, {"demo": (3, 0, 3)}, (3, 0, 3))

    def test_ambiguous_warning_retains_shared_measured_failure(self):
        literal = "short) WARN(access-root-only:1"
        expected = {**EXPECTED, "probe": 0.0, "short": 0.0}
        both = {**expected, literal: 0.0}
        tail = "verdict=FAIL(probe,没量到:short) WARN(access-root-only:1)\n"
        scope = "这次只跑请求的 2 条（EXPECTED.json 共 5 条）—— 按请求的那一组对账\n"
        warning = ("WARN 判据改了 /logs/verifier 的归属（分数要借 root 才读得到）：probe —— "
                   "判分契约不许动分数通道的归属，交付前修掉\n")
        self.package("archive-only", expected=both, log=tail)
        self.package("archive-scope", expected=both, log=scope + tail)
        self.package("retained-warning", expected=both, log=scope + warning + tail)
        self.package("retained-score", expected=both, log="probe reward=0.5 expected=0.0 MISMATCH\n" + scope + tail)
        self.package("no-competing-arm", expected=expected, log=tail)
        report = self.index()
        for name, line in (("archive-only", 1), ("archive-scope", 2), ("retained-warning", 3),
                           ("retained-score", 3), ("no-competing-arm", 1)):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:{line}（verdict=FAIL", "实测失败：probe")
        for name in ("archive-only", "archive-scope"):
            self.detail(report, name, "失败", "具体臂名无法确认")
            self.assertNotIn("未测量：short", self.row(report, f"`{name}`")[10])
        self.totals(report, {"demo": (5, 0, 0)}, (5, 0, 0))

    def test_unmeasured_count_resolves_warning_shaped_comma_arm(self):
        arm = "alpha,beta) WARN(access-root-only:1"
        expected = {**EXPECTED, "alpha": 0.0, "beta": 0.0, arm: 0.0}
        checks = (SOLUTION_OK + EMPTY_OK + "alpha reward=0.0 expected=0.0 OK\n"
                  "beta reward=0.0 expected=0.0 OK\n"
                  f"{arm} reward=None expected=0.0 MISMATCH (没量到: image_missing)\n"
                  f"{arm} 重测 reward=None 还是 MISMATCH\n")
        tail = ("determinism 2 次: [1.0, 1.0] OK\n"
                "判决 UNDECIDABLE：1 条都是没量到，没有一条是「量到了但不符期望」。\n"
                f"verdict=FAIL(没量到:{arm})\n")
        self.package("comma-full", expected=expected, log=checks + tail)
        self.package("comma-tail", expected=expected, log=tail)
        report = self.index()
        for name, line in (("comma-full", 9), ("comma-tail", 3)):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", f"{name}.arms.txt:{line}（verdict=FAIL")
                self.assertTrue(self.row(report, f"`{name}`")[10].endswith("未测量：" + arm))
        self.totals(report, {"demo": (0, 2, 0)}, (0, 2, 0))

    def test_log_uses_evidence_to_disambiguate_diagnostic_arm_names(self):
        probe_ok = "probe reward=0.0 expected=0.0 OK\n"
        probe_missing = "probe reward=None expected=0.0 MISMATCH (没量到: evaluator_timeout)\n"
        checks = SOLUTION_OK + EMPTY_OK + probe_ok + "determinism 2 次: [1.0, 1.0] OK\n"
        prefixes = ("not-run", "unknown-arm", "missing-existence-arm", "没量到")
        for prefix in prefixes:
            arm = f"{prefix}:probe"
            self.package(prefix, expected={**EXPECTED, "probe": 0.0, arm: 0.0},
                         log=checks + f"verdict=FAIL({arm})\n")
        not_run = "verdict=FAIL(not-run:probe)\n"
        scope = {**EXPECTED, "probe": 0.0, "not-run:probe": 0.0}
        self.package("tail", expected=scope, log=probe_ok + not_run)
        self.package("actual-not-run", expected=scope,
                     log="声明了但没跑的臂 1 条：probe\n" + not_run)
        self.package("actual-unmeasured", expected={**EXPECTED, "probe": 0.0, "没量到:probe": 0.0},
                     log=probe_missing + "verdict=FAIL(没量到:probe)\n")
        self.package("actual-unknown", expected={**EXPECTED, "probe": "<solution", "unknown-arm:probe": 0.0},
                     log=probe_ok + "--arms 里有 EXPECTED.json 不认识的臂 1 条：probe\n"
                     + "verdict=FAIL(unknown-arm:probe)\n")
        self.package("actual-existence", expected={**EXPECTED, "missing-existence-arm:probe": 0.0},
                     log="EXPECTED.json 里缺这一类的存在性臂 1 条：probe —— 这是必须的\n"
                     + "verdict=FAIL(missing-existence-arm:probe)\n")
        report = self.index()
        for prefix in prefixes:
            arm = f"{prefix}:probe"
            self.detail(report, prefix, "失败", f"{prefix}.arms.txt:5（verdict=FAIL({arm})）", f"实测失败：{arm}")
        self.detail(report, "tail", "失败", "tail.arms.txt:2（verdict=FAIL(not-run:probe)）")
        for name, line in (("actual-not-run", 2), ("actual-unmeasured", 2), ("actual-unknown", 3),
                           ("actual-existence", 2)):
            self.detail(report, name, "未测量", f"{name}.arms.txt:{line}")
        self.totals(report, {"demo": (5, 4, 0)}, (5, 4, 0))

    def test_log_resolves_comma_arm_against_passed_components(self):
        expected = {**EXPECTED, "alpha": 0.0, "beta": 0.0, "alpha,beta": 0.0}
        alpha = "alpha reward=0.0 expected=0.0 OK\n"
        beta = "beta reward=0.0 expected=0.0 OK\n"
        summary = "determinism 2 次: [1.0, 1.0] OK\n"
        terminal = "verdict=FAIL(alpha,beta)\n"
        checks = SOLUTION_OK + EMPTY_OK
        self.package("comma-arm", expected=expected, log=checks + alpha + beta + summary + terminal)
        self.package("separate-arms", expected=expected,
                     log=(checks + "alpha reward=0.5 expected=0.0 MISMATCH\n"
                          "beta reward=0.5 expected=0.0 MISMATCH\n" + summary + terminal))
        self.package("missing-name", expected={**EXPECTED, "alpha": 0.0, "beta": 0.0},
                     log=checks + alpha + beta + summary + terminal)
        report = self.index()
        self.detail(report, "comma-arm", "失败", "comma-arm.arms.txt:6（verdict=FAIL(alpha,beta)）",
                    "实测失败：alpha,beta")
        self.detail(report, "separate-arms", "失败", "实测失败：alpha、beta")
        self.detail(report, "missing-name", "未测量")
        self.totals(report, {"demo": (2, 1, 0)}, (2, 1, 0))

    def test_log_preserves_comma_arm_in_failures_and_unmeasured_diagnostics(self):
        summary = "determinism 2 次: [1.0, 1.0] OK\n"
        tail = EMPTY_OK + summary
        for name, arm in (("ordinary", "alpha,beta"), ("prefixed", "unknown-arm:probe,empty")):
            expected = {**EXPECTED, arm: 0.0}
            terminal = f"verdict=FAIL({arm})\n"
            self.package(name + "-tail", expected=expected, log=tail + terminal)
            self.package(name + "-full", expected=expected,
                         log=SOLUTION_OK + f"{arm} reward=0.5 expected=0.0 MISMATCH\n" + tail + terminal)
        for name, arm in (("comma", "alpha,beta"), ("hyphen", "alpha-beta")):
            log = (SOLUTION_OK + EMPTY_OK + f"{arm} reward=None expected=0.0 MISMATCH (没量到: image_missing)\n"
                   f"{arm} 重测 reward=None 还是 MISMATCH\n" + summary
                   + "判决 UNDECIDABLE：1 条都是没量到，没有一条是「量到了但不符期望」。\n"
                   + f"verdict=FAIL(没量到:{arm})\n")
            self.package(name + "-unmeasured", expected={**EXPECTED, arm: 0.0}, log=log)
        self.package("actual-unknown-list", expected={**EXPECTED, "unknown-arm:probe,variant": 0.0},
                     log=(tail + "--arms 里有 EXPECTED.json 不认识的臂 2 条：probe variant\n"
                          "这次只跑请求的 1 条（EXPECTED.json 共 3 条）—— 按请求的那一组对账\n"
                          "verdict=FAIL(unknown-arm:probe,variant)\n"))
        report = self.index()
        for name, arm in (("ordinary", "alpha,beta"), ("prefixed", "unknown-arm:probe,empty")):
            for suffix, line in (("tail", 3), ("full", 5)):
                pkg = f"{name}-{suffix}"
                self.detail(report, pkg, "失败", f"{pkg}.arms.txt:{line}（verdict=FAIL({arm})）")
                self.assertTrue(self.row(report, f"`{pkg}`")[10].endswith(f"；实测失败：{arm}"))
        for name, arm in (("comma", "alpha,beta"), ("hyphen", "alpha-beta")):
            self.detail(report, name + "-unmeasured", "未测量", f"{name}-unmeasured.arms.txt:7",
                        f"未测量：{arm}")
        self.detail(report, "actual-unknown-list", "未测量", "actual-unknown-list.arms.txt:5")
        self.totals(report, {"demo": (4, 3, 0)}, (4, 3, 0))

    def test_unmeasured_comma_arm_keeps_terminal_in_same_run_with_declared_suffix(self):
        expected = {**EXPECTED, "alpha,beta": 0.0, "beta": 0.0}
        missing = ("alpha,beta reward=None expected=0.0 MISMATCH (没量到: image_missing)\n"
                   "alpha,beta 重测 reward=None 还是 MISMATCH\n")
        tail = ("determinism 2 次: [1.0, 1.0] OK\n"
                "判决 UNDECIDABLE：1 条都是没量到，没有一条是「量到了但不符期望」。\n"
                "verdict=FAIL(没量到:alpha,beta)\n")
        for name, suffix in (("suffix-passed", "beta reward=0.0 expected=0.0 OK\n"), ("suffix-omitted", "")):
            self.package(name, expected=expected, log=SOLUTION_OK + EMPTY_OK + missing + suffix + tail)
        self.package("separate-beta-failure", expected=expected,
                     log=SOLUTION_OK + EMPTY_OK + missing + tail + "verdict=FAIL(beta)\n")
        report = self.index()
        for name, line in (("suffix-passed", 8), ("suffix-omitted", 7)):
            self.detail(report, name, "未测量", f"{name}.arms.txt:{line}（verdict=FAIL(没量到:alpha,beta)）",
                        "未测量：alpha,beta")
        self.detail(report, "separate-beta-failure", "失败", "separate-beta-failure.arms.txt:8", "实测失败：beta")
        self.totals(report, {"demo": (1, 2, 0)}, (1, 2, 0))

    def test_unmeasured_notice_disambiguates_archived_comma_arm_names(self):
        summary = "determinism 2 次: [1.0, 1.0] OK\n"
        notice = "判决 UNDECIDABLE：{} 条都是没量到，没有一条是「量到了但不符期望」。\n"
        tail = (summary + notice.format(1) + "这不是 FAIL —— 作者改不了测量失败。\n"
                + "verdict=FAIL(没量到:alpha,beta)\n")
        expected = {**EXPECTED, "alpha": 0.0, "beta": 0.0, "alpha,beta": 0.0}
        passed = SOLUTION_OK + EMPTY_OK + "alpha reward=0.0 expected=0.0 OK\nbeta reward=0.0 expected=0.0 OK\n"
        self.package("archive-tail", expected=expected, log=tail)
        self.package("archive-other-arms", expected=expected, log=passed + tail)
        both = ("alpha,beta", "alpha,beta,gamma")
        checks = "".join(f"{arm} reward=None expected=0.0 MISMATCH (没量到: image_missing)\n"
                         f"{arm} 重测 reward=None 还是 MISMATCH\n" for arm in both)
        self.package("shared-prefixes", expected={**EXPECTED, **dict.fromkeys(both, 0.0)},
                     log=SOLUTION_OK + EMPTY_OK + checks + summary + notice.format(2)
                     + "verdict=FAIL(没量到:alpha,beta,没量到:alpha,beta,gamma)\n")
        self.package("next-measured-failure", expected=expected, log=tail + "verdict=FAIL(beta)\n")
        report = self.index()
        self.detail(report, "archive-tail", "未测量", "archive-tail.arms.txt:4", "未测量：alpha,beta")
        self.detail(report, "archive-other-arms", "未测量", "archive-other-arms.arms.txt:8", "未测量：alpha,beta")
        self.detail(report, "shared-prefixes", "未测量", "shared-prefixes.arms.txt:9", "未测量：alpha,beta、alpha,beta,gamma")
        self.detail(report, "next-measured-failure", "失败", "next-measured-failure.arms.txt:5", "实测失败：beta")
        self.totals(report, {"demo": (1, 3, 0)}, (1, 3, 0))

    def test_notice_count_must_match_terminal_before_combining_runs(self):
        expected = {**EXPECTED, "probe": 0.0}
        initial = SOLUTION_OK + "probe reward=0.5 expected=0.0 MISMATCH\n" + EMPTY_OK + "verdict=FAIL(probe)\n"
        notice = "判决 UNDECIDABLE：{} 条都是没量到，没有一条是「量到了但不符期望」。\n"
        terminal = "verdict=FAIL(没量到:solution,没量到:probe)\n"
        self.package("count-mismatch", expected=expected, log=initial + EMPTY_OK + notice.format(1) + terminal)
        self.package("explicit-boundary", expected=expected,
                     log=initial + EMPTY_OK + notice.format(1) + "== 闸门版本 2\n" + terminal)
        self.package("same-count", expected=expected, log=initial + EMPTY_OK + notice.format(2) + terminal)
        report = self.index()
        self.detail(report, "count-mismatch", "失败", "count-mismatch.arms.txt:4", "实测失败：probe")
        self.detail(report, "explicit-boundary", "失败", "explicit-boundary.arms.txt:4", "实测失败：probe")
        self.detail(report, "same-count", "未测量", "same-count.arms.txt:7", "未测量：probe、solution")
        self.totals(report, {"demo": (2, 1, 0)}, (2, 1, 0))

    def test_missing_arm_can_contain_diagnostic_labels(self):
        summary = "determinism 2 次: [1.0, 1.0] OK\n"
        notice = "判决 UNDECIDABLE：{} 条都是没量到，没有一条是「量到了但不符期望」。\n"
        passed = SOLUTION_OK + EMPTY_OK + "alpha reward=0.0 expected=0.0 OK\nbeta reward=0.0 expected=0.0 OK\n"
        cases = {}
        for label in ("determinism-not-measured", "no-arm-ran", "ordinary"):
            arm = f"alpha,{label},beta"
            tail = summary + notice.format(1) + f"verdict=FAIL(没量到:{arm})\n"
            for variant, prefix in (("tail", ""), ("passed", passed)):
                name = f"{label}-{variant}"
                self.package(name, expected={**EXPECTED, "alpha": 0.0, "beta": 0.0, arm: 0.0},
                             log=prefix + tail)
                cases[name] = (len((prefix + tail).splitlines()), arm)
        shorter = "alpha,determinism-not-measured,beta"
        longer = shorter + ",gamma"
        checks = "".join(f"{arm} reward=None expected=0.0 MISMATCH (没量到: image_missing)\n"
                         f"{arm} 重测 reward=None 还是 MISMATCH\n" for arm in (shorter, longer))
        self.package("shared-diagnostic-prefix", expected={**EXPECTED, shorter: 0.0, longer: 0.0},
                     log=SOLUTION_OK + EMPTY_OK + checks + summary + notice.format(2)
                     + f"verdict=FAIL(没量到:{shorter},没量到:{longer})\n")
        cases["shared-diagnostic-prefix"] = (9, f"{shorter}、{longer}")
        # 条数可以排除跨过下一条诊断的较长声明：应保留短臂与独立缺测项。
        self.package("shorter-count-match", expected={**EXPECTED, "alpha,beta": 0.0, "alpha,beta,no-arm-ran": 0.0},
                     log=notice.format(2) + "verdict=FAIL(没量到:alpha,beta,no-arm-ran)\n")
        cases["shorter-count-match"] = (2, "alpha,beta")
        report = self.index()
        for name, (line, arms) in cases.items():
            self.detail(report, name, "未测量", f"{name}.arms.txt:{line}（verdict=", f"未测量：{arms}")
        self.totals(report, {"demo": (0, 8, 0)}, (0, 8, 0))

    def test_notice_verdict_split_respects_final_arm_checks(self):
        expected = {**EXPECTED, "a": 0.0, "b,没量到:c": 0.0, "a,没量到:b": 0.0, "c": 0.0}
        summary = "determinism 2 次: [1.0, 1.0] OK\n"
        notice = "判决 UNDECIDABLE：{} 条都是没量到，没有一条是「量到了但不符期望」。\n"

        def passed(arm):
            return f"{arm} reward=0.0 expected=0.0 OK\n"

        def absent(arm):
            return (f"{arm} reward=None expected=0.0 MISMATCH (没量到: image_missing)\n"
                    f"{arm} 重测 reward=None 还是 MISMATCH\n")

        cases = {}
        for name, missing, passed_arms in (
            ("first-split", ("a", "b,没量到:c"), ("a,没量到:b", "c")),
            ("other-split", ("a,没量到:b", "c"), ("a", "b,没量到:c")),
        ):
            tail = "".join(absent(arm) for arm in missing)
            tail += summary + notice.format(2) + "这不是 FAIL —— 作者改不了测量失败。\n"
            tail += "verdict=FAIL(没量到:a,没量到:b,没量到:c)\n"
            checks = SOLUTION_OK + EMPTY_OK + "".join(passed(arm) for arm in passed_arms)
            for package, log in ((name, checks + tail), (name + "-tail", tail)):
                self.package(package, expected=expected, log=log)
                cases[package] = (len(log.splitlines()), missing)
        terminal = summary + notice.format(3) + "verdict=FAIL(没量到:a,没量到:b,没量到:c,没量到:a,没量到:b)\n"
        earlier = ("== 闸门版本 v1\n" + SOLUTION_FAIL + "solution 重测 reward=0.0 还是 MISMATCH\n"
                   "determinism 2 次: [0.0, 0.0] OK\n"
                   "这次只跑请求的 1 条（EXPECTED.json 共 6 条）—— 按请求的那一组对账\n"
                   "verdict=FAIL(solution)\n== 闸门版本 v1\n")
        without_c = {arm: score for arm, score in expected.items() if arm != "c"}
        for suffix, scope, c_check in (("", expected, passed("c")), ("-without-c", without_c, "")):
            later = SOLUTION_OK + EMPTY_OK + c_check + terminal
            for name, prefix in (("archived-checks", ""), ("ordered-runs", earlier)):
                name += suffix
                log = prefix + later
                self.package(name, expected=scope, log=log)
                cases[name] = (len(log.splitlines()), ("a", "a,没量到:b", "b,没量到:c"))
        report = self.index()
        for name, (line, missing) in cases.items():
            self.detail(report, name, "未测量", f"{name}.arms.txt:{line}（verdict=FAIL")
            self.assertTrue(self.row(report, f"`{name}`")[10].endswith("未测量：" + "、".join(sorted(missing))))
        self.totals(report, {"demo": (0, 8, 0)}, (0, 8, 0))

    def test_equal_notice_splits_do_not_claim_unconfirmed_arm_names(self):
        expected = {**EXPECTED, "a": 0.0, "b,没量到:c": 0.0, "a,没量到:b": 0.0, "c": 0.0}
        tail = ("determinism 2 次: [1.0, 1.0] OK\n"
                "判决 UNDECIDABLE：2 条都是没量到，没有一条是「量到了但不符期望」。\n"
                "这不是 FAIL —— 作者改不了测量失败。\n"
                "verdict=FAIL(没量到:a,没量到:b,没量到:c)\n")
        self.package("ambiguous-tail", expected=expected, log=tail)
        report = self.index()
        self.detail(report, "ambiguous-tail", "未测量", "ambiguous-tail.arms.txt:4", "2 项缺测，具体臂名无法确认")
        self.assertNotIn("未测量：", self.row(report, "`ambiguous-tail`")[10])
        self.totals(report, {"demo": (0, 1, 0)}, (0, 1, 0))

    def test_repeated_arm_name_cannot_multiply_notice_evidence(self):
        arms = ("a", "b,没量到:c", "a,没量到:b", "c")
        expected = {**EXPECTED, **dict.fromkeys(arms, 0.0)}
        later = SOLUTION_OK + EMPTY_OK

        def missing(arm):
            return (f"{arm} reward=None expected=0.0 MISMATCH (没量到: image_missing)\n"
                    f"{arm} 重测 reward=None 还是 MISMATCH\n")

        tail = ("determinism 2 次: [1.0, 1.0] OK\n"
                "判决 UNDECIDABLE：4 条都是没量到，没有一条是「量到了但不符期望」。\n"
                "verdict=FAIL(" + ",".join("没量到:" + arm for arm in arms) + ")\n")
        earlier = ("== 闸门版本 v1\n" + SOLUTION_FAIL + "solution 重测 reward=0.0 还是 MISMATCH\n"
                   "determinism 2 次: [0.0, 0.0] OK\nverdict=FAIL(solution)\n== 闸门版本 v1\n")
        cases = {}
        for name, prefix, recorded in (
            ("archived-single", "", (arms[2],)),
            ("archived-two-runs", earlier, (arms[2],)),
            ("complete-two-runs", earlier, arms),
        ):
            log = prefix + later + "".join(map(missing, recorded)) + tail
            self.package(name, expected=expected, log=log)
            cases[name] = len(log.splitlines())
        report = self.index()
        for name, line in cases.items():
            self.detail(report, name, "未测量", f"{name}.arms.txt:{line}（verdict=FAIL")
            self.assertTrue(self.row(report, f"`{name}`")[10].endswith("未测量：" + "、".join(sorted(arms))))
        self.totals(report, {"demo": (0, 3, 0)}, (0, 3, 0))

    def test_notice_keeps_independent_determinism_failure_outside_arm_name(self):
        compound = "b,没量到:c"
        expected = {**EXPECTED, "a": 0.0, compound: 0.0, "b": 0.0, "c,determinism-invalid:1": 0.0}
        checks = SOLUTION_OK + EMPTY_OK
        checks += "".join(f"{arm} reward=None expected=0.0 MISMATCH (没量到: image_missing)\n"
                          f"{arm} 重测 reward=None 还是 MISMATCH\n" for arm in ("a", compound))
        checks += "b reward=0.0 expected=0.0 OK\nc,determinism-invalid:1 reward=0.0 expected=0.0 OK\n"
        tail = ("determinism 3 次: [1.0, 1.0] OK\n"
                "其中 1 次没量到（每次已重试一次）：第3次 image_missing —— 这不算漂移，单独记 invalid\n"
                "判决 UNDECIDABLE：3 条都是没量到，没有一条是「量到了但不符期望」。\n"
                "这不是 FAIL —— 作者改不了测量失败。\n"
                "verdict=FAIL(没量到:a,没量到:b,没量到:c,determinism-invalid:1)\n")
        self.package("determinism-tail", expected=expected, log=tail)
        self.package("determinism-full", expected=expected, log=checks + tail)
        report = self.index()
        for name, notice_line, verdict_line in (("determinism-tail", 2, 5), ("determinism-full", 10, 13)):
            self.detail(report, name, "未测量", f"{name}.arms.txt:{verdict_line}（verdict=FAIL",
                        f"{name}.arms.txt:{notice_line}（其中 1 次没量到")
            self.assertTrue(self.row(report, f"`{name}`")[10].endswith("；未测量：a、b,没量到:c"))
        self.totals(report, {"demo": (0, 2, 0)}, (0, 2, 0))

    def test_independent_determinism_missing_item_must_match_same_run_terminal(self):
        expected = {**EXPECTED, "probe": 0.0}
        checks = SOLUTION_OK + EMPTY_OK
        first = checks + "probe reward=0.5 expected=0.0 MISMATCH\nverdict=FAIL(probe)\n"
        repeat = ("determinism 3 次: [1.0, 1.0] OK\n"
                  "其中 1 次没量到（每次已重试一次）：第3次 image_missing —— 这不算漂移，单独记 invalid\n")
        notice = "判决 UNDECIDABLE：{} 条都是没量到，没有一条是「量到了但不符期望」。\n"
        prefix = first + checks + repeat
        probe = "verdict=FAIL(没量到:probe)\n"
        self.package("missing-det-item", expected=expected, log=prefix + notice.format(1) + probe)
        self.package("explicit-boundary", expected=expected,
                     log=prefix + notice.format(1) + "== 闸门版本 3\n" + probe)
        self.package("only-det-item", expected=expected,
                     log=prefix + notice.format(1) + "verdict=FAIL(determinism-invalid:1)\n")
        self.package("both-items", expected=expected,
                     log=prefix + notice.format(2) + "verdict=FAIL(没量到:probe,determinism-invalid:1)\n")
        report = self.index()
        for name in ("missing-det-item", "explicit-boundary", "only-det-item"):
            self.detail(report, name, "失败", f"{name}.arms.txt:4", "实测失败：probe")
        self.detail(report, "both-items", "未测量", "both-items.arms.txt:10", "未测量：probe")
        self.totals(report, {"demo": (3, 1, 0)}, (3, 1, 0))

    def test_arm_names_preserve_whitespace_inside_commas(self):
        cases = {}
        for index, arm in enumerate(("alpha, beta", "alpha ,beta", "alpha, ,beta", "alpha,\tbeta", "alpha,beta")):
            expected = {**EXPECTED, "beta": 0.0, arm: 0.0}
            full = (SOLUTION_OK + EMPTY_OK + "beta reward=0.0 expected=0.0 OK\n"
                    + f"{arm} reward=None expected=0.0 MISMATCH (没量到: container_start_failed:invalid_container_name)\n"
                    + f"{arm} 重测 reward=None 还是 MISMATCH\n")
            tail = ("determinism 2 次: [1.0, 1.0] OK\n"
                    "判决 UNDECIDABLE：1 条都是没量到，没有一条是「量到了但不符期望」。\n"
                    f"verdict=FAIL(没量到:{arm})\n")
            for variant, body in (("full", full), ("tail", "")):
                name = f"whitespace-{index}-{variant}"
                self.package(name, expected=expected, log=body + tail)
                cases[name] = (len((body + tail).splitlines()), arm)
        expected = {**EXPECTED, "alpha,beta": 0.0, "alpha, beta": 0.0}
        retry_log = (SOLUTION_OK + EMPTY_OK + "alpha,beta reward=0.0 expected=0.0 OK\n"
                     "alpha, beta reward=None expected=0.0 MISMATCH (没量到: image_missing)\n"
                     "alpha, beta 重测 reward=0.0 OK\nverdict=PASS\n")
        self.package("whitespace-retry", expected=expected, log=retry_log)
        report = self.index()
        for name, (line, arm) in cases.items():
            self.detail(report, name, "未测量", f"{name}.arms.txt:{line}（verdict=FAIL")
            self.assertTrue(self.row(report, f"`{name}`")[10].endswith(f"；未测量：{arm}"))
        self.detail(report, "whitespace-retry", "通过", "whitespace-retry.arms.txt:6", "完整通过")
        self.totals(report, {"demo": (0, 10, 1)}, (0, 10, 1))

    def test_unmeasured_notice_conflicting_with_pass_starts_new_run(self):
        expected = {**EXPECTED, "probe": 0.0, "variant": 0.0}
        first = ("variant reward=0.0 expected=0.0 OK\nprobe reward=0.5 expected=0.0 MISMATCH\n"
                 + SOLUTION_OK + EMPTY_OK + "verdict=FAIL(probe)\n")
        middle = ("probe reward=None expected=0.0 MISMATCH (没量到: image_missing)\n"
                  "probe 重测 reward=None 还是 MISMATCH\n" + SOLUTION_OK + EMPTY_OK
                  + "判决 UNDECIDABLE：2 条都是没量到，没有一条是「量到了但不符期望」。\n")
        conflicting = "verdict=FAIL(没量到:variant,没量到:solution)\n"
        self.package("passed-arm-conflict", expected=expected, log=first + middle + conflicting)
        self.package("explicit-boundary", expected=expected, log=first + middle + "== 闸门版本 3\n" + conflicting)
        self.package("consistent-terminal", expected=expected,
                     log=first + middle + "verdict=FAIL(没量到:variant,没量到:probe)\n")
        report = self.index()
        for name in ("passed-arm-conflict", "explicit-boundary"):
            self.detail(report, name, "失败", f"{name}.arms.txt:5", "实测失败：probe")
        self.detail(report, "consistent-terminal", "未测量", "consistent-terminal.arms.txt:11",
                    "未测量：probe、variant")
        self.totals(report, {"demo": (2, 1, 0)}, (2, 1, 0))

    def test_unmeasured_notice_requires_each_final_named_missing_arm(self):
        expected = {**EXPECTED, "variant-a": 0.0, "variant-b": 0.0, "probe": 0.0}
        variant_a = "variant-a reward=0.0 expected=0.0 OK\n"
        first = (variant_a + "variant-b reward=0.0 expected=0.0 OK\n"
                 "probe reward=0.5 expected=0.0 MISMATCH\n" + SOLUTION_OK + EMPTY_OK + "verdict=FAIL(probe)\n")
        middle = ("probe reward=None expected=0.0 MISMATCH (没量到: image_missing)\n"
                  "probe 重测 reward=None 还是 MISMATCH\n" + SOLUTION_OK + EMPTY_OK
                  + "判决 UNDECIDABLE：2 条都是没量到，没有一条是「量到了但不符期望」。\n")
        unrelated = "verdict=FAIL(没量到:variant-a,没量到:variant-b)\n"
        self.package("omitted-probe", expected=expected, log=first + middle + unrelated)
        self.package("explicit-boundary", expected=expected, log=first + middle + "== 闸门版本 3\n" + unrelated)
        self.package("same-run", expected=expected, log=first + variant_a + middle + "verdict=FAIL(没量到:variant-b,没量到:probe)\n")
        report = self.index()
        for name in ("omitted-probe", "explicit-boundary"):
            self.detail(report, name, "失败", f"{name}.arms.txt:6", "实测失败：probe")
        self.detail(report, "same-run", "未测量", "same-run.arms.txt:13", "未测量：probe、variant-b")
        self.totals(report, {"demo": (2, 1, 0)}, (2, 1, 0))

    def test_receipts_keep_edge_whitespace_in_unmeasured_names(self):
        base = {**EXPECTED, "probe": 0.0}
        earlier = SOLUTION_FAIL + "solution 重测 reward=0.0 还是 MISMATCH\nverdict=FAIL(solution)\n"
        cases = {}
        for index, arm in enumerate(("probe ", "probe-x")):
            expected = {**base, arm: 0.0}
            good = {name: {"ok": True, "valid": True, "reward": score} for name, score in base.items()}
            archived = {"run_id": "late", "verdict": "UNDECIDABLE", "requested": None,
                        "all_declared": sorted(expected), "declared": sorted(expected), "ran": sorted(expected),
                        "not_run": [], "mismatched": [], "unmeasured": ["没量到:" + arm], "arms": good}
            full = {**archived, "arms": {**good, arm: {"ok": False, "valid": False, "reward": None}}}
            for label, log, receipt in (("full", "", full), ("ordered", earlier + "run_id=late\n", archived)):
                name = f"receipt-{index}-{label}"
                self.package(name, expected=expected, log=log, receipt=receipt)
                cases[name] = arm
        report = self.index()
        for name, arm in cases.items():
            self.detail(report, name, "未测量", "evidence/arms.json")
            row = next(line for line in report.splitlines() if line.startswith(f"| `{name}` |"))
            self.assertEqual(row.split("未测量：", 1)[1].split("（关联", 1)[0].split(" | ", 1)[0], arm)
        self.totals(report, {"demo": (0, 4, 0)}, (0, 4, 0))

    def test_padded_arm_collision_keeps_truncated_measured_mismatch(self):
        def check(arm, reward, result):
            return f"  {arm:<10} reward={str(reward):<8} expected=0.0   {result}\n"

        first = SOLUTION_OK + EMPTY_OK + check("probe", 0.5, "MISMATCH")
        summary = "determinism 2 次: [1.0, 1.0] OK\n"
        for name, arm, terminal in (("truncated", "probe ", ""), ("terminated", "probe ", "verdict=FAIL(probe,没量到:probe )\n"),
                                    ("different-padding", "probe-x", "")):
            log = first + check(arm, None, "MISMATCH (没量到: container_start_failed:invalid_container_name)")
            log += f"    {arm} 重测 reward=None     还是 MISMATCH\n" + summary + terminal
            self.package(name, expected={**EXPECTED, "probe": 0.0, arm: 0.0}, log=log)
        self.package("retry-recovers", expected={**EXPECTED, "probe": 0.0, "probe ": 0.0},
                     log=first + "    probe 重测 reward=0.0     OK\n" + summary)
        report = self.index()
        self.detail(report, "truncated", "失败", "truncated.arms.txt:3", "实测失败")
        self.detail(report, "terminated", "失败", "实测失败：probe")
        self.detail(report, "different-padding", "失败", "different-padding.arms.txt:3", "实测失败")
        self.detail(report, "retry-recovers", "未测量")
        self.totals(report, {"demo": (3, 1, 0)}, (3, 1, 0))

    def test_padded_reference_arm_keeps_effective_initial_failure_after_no_score_retry(self):
        initial = f"  {'solution':<10} reward={0.0:<8} expected={1.0:<5} MISMATCH\n"
        cases = (
            ("same-padding-cutoff", "solution ", "None", "还是 MISMATCH", "", "失败", 1),
            ("same-padding-followed", "solution ", "None", "还是 MISMATCH", EMPTY_OK, "失败", 1),
            ("measured-retry", "solution ", "0.0", "还是 MISMATCH", "", "失败", 2),
            ("successful-retry", "solution ", "1.0", "OK", "", "未测量", None),
            ("different-padding", "other", "None", "还是 MISMATCH", "", "失败", 1),
        )
        for name, other, reward, status, following, _, _ in cases:
            retry = f"    solution 重测 reward={reward:<8} {status}\n"
            self.package(name, expected={**EXPECTED, other: 0.0}, log=initial + retry + following)
        report = self.index()
        for name, _, _, _, _, state, line in cases:
            with self.subTest(name=name):
                if line:
                    self.detail(report, name, state, f"{name}.arms.txt:{line}（", "实测失败")
                else:
                    self.detail(report, name, state, "具名通过：solution")
        self.totals(report, {"demo": (4, 1, 0)}, (4, 1, 0))

    def test_next_initial_check_confirms_padded_reference_mismatch(self):
        initial = f"  {'solution':<10} reward={0.0:<8} expected={1.0:<5} MISMATCH\n"
        next_check = f"  {'empty':<10} reward={0.0:<8} expected={0.0:<5} OK\n"
        cases = (
            ("next-check", "solution ", next_check),
            ("before-next", "solution ", ""),
            ("different-padding", "other", next_check),
            ("with-retry", "solution ", "    solution 重测 reward=None     还是 MISMATCH\n" + next_check),
            ("recovered", "solution ", "    solution 重测 reward=1.0      OK\n" + next_check),
        )
        for name, sibling, suffix in cases:
            self.package(name, expected={**EXPECTED, sibling: 0.0}, log=initial + suffix)
        same_width = {"solution": 1.0, "solution ": 0.0, "empty": 0.0}
        self.package("ambiguous-next-field", expected={**same_width, "empty ": 0.0}, log=initial + next_check)
        for name, sibling in (("same-padded-field", "solution "), ("same-trimmed-name", " solution")):
            missing = (f"  {sibling:<10} reward=None     expected=0.0   "
                       "MISMATCH (没量到: container_start_failed:invalid_container_name)\n")
            self.package(name, expected={**same_width, sibling: 0.0}, log=initial + missing)
        report = self.index()
        for name in ("next-check", "different-padding", "with-retry", "ambiguous-next-field",
                     "same-padded-field", "same-trimmed-name"):
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:1", "实测失败")
        self.detail(report, "before-next", "未测量", "本段缺少臂终判")
        self.detail(report, "recovered", "未测量", "具名通过：empty、solution")
        self.totals(report, {"demo": (6, 2, 0)}, (6, 2, 0))

    def test_arm_names_preserve_edge_whitespace_and_full_later_coverage(self):
        earlier = ("== 闸门版本 v1\n" + SOLUTION_FAIL + "solution 重测 reward=0.0 还是 MISMATCH\n"
                   "determinism 2 次: [0.0, 0.0] OK\nverdict=FAIL(solution)\n== 闸门版本 v1\n")
        tail = ("determinism 2 次: [1.0, 1.0] OK\n"
                "判决 UNDECIDABLE：1 条都是没量到，没有一条是「量到了但不符期望」。\n")
        cases = {}
        for prefix, base, arms, producer_format in (
            ("direct", "probe", ("probe ", " probe", "probe\t", "probe-x"), False),
            ("formatted", "beta", (" beta", "beta "), True),
        ):
            passed = (f"  {base:<10} reward={0.0:<8} expected={0.0:<5} OK\n" if producer_format
                      else f"{base} reward=0.0 expected=0.0 OK\n")
            for i, arm in enumerate(arms):
                expected = {**EXPECTED, base: 0.0, arm: 0.0}
                initial = f"  {arm:<10} reward={'None':<8} expected={0.0:<5}" if producer_format else f"{arm} reward=None expected=0.0"
                retry = f"    {arm} 重测 reward=None     还是 MISMATCH" if producer_format else f"{arm} 重测 reward=None 还是 MISMATCH"
                missing = initial + " MISMATCH (没量到: container_start_failed:invalid_container_name)\n" + retry + "\n"
                for variant, header, checks in (("both-full", earlier, missing), ("both-tail", earlier, ""),
                                               ("single-full", "", missing)):
                    name = f"{prefix}-{i}-{variant}"
                    log = header + SOLUTION_OK + EMPTY_OK + passed + checks + tail + f"verdict=FAIL(没量到:{arm})\n"
                    self.package(name, expected=expected, log=log)
                    cases[name] = (len(log.splitlines()), arm)
        report = self.index()
        for name, (line, arm) in cases.items():
            with self.subTest(name=name):
                self.detail(report, name, "未测量", f"{name}.arms.txt:{line}（verdict=FAIL")
                row = next(line for line in report.splitlines() if line.startswith(f"| `{name}` |"))
                self.assertTrue(row.split(" | ")[-2].endswith(f"；未测量：{arm}"))
        self.totals(report, {"demo": (0, len(cases), 0)}, (0, len(cases), 0))

    def test_missing_arm_names_keep_empty_comma_fragments(self):
        cases = {}
        for index, arm in enumerate(("alpha,,beta", "alpha,", "alpha,beta")):
            expected = {**EXPECTED, "beta": 0.0, arm: 0.0}
            full = (SOLUTION_OK + EMPTY_OK + "beta reward=0.0 expected=0.0 OK\n"
                    + f"{arm} reward=None expected=0.0 MISMATCH (没量到: container_start_failed:invalid_container_name)\n"
                    + f"{arm} 重测 reward=None 还是 MISMATCH\n")
            tail = ("determinism 2 次: [1.0, 1.0] OK\n"
                    "判决 UNDECIDABLE：1 条都是没量到，没有一条是「量到了但不符期望」。\n"
                    f"verdict=FAIL(没量到:{arm})\n")
            for variant, body in (("full", full), ("tail", "")):
                name = f"comma-{index}-{variant}"
                self.package(name, expected=expected, log=body + tail)
                cases[name] = (len((body + tail).splitlines()), arm)
        report = self.index()
        for name, (line, arm) in cases.items():
            self.detail(report, name, "未测量", f"{name}.arms.txt:{line}（verdict=FAIL")
            self.assertTrue(self.row(report, f"`{name}`")[10].endswith(f"；未测量：{arm}"))
        self.totals(report, {"demo": (0, 6, 0)}, (0, 6, 0))

    def test_expected_object_text_does_not_supply_measurement_diagnostics(self):
        want = {"reward": 0.0, "valid": True, "reason": "保留原始状态 (没量到: 另行补测)"}
        expected = {**EXPECTED, "probe": want}
        checks = SOLUTION_OK + EMPTY_OK
        mismatch = f"probe reward=0.5 expected={want} MISMATCH"
        summary = "determinism 2 次: [1.0, 1.0] OK\n"
        self.package("valid-mismatch", expected=expected, log=checks + mismatch + "\n" + summary + "verdict=FAIL(probe)\n")
        self.package("invalid-result", expected=expected,
                     log=checks + mismatch + " (没量到: image_missing)\n" + summary + "verdict=FAIL(没量到:probe)\n")
        report = self.index()
        self.detail(report, "valid-mismatch", "失败", "valid-mismatch.arms.txt:5", "实测失败：probe")
        self.detail(report, "invalid-result", "未测量", "invalid-result.arms.txt:5", "未测量：probe")
        self.totals(report, {"demo": (1, 1, 0)}, (1, 1, 0))

    def test_log_diagnostic_can_explain_only_one_same_named_failure(self):
        unknown = "unknown-arm:probe"
        unknown_scope = {**EXPECTED, "probe": "<solution", unknown: 0.0}
        probe_ok = "probe reward=0.0 expected=<solution OK\n"
        request = ("--arms 里有 EXPECTED.json 不认识的臂 1 条：probe\n"
                   "这次只跑请求的 3 条（EXPECTED.json 共 3 条）—— 按请求的那一组对账\n")
        tail = probe_ok + "determinism 2 次: [1.0, 1.0] OK\n"
        terminal = f"verdict=FAIL({unknown})\n"
        self.package("relative-tail", expected=unknown_scope, log=tail + terminal)
        self.package("relative-no-scope", expected=unknown_scope, log=SOLUTION_OK + EMPTY_OK + tail + terminal)
        self.package("relative-confirmed", expected=unknown_scope,
                     log=f"{unknown} reward=0.5 expected=0.0 MISMATCH\n" + tail + terminal)
        missing = "没量到:probe"
        missing_scope = {**EXPECTED, "probe": 0.0, missing: 0.0}
        missing_lines = ("probe reward=None expected=0.0 MISMATCH (没量到: image_missing)\n"
                         "probe 重测 reward=None 还是 MISMATCH\n"
                         "判决 UNDECIDABLE：2 条都是没量到，没有一条是「量到了但不符期望」。\n")
        for name, arm, body, scope in (
            ("unknown", unknown, probe_ok + request, unknown_scope),
            ("unmeasured", missing, missing_lines, missing_scope),
        ):
            checks = SOLUTION_OK + EMPTY_OK + body
            self.package(f"{name}-and-arm", expected=scope, log=checks + f"verdict=FAIL({arm},{arm})\n")
            single = checks.replace("UNDECIDABLE：2 条", "UNDECIDABLE：1 条")
            self.package(f"{name}-only", expected=scope, log=single + f"verdict=FAIL({arm})\n")
        report = self.index()
        self.detail(report, "relative-tail", "未测量", "relative-tail.arms.txt:3")
        self.detail(report, "relative-no-scope", "未测量", "relative-no-scope.arms.txt:5")
        self.detail(report, "relative-confirmed", "失败", "relative-confirmed.arms.txt:4", f"实测失败：{unknown}")
        self.detail(report, "unknown-and-arm", "失败", "unknown-and-arm.arms.txt:6", f"实测失败：{unknown}")
        self.detail(report, "unmeasured-and-arm", "失败", "unmeasured-and-arm.arms.txt:6", f"实测失败：{missing}")
        for name in ("unknown-only", "unmeasured-only"):
            self.detail(report, name, "未测量", f"{name}.arms.txt:6")
        self.totals(report, {"demo": (3, 4, 0)}, (3, 4, 0))

    def test_flat_arm_with_only_partial_fields_keeps_measured_sibling_failure(self):
        scope = {"solution": 1.0, "arms": 0.0}
        cases = {
            "expected-object": {"expected": {"reward": 0.0, "valid": True}},
            "expected-null": {"expected": None},
            "retry-null": {"retry_reward": None},
            "reward-control": {"reward": None},
        }
        for name, arm in cases.items():
            self.package(name, {"solution": FAILED["solution"], "arms": arm}, expected=scope)
        self.package("nested-expected-arm", {"arms": {"expected": {"ok": False}, "solution": {"ok": True}}},
                     expected={"expected": 0.0, "solution": 1.0})
        report = self.index()
        for name in cases:
            with self.subTest(name=name):
                self.detail(report, name, "失败", "evidence/arms.json：失败（solution）")
        self.detail(report, "nested-expected-arm", "失败", "evidence/arms.json：失败（expected）")
        self.totals(report, {"demo": (5, 0, 0)}, (5, 0, 0))

    def test_duplicate_scan_label_supplies_ordinary_arm_coverage(self):
        receipt = {"run_id": "second", "verdict": "UNDECIDABLE",
                   "arms": {"solution": {"ok": False, "valid": False}, "empty": {"ok": True}}}
        scans = {
            "refscan": "refscan 命中 1 个：判分期候选能读到和 /tests 内容相同的文件 /example\n",
            "hidden-readable": "隐藏数据对 nobody 可读（A 类，实测）：/example\n",
        }
        for name, scan in scans.items():
            scope = {**EXPECTED, name: 0.0}
            start = SOLUTION_OK + EMPTY_OK + f"{name} reward=0.0 expected=0.0 OK\nverdict=PASS\nrun_id=second\n"
            self.package(f"{name}-duplicate", receipt, start + scan + f"verdict=FAIL(没量到:solution,{name},{name})\n",
                         expected=scope)
            self.package(f"{name}-scan-only", receipt, start + scan + f"verdict=FAIL(没量到:solution,{name})\n",
                         expected=scope)
        report = self.index()
        for name in scans:
            with self.subTest(name=name):
                self.detail(report, f"{name}-duplicate", "未测量", "evidence/arms.json",
                            f"{name}-duplicate.arms.txt:7（verdict=FAIL(没量到:solution,{name},{name})）")
                self.detail(report, f"{name}-scan-only", "通过", f"{name}-scan-only.arms.txt:4")
        self.totals(report, {"demo": (0, 2, 2)}, (0, 2, 2))

    def test_pass_after_unmeasured_notice_requires_new_run_coverage(self):
        marker = "判决 UNDECIDABLE：2 条都是没量到，没有一条是「量到了但不符期望」。\n"
        first = (SOLUTION_OK + EMPTY_OK + "determinism 2 次: [1.0] DRIFT\n"
                 "其中 1 次没量到（每次已重试一次）：第2次 image_missing —— 这不算漂移，单独记 invalid\n"
                 "一次有效的复跑都没有 —— 这不是通过，是没量到\n" + marker
                 + "这不是 FAIL —— 作者改不了测量失败。\n")
        passed = "verdict=PASS\n"
        self.package("isolated-pass", log=first + passed)
        self.package("headed-pass", log=first + "== 闸门版本 v2\n" + passed)
        self.package("marker-only", log=first)
        self.package("notice-after-pass", log=PASS_LOG + first + passed)
        self.package("partial-notice", log=PASS_LOG + EMPTY_OK + marker + passed)
        self.package("producer-tail", log=first + "verdict=FAIL(determinism-invalid:1,determinism-not-measured)\n")
        self.package("complete-later", log=first + SOLUTION_OK + EMPTY_OK + "determinism 2 次: [1.0, 1.0] OK\n" + passed)
        report = self.index()
        for name in ("isolated-pass", "headed-pass", "marker-only"):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", f"{name}.arms.txt:6（判决 UNDECIDABLE")
        self.detail(report, "notice-after-pass", "未测量", "notice-after-pass.arms.txt:9（判决 UNDECIDABLE")
        self.detail(report, "partial-notice", "通过", "partial-notice.arms.txt:3（verdict=PASS）")
        self.detail(report, "producer-tail", "未测量", "producer-tail.arms.txt:8（verdict=FAIL")
        self.detail(report, "complete-later", "通过", "complete-later.arms.txt:11（verdict=PASS）")
        self.totals(report, {"demo": (0, 5, 2)}, (0, 5, 2))

    def test_known_missing_labels_are_named_failures_when_run_rules_out_diagnostic(self):
        notice = "判决 UNDECIDABLE：1 条都是没量到，没有一条是「量到了但不符期望」。\n"
        stable = "determinism 2 次: [1.0, 1.0] OK\n"
        cases = (
            ("ran-other-arms", "no-arm-ran", SOLUTION_OK + EMPTY_OK),
            ("completed-repeats", "determinism-not-measured", SOLUTION_OK + EMPTY_OK + stable),
            ("repeats-tail-only", "determinism-not-measured", stable),
        )
        for name, arm, log in cases:
            self.package(name, expected={**EXPECTED, arm: 0.0}, log=log + notice + f"verdict=FAIL({arm})\n")
        self.package("genuine-no-arm", log=notice + "verdict=FAIL(no-arm-ran)\n")
        self.package("genuine-no-repeat", expected={**EXPECTED, "determinism-not-measured": 0.0},
                     log=SOLUTION_OK + EMPTY_OK + "determinism 2 次: [1.0] DRIFT\n" + notice
                     + "verdict=FAIL(determinism-not-measured)\n")
        report = self.index()
        for name, arm, log in cases:
            with self.subTest(name=name):
                self.detail(report, name, "失败", f"{name}.arms.txt:{len(log.splitlines()) + 2}（verdict=FAIL({arm})）")
        self.detail(report, "genuine-no-arm", "未测量", "genuine-no-arm.arms.txt:2")
        self.detail(report, "genuine-no-repeat", "未测量", "genuine-no-repeat.arms.txt:5")
        self.totals(report, {"demo": (3, 2, 0)}, (3, 2, 0))

    def test_determinism_missing_evidence_blocks_later_isolated_pass_and_failure_splice(self):
        missing_repeat = (SOLUTION_OK + EMPTY_OK + "determinism 3 次: [1.0, 1.0] OK\n"
                          "其中 1 次没量到（每次已重试一次）：第3次 image_missing —— 这不算漂移，单独记 invalid\n")
        notice = "判决 UNDECIDABLE：1 条都是没量到，没有一条是「量到了但不符期望」。\n"
        self.package("new-failure", log=missing_repeat + notice + "verdict=FAIL(solution)\n")
        self.package("headed-failure", log=missing_repeat + notice + "== 闸门版本 v2\nverdict=FAIL(solution)\n")
        self.package("isolated-pass", log=missing_repeat + "verdict=PASS\n")
        self.package("headed-pass", log=missing_repeat + "== 闸门版本 v2\nverdict=PASS\n")
        self.package("same-run-missing", log=missing_repeat + "verdict=FAIL(determinism-invalid:1)\n")
        self.package("completed-next-run", log=missing_repeat + PASS_LOG)
        # 没有包级缺测说明时，同轮可以同时含独立复跑缺测及普通臂失败。
        self.package("same-run-mixed", log=missing_repeat.replace(SOLUTION_OK, SOLUTION_FAIL)
                     + "verdict=FAIL(solution,determinism-invalid:1)\n")
        report = self.index()
        self.detail(report, "new-failure", "失败", "new-failure.arms.txt:6（verdict=FAIL(solution)）")
        self.detail(report, "headed-failure", "失败", "headed-failure.arms.txt:7（verdict=FAIL(solution)）")
        for name in ("isolated-pass", "headed-pass"):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", f"{name}.arms.txt:4（其中 1 次没量到")
        self.detail(report, "same-run-missing", "未测量", "same-run-missing.arms.txt:5（verdict=FAIL")
        self.detail(report, "completed-next-run", "通过", "completed-next-run.arms.txt:7（verdict=PASS）")
        self.detail(report, "same-run-mixed", "失败", "same-run-mixed.arms.txt:5（verdict=FAIL")
        self.totals(report, {"demo": (3, 3, 1)}, (3, 3, 1))

    def test_04_final_reference_measurement_replaces_prior_evaluator_error(self):
        timeout = ("solution rc=1 12:01:10 TimeoutExpired\n"
                   "solution: 官方评测器没出结果（evaluator_timeout）：TimeoutExpired\n"
                   "solution: 这个 0 分不算证据 —— 它说的是「没量到」\n")
        first = "== arm solution 12:01:00\n"
        second = "== arm solution 12:02:00\n"
        empty = "== arm empty 12:03:00\nempty rc=0 12:03:10\n"
        fail = '{"solution": 0.0, "empty": 0.0} active=1 verdict=FAIL\n'
        passed = '{"solution": 1.0, "empty": 0.0} active=1 verdict=PASS\n'
        rerun = first + timeout + second + "solution rc=0 12:02:10\n" + empty
        self.package("valid-zero", log=rerun + fail)
        self.package("valid-one", log=rerun + passed)
        self.package("valid-without-prior-error", log=second + empty + fail)
        self.package("latest-error", log=first + second + timeout + empty + fail)
        self.package("reused-error", log=first + timeout + "== arm solution 复用本轮已有的结果 2020-09-13 12:26:40\n"
                     + empty + fail)
        report = self.index()
        self.detail(report, "valid-zero", "失败", "valid-zero.arms.txt:9", "实测失败：solution")
        self.detail(report, "valid-one", "通过", "valid-one.arms.txt:9")
        self.detail(report, "valid-without-prior-error", "失败", "valid-without-prior-error.arms.txt:4")
        for name in ("latest-error", "reused-error"):
            self.detail(report, name, "未测量", f"{name}.arms.txt", "未测量：solution")
        self.totals(report, {"demo": (2, 2, 1)}, (2, 2, 1))

    def test_determinism_missing_label_can_also_name_a_failed_ordinary_arm(self):
        arm = "determinism-not-measured"
        expected = {**EXPECTED, arm: 0.0}
        drift = "determinism 2 次: [None, 1.0] DRIFT\n"
        no_repeat = (SOLUTION_OK + EMPTY_OK + "determinism 2 次: [1.0] DRIFT\n"
                     "其中 1 次没量到（每次已重试一次）：第2次 image_missing —— 这不算漂移，单独记 invalid\n"
                     "一次有效的复跑都没有 —— 这不是通过，是没量到\n"
                     "判决 UNDECIDABLE：3 条都是没量到，没有一条是「量到了但不符期望」。\n")
        self.package("valid-repeat", expected=expected, log=drift + f"verdict=FAIL(没量到:solution,{arm},determinism)\n")
        self.package("duplicate", expected=expected, log=no_repeat + f"verdict=FAIL({arm},determinism-invalid:1,{arm})\n")
        self.package("without-ordinary-failure", expected=expected, log=drift + "verdict=FAIL(没量到:solution,determinism)\n")
        single = no_repeat.replace("UNDECIDABLE：3 条", "UNDECIDABLE：2 条")
        self.package("only-run-diagnostic", expected=expected, log=single + f"verdict=FAIL(determinism-invalid:1,{arm})\n")
        self.package("only-base-score", expected=expected,
                     log=f"determinism 2 次: [1.0] DRIFT\nverdict=FAIL({arm})\n")
        report = self.index()
        self.detail(report, "valid-repeat", "失败", "valid-repeat.arms.txt:2（verdict=FAIL", f"实测失败：{arm}")
        self.detail(report, "duplicate", "失败", "duplicate.arms.txt:7（verdict=FAIL", f"实测失败：{arm}")
        for name, line in (("without-ordinary-failure", 2), ("only-run-diagnostic", 7), ("only-base-score", 2)):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", f"{name}.arms.txt:{line}（verdict=FAIL")
        self.totals(report, {"demo": (2, 3, 0)}, (2, 3, 0))

    def test_04_final_ordinary_measurement_replaces_prior_prepare_error(self):
        solution = "== arm solution 12:01:00\nsolution rc=0 12:01:10\n"
        prepare_error = "empty: prepare.sh 失败 rc=1 —— 这条臂的 0 分不是证据（见 /example/prepare.log）\n"
        failed_prepare = prepare_error + "== arm empty 12:02:00\nempty rc=1 12:02:10\n"
        fresh = "== arm empty 12:03:00\nempty rc=0 12:03:10\n"
        reused = "== arm empty 复用本轮已有的结果 2020-09-13 12:26:40\n"
        passed = '{"solution": 1.0, "empty": 0.0} active=1 verdict=PASS\n'
        failed = '{"solution": 1.0, "empty": 1.0} active=1 verdict=FAIL\n'
        unmeasured = '{"solution": 1.0, "empty": null} active=1 verdict=FAIL\n'
        self.package("final-pass", log=solution + failed_prepare + fresh + passed)
        self.package("final-fail", log=solution + failed_prepare + fresh + failed)
        self.package("no-prior-error", log=solution + fresh + failed)
        self.package("only-prepare-error", log=solution + failed_prepare + unmeasured)
        self.package("final-prepare-error", log=solution + fresh + failed_prepare + unmeasured)
        self.package("reused-prepare-error", log=solution + failed_prepare + reused + passed)
        report = self.index()
        self.detail(report, "final-pass", "通过", "final-pass.arms.txt:8")
        self.detail(report, "final-fail", "失败", "final-fail.arms.txt:8", "实测失败：empty")
        self.detail(report, "no-prior-error", "失败", "no-prior-error.arms.txt:5")
        for name, line in (("only-prepare-error", 6), ("final-prepare-error", 8), ("reused-prepare-error", 7)):
            with self.subTest(name=name):
                self.detail(report, name, "未测量", f"{name}.arms.txt:{line}", "未测量：empty")
        self.totals(report, {"demo": (2, 3, 1)}, (2, 3, 1))

    def test_04_end_warning_stays_with_its_run(self):
        expected = {"solution": 1.0, "read-hidden": 0.0}
        first = ("== arm solution 12:01:00\n== arm read-hidden 12:01:01\n"
                 "注意：这些臂的程序在官方评测器里根本没跑起来，这里的 0 分不是证据，以 harbor-arms 闸门为准：read-hidden\n")
        start = "== arm read-hidden 12:30:01\n"
        summary = '{"solution":1.0,"read-hidden":0.0} active=1 verdict=PASS\n'
        self.package("warning-restart", log=first + start + summary, expected=expected)
        self.package("warning-version-header", log=first + "== 闸门版本 v2\n" + start + summary, expected=expected)
        self.package("warning-same-run", log=first + summary, expected=expected)
        report = self.index()
        self.detail(report, "warning-restart", "通过", "warning-restart.arms.txt:5")
        self.detail(report, "warning-version-header", "通过", "warning-version-header.arms.txt:6")
        self.detail(report, "warning-same-run", "未测量", "warning-same-run.arms.txt:4", "未测量：read-hidden")
        self.totals(report, {"demo": (0, 1, 2)}, (0, 1, 2))

    def test_04_preparation_failure_marks_ordinary_arm_phase(self):
        first = ("== arm solution 12:01:00\n"
                 "empty: prepare.sh 失败 rc=1 —— 这条臂的 0 分不是证据（见 /tmp/example/prepare.log）\n")
        reuse = "== arm solution 复用本轮已有的结果 2026-12-11 12:20:00\n"
        second = '== arm empty 12:30:01\n{"solution":1.0,"empty":0.0} active=1 verdict=PASS\n'
        first_start = "== arm solution 12:01:00\n"
        diagnostic_variants = {
            "prep-cutoff": first.removeprefix(first_start),
            "prep-unchanged": "empty: prepare.sh 在任务镜像里什么都没改 —— 这条臂的 0 分不是证据\n",
            "prep-no-files": "empty: 提交里没有任何文件（102 字节）—— prepare 没产出东西，这条臂的 0 分不是证据\n",
        }
        for name, diagnostic in diagnostic_variants.items():
            self.package(name, log=first_start + diagnostic + reuse + second)
        self.package("prep-version-header", log=first + "== 闸门版本 v2\n" + reuse + second)
        self.package("prep-same-run", log=first + second)
        report = self.index()
        for name in diagnostic_variants:
            with self.subTest(name=name):
                self.detail(report, name, "通过", f"{name}.arms.txt:5")
        self.detail(report, "prep-version-header", "通过", "prep-version-header.arms.txt:6")
        self.detail(report, "prep-same-run", "未测量", "prep-same-run.arms.txt:4", "未测量：empty")
        self.totals(report, {"demo": (0, 1, 4)}, (0, 1, 4))

    def test_complete_formal_pass_takes_precedence_over_text_missing_verdict(self):
        receipt = {"verdict": "PASS", "run_id": "trial", "ran": list(EXPECTED),
                   "arms": {"solution": {"ok": True, "valid": True, "reward": 1.0},
                            "empty": {"ok": True, "valid": True, "reward": 0.0}}}
        log = ("run_id=trial\n" + SOLUTION_OK
               + "empty reward=None expected=0.0 MISMATCH (没量到: image_missing)\nverdict=FAIL(没量到:empty)\n")
        undecidable_log = log.replace("verdict=FAIL(没量到:empty)", "verdict=UNDECIDABLE")
        self.package("linked-legacy", receipt, log)
        self.package("linked-undecidable", receipt, undecidable_log)
        self.package("unlinked-undecidable", receipt, undecidable_log.replace("run_id=trial", "run_id=other"))
        self.package("formal-only", receipt)
        self.package("legacy-only", log=log)
        self.package("incomplete-formal", {**receipt, "arms": {"solution": receipt["arms"]["solution"]}}, log)
        report = self.index()
        for name in ("linked-legacy", "linked-undecidable"):
            with self.subTest(name=name):
                self.detail(report, name, "通过", "采用同次正式回执的完整通过",
                            "evidence/arms.json：完整通过", f"{name}.arms.txt:4")
        self.detail(report, "unlinked-undecidable", "通过", "evidence/arms.json：完整通过")
        self.detail(report, "formal-only", "通过", "evidence/arms.json：完整通过")
        self.detail(report, "legacy-only", "未测量", "legacy-only.arms.txt:4", "未测量：empty")
        self.detail(report, "incomplete-formal", "未测量", "evidence/arms.json", "未测量：empty")
        self.totals(report, {"demo": (0, 2, 4)}, (0, 2, 4))

    def test_equal_log_scope_does_not_establish_coverage_without_expectations(self):
        subset = (SOLUTION_OK + EMPTY_OK
                  + "这次只跑请求的 2 条（EXPECTED.json 共 2 条）—— 按请求的那一组对账\nverdict=PASS\n")
        self.package("no-expectations", log=FAIL_LOG + subset, expected=None)
        self.package("no-expectations-standalone", log=subset, expected=None)
        self.package("two-expected-arms", log=FAIL_LOG + subset)
        self.package("relative-expectation", log=FAIL_LOG + subset, expected={**EXPECTED, "variant": "<solution"})
        report = self.index()
        self.detail(report, "no-expectations", "失败", "no-expectations.arms.txt:3", "solution")
        self.detail(report, "no-expectations-standalone", "未测量", "no-expectations-standalone.arms.txt:4")
        self.detail(report, "two-expected-arms", "通过", "two-expected-arms.arms.txt:7")
        self.detail(report, "relative-expectation", "失败", "relative-expectation.arms.txt:3", "solution")
        self.totals(report, {"demo": (2, 1, 1)}, (2, 1, 1))

    def test_read_only_inputs(self):
        self.package("readonly", {"verdict": "PASS", "arms": PASSED}, log=PASS_LOG)
        paths = [self.root, *self.root.rglob("*")]
        for path in paths:
            path.chmod(0o555 if path.is_dir() else 0o444)
        self.addCleanup(self.root.chmod, 0o755)
        for path in paths[1:]:
            self.addCleanup(path.chmod, 0o755 if path.is_dir() else 0o644)
        def snapshot():
            return {p: (p.stat().st_mode, None if p.is_dir() else p.read_bytes())
                    for p in self.root.rglob("*")}
        before = snapshot()
        # 拦住外部进程及输入写入，即使测试由能绕过文件权限的用户运行。
        runner = """
import os
import runpy
import sys

script, _, root = sys.argv[1:4]
def audit(event, args):
    if event in {"subprocess.Popen", "os.system", "os.posix_spawn"}:
        raise AssertionError(event)
    if event == "open" and isinstance(args[0], str):
        path = os.path.realpath(args[0])
        if os.path.commonpath([root, path]) == root and args[2] & (
            os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
        ):
            raise AssertionError(path)
    if event in {"os.mkdir", "os.remove", "os.rmdir", "os.rename"}:
        raise AssertionError(event)

sys.addaudithook(audit)
sys.argv = sys.argv[1:]
runpy.run_path(script, run_name="__main__")
"""
        self.detail(self.index(["-c", runner]), "readonly", "通过")
        self.assertEqual(snapshot(), before)


if __name__ == "__main__":
    unittest.main()
