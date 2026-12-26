import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


GRADE = Path(__file__).resolve().parents[1] / "adapters/04-program-rebuild/grade"


@pytest.fixture
def report_package(tmp_path):
    for name, xml in {
        "first": (
            '<testsuite><testcase name="healthy"/><testcase name="ignored"/>'
            '<testcase name="broken"><failure/></testcase></testsuite>'
        ),
        "second": (
            '<testsuite><testcase name="healthy"/><testcase name="ignored"><failure/></testcase>'
            '<testcase name="broken"><failure/></testcase></testsuite>'
        ),
        "malformed": '<testsuite><testcase name="phantom"/>',
    }.items():
        (tmp_path / f"{name}.xml").write_text(xml)

    pkg = tmp_path / "package"
    task = pkg / "tasks/demo"
    for branch in ("smoke", "unusable"):
        branch_eval = task / "tests" / branch / "eval"
        branch_eval.mkdir(parents=True)
        (branch_eval / "run.sh").touch()
    (task / "task.yaml").write_text("{}")
    (task / "tests.json").write_text(json.dumps({
        "branches": {
            "smoke": {
                "tests": ["healthy", "ignored", "broken"],
                "ignored_tests": [{"name": "ignored"}],
            },
            "unusable": {"tests": ["phantom"]},
        },
    }))

    # Replace container I/O while exercising the actual entrypoints and their output files.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text("""#!/bin/bash
set -eu
case "$1" in
    image|run|rm) ;;
    exec)
        case "${!#}" in
            *LOOM_BUILD=*) printf '\\nLOOM_BUILD=0\\n' ;;
            *"stat -c"*executable*) echo "1 11 81ed" ;;
        esac
        ;;
    cp)
        case "$2" in
            */smoke/.)
                if [[ "${COPY_FAILURE:-}" == source && "$3" == *-smoke-2-* ]]; then exit 1; fi
                ;;
            *:/workspace/executable) echo executable > "$3"; chmod 755 "$3" ;;
            *:/workspace/eval/results.xml)
                case "$3" in
                    */submission-unusable.xml|*/unusable/run2.xml) report=malformed ;;
                    */steady/run*.xml) report=steady ;;
                    */smoke/run2.xml)
                        case "${COPY_FAILURE:-}" in
                            missing) exit 1 ;;
                            absent) exit 0 ;;
                            partial) cp "$REPORT_FIXTURES/first.xml" "$3"; exit 1 ;;
                        esac
                        report=second
                        ;;
                    */submission-smoke.xml)
                        if [[ "${COPY_FAILURE:-}" == absent ]]; then exit 0; fi
                        report=first
                        ;;
                    */run1.xml) report=first ;;
                    *) exit 2 ;;
                esac
                cp -r "$REPORT_FIXTURES/$report.xml" "$3"
                ;;
        esac
        ;;
    *) exit 2 ;;
esac
""")
    docker.chmod(0o755)
    env = os.environ.copy()
    for name in ("PYTHONPATH", "PYTHONHOME", "LOOM_CORE", "LOOM_VENV"):
        env.pop(name, None)
    env.update(
        PATH=f"{bin_dir}{os.pathsep}{env['PATH']}",
        LOOM_ADAPTER=str(GRADE.parent),
        LOOM_DOCKER=str(docker),
        LOOM_PY=sys.executable,
        LOOM_ROOT=str(tmp_path),
        REPORT_FIXTURES=str(tmp_path),
    )
    return pkg, env


def test_grade_fresh_loads_by_path_and_counts_only_active_passes(tmp_path, report_package):
    pkg, env = report_package
    loader = """
import importlib.util
import sys

path = sys.argv.pop(1)
spec = importlib.util.spec_from_file_location("grade_fresh", path)
grader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grader)
sys.exit(grader.main())
"""
    done = subprocess.run(
        [sys.executable, "-I", "-c", loader, str(GRADE / "grade_fresh.py"),
         str(pkg), "submission.tar.gz"],
        cwd=tmp_path, env=env, capture_output=True, text=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    result = json.loads((pkg / "evidence/grade_fresh/submission.json").read_text())
    assert result["active_tests"] == 3
    assert result["passed"] == 1
    assert result["score"] == 0.3333
    assert result["passed_names_sample"] == ["smoke/healthy"]
    assert result["branches"]["smoke"]["cases"] == 3
    assert result["branches"]["unusable"]["error"].startswith("malformed XML:")


def test_run_branch_preserves_each_run_and_counts_only_stable_passes(tmp_path, report_package):
    pkg, env = report_package
    done = subprocess.run(
        ["bash", str(GRADE / "run_branch.sh"), str(pkg), "all", "2"],
        cwd=tmp_path, env=env, capture_output=True, text=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    result = json.loads((pkg / "evidence/determinism.json").read_text())
    assert result == {
        "smoke": {
            "runs": 2,
            "n_tests": 3,
            "all_pass": 1,
            "tests": {
                "healthy": ["passed", "passed"],
                "ignored": ["passed", "failure"],
                "broken": ["failure", "failure"],
            },
        },
        "unusable": {
            "runs": 2,
            "n_tests": 3,
            "all_pass": 0,
            "tests": {
                "healthy": ["passed", None],
                "ignored": ["passed", None],
                "broken": ["failure", None],
            },
        },
    }
    assert "unusable run 2 unusable: malformed XML:" in done.stdout


@pytest.mark.parametrize("failure, stale", [
    ("missing", False), ("missing", True), ("partial", False), ("absent", True), ("source", False),
])
def test_failed_copy_keeps_empty_run_slot(tmp_path, report_package, failure, stale):
    pkg, env = report_package
    env["COPY_FAILURE"] = failure
    reports = pkg / "evidence/gold-runs/smoke"
    if stale:
        reports.mkdir(parents=True)
        (reports / "run2.xml").write_text('<testsuite><testcase name="stale_marker"/></testsuite>')

    done = subprocess.run(
        ["bash", str(GRADE / "run_branch.sh"), str(pkg), "smoke", "2"],
        cwd=tmp_path, env=env, capture_output=True, text=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    result = json.loads((pkg / "evidence/determinism.json").read_text())
    assert result["smoke"] == {
        "runs": 2,
        "n_tests": 3,
        "all_pass": 0,
        "tests": {
            "healthy": ["passed", None],
            "ignored": ["passed", None],
            "broken": ["failure", None],
        },
    }


def test_run_branch_merges_only_selected_branch_and_planned_runs(tmp_path, report_package):
    pkg, env = report_package
    evidence = pkg / "evidence"
    for branch in ("smoke", "unusable"):
        reports = evidence / "gold-runs" / branch
        reports.mkdir(parents=True)
        (reports / "run3.xml").write_text('<testsuite><testcase name="stale_marker"/></testsuite>')
    previous = {"runs": 1, "n_tests": 0, "all_pass": 0, "tests": {}}
    summary = evidence / "determinism.json"
    summary.write_text(json.dumps({"unusable": previous}))

    done = subprocess.run(
        ["bash", str(GRADE / "run_branch.sh"), str(pkg), "smoke", "1"],
        cwd=tmp_path, env=env, capture_output=True, text=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    result = json.loads(summary.read_text())
    assert result["unusable"] == previous
    assert result["smoke"]["runs"] == 1
    assert result["smoke"]["tests"] == {
        "healthy": ["passed"], "ignored": ["passed"], "broken": ["failure"],
    }


@pytest.fixture
def successful_branches(tmp_path, report_package):
    pkg, env = report_package
    branches = pkg / "tasks/demo/tests"
    (branches / "unusable").rename(branches / "steady")
    for name in ("first", "second"):
        (tmp_path / f"{name}.xml").write_text('<testsuite><testcase name="healthy"/></testsuite>')
    (tmp_path / "steady.xml").write_text('<testsuite><testcase name="steady_case"/></testsuite>')

    def run(branch, runs="2"):
        return subprocess.run(
            ["bash", str(GRADE / "run_branch.sh"), str(pkg), branch, runs],
            cwd=tmp_path, env=env, capture_output=True, text=True,
        )

    initial = run("all")
    assert initial.returncode == 0, initial.stdout + initial.stderr
    summary = pkg / "evidence/determinism.json"
    before = json.loads(summary.read_text())
    for branch, case in (("smoke", "healthy"), ("steady", "steady_case")):
        assert before[branch]["tests"] == {case: ["passed", "passed"]}
        assert before[branch]["all_pass"] == 1

    return branches, summary, run


def test_selected_branch_without_runner_fails_after_success(successful_branches):
    branches, summary, run = successful_branches
    before = json.loads(summary.read_text())
    (branches / "smoke/eval/run.sh").unlink()
    retry = run("smoke")
    assert retry.returncode != 0, retry.stdout + retry.stderr
    assert "smoke/eval/run.sh" in retry.stderr
    assert json.loads(summary.read_text())["steady"] == before["steady"]


@pytest.mark.parametrize("missing", ["smoke", "steady"])
def test_all_rejects_missing_runner_before_refreshing_evidence(tmp_path, successful_branches, missing):
    branches, summary, run = successful_branches
    before = summary.read_bytes()
    reports = summary.parent / "gold-runs"
    original = {p: p.read_bytes() for p in reports.glob("*/run*.xml")}
    assert len(original) == 4

    (branches / missing / "eval/run.sh").unlink()
    for name, case in (("first", "healthy"), ("second", "healthy"), ("steady", "steady_case")):
        (tmp_path / f"{name}.xml").write_text(
            f'<testsuite><testcase name="{case}"><failure/></testcase></testsuite>'
        )

    retry = run("all")
    assert retry.returncode != 0, retry.stdout + retry.stderr
    assert f"{missing}/eval/run.sh" in retry.stderr
    assert summary.read_bytes() == before
    for path, content in original.items():
        assert path.read_bytes() == content


def test_all_with_no_branch_directories_cannot_reuse_previous_success(successful_branches):
    branches, summary, run = successful_branches
    before = summary.read_bytes()
    branches.rename(branches.with_name("previous"))
    branches.mkdir()
    (branches / "README").touch()

    retry = run("all")
    assert retry.returncode != 0
    assert "no test branches" in retry.stderr
    assert summary.read_bytes() == before


def test_all_drops_removed_branch_from_scoring_input(tmp_path, successful_branches):
    branches, summary, run = successful_branches
    (branches / "smoke").rename(tmp_path / "removed")
    (tmp_path / "steady.xml").write_text(
        '<testsuite><testcase name="steady_case"><failure/></testcase></testsuite>'
    )
    retry = run("all")
    assert retry.returncode == 0, retry.stdout + retry.stderr
    result = json.loads(summary.read_text())
    assert result["steady"]["all_pass"] == 0
    assert "smoke" not in result


@pytest.mark.parametrize("stale", [False, True])
def test_native_missing_output_never_scores_a_previous_report(tmp_path, report_package, stale):
    pkg, env = report_package
    env["COPY_FAILURE"] = "absent"
    out = pkg / "evidence/grade_fresh"
    if stale:
        out.mkdir(parents=True)
        (out / "submission-smoke.xml").write_bytes((tmp_path / "first.xml").read_bytes())
    done = subprocess.run(
        [sys.executable, "-I", str(GRADE / "grade_fresh.py"), str(pkg), "submission.tar.gz"],
        cwd=tmp_path, env=env, capture_output=True, text=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    result = json.loads((out / "submission.json").read_text())
    assert result["active_tests"] == 3
    assert result["passed"] == 0
    assert result["score"] == 0
    assert not (out / "submission-smoke.xml").exists()
    assert result["branches"]["smoke"]["error"] == "no results.xml"


def test_empty_run_plan_cannot_publish_a_summary(successful_branches):
    _, summary, run = successful_branches
    before = summary.read_bytes()
    retry = run("all", "0")
    assert retry.returncode != 0
    assert summary.read_bytes() == before


def test_single_report_needs_no_engine_environment(tmp_path, report_package):
    _, env = report_package
    for name in ("LOOM_ROOT", "LOOM_ADAPTER", "LOOM_CORE", "LOOM_DOCKER"):
        env.pop(name, None)

    def read(name):
        done = subprocess.run(
            ["bash", str(GRADE / "run_branch.sh"), "--read-report", str(tmp_path / name)],
            cwd=tmp_path, env=env, capture_output=True, text=True,
        )
        assert done.returncode == 0, done.stdout + done.stderr
        return json.loads(done.stdout)

    assert read("first.xml") == {"cases": [["healthy", True], ["ignored", True], ["broken", False]]}
    assert read("malformed.xml")["error"].startswith("malformed XML:")
    assert "error" in read("missing.xml")


@pytest.mark.parametrize("runs, stale", [(1, True), (2, True), (2, False)])
def test_unstarted_run_cannot_reuse_branch_xml(tmp_path, report_package, runs, stale):
    pkg, env = report_package
    old = pkg / "tasks/demo/tests/smoke/eval/results.xml"
    prior = '<testsuite><testcase name="healthy"/><testcase name="old"/></testsuite>'
    if stale:
        old.write_text(prior)

    # Model both copy directions. The final exec fails before bash can clean the workspace.
    env["FAIL_RUN"] = str(runs)
    (tmp_path / "bin/docker").write_text("""#!/bin/bash
set -eu
case "$1" in
    image|rm) ;;
    run) mkdir "$REPORT_FIXTURES/$4" ;;
    cp)
        if [[ $2 == *:/workspace/eval/results.xml ]]; then
            cp "$REPORT_FIXTURES/${2%%:*}/eval/results.xml" "$3"
        else
            cp -r "$2" "$REPORT_FIXTURES/${3%%:*}/"
        fi
        ;;
    exec)
        [[ "$2" != *-smoke-$FAIL_RUN-* ]] || exit 125
        cd "$REPORT_FIXTURES/$2"
        test -f eval/run.sh
        cp "$REPORT_FIXTURES/first.xml" eval/results.xml
        exit 1  # Completed test run with a failing case.
        ;;
    *) exit 2 ;;
esac
""")
    done = subprocess.run(
        ["bash", GRADE / "run_branch.sh", pkg, "smoke", str(runs)],
        cwd=tmp_path, env=env, capture_output=True, text=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    result = json.loads((pkg / "evidence/determinism.json").read_text())["smoke"]
    assert result["runs"] == runs
    assert result["all_pass"] == 0
    assert result["tests"] == ({} if runs == 1 else {
        "healthy": ["passed", None], "ignored": ["passed", None], "broken": ["failure", None],
    })
    if stale:
        assert old.read_text() == prior
    subprocess.run([sys.executable, GRADE / "make_tests_json.py", pkg], check=True, env=env)
    branch = json.loads((pkg / "tasks/demo/tests.json").read_text())["branches"]["smoke"]
    assert "old" not in branch["tests"]
    if runs == 2:
        assert {"name": "healthy", "reasons": [{"id": "gold_flaky"}]} in branch["ignored_tests"]


@pytest.mark.parametrize("encoding", ["GBK", "not-a-codec"])
def test_unreadable_encoding_is_local_to_one_report(tmp_path, report_package, encoding):
    pkg, env = report_package
    (tmp_path / "malformed.xml").write_text(
        f'<?xml version="1.0" encoding="{encoding}"?><testsuite><testcase name="phantom"/></testsuite>'
    )
    for command in (
        ["bash", GRADE / "run_branch.sh", pkg, "all", "2"],
        [sys.executable, "-I", GRADE / "grade_fresh.py", pkg, "submission.tar.gz"],
    ):
        subprocess.run(command, cwd=tmp_path, env=env, check=True)

    evidence = pkg / "evidence"
    summary = json.loads((evidence / "determinism.json").read_text())
    assert summary["smoke"]["all_pass"] == 1
    assert summary["unusable"]["all_pass"] == 0
    assert summary["unusable"]["tests"]["healthy"] == ["passed", None]
    assert "phantom" not in summary["unusable"]["tests"]
    grade = json.loads((evidence / "grade_fresh/submission.json").read_text())
    assert grade["branches"]["unusable"]["error"]
    assert grade["passed_names_sample"] == ["smoke/healthy"]
    assert grade["score"] == 0.3333


def test_targeted_rerun_rejects_branch_path_before_writing(successful_branches, tmp_path):
    _, summary, run = successful_branches
    before = summary.read_bytes()
    (tmp_path / "first.xml").write_text(
        '<testsuite><testcase name="healthy"><failure/></testcase></testsuite>'
    )
    retry = run("smoke/", "1")
    assert retry.returncode != 0
    assert summary.read_bytes() == before
    assert not (summary.parent / "gold-runs/run1.xml").exists()


@pytest.mark.parametrize("legacy_directory", [False, True])
def test_directory_report_does_not_block_same_name_retry(tmp_path, report_package, legacy_directory):
    pkg, env = report_package
    evidence = pkg / "evidence"
    native = evidence / "grade_fresh"
    reports = [evidence / "gold-runs/smoke/run1.xml", native / "submission-smoke.xml"]

    if legacy_directory:
        for report in reports:
            report.mkdir(parents=True)
            (report / "previous.txt").write_text("keep")

    def run_both():
        for command in (
            ["bash", GRADE / "run_branch.sh", pkg, "smoke", "1"],
            [sys.executable, "-I", GRADE / "grade_fresh.py", pkg, "submission.tar.gz"],
        ):
            subprocess.run(command, cwd=tmp_path, env=env, check=True)
        summary = json.loads((evidence / "determinism.json").read_text())
        return summary["smoke"], json.loads((native / "submission.json").read_text())

    source = tmp_path / "first.xml"
    valid = source.read_bytes()
    source.unlink()
    source.mkdir()
    (source / "nested.xml").write_bytes(valid)
    smoke, grade = run_both()
    assert smoke == {"runs": 1, "n_tests": 0, "all_pass": 0, "tests": {}}
    assert grade["branches"]["smoke"]["error"] == "no results.xml"
    assert grade["score"] == 0

    for report in reports:
        assert not report.exists()
        assert not list(report.parent.rglob("nested.xml"))
        if legacy_directory:
            assert [p.read_text() for p in report.parent.rglob("previous.txt")] == ["keep"]

    # Only repair the container output. Reuse the same package, branch, run and arm.
    source.rename(tmp_path / "bad-output")
    source.write_bytes(valid)
    smoke, grade = run_both()
    assert smoke["n_tests"] == 3
    assert smoke["all_pass"] == 2
    assert grade["score"] == 0.3333
    assert grade["passed_names_sample"] == ["smoke/healthy"]
    for report in reports:
        assert report.read_bytes() == valid
