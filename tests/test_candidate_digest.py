import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

DIGEST = Path(__file__).resolve().parents[1] / "tools" / "candidate_digest.py"
spec = importlib.util.spec_from_file_location("candidate_digest", DIGEST)
candidate_digest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(candidate_digest)


class TestCandidateDigest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.line = self.root / "01-demo" / "lines" / "one"
        self.line.mkdir(parents=True)

    def write(self, path, contents):
        artifact = self.line / path
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_text(contents, encoding="utf-8")
        return artifact

    def candidate(self, path, subtype):
        return self.write(path, json.dumps({"subtype": subtype}))

    def test_latest_numeric_snapshot_and_its_review(self):
        for rnd, verdict in ((9, "REVISE"), (10, "CONVERGED")):
            self.candidate(f"snap/d{rnd}/candidate.json", f"candidate {rnd}")
            self.write(f"review/d{rnd}-{verdict}", "")
            self.write(f"review/d{rnd}-findings.md", f"SUMMARY: review {rnd}\n\n")
        self.write("review/d11-ABANDON", "")
        self.write("ROUND", "11\n")

        [row] = candidate_digest.line_rows(self.root)
        self.assertEqual(row["round"], "10")
        self.assertEqual(row["subtype"], "candidate 10")
        self.assertEqual(row["path"], "01-demo/lines/one/snap/d10/candidate.json")
        self.assertEqual(row["review"], "d10=CONVERGED")
        self.assertEqual(row["summary"], "review 10")

        (self.line / "review/d10-CONVERGED").unlink()
        [row] = candidate_digest.line_rows(self.root)
        self.assertEqual(row["round"], "10")
        self.assertEqual(row["review"], "")
        self.assertEqual(row["summary"], "review 10")

    def test_single_snapshot_takes_precedence_over_live(self):
        self.candidate("snap/d7/candidate.json", "snapshot")
        self.candidate("work/out/candidate.json", "live")
        self.write("ROUND", "8\n")

        [row] = candidate_digest.line_rows(self.root)
        self.assertEqual(row["round"], "7")
        self.assertEqual(row["subtype"], "snapshot")
        self.assertEqual(row["path"], "01-demo/lines/one/snap/d7/candidate.json")

    def test_live_fallback_and_missing_candidate(self):
        live = self.candidate("work/out/candidate.json", "live")
        round_file = self.write("ROUND", " 10\n")
        self.write("review/d9-CONVERGED", "")

        for rnd in ("10", "?"):
            [row] = candidate_digest.line_rows(self.root)
            self.assertEqual(row["round"], rnd)
            self.assertEqual(row["subtype"], "live")
            self.assertEqual(row["review"], "d9=CONVERGED")
            self.assertEqual(row["path"], "01-demo/lines/one/work/out/candidate.json")
            round_file.unlink(missing_ok=True)

        live.unlink()
        self.assertEqual(candidate_digest.line_rows(self.root), [])
