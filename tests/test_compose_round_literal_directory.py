"""Exercise round composition with local materials through its command-line entry point."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


def write_files(line, files):
    for name, content in files.items():
        path = line / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def converged_line(campaign, name):
    line = campaign / "lines" / name
    write_files(line, {
        "ROUND": "2\n",
        "BRIEF.md": "Local candidate brief\n",
        "review/d2-CONVERGED": "",
        "review/d2-findings.md": "Candidate accepted\n",
        "gates/d2-package.txt": "Details kept on disk\nOVERALL PASS package ready\n",
        "gates/d2-audit.json": '{"audit": "accepted"}\n',
        "snap/d2/candidate.json": "{}\n",
    })
    return line


def compose(campaign, line, stage="i", previous=0):
    subprocess.run(
        [sys.executable, ROOT / "core/tools/compose_round.py", line.name, stage, str(previous)],
        env=dict(os.environ, P=str(campaign), CODE=str(ROOT / "core"),
                 LOOM_ADAPTER=str(ROOT / "adapters/01-bugfix"), DOCS=str(ROOT / "docs"),
                 LOOM_PY=sys.executable),
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    return (line / "in" / f"{stage}{previous + 1}.txt").read_text(encoding="utf-8")


def snapshot_entries(prompt):
    snapshot = prompt.split("## 你收敛的候选", 1)[1].split("\n## ", 1)[0]
    return [row for row in snapshot.splitlines() if row.startswith("- `")]


def gate_headings(prompt):
    return [row for row in prompt.splitlines()
            if row.startswith(("## 闸门 ", "## 协调方独立重跑 "))]


@pytest.mark.parametrize("with_sibling, lines_mode", [
    pytest.param(False, None, id="alone"),
    pytest.param(True, None, id="with-sibling"),
    pytest.param(False, 0o100, id="owner-traverse-only"),
    pytest.param(False, 0o111, id="all-traverse-only"),
])
def test_converged_input_reads_the_selected_line(tmp_path, with_sibling, lines_mode):
    plain = converged_line(tmp_path, "plain")
    selected = converged_line(tmp_path, "run[3]")
    sibling = selected.with_name("run3")
    if with_sibling:
        write_files(sibling, {
            "gates/d2-package.txt": "OVERALL FAIL sibling package\n",
            "gates/d2-audit.json": '{"audit": "sibling"}\n',
            "snap/d2/sibling.json": "{}\n",
        })
    else:
        assert not sibling.exists()

    lines = selected.parent
    original_mode = lines.stat().st_mode & 0o777
    try:
        if lines_mode is not None:
            lines.chmod(lines_mode)
            if os.access(lines, os.R_OK):
                pytest.skip("requires a user who cannot bypass directory read permissions")
            assert os.access(lines, os.X_OK)
            assert not sibling.exists()

        env = dict(
            os.environ, LOOM_ROOT=str(tmp_path), LOOM_CORE=str(ROOT / "core"),
            LOOM_ADAPTER=str(ROOT / "adapters/01-bugfix"), LOOM_DOCS=str(ROOT / "docs"),
            LOOM_PY=sys.executable,
        )
        for line in (plain, selected):
            subprocess.run(
                ["bash", ROOT / "core/tools/settle_verdict.sh", line.name, "d", "2", "0"],
                env=env, check=True, capture_output=True, text=True, timeout=20,
            )
            assert "reviewed=CONVERGED" in (line / "STATE").read_text(encoding="utf-8")
            prompt = (line / "in/i1.txt").read_text(encoding="utf-8")
            assert f"`{line / 'gates/d2-package.txt'}`" in prompt
            assert "\nOVERALL PASS package ready\n" in prompt
            assert "Details kept on disk" not in prompt
            assert '## 协调方独立重跑 d2-audit.json\n\n{"audit": "accepted"}\n' in prompt
            assert snapshot_entries(prompt) == ["- `candidate.json`"]
            assert "OVERALL FAIL sibling package" not in prompt
            assert '{"audit": "sibling"}' not in prompt
    finally:
        if lines_mode is not None:
            lines.chmod(original_mode)


@pytest.mark.parametrize("line_name", ["plain", "run[3]"])
def test_converged_input_preserves_filtering_and_order(tmp_path, line_name):
    line = converged_line(tmp_path, line_name)
    write_files(line, {
        "gates/d2-z.txt": "OVERALL PASS z\n",
        "gates/d2-a.txt": "OVERALL PASS a\n",
        "gates/d2-z.json": "{}\n",
        "gates/d2-a.json": "{}\n",
        "gates/d1-old.txt": "OVERALL PASS old\n",
        "gates/d20-other.json": "{}\n",
        "gates/d2.txt": "OVERALL PASS missing hyphen\n",
        "gates/d2-wrong.json.bak": "{}\n",
        "gates/d2-nested/d2-nested.txt": "OVERALL PASS nested\n",
        "snap/d2/z-dir/child.txt": "nested\n",
        "snap/d2/a.txt": "first\n",
        "snap/d2/.hidden": "hidden\n",
        "snap/d1/old.txt": "old round\n",
    })

    prompt = compose(tmp_path, line)
    headings = gate_headings(prompt)
    assert [row.split("（", 1)[0] for row in headings] == [
        "## 闸门 d2-a.txt",
        "## 闸门 d2-package.txt",
        "## 闸门 d2-z.txt",
        "## 协调方独立重跑 d2-a.json",
        "## 协调方独立重跑 d2-audit.json",
        "## 协调方独立重跑 d2-z.json",
    ]
    assert snapshot_entries(prompt) == ["- `a.txt`", "- `candidate.json`", "- `z-dir`"]


@pytest.mark.parametrize("stage", ["d", "i"])
def test_revision_input_reads_the_selected_line(tmp_path, stage):
    line = tmp_path / "campaign[2]" / "lines" / "run[3]"
    tag = f"{stage}2"
    write_files(line, {
        f"review/{tag}-request.md": "Revise the package\n",
        f"review/{tag}-findings.md": "Review findings\n",
        f"gates/{tag}-package.txt": "OVERALL PASS local package\n",
        f"gates/{tag}-audit.json": '{"audit": "local"}\n',
    })

    prompt = compose(line.parents[1], line, stage, 2)
    assert "\nOVERALL PASS local package\n" in prompt
    assert f'## 协调方独立重跑 {tag}-audit.json\n\n{{"audit": "local"}}\n' in prompt
