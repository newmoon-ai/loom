"""Exercise the activity panel during a workline's STATE creation window."""
import json
import os
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory


PANEL = Path(__file__).resolve().parents[1] / "tools" / "line_activity.py"


class LineActivityTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def workline(self, slug, state=None):
        line = self.root / "01-fixture" / "lines" / slug
        line.mkdir(parents=True)
        (line / ".running").write_text(f"{os.getpid()} fixture\n")
        if state is not None:
            (line / "STATE").write_text(f"{state}\n")
        return line

    def record(self, line, role, words):
        session = line / f".cc-{role}" / "projects" / "fixture" / "session.jsonl"
        session.parent.mkdir(parents=True)
        entry = {
            "type": "assistant",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "message": {"id": "step", "content": [{"type": "text", "text": words}]},
        }
        session.write_text(json.dumps(entry) + "\n")

    def query(self):
        result = subprocess.run(
            [sys.executable, str(PANEL), "5"],
            env={**os.environ, "LOOM_CAMPAIGNS": str(self.root), "PYTHONIOENCODING": "utf-8"},
            capture_output=True,
            encoding="utf-8",
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_missing_state_skips_only_pending_line(self):
        pending = self.workline("00-pending")
        ready = self.workline("10-ready", "RUNNING d1 author")
        self.record(pending, "author", "Prepared the pending draft")
        self.record(ready, "author", "Checked the ready workline")

        output = self.query()

        self.assertNotIn("01/00-pending", output)
        self.assertNotIn("Prepared the pending draft", output)
        self.assertIn("01/10-ready  候选第1轮·作者", output)
        self.assertIn("最后说：Checked the ready workline", output)

    def test_next_query_shows_existing_activity_after_state_creation(self):
        draft = self.workline("draft")
        self.record(draft, "author", "Prepared the example input")

        self.assertNotIn("Prepared the example input", self.query())
        (draft / "STATE").write_text("RUNNING i1 author\n")
        output = self.query()

        self.assertIn("01/draft  实现第1轮·作者", output)
        self.assertIn("最后说：Prepared the example input", output)

    def test_author_and_audit_rounds_show_their_own_activity(self):
        self.workline("00-pending")
        author = self.workline("10-author", "RUNNING i3 author")
        audit = self.workline("20-audit", "RUNNING i4 auditor")
        self.record(author, "author", "Updated the sample index")
        self.record(audit, "reviewer", "Checked the sample schema")
        self.record(audit, "author", "Drafted the sample schema")

        output = self.query()

        _, author_section, audit_section = output.split("### ")
        self.assertIn("01/10-author  实现第3轮·作者\n", author_section)
        self.assertIn("1 步、0 次工具调用", author_section)
        self.assertIn("最后说：Updated the sample index", author_section)
        self.assertIn("01/20-audit  实现第4轮·复核\n", audit_section)
        self.assertIn("1 步、0 次工具调用", audit_section)
        self.assertIn("最后说：Checked the sample schema", audit_section)
        self.assertNotIn("Drafted the sample schema", output)


if __name__ == "__main__":
    unittest.main()
