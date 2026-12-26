"""Exercise the completed candidate-author row through the rounds CLI."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "campaign_times.py"
FIRST = """==== 2026-11-23 09:00:00 /engine/cand_round.sh sample d1
role=author round=1 rc=0 start=2026-11-23 09:00:00 end=2026-11-23 09:10:00 turns=4
"""
LONG = FIRST.replace("09:10:00", "09:30:00")
FOLLOWUP = """==== 2026-11-23 09:40:00 /engine/cand_round.sh sample-smoke d2
role=author round=2 rc=0 start=2026-11-23 09:40:00 end=2026-11-23 10:00:00 turns=5
"""


class TestCampaignTimes(unittest.TestCase):
    def setUp(self):
        campaigns = tempfile.TemporaryDirectory()
        self.addCleanup(campaigns.cleanup)
        self.root = Path(campaigns.name)

    def write_log(self, category, line, content):
        log = self.root / category / "lines" / line / "round.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(content, encoding="ascii")

    def assert_candidate_author(self, count, max_minutes):
        report = subprocess.check_output(
            [sys.executable, SCRIPT, "--root", self.root, "rounds"],
            env=dict(os.environ, TZ="UTC"), encoding="utf-8", timeout=10,
        )
        row = next((line.split() for line in report.splitlines()
                    if line.startswith("候选·作者 ")), [])
        self.assertTrue(row, report)
        self.assertEqual(int(row[1]), count, report)
        self.assertEqual(row[-3:-1], [str(max_minutes), "分"], report)

    def test_cross_category_rounds_and_same_category_copy(self):
        self.write_log("04-program-rebuild", "sample", FIRST)
        self.write_log("07-migration", "sample", LONG)
        self.assert_candidate_author(2, 30)

        self.write_log("04-program-rebuild", "sample-smoke", FIRST)
        self.assert_candidate_author(2, 30)

    def test_identical_rounds_in_distinct_categories(self):
        self.write_log("04-program-rebuild", "sample", FIRST)
        self.write_log("04-other", "sample", FIRST)
        self.assert_candidate_author(2, 10)

    def test_independent_smoke_followup(self):
        self.write_log("04-program-rebuild", "sample", FIRST)
        self.write_log("07-migration", "sample", LONG)
        self.write_log("04-program-rebuild", "sample-smoke", FIRST + FOLLOWUP)
        self.assert_candidate_author(3, 30)


    def test_main_and_smoke_followups_started_together(self):
        main_followup = FOLLOWUP.replace("sample-smoke", "sample")
        self.write_log("07-migration", "sample", LONG)
        self.write_log("04-program-rebuild", "sample-smoke", FIRST + FOLLOWUP)
        for end in ("09:55:00", "10:00:00"):
            with self.subTest(main_end=end):
                main_log = FIRST + main_followup.replace("10:00:00", end)
                self.write_log("04-program-rebuild", "sample", main_log)
                self.assert_candidate_author(4, 30)


if __name__ == "__main__":
    unittest.main()
