"""Private guidance for grading when the solver has its own runtime mounts."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from workspace.prompt import contrast_focus, local_build_focus


@pytest.mark.parametrize("role", ["author", "reviewer"])
def test_scope_is_private_and_keeps_submission_checks(role):
    assert not contrast_focus("d2", role)
    note = contrast_focus("i1", role)
    assert "私有副本" in note and "共享临时目录" in note
    assert "交卷目录内的文件类型和越界检查照常执行" in note
    assert "/tmp/" not in note


@pytest.mark.parametrize("lane", ["02", "05", "07", "10"])
def test_cargo_output_advice_preserves_deliverables(tmp_path, lane):
    line = tmp_path / f"p19-{lane}-demo"
    (line / "in").mkdir(parents=True)
    spec = line / "in" / "dataset-review.json"
    spec.write_text(json.dumps({"task": line.name, "upstream_language": "rust"}))
    assert not local_build_focus(line, "d1")
    text = local_build_focus(line, "i1")
    assert "CARGO_TARGET_DIR" in text and "必交产物保持原位" in text
    assert "crate-type" in text
    spec.write_text(json.dumps({"task": line.name, "upstream_language": "ruby"}))
    assert "CARGO_TARGET_DIR" not in local_build_focus(line, "i1")
