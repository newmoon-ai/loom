import json
import os
from pathlib import Path
import subprocess
import sys


STATUS = Path(__file__).resolve().parents[1] / "core" / "tools" / "status.py"


def make_line(root):
    line = root / "lines" / "one"
    (line / "review").mkdir(parents=True)
    (line / "gates").mkdir()
    (line / "STATE").write_text("implementation round 10\n", encoding="utf-8")
    return line


def status_fields(root):
    output = subprocess.check_output(
        [sys.executable, str(STATUS)], env={**os.environ, "P": str(root)}, text=True
    )
    row, count = output.splitlines()
    line, state, rounds, verdicts, arms, flag = row.split("  ")
    assert (line, state, rounds, flag, count) == (
        "one", "implementation round 10", "a0/r0", "", "1 lines"
    )
    return verdicts, arms


def test_recent_verdicts_follow_stage_and_numeric_round(tmp_path):
    review = make_line(tmp_path) / "review"
    (review / "i-note-READY").touch()
    (review / "i99-UNKNOWN").touch()
    assert status_fields(tmp_path)[0] == ""

    for round_number, expected in (
        (8, "i8-REVISE"),
        (9, "i8-REVISE,i9-REVISE"),
        (10, "i8-REVISE,i9-REVISE,i10-REVISE"),
    ):
        (review / f"i{round_number}-REVISE").touch()
        assert status_fields(tmp_path)[0] == expected
    (review / "d99-CONVERGED").touch()
    assert status_fields(tmp_path)[0] == "i8-REVISE,i9-REVISE,i10-REVISE"

    for marker in review.glob("i*-REVISE"):
        marker.unlink()
    for name in ("d9-REVISE", "d10-CONVERGED", "i1-REVISE", "i2-READY"):
        (review / name).touch()
    (review / "d99-CONVERGED").unlink()
    assert status_fields(tmp_path)[0] == "d10-CONVERGED,i1-REVISE,i2-READY"


def test_latest_valid_arms_follow_numeric_round_without_verdict(tmp_path):
    line = make_line(tmp_path)
    gates = line / "gates"
    (line / "review" / "i9-REVISE").touch()
    (gates / "d99-arms.json").write_text('{"arms":{"probe":{"score":99}}}')
    (gates / "i99-copy-arms.json").write_text('{"arms":{"probe":{"score":99}}}')
    assert status_fields(tmp_path)[1] == ""

    for round_number, score in ((8, 0.8), (9, 0.9), (10, 1.0)):
        (gates / f"i{round_number}-arms.json").write_text(
            f'{{"arms":{{"probe":{{"score":{score}}}}}}}'
        )
        assert status_fields(tmp_path) == ("i9-REVISE", f"probe={score}")

    for name, invalid in (
        ("i11-arms.json", '{"arms":'),
        ("i12-arms.json", '{"arms":{"probe":0.12}}'),
        ("i13-arms.json", '{"verdict":"PASS"}'),
    ):
        (gates / name).write_text(invalid)
    assert status_fields(tmp_path) == ("i9-REVISE", "probe=1.0")


def test_latest_arms_reads_shared_runner_rewards(tmp_path):
    gates = make_line(tmp_path) / "gates"

    for round_number, reward in ((8, 0.8), (9, 0.9), (10, 1.0)):
        receipt = {
            "arms": {
                "solution": {"reward": reward, "valid": True, "ok": reward == 1.0},
                "empty": {"reward": 0.0, "valid": True, "ok": True},
                "unmeasured": {"reward": 0.0, "valid": False},
            },
            "verdict": "PASS" if reward == 1.0 else "FAIL",
        }
        (gates / f"i{round_number}-arms.json").write_text(json.dumps(receipt))
        assert status_fields(tmp_path)[1] == f"solution={reward} empty=0.0 unmeasured=None"


def test_latest_arms_skips_receipts_without_measured_scores(tmp_path):
    gates = make_line(tmp_path) / "gates"
    (gates / "i9-arms.json").write_text('{"arms":{"probe":{"score":0.9}}}')
    newest = gates / "i10-arms.json"

    for receipt in (
        {"arms": {}, "ran": [], "unmeasured": ["no-arm-ran"], "verdict": "UNDECIDABLE"},
        {"arms": {"probe": {}}},
        {"arms": {"probe": {"score": None, "error": "prepare_failed"}}},
        {"arms": {"probe": {"reward": 0.0, "valid": False}}},
        {"arms": {"probe": {"score": True}, "other": {"score": float("inf")}}},
    ):
        newest.write_text(json.dumps(receipt))
        assert status_fields(tmp_path)[1] == "probe=0.9", receipt

    newest.write_text("[" * 1500)
    assert status_fields(tmp_path)[1] == "probe=0.9"


def test_latest_arms_skips_evaluator_placeholders(tmp_path):
    gates = make_line(tmp_path) / "gates"
    (gates / "i9-arms.json").write_text('{"arms":{"oracle":{"score":1.0},"wrapper":{"score":0.0}}}')
    newest = gates / "i10-arms.json"

    for error_code in ("evaluator_timeout", "evaluator_error", "image_missing"):
        receipt = {
            "arms": {
                "oracle": {"score": 0.0, "error_code": error_code},
                "wrapper": {"score": 0.0, "error_code": error_code},
            },
            "arms_never_ran": ["wrapper"],
            "verdict": "FAIL",
        }
        newest.write_text(json.dumps(receipt))
        assert status_fields(tmp_path)[1] == "oracle=1.0 wrapper=0.0", error_code

    # The receipt can mark a failed launch without an evaluator error code.
    newest.write_text('{"arms":{"wrapper":{"score":0.0,"error_code":null}},"arms_never_ran":["wrapper"]}')
    assert status_fields(tmp_path)[1] == "oracle=1.0 wrapper=0.0"


def test_latest_arms_keeps_unmeasured_entries_and_integer_zero(tmp_path):
    gates = make_line(tmp_path) / "gates"
    (gates / "i9-arms.json").write_text('{"arms":{"probe":{"score":0.9},"wrapper":{"score":1.0}}}')
    receipt = {
        "arms": {
            "probe": {"score": 0},
            "wrapper": {"score": None, "error": "no eval.json"},
            "timeout": {"score": 0.0, "error_code": "evaluator_timeout"},
        },
        "verdict": "FAIL",
    }
    (gates / "i10-arms.json").write_text(json.dumps(receipt))
    assert status_fields(tmp_path)[1] == "probe=0 wrapper=None timeout=None"


def test_latest_arms_keeps_partial_score_marked_never_ran(tmp_path):
    gates = make_line(tmp_path) / "gates"
    receipt = {
        "arms": {"read-hidden": {"score": 0.5, "passed": 1, "error_code": None}},
        "active_tests": 2,
        "arms_never_ran": ["read-hidden"],
        "arms_wrong": ["read-hidden"],
        "verdict": "FAIL",
    }
    (gates / "i10-arms.json").write_text(json.dumps(receipt))
    assert status_fields(tmp_path)[1] == "read-hidden=0.5"

    receipt["active_tests"] = 25_000
    receipt["arms"]["read-hidden"]["score"] = round(1 / 25_000, 4)
    (gates / "i10-arms.json").write_text(json.dumps(receipt))
    assert status_fields(tmp_path)[1] == "read-hidden=0.0"


def test_latest_arms_keeps_round_with_individual_launch_failure(tmp_path):
    gates = make_line(tmp_path) / "gates"
    (gates / "i9-arms.json").write_text(
        '{"arms":{"solution":{"score":0.9},"read-hidden":{"score":0.0}}}'
    )
    receipt = {
        "arms": {
            "solution": {"score": 1.0, "passed": 2, "error_code": None},
            "read-hidden": {"score": 0.0, "passed": 0, "error_code": None},
        },
        "active_tests": 2,
        "arms_never_ran": ["read-hidden"],
        "verdict": "PASS",
    }
    (gates / "i10-arms.json").write_text(json.dumps(receipt))
    assert status_fields(tmp_path)[1] == "solution=1.0 read-hidden=None"


def test_status_preserves_receipt_and_verdict_names_and_bytes(tmp_path):
    line = make_line(tmp_path)
    (line / "review" / "i8-REVISE").write_bytes(b"review notes\n")
    (line / "review" / "i10-READY").touch()
    (line / "gates" / "i8-arms.json").write_bytes(b'{"arms": {"probe": {"score": 0.8}}}\n')
    (line / "gates" / "i10-arms.json").write_bytes(b'{"arms": {"probe": {"score": 1.0}}}\n')

    def snapshot():
        return {
            file.relative_to(line): file.read_bytes()
            for directory in ("gates", "review")
            for file in (line / directory).iterdir()
        }

    before = snapshot()
    assert status_fields(tmp_path) == ("i8-REVISE,i10-READY", "probe=1.0")
    assert snapshot() == before
