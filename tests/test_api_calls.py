import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "api_calls.py"


class ApiCallsReportTest(unittest.TestCase):
    def setUp(self):
        campaign = tempfile.TemporaryDirectory()
        self.addCleanup(campaign.cleanup)
        self.campaign = Path(campaign.name)
        self.session = self.campaign / "demo/lines/001/.cc-demo/projects/sample/session.jsonl"
        self.now = datetime.now(timezone.utc)
        self.request_count = 0

    def add_call(self, *, elapsed=None, age=200, usage=None, thinking_ms=None):
        self.request_count += 1
        sent = self.now - timedelta(seconds=age)
        entry = {"type": "api-request", "id": str(self.request_count), "timestamp": sent.isoformat()}
        self.session.parent.mkdir(parents=True, exist_ok=True)
        with self.session.open("a", encoding="utf-8") as log:
            print(json.dumps(entry), file=log)
            if elapsed is not None:
                reply = {
                    "type": "assistant",
                    "requestRef": entry["id"],
                    "timestamp": (sent + timedelta(seconds=elapsed)).isoformat(),
                    "message": {},
                }
                if usage is not None:
                    reply["message"]["usage"] = usage
                if thinking_ms is not None:
                    reply["thinkingDurationMs"] = thinking_ms
                print(json.dumps(reply), file=log)

    def query(self, minutes=10):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(self.campaign), str(minutes)],
            capture_output=True, encoding="utf-8", timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def test_empty_window(self):
        with self.subTest("empty campaign"):
            self.assertIn("0 次 API 调用", self.query())
        self.add_call(elapsed=8, age=900, usage={"output_tokens": 200})
        with self.subTest("completed request outside window"):
            self.assertIn("0 次 API 调用", self.query())
        self.add_call()
        with self.subTest("only a pending request in window"):
            self.assertIn("0 次 API 调用", self.query())

    def test_missing_output_samples(self):
        self.add_call(elapsed=6, usage={
            "input_tokens": 1000, "cache_read_input_tokens": 2000, "output_tokens": 0,
        })
        with_input = self.query()
        self.assertIn("1 次 API 调用", with_input)
        self.assertIn("发出→回复写完：中位 6 秒", with_input)
        self.assertIn("每次调用的输入：中位 3k token", with_input)
        self.assertIn("耗时分布：0–10s 100%", with_input)
        self.assertEqual(with_input.splitlines()[-1], "平均每次调用 6 秒；输出撞上 32000 上限的 0 次")
        self.assert_missing_output(with_input)

        self.session.unlink()
        self.add_call(elapsed=4, thinking_ms=2000)
        self.add_call(elapsed=8)
        without_input = self.query()
        self.assertIn("2 次 API 调用", without_input)
        self.assertIn("发出→回复写完：中位 6 秒", without_input)
        self.assertIn("每次调用的输入：无有效样本", without_input)
        self.assertIn("其中思考占 17%", without_input)
        self.assert_missing_output(without_input)

    def assert_missing_output(self, report):
        self.assertIn("每次调用的输出：无有效样本", report)
        self.assertIn("每次调用的生成速度（输出 token ÷ 用时）：无有效样本", report)
        self.assertIn("最慢的 5 次：无有效样本", report)

    def test_zero_total_duration(self):
        self.add_call(elapsed=0)
        report = self.query()
        self.assertIn("1 次 API 调用", report)
        self.assertIn("发出→回复写完：中位 0 秒", report)
        self.assertEqual(report.splitlines()[-1], "平均每次调用 0 秒；输出撞上 32000 上限的 0 次")
        self.assertIn("思考和慢调用时长占比无法计算（总时长为零）", report)
        self.assert_missing_output(report)

    def test_output_without_input_or_thinking(self):
        self.add_call(elapsed=8, usage={"output_tokens": 200})
        report = self.query()
        self.assertIn("每次调用的输出：中位 200 token，p90 200", report)
        self.assertIn("思考时长无有效样本", report)
        self.assertIn("（输出 token ÷ 用时）：中位 25.0 tok/s", report)
        self.assertIn("每次调用的输入：无有效样本", report)
        self.assertEqual(report.splitlines()[-1], "平均每次调用 8 秒；输出撞上 32000 上限的 0 次")

    def test_summary_with_complete_samples_matches_base(self):
        usage = {"input_tokens": 3000, "output_tokens": 200}
        for durations, median, mean in (
            ((8,), 8, 8),
            ((13, 13, 120), 13, 49),
            ((8, 8), 8, 8),
            ((8, 8, 120), 8, 45),
        ):
            with self.subTest(durations=durations):
                self.session.unlink(missing_ok=True)
                for elapsed in durations:
                    self.add_call(elapsed=elapsed, usage=usage, thinking_ms=2000)
                report = self.query()
                self.assertIn(f"发出→回复写完：中位 {median} 秒", report)
                self.assertEqual(
                    report.splitlines()[-1],
                    f"平均每次调用 {mean} 秒（中位 23 秒被长尾拉高）；输出撞上 32000 上限的 0 次",
                )

    def test_existing_metric_populations(self):
        self.add_call(elapsed=120, usage={"input_tokens": 9000, "output_tokens": 2400}, thinking_ms=130000)
        self.add_call(elapsed=20, usage={"input_tokens": 1000, "output_tokens": 100}, thinking_ms=4000)
        self.add_call(elapsed=0.5, usage={"input_tokens": 11000, "output_tokens": 32000}, thinking_ms=250)
        self.add_call(elapsed=6, usage={"input_tokens": 7000}, thinking_ms=2000)
        report = self.query()
        for line in (
            "最近 10 分钟：4 次 API 调用（主会话 + 子 agent）",
            "每次调用 发出→回复写完：中位 13 秒，p25 6，p75 120，p90 120，最长 120",
            "每次调用的输出：中位 1250 token，p90 2400；其中思考时长中位 67 秒",
            "每次调用的生成速度（输出 token ÷ 用时）：中位 12.5 tok/s，p25 5.0，p75 20.0",
            "每次调用的输入：中位 8k token",
            "耗时分布：0–10s 50%  10–30s 25%  30–60s 0%  60–120s 0%  120–300s 25%  >300s 0%",
            "最慢的 5 次：120 秒 / 2400 token / 20.0 tok/s；20 秒 / 100 token / 5.0 tok/s",
            "合计：全部调用共 0.0 小时，其中思考占 86%；≥2 分钟的那 25% 调用占了总时长的 82%",
        ):
            self.assertIn(line, report.splitlines())
        self.assertEqual(
            report.splitlines()[-1],
            "平均每次调用 37 秒（中位 23 秒被长尾拉高）；输出撞上 32000 上限的 1 次",
        )


if __name__ == "__main__":
    unittest.main()
