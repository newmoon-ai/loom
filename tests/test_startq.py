"""Exercise the queue and native material gate with a local Docker census fixture."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "core" / "tools"
ADAPTER = TOOLS.parents[1] / "adapters" / "04-program-rebuild"


def campaign(root, queue, rejected=()):
    bin_dir = root / "bin"
    bin_dir.mkdir(parents=True)
    (root / "queue.txt").write_text("".join(f"{rid} # queued material\n" for rid in queue))
    inventory = root / "inventory.json"
    inventory.write_text(json.dumps([
        {"repo": rid, "image_uri": "ts-fixture" if rid in rejected else "c-fixture"}
        for rid in dict.fromkeys([*queue, *rejected, "existing"])
    ]))
    docker = bin_dir / "docker"
    docker.write_text("""#!/bin/bash
case "$*" in
  "run --rm --network none --entrypoint sh ts-fixture "*) echo "typescript 900" ;;
  "run --rm --network none --entrypoint sh c-fixture "*) echo "c 120" ;;
  *) exit 1 ;;
esac
""")
    docker.chmod(0o755)
    env = dict(os.environ, P=str(root), CODE=str(TOOLS.parent), ADAPTER=str(ADAPTER),
               LOOM_ROOT=str(root), LOOM_CORE=str(TOOLS.parent), LOOM_ADAPTER=str(ADAPTER),
               LOOM_INVENTORY=str(inventory), LOOM_PY=sys.executable, LOOM_VENV="", LOOM_FORCE_LINE="0",
               PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return env


def run_queue(env, capacity):
    root = Path(env["P"])
    output = root / "startq.log"
    with output.open("w") as log, subprocess.Popen(
        [sys.executable, "-u", TOOLS / "startq.py", "--lines", str(capacity), "--poll", "1"],
        env=env, stdout=log, stderr=subprocess.STDOUT,
    ) as queue:
        try:
            deadline = time.monotonic() + 15
            while True:
                log_text = output.read_text()
                polls = [row for row in log_text.splitlines() if " queue_left=" in row]
                if len(polls) >= 3:
                    break
                assert queue.poll() is None, log_text
                assert time.monotonic() < deadline, log_text
                time.sleep(0.02)
        finally:
            queue.terminate()
            queue.wait(timeout=5)
    return [row.split(" ", 2)[2] for row in (root / "EVENTS.log").read_text().splitlines()]


def assert_lines_and_starts(root, events, opened, existing=()):
    states = list((root / "lines").glob("*/STATE"))
    assert {state.parent.name for state in states} == set(opened) | set(existing)
    for state in states:
        assert state.read_text().startswith("NEW ")
        assert (state.parent / "REPO_ID").read_text().strip() == state.parent.name
    assert [row for row in events if row.startswith("startq START ")] == [
        f"startq START {rid}" for rid in opened
    ]
    for rid in opened:
        assert events.index(f"{rid} NEW repo={rid}") < events.index(f"startq START {rid}")


def test_startq_skips_material_rejection(tmp_path):
    for name, queue in [("mixed", ["rejected", "good"]), ("control", ["good"])]:
        root = tmp_path / name
        env = campaign(root, queue, rejected=["rejected"])
        for rid, expected in [("rejected", 3), ("good", 0)]:
            result = subprocess.run(
                [sys.executable, TOOLS / "check_material.py", rid],
                env=env, capture_output=True, text=True, timeout=5,
            )
            assert result.returncode == expected, result.stdout + result.stderr
        events = run_queue(env, capacity=1)
        assert_lines_and_starts(root, events, ["good"])
        assert not (root / "lines" / "rejected").exists()
        rejections = [row for row in events if row.startswith("startq REJECT ")]
        if name == "mixed":
            assert len(rejections) == 1
            assert "REJECT rejected:" in rejections[0]
            assert "不通过" in rejections[0] and "typescript=900" in rejections[0]
        else:
            assert rejections == []


def test_startq_retries_incomplete_line(tmp_path):
    env = campaign(tmp_path, ["flaky", "good"])
    shim = tmp_path / "bin" / "fail-once"
    shim.write_text("""#!/bin/bash
set -eu
if [ "${1##*/}" = make_brief.py ] && [ "$2" = flaky ] && [ ! -e "$P/brief-failed" ]; then
  test "$(cat "$P/lines/flaky/REPO_ID")" = flaky
  test ! -e "$P/lines/flaky/STATE"
  touch "$P/brief-failed"
  echo "brief temporarily unavailable" >&2
  exit 3
fi
exec "$TEST_PY" "$@"
""")
    shim.chmod(0o755)
    env.update(LOOM_PY=str(shim), TEST_PY=sys.executable)
    events = run_queue(env, capacity=2)
    assert (tmp_path / "brief-failed").is_file()
    assert_lines_and_starts(tmp_path, events, ["good", "flaky"])
    retries = [row for row in events if row.startswith("startq RETRY flaky ")]
    assert len(retries) == 1 and "brief temporarily unavailable" in retries[0]
    assert events.index(retries[0]) < events.index("startq START good")
    assert not any(row.startswith("startq REJECT flaky:") for row in events)


def test_startq_fills_only_free_slots(tmp_path):
    env = campaign(tmp_path, ["existing", "first", "first", "second", "waiting"])
    subprocess.run(["bash", TOOLS / "new_line.sh", "existing"], env=env, check=True, timeout=5)
    events = run_queue(env, capacity=3)
    assert_lines_and_starts(tmp_path, events, ["first", "second"], existing=["existing"])
    assert not (tmp_path / "lines" / "waiting").exists()
