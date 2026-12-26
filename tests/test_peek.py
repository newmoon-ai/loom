import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


PEEK = Path(__file__).resolve().parents[1] / "core" / "tools" / "peek.py"


def write_round(root, line, *messages):
    journal = root / "lines" / line / "rounds" / "author-r1.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text(
        "".join(
            json.dumps({"type": "assistant", "message": message}) + "\n"
            for message in messages
        ),
        encoding="utf-8",
    )
    return journal


def run_peek(root, *args):
    return subprocess.check_output(
        [sys.executable, str(PEEK), *args],
        env={**os.environ, "P": str(root)},
        text=True,
    )


@pytest.mark.parametrize(
    ("response_ids", "expected_steps"),
    [
        (("a", "a"), 1),
        (("a", "b"), 2),
        (("a", "b", "a"), 2),
    ],
)
def test_response_ids_are_counted_once_per_round(tmp_path, response_ids, expected_steps):
    write_round(tmp_path, "first", *({"id": response_id} for response_id in response_ids))
    write_round(tmp_path, "second", {"id": "a"})

    first, second = run_peek(tmp_path, "first", "second").splitlines()
    assert f" assistant={expected_steps} tools=0 " in first
    assert " assistant=1 tools=0 " in second


def test_assistant_steps_only_include_latest_round(tmp_path):
    older = write_round(tmp_path, "demo", {"id": "old"}, {"id": "shared"})
    latest = older.with_name("author-r2.jsonl")
    entry = json.dumps({"type": "assistant", "message": {"id": "shared"}})
    latest.write_text(f"{entry}\n{entry}\n", encoding="utf-8")
    os.utime(older, (1000, 1000))
    os.utime(latest, (2000, 2000))

    summary, = run_peek(tmp_path, "demo").splitlines()
    assert " author-r2.jsonl  assistant=1 tools=0 " in summary


@pytest.mark.parametrize(
    ("limit", "expected_calls"),
    [
        ("2", ["Read: a.txt", "Read: b.txt"]),
        ("1", ["Read: b.txt"]),
    ],
)
def test_split_response_counts_calls_independently_of_display_limit(
    tmp_path, limit, expected_calls
):
    write_round(
        tmp_path,
        "demo",
        *(
            {
                "id": "a",
                "content": [
                    {"type": "tool_use", "name": "Read", "input": {"file_path": path}}
                ],
            }
            for path in ("a.txt", "b.txt")
        ),
    )

    summary, *calls = run_peek(tmp_path, "demo", "-n", limit).splitlines()
    assert " assistant=1 tools=2 " in summary
    assert [call.strip() for call in calls] == expected_calls


def test_legacy_messages_are_counted_per_record(tmp_path):
    write_round(tmp_path, "demo", {}, {}, {"id": "a"}, {"id": "a"})

    assert " assistant=3 tools=0 " in run_peek(tmp_path, "demo")
