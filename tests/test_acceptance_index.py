import os
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "acceptance_index.py"


@pytest.mark.parametrize("lane_source", ["environment", "argument"])
@pytest.mark.parametrize("use_loom_index", [False, True])
def test_explicit_output_uses_the_selected_lanes(tmp_path, lane_source, use_loom_index):
    lanes = tmp_path / "lanes"
    (lanes / "01-bugfix" / "delivery" / "batch" / "index-sample").mkdir(parents=True)
    output = tmp_path / "chosen.md"
    env_output = tmp_path / "env.md"
    env = os.environ.copy()
    env.pop("LOOM_LANES", None)
    env.pop("LOOM_INDEX", None)
    if use_loom_index:
        env["LOOM_INDEX"] = str(env_output)

    command = [sys.executable, str(SCRIPT)]
    if lane_source == "environment":
        env["LOOM_LANES"] = str(lanes)
    else:
        command.append(str(lanes))
    subprocess.run([*command, str(output)], env=env, check=True)

    assert "`index-sample`" in output.read_text(encoding="utf-8")
    assert not env_output.exists()
    assert not (lanes / "ACCEPTANCE-INDEX.md").exists()


@pytest.mark.parametrize("name", ["-h", "--help"])
def test_option_like_output_is_a_path(tmp_path, monkeypatch, name):
    lanes = tmp_path / "lanes"
    (lanes / "01-bugfix" / "delivery" / "batch" / "output-sample").mkdir(parents=True)
    monkeypatch.setenv("LOOM_LANES", "lanes")
    monkeypatch.setenv("LOOM_INDEX", "override.md")

    subprocess.run([sys.executable, str(SCRIPT), name], cwd=tmp_path, check=True)

    assert "`output-sample`" in (tmp_path / name).read_text(encoding="utf-8")
    assert not (tmp_path / "override.md").exists()
    assert not (lanes / "ACCEPTANCE-INDEX.md").exists()


@pytest.mark.parametrize("name", ["-h", "--help"])
@pytest.mark.parametrize("use_loom_index", [False, True])
def test_option_like_lane_root_is_a_path(tmp_path, monkeypatch, name, use_loom_index):
    lanes = tmp_path / name
    (lanes / "01-bugfix" / "delivery" / "batch" / "root-sample").mkdir(parents=True)
    monkeypatch.delenv("LOOM_LANES", raising=False)
    monkeypatch.delenv("LOOM_INDEX", raising=False)
    output = lanes / "ACCEPTANCE-INDEX.md"
    if use_loom_index:
        monkeypatch.setenv("LOOM_INDEX", "override.md")
        output = tmp_path / "override.md"

    subprocess.run([sys.executable, str(SCRIPT), name], cwd=tmp_path, check=True)

    assert "`root-sample`" in output.read_text(encoding="utf-8")


def test_environment_lanes_take_priority_with_two_arguments(tmp_path, monkeypatch):
    for name in ("env", "arg"):
        (tmp_path / name / "01-bugfix" / "delivery" / "batch" / f"{name}-sample").mkdir(parents=True)
    monkeypatch.setenv("LOOM_LANES", "env")
    monkeypatch.delenv("LOOM_INDEX", raising=False)

    subprocess.run([sys.executable, str(SCRIPT), "arg", "chosen.md"], cwd=tmp_path, check=True)

    index = (tmp_path / "chosen.md").read_text(encoding="utf-8")
    assert "`env-sample`" in index
    assert "`arg-sample`" not in index
