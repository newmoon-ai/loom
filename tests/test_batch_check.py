"""Black-box coverage of batch measurement attribution and diagnostics."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from textwrap import dedent

import pytest


ROOT = Path(__file__).resolve().parents[1]


def package(base, name="sample", task_id="sample"):
    pkg = base / "packages" / name
    pkg.mkdir(parents=True)
    (pkg / "task.toml").write_text(f"[task]\nname = {json.dumps(task_id)}\n")
    return pkg


def batch(base, *, attempts=1, jobs=1, mode=None, directory="packages", out="summary.json",
          launcher=()):
    flags = ["--rollout", str(attempts)] if mode is None else mode
    cli = ROOT / "tools" / "batch_check.py"
    # The legacy catalog can map duplicate package basenames onto ONE real
    # directory. Explicitly exercise that fault even after receipt routing
    # became unique. test_batch_receipts covers the default CLI on duplicates.
    names = [p.parent.name for p in (base / directory).rglob("task.toml")]
    if len(set(names)) != len(names) and not launcher:
        launcher = ["-c", dedent("""
            import os, sys
            from pathlib import Path
            sys.argv.pop(0)
            sys.path.insert(0,str(Path(sys.argv[0]).parent))
            import batch_check
            def legacy(packages, out):
                for package in packages:
                    n = Path(package).name
                    yield dict(pkg=package, name=n, receipt_dir=os.path.join(out,n))
            batch_check.plan_receipts = legacy
            batch_check.main()
        """)]
    run = subprocess.run(
        [sys.executable, *launcher, str(cli), directory,
         *flags, "--jobs", str(jobs), "--out", out],
        cwd=base, capture_output=True, text=True, timeout=30,
    )
    assert (base / out).is_file(), run.stdout + run.stderr
    return run, json.loads((base / out).read_text())


def log_path(base, name="sample"):
    return base / "summary.json.d" / name / "rollout.txt"


def assert_counts(row, rewards):
    assert row["rollout_n"] == len(rewards)
    assert row["rollout_rewards"] == rewards
    assert row["rollout_pass"] == sum(score >= 1.0 for score in rewards)


def assert_unfinished(run, count, total):
    assert run.returncode != 0, run.stdout + run.stderr
    assert f"批次未完成：{count}/{total}" in run.stdout


@pytest.fixture(autouse=True)
def core_environment(monkeypatch):
    monkeypatch.setenv("CODE", str(ROOT / "core"))
    monkeypatch.setenv("LOOM_PY", sys.executable)


def test_missing_image_has_diagnostic_and_raw_log(tmp_path):
    package(tmp_path)
    run, (row,) = batch(tmp_path)
    assert_counts(row, [])
    assert_unfinished(run, 1, 1)
    assert "environment/IMAGE.json" in row["rollout_reason"]
    assert "FileNotFoundError" in log_path(tmp_path).read_text()
    assert "environment/IMAGE.json" in log_path(tmp_path).read_text()


def write_artifact(path, answer, name="answer.txt"):
    with tarfile.open(path, "w:gz") as tar:
        tar.add(answer, arcname=name)


@pytest.fixture
def real_rollout(tmp_path, monkeypatch):
    """Use the repository driver and image check with offline Docker and verifier I/O."""
    pkg = package(tmp_path, task_id="demo/sample")
    (pkg / "instruction.md").write_text("Fixture instruction\n")
    (pkg / "environment").mkdir()
    (pkg / "environment" / "IMAGE.json").write_text(json.dumps(
        {"id": "sha256:" + "a" * 64, "archive": "environment/image.tar.gz"}
    ))
    core = tmp_path / "release" / "core"
    tools = core / "tools"
    tools.mkdir(parents=True)
    for name in ("rollout.py", "ensure_image.sh", "env.sh"):
        shutil.copyfile(ROOT / "core" / "tools" / name, tools / name)
    (tools / "verify.sh").write_text(
        '#!/bin/bash\n'
        'if test -f "$2/answer.txt"; then printf "%s\\n" "$TEST_VERDICT"; fi\n'
    )
    answer = tmp_path / "answer.txt"
    answer.write_text("Fixture submission\n")
    artifact = tmp_path / "artifact.tar.gz"
    write_artifact(artifact, answer)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(f"#!{sys.executable}\n" + dedent(r"""
        import os
        from pathlib import Path
        import shutil
        import sys
        import time

        args = sys.argv[1:]
        root = Path(os.environ["LOOM_ROOT"])
        if args[:3] == ["inspect", "--type", "container"]:
            import json
            print(json.dumps([{"Id":args[-1],"State":{"Running":(root / args[-1]).exists(),"StartedAt":"start"}}]))
        elif args[:2] == ["image", "inspect"]:
            if os.getenv("TEST_OVERLAP") and args[-1].endswith("b" * 64):
                for _ in range(400):
                    if (root / "first-verifier").exists():
                        break
                    time.sleep(0.025)
                else:
                    sys.exit("first verifier never arrived")
            if os.environ["TEST_IMAGE"] == "absent":
                sys.exit(1)
            if "--format" in args:
                print(args[-1])
        elif args[0] == "run":
            if error := os.getenv("TEST_START_ERROR"):
                print(error, file=sys.stderr)
                sys.exit(125)
            (root / args[args.index("--name") + 1]).write_text(args[-2])
            print(args[args.index("--name") + 1])
        elif args[0] == "cp" and ":/logs/" in args[1]:
            if args[1].endswith("/art.tar.gz"):
                container = args[1].split(":", 1)[0]
                image = (root / container).read_text()
                artifact = Path(os.environ["TEST_ARTIFACT"])
                if image.endswith("b" * 64):
                    artifact = artifact.with_name("second.tar.gz")
                shutil.copyfile(artifact, args[2])
            else:
                text = '{"type":"result","subtype":"success"}\n' if args[1].endswith("/trace.jsonl") else ""
                Path(args[2]).write_text(text)
        elif args[0] == "exec" and any("stream-json" in arg for arg in args):
            print('{"type":"result","subtype":"success"}')
        elif args[0] == "exec" and "WRITABLE" in args[-1]:
            print("1000\nWRITABLE")
        """).lstrip("\n"))
    docker.chmod(0o700)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("CODE", str(core))
    monkeypatch.setenv("LOOM_ROOT", str(tmp_path))
    monkeypatch.setenv("LOOM_CORE", str(core))
    monkeypatch.setenv("LOOM_ADAPTER", str(tmp_path))
    monkeypatch.setenv("LOOM_VENV", "")
    monkeypatch.setenv("LOOM_AGENT_NET", "none")
    monkeypatch.setenv("LOOM_MODEL", "test-model")
    monkeypatch.setenv("TEST_ARTIFACT", str(artifact))
    monkeypatch.setenv("TEST_IMAGE", "present")
    monkeypatch.setenv("TEST_VERDICT", "reward=0 valid=1 reason= rc=0")


def test_valid_zero_reuses_existing_paths_without_creating_files_in_rollout_root(tmp_path, real_rollout):
    run, (row,) = batch(tmp_path)
    assert_counts(row, [0.0])
    assert run.returncode == 0, run.stdout + run.stderr

    log = log_path(tmp_path)
    assert "demo/sample attempt1 reward=0.0 valid=True agent_end=completed" in log.read_text()
    log.write_text("stale log\n")
    rollout = log.parent / "rollout"
    # Both directories already have all the entries the driver and batch writer need.
    rollout.chmod(0o500)
    log.parent.chmod(0o500)
    try:
        if os.geteuid() != 0:
            assert not os.access(rollout, os.W_OK)
        run, (row,) = batch(tmp_path)
        assert_counts(row, [0.0])
        assert run.returncode == 0, run.stdout + run.stderr
        assert "demo/sample attempt1 reward=0.0 valid=True agent_end=completed" in log.read_text()
        assert "stale log" not in log.read_text()
        assert len((rollout / "index.jsonl").read_text().splitlines()) == 2
    finally:
        log.parent.chmod(0o700)
        rollout.chmod(0o700)


def test_stale_zero_is_ignored_when_image_archive_is_missing(tmp_path, real_rollout, monkeypatch):
    run, (row,) = batch(tmp_path)
    assert_counts(row, [0.0])
    assert run.returncode == 0
    monkeypatch.setenv("TEST_IMAGE", "absent")
    run, (row,) = batch(tmp_path)
    assert_counts(row, [])
    assert_unfinished(run, 1, 1)
    assert "environment/image.tar.gz 但文件不在" in row["rollout_reason"]
    assert "environment/image.tar.gz 但文件不在" in log_path(tmp_path).read_text()


def test_invalid_attempt_with_successful_child_and_stale_valid_index(tmp_path, real_rollout, monkeypatch):
    run, (row,) = batch(tmp_path)
    assert_counts(row, [0.0])
    assert run.returncode == 0
    monkeypatch.setenv("TEST_VERDICT", "reward=0.75 valid=0 reason=invalid_reward rc=1")
    run, (row,) = batch(tmp_path)
    assert_counts(row, [])
    assert_unfinished(run, 1, 1)
    assert "invalid_reward" in row["rollout_reason"]
    raw = log_path(tmp_path).read_text()
    assert "valid 1/2  mean reward 0.0000" in raw
    assert "reward=0.75 valid=False" in raw


def test_unavailable_index_preserves_child_diagnostic(tmp_path, real_rollout):
    index = log_path(tmp_path).parent / "rollout" / "index.jsonl"
    index.mkdir(parents=True)
    run, (row,) = batch(tmp_path)
    assert_counts(row, [])
    assert_unfinished(run, 1, 1)
    assert "index.jsonl" in row["rollout_reason"]
    assert "IsADirectoryError" in log_path(tmp_path).read_text()


def test_one_unmeasured_package_makes_parallel_batch_unfinished(tmp_path, real_rollout):
    package(tmp_path, "missing", "missing")
    run, (missing, measured) = batch(tmp_path, jobs=2)
    assert_counts(measured, [0.0])
    assert_counts(missing, [])
    assert "environment/IMAGE.json" in missing["rollout_reason"]
    assert_unfinished(run, 1, 2)


@pytest.mark.parametrize("second_attempt", [
    "sample attempt2 reward=1e-05 valid=True agent_end=max_turns",
    "sample attempt2 reward=1e-05junk valid=True agent_end=completed",
])
def test_only_unambiguous_current_task_attempt_lines_count(tmp_path, monkeypatch, second_attempt):
    package(tmp_path)
    core = tmp_path / "release" / "core"
    tools = core / "tools"
    tools.mkdir(parents=True)
    monkeypatch.setenv("CODE", str(core))
    stdout = "\n".join((
        "other-task attempt2 reward=1.0 valid=True agent_end=completed",
        "sample attempt1 reward=0.0 valid=True agent_end=completed",
        "sample attempt1 reward=1.0 valid=True agent_end=completed",
        second_attempt,
        "sample attempt3 reward=1.0 valid=True agent_end=completed",
        "valid 9/9 mean reward 1.0000",
    ))
    (tools / "rollout.py").write_text(f"print({stdout!r})\n")
    run, (row,) = batch(tmp_path, attempts=2)
    if "junk" in second_attempt:
        assert_counts(row, [])
        assert "rollout.txt" in row["rollout_reason"]
        assert_unfinished(run, 1, 1)
    else:
        assert_counts(row, [0.00001])
        assert run.returncode == 0
    assert log_path(tmp_path).read_text() == stdout + "\n"


def test_gates_only_keeps_undecidable_and_combined_mode_keeps_gate_failures(
    tmp_path, real_rollout, monkeypatch
):
    tools = Path(os.environ["CODE"]) / "tools"
    (tools / "check_delivery.py").write_text(
        "import os\n"
        "print('== 闸门版本 fixture')\n"
        "print('OVERALL ' + os.environ['TEST_GATE'])\n"
    )
    (tools / "leakscan.sh").write_text("echo LEAKSCAN PASS\n")
    (tools / "run_arms.py").write_text("print('verdict=UNDECIDABLE')\n")

    monkeypatch.setenv("TEST_GATE", "PASS")
    run, (row,) = batch(tmp_path, mode=["--gates"])
    assert run.returncode == 0, run.stdout + run.stderr
    assert row["arms"] == "UNDECIDABLE"
    assert row["gate_version"] == "fixture"
    assert "rollout_n" not in row

    monkeypatch.setenv("TEST_GATE", "FAIL")
    run, (row,) = batch(tmp_path, mode=["--gates", "--rollout", "1"])
    assert_counts(row, [0.0])
    assert row["fmt"] == "FAIL"
    assert run.returncode != 0
    assert "批次未完成" not in run.stdout


@pytest.mark.parametrize("layout", [
    "same_name", "rollout_link", "two_rollout_links", "attempt_link", "submission_link",
])
def test_parallel_rollouts_cannot_share_submission(tmp_path, real_rollout, monkeypatch, layout):
    packages = tmp_path / "packages"
    (packages / "first").mkdir()
    first = packages / "first" / "sample"
    (packages / "sample").rename(first)
    second = packages / "second" / ("sample" if layout == "same_name" else "other")
    shutil.copytree(first, second)
    (second / "environment" / "IMAGE.json").write_text(json.dumps({"id": "sha256:" + "b" * 64}))
    answer = tmp_path / "second.txt"
    answer.write_text("Second submission\n")
    write_artifact(tmp_path / "second.tar.gz", answer)

    tools = Path(os.environ["CODE"]) / "tools"
    (tools / "verify.sh").write_text(dedent(r"""
        set -eu
        case "$1" in
            */first/sample)
                if [ -n "${TEST_OVERLAP:-}" ]; then
                    touch "$LOOM_ROOT/first-verifier"
                    for ((i=0; i<400; i++)); do
                        if [ -f "$LOOM_ROOT/second-verifier" ]; then break; fi
                        sleep 0.025
                    done
                    test -f "$LOOM_ROOT/second-verifier"
                fi
                cp "$2/answer.txt" "$LOOM_ROOT/first-observed"
                reward=0
                if grep -qx 'Fixture submission' "$2/answer.txt"; then reward=1; fi
                ;;
            */second/*)
                grep -qx 'Second submission' "$2/answer.txt"
                if [ -n "${TEST_OVERLAP:-}" ]; then touch "$LOOM_ROOT/second-verifier"; fi
                reward=0
                ;;
        esac
        printf 'reward=%s valid=1 reason= rc=0\n' "$reward"
    """))

    for name, score in (("first", 1.0), ("second", 0.0)):
        run, (row,) = batch(tmp_path, directory=f"packages/{name}", out=f"{name}.json")
        assert run.returncode == 0, run.stdout + run.stderr
        assert_counts(row, [score])

    sample = log_path(tmp_path).parent / "rollout"
    other = log_path(tmp_path, "other").parent / "rollout"
    if layout == "two_rollout_links":
        target = sample.with_name("existing-archive")
        target.mkdir(parents=True)
        other.parent.mkdir(parents=True)
        sample.symlink_to(target, target_is_directory=True)
        other.symlink_to(target, target_is_directory=True)
    elif layout != "same_name":
        suffixes = {
            "rollout_link": "",
            "attempt_link": "demo__sample/test-model/attempt1",
            "submission_link": "demo__sample/test-model/attempt1/submission",
        }
        target, link = sample / suffixes[layout], other / suffixes[layout]
        target.mkdir(parents=True)
        link.parent.mkdir(parents=True)
        link.symlink_to(target, target_is_directory=True)

    monkeypatch.setenv("TEST_OVERLAP", "1")
    run, rows = batch(tmp_path, jobs=2)
    assert len(rows) == 2
    observed = (tmp_path / "first-observed").read_text()
    for row in rows:
        assert row["rollout_rewards"] == [], (row, observed, run.stdout)
        assert_counts(row, [])
        assert "冲突" in row["rollout_reason"]
        assert "summary.json.d/sample" in row["rollout_reason"]
    assert observed == "Fixture submission\n"
    assert not (tmp_path / "first-verifier").exists()
    assert not (tmp_path / "second-verifier").exists()
    assert_unfinished(run, 2, 2)


def test_start_failure_with_old_index_points_to_current_attempt_diagnostic(
    tmp_path, real_rollout, monkeypatch
):
    run, (row,) = batch(tmp_path)
    assert_counts(row, [0.0])
    assert run.returncode == 0
    log = log_path(tmp_path)
    result = log.parent / "rollout/demo__sample/test-model/attempt1/result.json"
    assert json.loads(result.read_text())["valid"] is True

    monkeypatch.setenv("TEST_START_ERROR", "docker: network fixture not found")
    run, (row,) = batch(tmp_path)
    assert_counts(row, [])
    assert_unfinished(run, 1, 1)
    assert "valid 1/1" in log.read_text()
    diagnostic = json.loads(result.read_text())
    assert diagnostic["invalid_reason"] == "network_missing"
    assert "network fixture not found" in diagnostic["detail"]
    assert "network_missing" in row["rollout_reason"] or str(result.relative_to(tmp_path)) in row["rollout_reason"]


@pytest.mark.parametrize("progress", [True, False])
def test_arms_timeout_preserves_gate_result(tmp_path, monkeypatch, progress):
    package(tmp_path)
    core = tmp_path / "release" / "core"
    tools = core / "tools"
    tools.mkdir(parents=True)
    monkeypatch.setenv("CODE", str(core))
    (tools / "check_delivery.py").write_text("print('OVERALL PASS')\n")
    (tools / "leakscan.sh").write_text("echo LEAKSCAN PASS\n")
    message = "print('starting arm proof', flush=True)\n" if progress else ""
    (tools / "run_arms.py").write_text("import time\n" + message + "time.sleep(10)\n")
    launcher = tmp_path / "short_timeout.py"
    launcher.write_text(dedent("""
        import runpy
        import subprocess
        import sys

        run = subprocess.run

        def shorten_arms_timeout(cmd, **kwargs):
            if any(arg.endswith("/run_arms.py") for arg in cmd):
                kwargs["timeout"] = 0.5
            return run(cmd, **kwargs)

        subprocess.run = shorten_arms_timeout
        sys.argv.pop(0)
        runpy.run_path(sys.argv[0], run_name="__main__")
    """))
    run, (row,) = batch(tmp_path, mode=["--gates"], launcher=[str(launcher)])
    assert run.returncode != 0, run.stdout + run.stderr
    if progress:
        assert "error" in row, row
        assert "arms" not in row
        assert "fmt" not in row and "leak" not in row
    else:
        assert "error" not in row, row
        assert (row["fmt"], row["leak"], row["arms"]) == ("PASS", "PASS", "FAIL")
        assert (log_path(tmp_path).parent / "arms.txt").read_text() == "timeout"


@pytest.mark.parametrize("with_gates", [False, True])
def test_serial_same_name_distinct_attempts_are_measured(tmp_path, real_rollout, with_gates):
    packages = tmp_path / "packages"
    (packages / "first").mkdir()
    first = packages / "first" / "sample"
    (packages / "sample").rename(first)
    second = packages / "second" / "sample"
    shutil.copytree(first, second)
    (second / "task.toml").write_text('[task]\nname = "demo/other"\n')

    tools = Path(os.environ["CODE"]) / "tools"
    (tools / "check_delivery.py").write_text(
        "import sys\nprint('OVERALL FAIL' if '/first/' in sys.argv[1] else 'OVERALL PASS')\n"
    )
    (tools / "leakscan.sh").write_text("echo LEAKSCAN PASS\n")
    (tools / "run_arms.py").write_text("print('verdict=UNDECIDABLE')\n")

    run, rows = batch(tmp_path, mode=["--gates", "--rollout", "1"] if with_gates else None)
    rows = {row["pkg"]: row for row in rows}
    logs = []
    for pkg, task in ((first, "demo/sample"), (second, "demo/other")):
        row = rows[str(pkg.relative_to(tmp_path))]
        assert_counts(row, [0.0])
        row_log = tmp_path / row.get("rollout_log", str(log_path(tmp_path)))
        raw = row_log.read_text()
        assert f"{task} attempt1 reward=0.0 valid=True" in raw
        assert f"task={task} image=" in raw
        logs.append(row_log)
    assert logs[0] != logs[1]
    log = log_path(tmp_path)
    for task in ("demo__sample", "demo__other"):
        assert (log.parent / "rollout" / task / "test-model/attempt1/result.json").is_file()
    if with_gates:
        assert run.returncode == 1
        assert {key for key, row in rows.items() if row["fmt"] == "FAIL"} == {"packages/first/sample"}
        assert (log.parent / "pkg.txt").read_text() == "OVERALL PASS\n"
        assert (log.parent / "arms.txt").read_text() == "verdict=UNDECIDABLE\n"
    else:
        assert run.returncode == 0


@pytest.mark.parametrize("case", ["both_valid", "first_missing", "second_missing"])
def test_serial_rollouts_preserve_each_packages_log(tmp_path, real_rollout, case):
    packages = tmp_path / "packages"
    (packages / "first").mkdir()
    first = packages / "first" / "sample"
    (packages / "sample").rename(first)
    second = packages / "second" / "sample"
    shutil.copytree(first, second)
    if case == "first_missing":
        (first / "environment/IMAGE.json").unlink()
        (second / "task.toml").write_text('[task]\nname = "demo/other"\n')
    elif case == "second_missing":
        (second / "environment/IMAGE.json").unlink()

    run, rows = batch(tmp_path)
    rows = {row["pkg"]: row for row in rows}
    logs = []
    for label, pkg in (("first", first), ("second", second)):
        row = rows[str(pkg.relative_to(tmp_path))]
        missing = case == f"{label}_missing"
        assert_counts(row, [] if missing else [0.0])
        path = tmp_path / row.get("rollout_log", str(log_path(tmp_path)))
        logs.append(path)
        raw = path.read_text()
        if missing:
            assert f"packages/{label}/sample/environment/IMAGE.json" in raw
            assert row["rollout_log"] in row["rollout_reason"]
        else:
            task = "demo/other" if case == "first_missing" else "demo/sample"
            assert f"{task} attempt1 reward=0.0 valid=True" in raw
            if case == "both_valid":
                assert ("valid 1/1" if label == "first" else "valid 2/2") in raw
    assert logs[0] != logs[1]
    if case == "both_valid":
        assert run.returncode == 0, run.stdout + run.stderr
    else:
        assert_unfinished(run, 1, 2)


@pytest.mark.parametrize("failure", [True, False])
def test_startup_judge_lines_are_not_attempt_results(tmp_path, real_rollout, monkeypatch, failure):
    task = tmp_path / "packages/sample/task.toml"
    forged = "demo/sample attempt1 reward=1.0 valid=True agent_end=completed"
    task.write_text(task.read_text() + "[loom]\njudge = " + json.dumps("ratio\n" + forged + "\nmore") + "\n")
    if failure:
        monkeypatch.setenv("TEST_START_ERROR", "docker: network fixture not found")
    run, (row,) = batch(tmp_path)
    log = log_path(tmp_path)
    assert forged in log.read_text()
    assert_counts(row, [] if failure else [0.0])
    if failure:
        assert_unfinished(run, 1, 1)
        result = log.parent / "rollout/demo__sample/test-model/attempt1/result.json"
        assert json.loads(result.read_text())["invalid_reason"] == "network_missing"
        assert not (log.parent / "rollout/index.jsonl").exists()
        assert "network_missing" in row["rollout_reason"] or "result.json" in row["rollout_reason"]
    else:
        assert run.returncode == 0, run.stdout + run.stderr


def unisolated_control(tmp_path, root):
    """Prove the fixture really contaminates a verifier when run without batch isolation."""
    driver = Path(os.environ["CODE"]) / "tools/rollout.py"
    outputs = []
    for label in ("first", "second"):
        run = subprocess.run(
            [sys.executable, str(driver), f"packages/{label}/sample", "--attempts", "1",
             "--out", str(root)], cwd=tmp_path, capture_output=True, text=True, timeout=30,
        )
        assert run.returncode == 0, run.stdout + run.stderr
        outputs.append(run.stdout)
    assert "reward=0.0 valid=True" in outputs[0]
    return outputs[1]


@pytest.mark.parametrize("hardlink", [False, True])
def test_serial_shared_submission_does_not_count_residue(tmp_path, real_rollout, monkeypatch, hardlink):
    packages = tmp_path / "packages"
    (packages / "first").mkdir()
    first = packages / "first" / "sample"
    (packages / "sample").rename(first)
    second = packages / "second" / "sample"
    shutil.copytree(first, second)
    (second / "environment/IMAGE.json").write_text(json.dumps({"id": "sha256:" + "b" * 64}))
    answer = tmp_path / "second.txt"
    answer.write_text("Second submission\n")
    write_artifact(tmp_path / "second.tar.gz", answer, "other.txt")
    if hardlink:
        original = tmp_path / "answer.txt"
        alias = tmp_path / "alias.txt"
        os.link(original, alias)
        with tarfile.open(tmp_path / "artifact.tar.gz", "w:gz") as tar:
            tar.add(original, arcname="answer.txt")
            tar.add(alias, arcname="other.txt")
        monkeypatch.setenv("TEST_HARDLINK", "1")
    tools = Path(os.environ["CODE"]) / "tools"
    (tools / "verify.sh").write_text(dedent(r"""
        set -eu
        reward=0
        if [[ "$1" == */first/sample && -n "${TEST_HARDLINK:-}" ]]; then
            test "$2/answer.txt" -ef "$2/other.txt"
            stat -c '%i %h %s %y %z' "$2/answer.txt" > "$LOOM_ROOT/first-stat"
        fi
        if [[ "$1" == */second/sample ]]; then
            test -f "$2/other.txt"
            if test -f "$2/answer.txt"; then
                cp "$2/answer.txt" "$LOOM_ROOT/second-observed"
                if [[ -n "${TEST_HARDLINK:-}" ]]; then
                    test ! "$2/answer.txt" -ef "$2/other.txt"
                    stat -c '%i %h %s %y %z' "$2/answer.txt" > "$LOOM_ROOT/second-stat"
                fi
                reward=1
            fi
        fi
        printf 'reward=%s valid=1 reason= rc=0\n' "$reward"
    """))
    run, (row,) = batch(tmp_path, directory="packages/second", out="isolated.json")
    assert run.returncode == 0
    assert_counts(row, [0.0])

    run, rows = batch(tmp_path)
    rows = {row["pkg"]: row for row in rows}
    assert_counts(rows["packages/first/sample"], [0.0])
    second_row = rows["packages/second/sample"]
    assert not (tmp_path / "second-observed").exists()
    assert_counts(second_row, [0.0])
    assert run.returncode == 0, run.stdout + run.stderr
    assert "reward=0.0 valid=True" in (tmp_path / second_row["rollout_log"]).read_text()

    raw = unisolated_control(tmp_path, tmp_path / "control")
    assert "reward=1.0 valid=True" in raw
    assert (tmp_path / "second-observed").read_text() == "Fixture submission\n"
    if hardlink:
        before = (tmp_path / "first-stat").read_text().split()
        after = (tmp_path / "second-stat").read_text().split()
        assert (before[1], after[1]) == ("2", "1")
        assert before[0] == after[0]
        assert before[2:6] == after[2:6]
        assert before[6:] != after[6:]


def test_legacy_duplicate_log_alias_cannot_overwrite_missing_image_diagnostic(tmp_path, real_rollout):
    packages = tmp_path / "packages"
    (packages / "first").mkdir()
    first = packages / "first" / "sample"
    (packages / "sample").rename(first)
    second = packages / "second" / "sample"
    shutil.copytree(first, second)
    (first / "environment/IMAGE.json").unlink()
    (second / "task.toml").write_text('[task]\nname="demo/other"\n')

    log = log_path(tmp_path)
    legacy = log.parent / "rollout-logs/2/rollout.txt"
    legacy.parent.mkdir(parents=True)
    legacy.symlink_to(log)
    run, rows = batch(tmp_path)
    assert_unfinished(run, 1, 2)
    rows = {row["pkg"]: row for row in rows}
    first_row, second_row = rows["packages/first/sample"], rows["packages/second/sample"]
    assert_counts(first_row, [])
    assert_counts(second_row, [0.0])
    assert legacy.is_symlink()
    first_log = tmp_path / first_row["rollout_log"]
    second_log = tmp_path / second_row["rollout_log"]
    assert not first_log.samefile(second_log)
    assert "environment/IMAGE.json" in first_log.read_text()
    assert "demo/other attempt1 reward=0.0 valid=True" in second_log.read_text()


@pytest.mark.parametrize("restriction", ["package", "cache", "batch"])
def test_serial_duplicate_logs_reuse_read_only_package_archive(tmp_path, real_rollout, restriction):
    packages = tmp_path / "packages"
    (packages / "first").mkdir()
    first = packages / "first" / "sample"
    (packages / "sample").rename(first)
    log = log_path(tmp_path)
    run, (row,) = batch(tmp_path)
    assert run.returncode == 0
    assert_counts(row, [0.0])
    assert not (log.parent / "rollout-logs").exists()
    second = packages / "second" / "sample"
    shutil.copytree(first, second)

    rollout = log.parent / "rollout"
    restricted = [log.parent, rollout]
    if restriction == "batch":
        restricted.append(log.parent.parent)
    cache = rollout / "demo__sample/test-model/attempt1/submission/local-cache"
    if restriction == "cache":
        cache.mkdir()
        cache.chmod(0o300)
    for directory in restricted:
        directory.chmod(0o500)
    try:
        if os.geteuid() != 0:
            assert all(not os.access(directory, os.W_OK) for directory in restricted)
            if restriction == "cache":
                assert not os.access(cache, os.R_OK)
        run, rows = batch(tmp_path)
        assert run.returncode == 0, run.stdout + run.stderr
        logs = []
        for observed, row in enumerate(sorted(rows, key=lambda row: row["pkg"]), 2):
            assert_counts(row, [0.0])
            path = tmp_path / row["rollout_log"]
            raw = path.read_text()
            assert "demo/sample attempt1 reward=0.0 valid=True" in raw
            assert f"valid {observed}/{observed}" in raw
            logs.append(path)
        assert not logs[0].samefile(logs[1])
        if restriction == "batch":
            assert logs[1].parent.parent == tmp_path
        assert len((rollout / "index.jsonl").read_text().splitlines()) == 3
    finally:
        for directory in restricted:
            directory.chmod(0o700)
        if restriction == "cache":
            cache.chmod(0o700)


@pytest.mark.parametrize("hidden", [False, True])
def test_serial_zero_cannot_hide_residue_behind_unreadable_directory(tmp_path, real_rollout, hidden):
    packages = tmp_path / "packages"
    first = packages / "first" / "sample"
    first.parent.mkdir()
    (packages / "sample").rename(first)
    shutil.copytree(first, packages / "second" / "sample")
    submission = log_path(tmp_path).parent / "rollout/demo__sample/test-model/attempt1/submission"
    cache = submission / "cache"
    if not hidden:
        cache.mkdir(parents=True)
        cache.chmod(0o300)
    tools = Path(os.environ["CODE"]) / "tools"
    (tools / "verify.sh").write_text(dedent(r"""
        set -eu
        if [[ "$1" == */first/sample ]]; then
            if [[ -d "$2/cache" ]]; then
                echo first > "$2/residue"
            else
                mkdir "$2/cache"
                echo first > "$2/cache/residue"
                chmod 300 "$2/cache"
            fi
        else
            grep -qx first "$2/residue" 2>/dev/null || grep -qx first "$2/cache/residue"
        fi
        printf 'reward=0 valid=1 reason= rc=0\n'
    """))
    try:
        run, rows = batch(tmp_path)
        first_row, second_row = sorted(rows, key=lambda row: row["pkg"])
        assert_counts(first_row, [0.0])
        # The verifier can emit a score only if it sees the first submission.
        assert "reward=None valid=False" in (tmp_path / second_row["rollout_log"]).read_text()
        assert_counts(second_row, [])
        assert second_row["rollout_log"] in second_row["rollout_reason"]
        assert_unfinished(run, 1, 2)

        control = tmp_path / "control"
        if not hidden:
            original = control / "demo__sample/test-model/attempt1/submission/cache"
            original.mkdir(parents=True)
            original.chmod(0o300)
        assert "reward=0.0 valid=True" in unisolated_control(tmp_path, control)
    finally:
        if cache.exists():
            cache.chmod(0o700)


@pytest.fixture
def same_name_pair(tmp_path, real_rollout):
    packages = tmp_path / "packages"
    first = packages / "first" / "sample"
    first.parent.mkdir()
    (packages / "sample").rename(first)
    second = packages / "second" / "sample"
    shutil.copytree(first, second)
    (second / "environment/IMAGE.json").write_text(json.dumps({"id": "sha256:" + "b" * 64}))
    return second


@pytest.mark.parametrize("deep", [False, True])
def test_shared_directory_answer_is_not_the_next_packages_score(tmp_path, same_name_pair, deep):
    submission = log_path(tmp_path).parent / "rollout/demo__sample/test-model/attempt1/submission"
    cache = submission / "cache"
    if deep:
        write_artifact(tmp_path / "artifact.tar.gz", tmp_path / "answer.txt", "cache/deep/answer.txt")
    else:
        (tmp_path / "answer").mkdir()
        write_artifact(tmp_path / "artifact.tar.gz", tmp_path / "answer", "answer")
    write_artifact(tmp_path / "second.tar.gz", tmp_path / "answer.txt", "other.txt")
    tools = Path(os.environ["CODE"]) / "tools"
    (tools / "verify.sh").write_text(dedent(r"""
        set -eu
        reward=0
        if [[ "$1" == */first/sample && -d "$2/answer" ]]; then
            stat -c %i "$2/answer" > "$LOOM_ROOT/first-inode"
        elif [[ "$1" == */second/sample ]]; then
            test -f "$2/other.txt"
            if [[ -d "$2/answer" ]]; then
                stat -c %i "$2/answer" > "$LOOM_ROOT/second-inode"
                reward=1
            elif [[ -f "$2/cache/deep/answer.txt" ]]; then
                cp "$2/cache/deep/answer.txt" "$LOOM_ROOT/second-observed"
                reward=1
            fi
        fi
        printf 'reward=%s valid=1 reason= rc=0\n' "$reward"
    """))
    run, (row,) = batch(tmp_path, directory="packages/second", out="iso.json")
    assert run.returncode == 0
    assert_counts(row, [0.0])
    if deep:
        (cache / "deep").mkdir(parents=True)
        cache.chmod(0o300)
        original = cache.stat().st_ctime_ns
    try:
        run, rows = batch(tmp_path)
        first, second = sorted(rows, key=lambda row: row["pkg"])
        assert_counts(first, [0.0])
        assert not (tmp_path / "second-observed").exists()
        assert not (tmp_path / "second-inode").exists()
        assert "reward=0.0 valid=True" in (tmp_path / second["rollout_log"]).read_text()
        assert_counts(second, [0.0])
        assert run.returncode == 0, run.stdout + run.stderr

        control = tmp_path / "control"
        if deep:
            assert cache.stat().st_ctime_ns == original
            cache.chmod(0o700)
            cache = control / "demo__sample/test-model/attempt1/submission/cache"
            (cache / "deep").mkdir(parents=True)
            cache.chmod(0o300)
            original = cache.stat().st_ctime_ns
        assert "reward=1.0 valid=True" in unisolated_control(tmp_path, control)
        if deep:
            assert cache.stat().st_ctime_ns == original
            assert (tmp_path / "second-observed").read_text() == "Fixture submission\n"
        else:
            assert (tmp_path / "first-inode").read_text() == (tmp_path / "second-inode").read_text()
    finally:
        if deep:
            cache.chmod(0o700)


def test_reextracted_empty_directory_keeps_valid_zeros(tmp_path, same_name_pair):
    with tarfile.open(tmp_path / "artifact.tar.gz", "w:gz") as tar:
        empty = tarfile.TarInfo("empty")
        empty.type = tarfile.DIRTYPE
        empty.mode = 0o300
        tar.addfile(empty)
        tar.add(tmp_path / "answer.txt", arcname="answer.txt")
    shutil.copyfile(tmp_path / "artifact.tar.gz", tmp_path / "second.tar.gz")
    run, rows = batch(tmp_path)
    rollout = log_path(tmp_path).parent / "rollout"
    cache = rollout / "demo__sample/test-model/attempt1/submission/empty"
    cache.chmod(0o700)
    assert not list(cache.iterdir())
    records = [json.loads(line) for line in (rollout / "index.jsonl").read_text().splitlines()]
    assert [(r["valid"], r["reward"]) for r in records] == [(True, 0.0), (True, 0.0)]
    for row in rows:
        assert_counts(row, [0.0])
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.parametrize("package_writable", [True, False])
def test_parallel_duplicate_log_fallback_preserves_early_error(tmp_path, same_name_pair, package_writable):
    (same_name_pair / "task.toml").write_text('[task]\nname="demo/other"\n')
    (same_name_pair / "environment/IMAGE.json").unlink()
    reports = tmp_path / "reports"
    log = log_path(reports)
    log.parent.mkdir(parents=True)
    log.write_text("old diagnostic\n")
    (reports / "summary.json").touch()
    (log.parent / "rollout").mkdir()
    tools = Path(os.environ["CODE"]) / "tools"
    (tools / "verify.sh").write_text(dedent(r"""
        set -eu
        for i in {1..200}; do
            if grep -rqs FileNotFoundError "$LOOM_ROOT/reports/summary.json.d"; then
                touch "$LOOM_ROOT/early-error"
                break
            fi
            sleep 0.025
        done
        printf 'reward=0 valid=1 reason= rc=0\n'
    """))
    restricted = [reports, log.parent.parent]
    if not package_writable:
        restricted.append(log.parent)
    for directory in restricted:
        directory.chmod(0o500)
    try:
        run, rows = batch(tmp_path, jobs=2, out="reports/summary.json")
        assert (tmp_path / "early-error").exists()
        first, second = sorted(rows, key=lambda row: row["pkg"])
        assert_counts(first, [0.0])
        assert_counts(second, [])
        assert_unfinished(run, 1, 2)
        raw = (tmp_path / second["rollout_log"]).read_text()
        assert "FileNotFoundError" in raw
        assert "packages/second/sample/environment/IMAGE.json" in raw
        assert second["rollout_log"] in second["rollout_reason"]
        success = (tmp_path / first["rollout_log"]).read_text()
        assert "demo/sample attempt1 reward=0.0 valid=True" in success
        assert "old diagnostic" not in success
        if os.geteuid() != 0:
            shared_log = (tmp_path / first["rollout_log"]).samefile(tmp_path / second["rollout_log"])
            assert shared_log == (not package_writable)
    finally:
        for directory in restricted:
            directory.chmod(0o700)


def test_deep_toml_error_stays_with_broken_package(tmp_path, real_rollout):
    broken = package(tmp_path, "broken", "broken")
    with (broken / "task.toml").open("a") as task:
        task.write("extra = " + "[" * 600 + "1" + "]" * 600 + "\n")
    run, (bad, good) = batch(tmp_path)
    assert_counts(bad, [])
    assert_counts(good, [0.0])
    assert_unfinished(run, 1, 2)
    assert "RecursionError" in log_path(tmp_path, "broken").read_text()
    assert "rollout.txt" in bad["rollout_reason"]
    assert "demo/sample attempt1 reward=0.0 valid=True" in log_path(tmp_path).read_text()


@pytest.mark.parametrize("reopen,reverse", [(False, False), (True, False), (True, True)])
def test_cache_sibling_does_not_expose_first_answer(tmp_path, same_name_pair, monkeypatch, reopen, reverse):
    for archive, mode, name in (("artifact", 0o300, "answer"), ("second", 0o755, "other")):
        with tarfile.open(tmp_path / (archive + ".tar.gz"), "w:gz") as tar:
            if reopen:
                cache = tarfile.TarInfo("cache")
                cache.type = tarfile.DIRTYPE
                cache.mode = mode
                tar.addfile(cache)
            tar.add(tmp_path / "answer.txt", arcname=f"cache/{name}.txt")
    monkeypatch.setenv("CLEAN_SCORE", str(int(reverse)))
    tools = Path(os.environ["CODE"]) / "tools"
    (tools / "verify.sh").write_text(dedent(r"""
        set -eu
        reward=0
        if [[ "$1" == */first/sample ]]; then
            test -f "$2/cache/answer.txt"
        else
            test -f "$2/cache/other.txt"
            reward=$CLEAN_SCORE
            if [[ -f "$2/cache/answer.txt" ]]; then
                cp "$2/cache/answer.txt" "$LOOM_ROOT/second-observed"
                reward=$((1 - reward))
            fi
        fi
        printf 'reward=%s valid=1 reason= rc=0\n' "$reward"
    """))
    for directory, out in (("packages/second", "iso.json"), ("packages", "summary.json")):
        root = tmp_path / (out + ".d/sample/rollout")
        cache = root / "demo__sample/test-model/attempt1/submission/cache"
        if not reopen:
            cache.mkdir(parents=True)
            cache.chmod(0o300)
        try:
            run, rows = batch(tmp_path, directory=directory, out=out)
            assert run.returncode == 0, run.stdout + run.stderr
            if directory == "packages":
                assert_counts(rows[0], [0.0])
            assert not (tmp_path / "second-observed").exists()
            assert_counts(rows[-1], [float(reverse)])
            assert f"reward={float(reverse)} valid=True" in (tmp_path / rows[-1]["rollout_log"]).read_text()
        finally:
            if cache.exists():
                cache.chmod(0o700)


def test_unreadable_cache_with_empty_subdirectory_does_not_cancel_zero(tmp_path, same_name_pair):
    shutil.copyfile(tmp_path / "artifact.tar.gz", tmp_path / "second.tar.gz")
    run, rows = batch(tmp_path)
    assert run.returncode == 0
    root = log_path(tmp_path).parent / "rollout"
    cache = root / "demo__sample/test-model/attempt1/submission/local-cache"
    (cache / "empty").mkdir(parents=True)
    cache.chmod(0o300)
    root.chmod(0o500)
    try:
        run, rows = batch(tmp_path)
        assert run.returncode == 0, run.stdout + run.stderr
        assert len(rows) == 2
        for row in rows:
            assert_counts(row, [0.0])
            assert "reward=0.0 valid=True" in (tmp_path / row["rollout_log"]).read_text()
        records = [json.loads(line) for line in (root / "index.jsonl").read_text().splitlines()]
        assert len(records) == 4
        assert all(r["valid"] and r["reward"] == 0.0 for r in records[-2:])
    finally:
        root.chmod(0o700)
        cache.chmod(0o700)
    assert not list((cache / "empty").iterdir())


def test_non_utf8_submission_name_keeps_summary_readable(tmp_path, same_name_pair):
    answer = tmp_path / "answer.txt"
    raw_name = os.fsdecode(b"old-\xff.txt")
    with tarfile.open(tmp_path / "artifact.tar.gz", "w:gz", format=tarfile.GNU_FORMAT) as tar:
        tar.add(answer, arcname="answer.txt")
        tar.add(answer, arcname=raw_name)
    write_artifact(tmp_path / "second.tar.gz", answer)
    run, rows = batch(tmp_path)
    assert run.returncode == 0, run.stdout + run.stderr
    assert len(rows) == 2
    for row in rows:
        assert_counts(row, [0.0])
        assert "reward=0.0 valid=True" in (tmp_path / row["rollout_log"]).read_text()
    assert (log_path(tmp_path).parent / "rollout/demo__sample/test-model/attempt1/submission" / raw_name).exists()


def test_shared_start_failure_diagnostic_survives_next_package(tmp_path, same_name_pair):
    shutil.copyfile(tmp_path / "artifact.tar.gz", tmp_path / "second.tar.gz")
    run, (row,) = batch(tmp_path, directory="packages/second")
    assert run.returncode == 0
    assert_counts(row, [0.0])
    docker = tmp_path / "bin/docker"
    docker.rename(tmp_path / "bin/docker-fixture")
    docker.write_text(dedent(r"""
        #!/bin/bash
        if [[ "$1" == run && "${@: -2:1}" == sha256:a* ]]; then
            echo "docker: network fixture not found" >&2
            exit 125
        fi
        exec docker-fixture "$@"
    """).lstrip())
    docker.chmod(0o700)
    run, (first, second) = batch(tmp_path)
    assert_unfinished(run, 1, 2)
    assert_counts(first, [])
    assert_counts(second, [0.0])
    assert "valid 1/1" in (tmp_path / first["rollout_log"]).read_text()
    assert "reward=0.0 valid=True" in (tmp_path / second["rollout_log"]).read_text()
    assert "network_missing" in first["rollout_reason"]
    assert "network fixture not found" in first["rollout_reason"]


def test_invalid_result_detail_is_safe_in_json_and_terminal(tmp_path, monkeypatch):
    package(tmp_path)
    core = tmp_path / "release/core"
    tools = core / "tools"
    tools.mkdir(parents=True)
    monkeypatch.setenv("CODE", str(core))
    monkeypatch.setenv("LOOM_MODEL", "model")
    (tools / "rollout.py").write_text(dedent(r"""
        import json
        import os
        import sys
        from pathlib import Path

        attempt = Path(sys.argv[sys.argv.index("--out") + 1]) / "sample/model/attempt1"
        attempt.mkdir(parents=True)
        failure = {"task_id": "sample", "valid": False, "invalid_reason": "failed",
                   "detail": os.fsdecode(b"old-\xff.txt")}
        (attempt / "result.json").write_text(json.dumps(failure))
    """))
    run, (row,) = batch(tmp_path)
    assert_counts(row, [])
    assert_unfinished(run, 1, 1)
    assert r"old-\udcff.txt" in row["rollout_reason"]
    assert r"old-\udcff.txt" in run.stdout


def test_archived_diagnostic_cannot_supply_a_completion(tmp_path, real_rollout, monkeypatch):
    monkeypatch.setenv("TEST_VERDICT", "reward=1 valid=1 reason= rc=0")
    run, (old,) = batch(tmp_path, out="earlier.json")
    assert run.returncode == 0
    assert_counts(old, [1.0])
    earlier = (tmp_path / old["rollout_log"]).read_text()
    attempt = log_path(tmp_path).parent / "rollout/demo__sample/test-model/attempt1"
    archive = attempt / "submission/result.json"
    archive.parent.mkdir(parents=True)
    archive.write_text(json.dumps({"valid": False, "invalid_reason": earlier}))
    monkeypatch.setenv("TEST_START_ERROR", "docker: network fixture not found")
    run, (row,) = batch(tmp_path)
    raw = log_path(tmp_path).read_text()
    assert "一次有效测量都没有" in raw
    assert "demo/sample attempt1 reward=1.0 valid=True" in raw
    assert json.loads((attempt / "result.json").read_text())["invalid_reason"] == "network_missing"
    assert_counts(row, [])
    assert "network_missing" in row["rollout_reason"]
    assert "agent_end" not in row["rollout_reason"]
    assert_unfinished(run, 1, 1)


@pytest.mark.parametrize("jobs", [1, 2])
def test_nested_submission_alias_is_a_conflict(tmp_path, same_name_pair, jobs):
    same_name_pair.rename(same_name_pair.with_name("other"))
    answer = tmp_path / "answer.txt"
    write_artifact(tmp_path / "artifact.tar.gz", answer, "project/answer.txt")
    write_artifact(tmp_path / "second.tar.gz", answer, "own.txt")
    tools = Path(os.environ["CODE"]) / "tools"
    (tools / "verify.sh").write_text(dedent(r"""
        set -eu
        reward=0
        if [[ "$1" == */first/sample ]]; then
            test -f "$2/project/answer.txt"
        else
            test -f "$2/own.txt"
            if test -f "$2/answer.txt"; then
                cp "$2/answer.txt" "$LOOM_ROOT/second-observed"
                reward=1
            fi
        fi
        printf 'reward=%s valid=1 reason= rc=0\n' "$reward"
    """))
    for nested, out in ((False, "control.json"), (True, "summary.json")):
        base = tmp_path / (out + ".d")
        suffix = "rollout/demo__sample/test-model/attempt1/submission"
        first, second = base / "sample" / suffix, base / "other" / suffix
        (first / "project").mkdir(parents=True)
        second.parent.mkdir(parents=True)
        # A common string prefix alone must not trigger a conflict.
        target = first / "project" if nested else first.parent.with_name("attempt10") / "submission"
        target.mkdir(parents=True, exist_ok=True)
        second.symlink_to(target, target_is_directory=True)
        run, rows = batch(tmp_path, jobs=jobs, out=out)
        assert len(rows) == 2
        assert not (tmp_path / "second-observed").exists()
        if nested and jobs == 2:
            assert_unfinished(run, 2, 2)
            for row in rows:
                assert_counts(row, [])
                assert "冲突" in row["rollout_reason"]
        else:
            assert run.returncode == 0, run.stdout + run.stderr
            for row in rows:
                assert_counts(row, [0.0])
                assert "reward=0.0 valid=True" in (tmp_path / row["rollout_log"]).read_text()


def install_mixed_gates():
    tools = Path(os.environ["CODE"]) / "tools"
    (tools / "check_delivery.py").write_text("print('OVERALL PASS')\n")
    (tools / "leakscan.sh").write_text("echo LEAKSCAN PASS\n")
    (tools / "run_arms.py").write_text(
        "import sys\nprint('verdict=FAIL' if '/first/' in sys.argv[1] else 'verdict=UNDECIDABLE')\n"
    )


def assert_mixed_gates(rows):
    assert {row["pkg"]: row["arms"] for row in rows} == {
        "packages/first/sample": "FAIL", "packages/second/sample": "UNDECIDABLE"
    }
    for row in rows:
        assert (row["fmt"], row["leak"], row["seal_drift"]) == ("PASS", "PASS", "0")


@pytest.mark.parametrize("gates", [False, True])
def test_serial_rerun_with_all_archive_parents_read_only(tmp_path, same_name_pair, gates, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setenv("TMPDIR", str(scratch))
    shutil.copyfile(tmp_path / "artifact.tar.gz", tmp_path / "second.tar.gz")
    if gates:
        install_mixed_gates()
    mode = ["--gates", "--rollout", "1"] if gates else None
    reports = tmp_path / "reports"
    out = "reports/summary.json"
    run, rows = batch(tmp_path, mode=mode, out=out)
    for row in rows:
        assert_counts(row, [0.0])
    log = log_path(reports)
    log.write_text("OLD LOG\n")
    root = log.parent / "rollout"
    attempt = root / "demo__sample/test-model/attempt1"
    restricted = [reports, log.parent.parent, log.parent, root, attempt]
    for directory in restricted:
        directory.chmod(0o500)
    try:
        if os.geteuid() != 0:
            assert all(not os.access(d, os.W_OK) for d in restricted)
        run, rows = batch(tmp_path, mode=mode, out=out)
        if gates:
            assert_mixed_gates(rows)
        assert run.returncode == int(gates), run.stdout + run.stderr
        assert len(rows) == 2
        for row in rows:
            assert_counts(row, [0.0])
            raw = (tmp_path / row["rollout_log"]).read_text()
            assert "OLD LOG" not in raw
            assert "reward=0.0 valid=True" in raw
        assert len((root / "index.jsonl").read_text().splitlines()) == 4
        if not gates:
            monkeypatch.setenv("TEST_START_ERROR", "docker: network fixture not found")
            run, rows = batch(tmp_path, mode=mode, out=out)
            assert_unfinished(run, 2, 2)
            for row in rows:
                assert_counts(row, [])
                assert "network_missing" in row["rollout_reason"]
                assert str(scratch) not in row["rollout_reason"]
                assert "valid 4/4" in (tmp_path / row["rollout_log"]).read_text()
        assert not list(scratch.iterdir())
    finally:
        for directory in restricted:
            directory.chmod(0o700)


def test_rollout_setup_error_retains_completed_gate_results(tmp_path, same_name_pair):
    install_mixed_gates()
    # An absolute model path would defeat isolation even with a fresh --out.
    model = tmp_path / "shared"
    (model / "attempt1").mkdir(parents=True)
    run, rows = batch(tmp_path, mode=["--gates", "--rollout", "1", "--model", str(model)])
    assert_mixed_gates(rows)
    assert "FAIL" in run.stdout and "UNDECIDABLE" in run.stdout
    assert_unfinished(run, 2, 2)
    for row in rows:
        assert_counts(row, [])
        assert "shared" in row["rollout_reason"]


@pytest.mark.parametrize("task_id", [
    "一次有效测量都没有：sample",
    "镜像装不进来，停止：sample",
    "valid 1/1 mean reward sample",
])
def test_diagnostic_prefix_is_part_of_task_id(tmp_path, real_rollout, task_id):
    (tmp_path / "packages/sample/task.toml").write_text(f'[task]\nname="{task_id}"\n')
    run, (row,) = batch(tmp_path)
    log = log_path(tmp_path)
    assert f"{task_id} attempt1 reward=0.0 valid=True" in log.read_text()
    result = json.loads((log.parent / "rollout/index.jsonl").read_text())
    assert (result["task_id"], result["valid"], result["reward"]) == (task_id, True, 0.0)
    assert_counts(row, [0.0])
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.parametrize("layout", ["replaced_link", "internal_link", "relative_link"])
def test_existing_submission_links_do_not_share_answers(tmp_path, same_name_pair, layout):
    same_name_pair.rename(same_name_pair.with_name("other"))
    project = tmp_path / "project"
    project.mkdir()
    shutil.copyfile(tmp_path / "answer.txt", project / "answer.txt")
    second = tmp_path / "second.txt"
    second.write_text("Second solution\n")
    if layout == "replaced_link":
        # The explicit directory member replaces an existing symlink.
        write_artifact(tmp_path / "artifact.tar.gz", project, "project")
        write_artifact(tmp_path / "second.tar.gz", second, "own.txt")
    else:
        write_artifact(tmp_path / "artifact.tar.gz", project / "answer.txt", "project/answer.txt")
        write_artifact(tmp_path / "second.tar.gz", second, "project/own.txt")
    tools = Path(os.environ["CODE"]) / "tools"
    (tools / "verify.sh").write_text(dedent(r"""
        set -eu
        reward=0
        if [[ "$1" == */first/sample ]]; then
            grep -qx 'Fixture submission' "$2/project/answer.txt"
        else
            dir=$2
            if [[ -f "$dir/project/own.txt" ]]; then dir=$dir/project; fi
            grep -qx 'Second solution' "$dir/own.txt"
            if [[ -f "$dir/answer.txt" ]]; then
                cp "$dir/answer.txt" "$LOOM_ROOT/second-observed"
                reward=1
            fi
        fi
        printf 'reward=%s valid=1 reason= rc=0\n' "$reward"
    """))
    for directory, out, jobs in (
        ("packages/second", "control.json", 1),
        ("packages", "summary.json", 1),
        ("packages", "parallel.json", 2),
    ):
        base = tmp_path / (out + ".d")
        suffix = "rollout/demo__sample/test-model/attempt1/submission"
        a, b = base / "sample" / suffix, base / "other" / suffix
        if layout == "replaced_link":
            a.mkdir(parents=True)
            (base / "old").mkdir()
            (a / "project").symlink_to(base / "old", target_is_directory=True)
            b.parent.mkdir(parents=True)
            b.symlink_to(a / "project", target_is_directory=True)
            assert b.samefile(base / "old")
        elif layout == "relative_link":
            (b / "previous").mkdir(parents=True)
            (b / "project").symlink_to("previous", target_is_directory=True)
        else:
            (a / "project").mkdir(parents=True)
            b.mkdir(parents=True)
            (b / "project").symlink_to(a / "project", target_is_directory=True)
            assert (b / "project").samefile(a / "project")
        run, rows = batch(tmp_path, directory=directory, out=out, jobs=jobs)
        assert run.returncode == 0, run.stdout + run.stderr
        if layout == "replaced_link":
            assert not (base / "old/own.txt").exists()
        else:
            # Even a single-package rerun must not extract through a link.
            original = b / "previous" if layout == "relative_link" else a / "project"
            assert (b / "project").is_symlink()
            assert not (original / "own.txt").exists()
        assert len(rows) == (2 if directory == "packages" else 1)
        assert not (tmp_path / "second-observed").exists()
        for row in rows:
            assert_counts(row, [0.0])
            assert "reward=0.0 valid=True" in (tmp_path / row["rollout_log"]).read_text()


def test_headerless_completion_with_task_prefix(tmp_path, monkeypatch):
    package(tmp_path, task_id="task=sample")
    core = tmp_path / "release/core"
    (core / "tools").mkdir(parents=True)
    monkeypatch.setenv("CODE", str(core))
    line = "task=sample attempt1 reward=0.0 valid=True agent_end=completed"
    (core / "tools/rollout.py").write_text(f"print({line!r})\n")
    run, (row,) = batch(tmp_path)
    assert log_path(tmp_path).read_text() == line + "\n"
    assert_counts(row, [0.0])
    assert run.returncode == 0


@pytest.mark.parametrize("layout", ["ordinary", "restricted", "reference", "long_chain"])
def test_disjoint_rerun_keeps_current_attempt_archive(tmp_path, same_name_pair, monkeypatch, layout):
    restricted = layout == "restricted"
    other = same_name_pair.rename(same_name_pair.with_name("other"))
    (other / "task.toml").write_text('[task]\nname="demo/other"\n')
    if layout == "reference":
        reference = tmp_path / "reference.txt"
        reference.write_text("Shared reference\n")
        reference.chmod(0o444)
        link = tmp_path / "reference-link"
        link.symlink_to(reference)
        with tarfile.open(tmp_path / "artifact.tar.gz", "w:gz", dereference=False) as tar:
            tar.add(tmp_path / "answer.txt", arcname="answer.txt")
            tar.add(link, arcname="reference-link")
    shutil.copyfile(tmp_path / "artifact.tar.gz", tmp_path / "second.tar.gz")
    if layout == "long_chain":
        with tarfile.open(tmp_path / "artifact.tar.gz", "w:gz") as tar:
            tar.add(tmp_path / "answer.txt", arcname="answer.txt")
            for n in range(1050):
                link = tarfile.TarInfo(str(n))
                link.type = tarfile.SYMTYPE
                link.linkname = str(n + 1) if n < 1049 else "answer.txt"
                tar.addfile(link)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setenv("TMPDIR", str(scratch))
    tools = Path(os.environ["CODE"]) / "tools"
    (tools / "verify.sh").write_text(dedent(r"""
        set -eu
        grep -qx 'Fixture submission' "$2/answer.txt"
        sha256sum "$(dirname "$2")/trace.jsonl" > "$LOOM_ROOT/${1##*/}.trace"
        printf '%s\n' "$TEST_VERDICT"
    """))
    reports = tmp_path / "reports"
    out = "reports/summary.json"
    if layout in ("ordinary", "reference"):
        monkeypatch.setenv("TEST_VERDICT", "reward=1 valid=1 reason= rc=0")
    run, rows = batch(tmp_path, out=out)
    assert run.returncode == 0, run.stdout + run.stderr
    assert len(rows) == 2
    for row in rows:
        assert_counts(row, [0.0 if layout in ("restricted", "long_chain") else 1.0])

    sample = log_path(reports).parent / "rollout"
    first = sample / "demo__sample/test-model/attempt1"
    if layout == "long_chain":
        assert sum(p.is_symlink() for p in (first / "submission").iterdir()) == 1050
    (first / "trace.jsonl").write_text('{"marker":"old"}\n')
    (first / "submission/answer.txt").write_text("old submission\n")
    blocked = [reports, sample.parent.parent, sample.parent, sample, first] if restricted else []
    for directory in blocked:
        directory.chmod(0o500)
    try:
        if os.geteuid() != 0:
            assert all(not os.access(d, os.W_OK) for d in blocked)
        monkeypatch.setenv("TEST_VERDICT", "reward=0 valid=1 reason= rc=0")
        run, rows = batch(tmp_path, out=out)
        assert run.returncode == 0, run.stdout + run.stderr
        assert {row["name"] for row in rows} == {"sample", "other"}
        for row in sorted(rows, key=lambda row: row["pkg"]):
            assert_counts(row, [0.0])
            name = row["name"]
            log = log_path(reports, name)
            root = log.parent / "rollout"
            attempt = root / f"demo__{name}/test-model/attempt1"
            digest, path = (tmp_path / f"{name}.trace").read_text().split(maxsplit=1)
            observed = Path(path.strip())
            assert observed.is_file()
            result = json.loads((attempt / "result.json").read_text())
            records = [json.loads(line) for line in (root / "index.jsonl").read_text().splitlines()]
            assert len(records) == 2
            assert result == records[-1]
            assert (result["batch"], result["valid"], result["reward"]) == ("rollout", True, 0.0)
            assert observed.samefile(attempt / "trace.jsonl")
            assert hashlib.sha256(observed.read_bytes()).hexdigest() == digest
            assert b"old" not in observed.read_bytes()
            assert (attempt / "submission/answer.txt").read_text() == "Fixture submission\n"
            if layout == "reference":
                link = attempt / "submission/reference-link"
                assert link.is_symlink() and link.samefile(reference)
                assert reference.read_text() == "Shared reference\n"
            assert f"out={root}\n" in log.read_text()
            assert f"demo/{name} attempt1 reward=0.0 valid=True" in log.read_text()
        assert not list(scratch.iterdir())
    finally:
        for directory in blocked:
            directory.chmod(0o700)


def test_restricted_shared_attempts_keep_separate_traces(tmp_path, same_name_pair, monkeypatch):
    shutil.copyfile(tmp_path / "artifact.tar.gz", tmp_path / "second.tar.gz")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setenv("TMPDIR", str(scratch))
    reports = tmp_path / "reports"
    out = "reports/summary.json"
    run, rows = batch(tmp_path, out=out)
    assert run.returncode == 0, run.stdout + run.stderr
    root = log_path(reports).parent / "rollout"
    suffix = "demo__sample/test-model/attempt1"
    first = root / suffix
    blocked = [reports, root.parent.parent, root.parent, root, first.parent.parent, first.parent, first]
    for directory in blocked:
        directory.chmod(0o500)
    try:
        run, rows = batch(tmp_path, out=out)
        assert run.returncode == 0, run.stdout + run.stderr
        assert len(rows) == 2
        traces = []
        for row in rows:
            assert_counts(row, [0.0])
            archive = tmp_path / row["rollout_root"]
            attempt = archive / suffix
            raw = (tmp_path / row["rollout_log"]).read_text()
            assert f"out={archive}\n" in raw
            assert (attempt / "submission/answer.txt").read_text() == "Fixture submission\n"
            result = json.loads((attempt / "result.json").read_text())
            assert (result["batch"], result["reward"]) == (archive.name, 0.0)
            trace = attempt / "trace.jsonl"
            assert json.loads(trace.read_text())["subtype"] == "success"
            traces.append(trace)
        assert not traces[0].samefile(traces[1])
    finally:
        for directory in blocked:
            directory.chmod(0o700)


@pytest.mark.parametrize("layout", ["long_dangling_chain", "inaccessible_attempt"])
def test_submission_preflight_keeps_mixed_batch(tmp_path, real_rollout, layout):
    package(tmp_path, "missing", "missing")
    attempt = log_path(tmp_path, "missing").parent / "rollout/missing/test-model/attempt1"
    if layout == "long_dangling_chain":
        submission = log_path(tmp_path).parent / "rollout/demo__sample/test-model/attempt1/submission"
        submission.mkdir(parents=True)
        for n in range(1010):
            (submission / f"s{n}").symlink_to(f"s{n + 1}")
    else:
        attempt.mkdir(parents=True)
        attempt.chmod(0)
    try:
        run, (missing, good) = batch(tmp_path)
        assert_counts(missing, [])
        assert "environment/IMAGE.json" in missing["rollout_reason"]
        assert "FileNotFoundError" in log_path(tmp_path, "missing").read_text()
        assert_counts(good, [0.0])
        assert "reward=0.0 valid=True" in log_path(tmp_path).read_text()
        assert_unfinished(run, 1, 2)
    finally:
        if layout == "inaccessible_attempt":
            attempt.chmod(0o700)


@pytest.mark.parametrize("layout", ["file", "replaced", "directory"])
def test_indirect_submission_alias_keeps_own_score(tmp_path, same_name_pair, layout):
    same_name_pair.rename(same_name_pair.with_name("other"))
    own = tmp_path / "own.txt"
    own.write_text("Second solution\n")
    answer = tmp_path / "answer.txt"
    if layout == "replaced":
        project = tmp_path / "project"
        (project / "src").mkdir(parents=True)
        shutil.copyfile(answer, project / "src/answer.txt")
        write_artifact(tmp_path / "artifact.tar.gz", project, "project")
        write_artifact(tmp_path / "second.tar.gz", own, "own.txt")
        first_name, second_dir = "project/src/answer.txt", "."
    else:
        first_name, second_dir = (("project/answer.txt", "project") if layout == "file"
                                  else ("src/answer.txt", "project/src"))
        write_artifact(tmp_path / "artifact.tar.gz", answer, first_name)
        write_artifact(tmp_path / "second.tar.gz", own, f"{second_dir}/own.txt")
    tools = Path(os.environ["CODE"]) / "tools"
    (tools / "verify.sh").write_text(dedent(rf"""
        set -eu
        reward=0
        if [[ "$1" == */first/sample ]]; then
            grep -qx 'Fixture submission' "$2/{first_name}"
        else
            grep -qx 'Second solution' "$2/{second_dir}/own.txt"
            if [[ -f "$2/{second_dir}/answer.txt" ]]; then
                cp "$2/{second_dir}/answer.txt" "$LOOM_ROOT/second-observed"
                reward=1
            fi
        fi
        printf 'reward=%s valid=1 reason= rc=0\n' "$reward"
    """))
    for directory, out in (("packages/second", "control.json"), ("packages", "summary.json")):
        base = tmp_path / (out + ".d")
        suffix = "rollout/demo__sample/test-model/attempt1/submission"
        a, b = base / "sample" / suffix, base / "other" / suffix
        a.mkdir(parents=True)
        b.parent.mkdir(parents=True)
        workspace = base / "workspace"
        workspace.mkdir()
        if layout == "replaced":
            (base / "empty").mkdir()
            (a / "project").symlink_to(workspace)
            (workspace / "src").symlink_to(base / "empty")
            b.symlink_to(a / "project/src")
            assert b.samefile(base / "empty")
        else:
            b.mkdir()
            (b / "project").symlink_to(workspace)
            (a / first_name).parent.mkdir()
            if layout == "file":
                (workspace / "answer.txt").symlink_to(a / first_name)
                assert not (b / "project/answer.txt").exists()
            else:
                (workspace / "src").symlink_to(a / "src")
                assert (b / "project/src").samefile(a / "src")
        run, rows = batch(tmp_path, directory=directory, out=out)
        assert run.returncode == 0, run.stdout + run.stderr
        if layout != "replaced":
            assert (b / "project").is_symlink()
            assert not (workspace / "own.txt").exists()
            assert not (a / "src/own.txt").exists()
        assert len(rows) == (2 if directory == "packages" else 1)
        assert not (tmp_path / "second-observed").exists()
        for row in rows:
            assert_counts(row, [0.0])
            assert "reward=0.0 valid=True" in (tmp_path / row["rollout_log"]).read_text()


@pytest.mark.parametrize("layout", ["parent", "reference", "indirect_reference"])
def test_replaced_link_cannot_redirect_another_submission(tmp_path, same_name_pair, layout):
    same_name_pair.rename(same_name_pair.with_name("other"))
    if layout == "parent":
        (tmp_path / "project").mkdir()
        with tarfile.open(tmp_path / "artifact.tar.gz", "w:gz") as tar:
            tar.add(tmp_path / "project", arcname="project")
            tar.add(tmp_path / "answer.txt", arcname="src/answer.txt")
    own = tmp_path / "own.txt"
    own.write_text("Second solution\n")
    write_artifact(tmp_path / "second.tar.gz", own, "own.txt")
    first_name = "src/answer.txt" if layout == "parent" else "answer.txt"
    tools = Path(os.environ["CODE"]) / "tools"
    (tools / "verify.sh").write_text(dedent(rf"""
        set -eu
        reward=0
        if [[ "$1" == */first/sample ]]; then
            grep -qx 'Fixture submission' "$2/{first_name}"
        else
            grep -qx 'Second solution' "$2/own.txt"
            if [[ -f "$2/answer.txt" ]]; then
                cp "$2/answer.txt" "$LOOM_ROOT/second-observed"
                if grep -qx 'Fixture submission' "$2/answer.txt"; then reward=1; fi
            fi
        fi
        printf 'reward=%s valid=1 reason= rc=0\n' "$reward"
    """))
    observed = tmp_path / "second-observed"
    for directory, out, jobs in (
        ("packages/second", "control.json", 1),
        ("packages", "summary.json", 1),
        ("packages", "parallel.json", 2),
    ):
        base = tmp_path / (out + ".d")
        suffix = "rollout/demo__sample/test-model/attempt1/submission"
        a, b = base / "sample" / suffix, base / "other" / suffix
        a.mkdir(parents=True)
        b.parent.mkdir(parents=True)
        if layout == "parent":
            (base / "workspace/project").mkdir(parents=True)
            (base / "workspace/src").mkdir()
            (a / "project").symlink_to(base / "workspace/project")
            b.symlink_to(a / "project/../src")
            assert b.samefile(base / "workspace/src")
        else:
            b.mkdir()
            reference = base / "reference.txt"
            reference.write_text("Shared reference\n")
            reference.chmod(0o444)
            (a / "answer.txt").symlink_to(reference)
            target = a / "answer.txt"
            if layout == "indirect_reference":
                (base / "alias").symlink_to(target.relative_to(base))
                target = base / "alias"
            (b / "answer.txt").symlink_to(target)
            assert (b / "answer.txt").samefile(reference)
        run, rows = batch(tmp_path, directory=directory, out=out, jobs=jobs)
        assert run.returncode == 0, run.stdout + run.stderr
        assert len(rows) == (1 if directory == "packages/second" else 2)
        for row in rows:
            assert_counts(row, [0.0])
            assert "reward=0.0 valid=True" in (tmp_path / row["rollout_log"]).read_text()
        if layout != "parent":
            assert reference.read_text() == "Shared reference\n"
            if directory == "packages/second":
                assert observed.is_file()
        if observed.exists():
            assert observed.read_text() == "Shared reference\n"
            observed.unlink()


@pytest.mark.parametrize("missing", ["archive", "manifest"])
def test_unsearchable_model_preserves_image_diagnostic(tmp_path, same_name_pair, monkeypatch, missing):
    other = same_name_pair.rename(same_name_pair.with_name("other"))
    (other / "task.toml").write_text('[task]\nname="demo/other"\n')
    shutil.copyfile(tmp_path / "artifact.tar.gz", tmp_path / "second.tar.gz")
    run, rows = batch(tmp_path)
    assert run.returncode == 0
    for row in rows:
        assert_counts(row, [0.0])
    log = log_path(tmp_path)
    assert "reward=0.0 valid=True" in log.read_text()
    if missing == "archive":
        monkeypatch.setenv("TEST_IMAGE", "absent")
        diagnostic = "environment/image.tar.gz 但文件不在"
    else:
        (tmp_path / "packages/first/sample/environment/IMAGE.json").unlink()
        diagnostic = "environment/IMAGE.json"
    model = log.parent / "rollout/demo__sample/test-model"
    model.chmod(0)
    try:
        run, rows = batch(tmp_path)
        sample = next(row for row in rows if row["name"] == "sample")
        assert_counts(sample, [])
        assert diagnostic in sample["rollout_reason"]
        assert (tmp_path / sample["rollout_log"]).samefile(log)
        raw = log.read_text()
        assert diagnostic in raw and "reward=0.0 valid=True" not in raw
        if missing == "manifest":
            assert "FileNotFoundError" in raw
        assert_unfinished(run, 2 if missing == "archive" else 1, 2)
    finally:
        model.chmod(0o700)


@pytest.mark.parametrize("layout", ["replaceable", "nested"])
def test_empty_attempt_keeps_model_link_isolation(tmp_path, same_name_pair, monkeypatch, layout):
    same_name_pair.rename(same_name_pair.with_name("other"))
    (tmp_path / "project").mkdir()
    with tarfile.open(tmp_path / "artifact.tar.gz", "w:gz") as tar:
        tar.add(tmp_path / "project", arcname="project")
        tar.add(tmp_path / "answer.txt", arcname="src/attempt1/submission/answer.txt")
    own = tmp_path / "own.txt"
    own.write_text("own\n")
    write_artifact(tmp_path / "second.tar.gz", own, "own.txt")
    (Path(os.environ["CODE"]) / "tools/verify.sh").write_text(dedent(r"""
        set -eu
        reward=0
        if [[ "$1" == */first/sample ]]; then
            grep -qx 'Fixture submission' "$2/src/attempt1/submission/answer.txt"
            touch "$LOOM_ROOT/first-verifier"
        else
            grep -qx own "$2/own.txt"
            if test -f "$2/answer.txt"; then
                cp "$2/answer.txt" "$LOOM_ROOT/second-observed"
                reward=1
            fi
        fi
        printf 'reward=%s valid=1 reason= rc=0\n' "$reward"
    """))
    monkeypatch.setenv("TEST_OVERLAP", "1")
    for jobs in (1, 2):
        (tmp_path / "first-verifier").unlink(missing_ok=True)
        out = f"batch-{jobs}.json"
        base = tmp_path / (out + ".d")
        suffix = "rollout/demo__sample/test-model"
        first = base / "sample" / suffix / "attempt1/submission"
        model = base / "other" / suffix
        model.parent.mkdir(parents=True)
        if layout == "replaceable":
            first.mkdir(parents=True)
            (base / "workspace/project").mkdir(parents=True)
            (base / "workspace/src").mkdir()
            (first / "project").symlink_to(base / "workspace/project")
            model.symlink_to(first / "project/../src")
            assert model.samefile(base / "workspace/src")
        else:
            model.symlink_to(first / "src")
        assert not (model / "attempt1").exists()
        run, rows = batch(tmp_path, out=out, jobs=jobs)
        if layout == "nested" and jobs == 2:
            assert_unfinished(run, 2, 2)
            for row in rows:
                assert_counts(row, [])
                assert "冲突" in row["rollout_reason"]
            continue
        assert run.returncode == 0, run.stdout + run.stderr
        assert len(rows) == 2
        for row in rows:
            assert_counts(row, [0.0])
        assert not (tmp_path / "second-observed").exists()


@pytest.mark.parametrize("output,hardlink", [
    ("result.json", False), ("result.json", True),
    ("instruction.md", False), ("trace.jsonl", True),
    ("index.jsonl", False), ("index.jsonl", True),
    ("rollout.txt", False), ("rollout.txt", True),
])
def test_attempt_write_cannot_change_another_submission(tmp_path, same_name_pair, output, hardlink):
    same_name_pair.rename(same_name_pair.with_name("other"))
    own = tmp_path / "own.txt"
    own.write_text("Second solution\n")
    write_artifact(tmp_path / "second.tar.gz", own, "own.txt")
    (Path(os.environ["CODE"]) / "tools/verify.sh").write_text(dedent(r"""
        set -eu
        reward=1
        if [[ "$1" == */first/sample ]]; then
            grep -qx 'Fixture submission' "$2/answer.txt"
        else
            grep -qx 'Second solution' "$2/own.txt"
            cp "$2/result.json" "$LOOM_ROOT/second-observed"
            if ! grep -Eq '"reward": 1.0|reward=1.0 valid=True' "$2/result.json"; then reward=0; fi
        fi
        printf 'reward=%s valid=1 reason= rc=0\n' "$reward"
    """))
    observed = tmp_path / "second-observed"
    for directory, out in (("packages/second", "control.json"), ("packages", "summary.json")):
        base = tmp_path / (out + ".d")
        suffix = "rollout/demo__sample/test-model/attempt1"
        if output == "index.jsonl":
            result = base / "sample/rollout/index.jsonl"
        elif output == "rollout.txt":
            result = base / "sample/rollout.txt"
        else:
            result = base / "sample" / suffix / output
        answer = base / "other" / suffix / "submission/result.json"
        result.parent.mkdir(parents=True)
        answer.parent.mkdir(parents=True)
        answer.write_text('{"reward": 0.0}\n')
        if hardlink:
            os.link(answer, result)
        else:
            result.symlink_to(answer)
        assert result.samefile(answer)
        run, rows = batch(tmp_path, directory=directory, out=out)
        assert run.returncode == 0, run.stdout + run.stderr
        by_name = {row["name"]: row for row in rows}
        assert_counts(by_name["other"], [0.0])
        assert json.loads(observed.read_text()) == {"reward": 0.0}
        assert observed.read_bytes() == answer.read_bytes()
        observed.unlink()
        if directory == "packages":
            assert_counts(by_name["sample"], [1.0])
            sample_log = tmp_path / by_name["sample"]["rollout_log"]
            assert "reward=1.0 valid=True" in sample_log.read_text()
            if output == "rollout.txt":
                assert sample_log == result
                assert not result.samefile(answer)
            if output == "index.jsonl":
                private = tmp_path / by_name["sample"]["rollout_root"] / "index.jsonl"
                assert not private.samefile(answer)
                assert json.loads(private.read_text())["reward"] == 1.0


def test_missing_manifest_is_not_a_parallel_writer(tmp_path, same_name_pair):
    shutil.copyfile(tmp_path / "artifact.tar.gz", tmp_path / "second.tar.gz")
    (tmp_path / "packages/first/sample/environment/IMAGE.json").unlink()
    for jobs in (1, 2):
        out = f"batch-{jobs}.json"
        run, rows = batch(tmp_path, out=out, jobs=jobs)
        assert_unfinished(run, 1, 2)
        first, second = sorted(rows, key=lambda row: row["pkg"])
        assert_counts(first, [])
        assert "environment/IMAGE.json" in first["rollout_reason"]
        assert_counts(second, [0.0])
        diagnostic = (tmp_path / first["rollout_log"]).read_text()
        assert "FileNotFoundError" in diagnostic
        assert "packages/first/sample/environment/IMAGE.json" in diagnostic
        assert "reward=0.0 valid=True" in (tmp_path / second["rollout_log"]).read_text()
        index = tmp_path / (out + ".d") / "sample/rollout/index.jsonl"
        record, = index.read_text().splitlines()
        assert json.loads(record)["valid"] is True


@pytest.mark.parametrize("link", ["symlink", "hardlink", "reverse"])
def test_attempt_result_preserves_missing_packages_log(tmp_path, same_name_pair, link):
    shutil.copyfile(tmp_path / "artifact.tar.gz", tmp_path / "second.tar.gz")
    (tmp_path / "packages/first/sample/environment/IMAGE.json").unlink()
    if link == "reverse":
        same_name_pair.rename(same_name_pair.with_name("other"))
    log = log_path(tmp_path)
    log.parent.mkdir(parents=True)
    package_dir = log_path(tmp_path, "other").parent if link == "reverse" else log.parent
    result = package_dir / "rollout/demo__sample/test-model/attempt1/result.json"
    result.parent.mkdir(parents=True)
    if link == "reverse":
        result.symlink_to(log)
    else:
        result.write_text("{}\n")
        if link == "hardlink":
            os.link(result, log)
        else:
            log.symlink_to(result)
    run, rows = batch(tmp_path)
    assert_unfinished(run, 1, 2)
    first, second = sorted(rows, key=lambda row: row["pkg"])
    assert_counts(first, [])
    assert_counts(second, [0.0])
    assert first["rollout_log"] in first["rollout_reason"]
    assert tmp_path / first["rollout_log"] == log
    raw = log.read_text()
    assert "FileNotFoundError" in raw and "environment/IMAGE.json" in raw
    assert "reward=0.0 valid=True" in (tmp_path / second["rollout_log"]).read_text()


def test_parallel_missing_archive_preserves_other_writer(tmp_path, same_name_pair):
    shutil.copyfile(tmp_path / "artifact.tar.gz", tmp_path / "second.tar.gz")
    run, (old,) = batch(tmp_path, directory="packages/first")
    assert run.returncode == 0
    assert_counts(old, [0.0])
    log = log_path(tmp_path)
    previous = log.read_bytes()
    docker = tmp_path / "bin/docker"
    docker.rename(tmp_path / "bin/docker-fixture")
    docker.write_text(dedent(r"""
        #!/bin/bash
        if [[ "$1 $2" == "image inspect" && "${@: -1}" == sha256:a* ]]; then exit 1; fi
        exec docker-fixture "$@"
    """).lstrip())
    docker.chmod(0o700)
    run, rows = batch(tmp_path, jobs=2)
    assert_unfinished(run, 1, 2)
    first, second = sorted(rows, key=lambda row: row["pkg"])
    assert_counts(first, [])
    assert_counts(second, [0.0])
    diagnostic = "environment/image.tar.gz 但文件不在"
    assert diagnostic in first["rollout_reason"]
    assert diagnostic in (tmp_path / first["rollout_log"]).read_text()
    assert "reward=0.0 valid=True" in (tmp_path / second["rollout_log"]).read_text()
    assert log.read_bytes() != previous
    records = (log.parent / "rollout/index.jsonl").read_text().splitlines()
    assert [json.loads(line)["image_id"] for line in records] == ["sha256:" + c * 64 for c in "ab"]


def test_multiline_task_is_still_a_submission_writer(tmp_path, same_name_pair):
    same_name_pair.rename(same_name_pair.with_name("other"))
    task = tmp_path / "packages/first/sample/task.toml"
    task.write_text('[task]\nname="demo/sample\\n"\n')
    own = tmp_path / "own.txt"
    own.write_text("own\n")
    write_artifact(tmp_path / "second.tar.gz", own, "own.txt")
    (Path(os.environ["CODE"]) / "tools/verify.sh").write_text(dedent(r"""
        set -eu
        reward=0
        if [[ "$1" == */second/other ]]; then
            grep -qx own "$2/own.txt"
            if test -f "$2/answer.txt"; then
                cp "$2/answer.txt" "$LOOM_ROOT/observed"
                reward=1
            fi
        fi
        printf 'reward=%s valid=1 reason= rc=0\n' "$reward"
    """))
    for directory, out in (("packages/second", "control.json"), ("packages", "summary.json")):
        base = tmp_path / (out + ".d")
        a = base / "sample/rollout/demo__sample\n/test-model/attempt1/submission"
        b = base / "other/rollout/demo__sample/test-model/attempt1/submission"
        a.parent.mkdir(parents=True)
        b.mkdir(parents=True)
        a.symlink_to(b)
        run, rows = batch(tmp_path, directory=directory, out=out)
        by_name = {row["name"]: row for row in rows}
        assert_counts(by_name["other"], [0.0])
        assert not (tmp_path / "observed").exists()
        if directory == "packages":
            assert_counts(by_name["sample"], [])
            assert by_name["sample"]["rollout_reason"]
            assert_unfinished(run, 1, 2)
        else:
            assert run.returncode == 0


def test_log_referenced_by_an_answer_uses_separate_path(tmp_path, same_name_pair):
    same_name_pair.rename(same_name_pair.with_name("other"))
    (tmp_path / "packages/first/sample/environment/IMAGE.json").unlink()
    shutil.copyfile(tmp_path / "artifact.tar.gz", tmp_path / "second.tar.gz")
    fixed = log_path(tmp_path)
    fixed.parent.mkdir(parents=True)
    fixed.write_text("existing input\n")
    answer = log_path(tmp_path, "other").parent / "rollout/demo__sample/test-model/attempt1/submission/input"
    answer.parent.mkdir(parents=True)
    answer.symlink_to(fixed)
    (Path(os.environ["CODE"]) / "tools/verify.sh").write_text(dedent(r"""
        set -eu
        grep -qx 'existing input' "$2/input"
        printf 'reward=0 valid=1 reason= rc=0\n'
    """))
    run, rows = batch(tmp_path)
    first, second = sorted(rows, key=lambda row: row["pkg"])
    assert_counts(first, [])
    assert_counts(second, [0.0])
    assert_unfinished(run, 1, 2)
    assert answer.read_text() == "existing input\n"
    raw = (tmp_path / first["rollout_log"]).read_text()
    assert "FileNotFoundError" in raw and "environment/IMAGE.json" in raw
