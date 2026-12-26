from ast import literal_eval
import builtins
import os
from pathlib import Path
import runpy
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


def make_line(campaigns, category, name, files):
    line = campaigns / category / "lines" / name
    for relative, content in files.items():
        path = line / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def report(campaigns):
    output = subprocess.check_output(
        [sys.executable, str(ROOT / "tools" / "campaign_health.py")],
        env={
            **os.environ,
            "LOOM_CAMPAIGNS": str(campaigns),
            "LOOM_DOCKER_DATA": str(campaigns),
            "LOOM_MODEL_URL": "",
        },
        encoding="utf-8",
    )
    return parse_report(output)


def parse_report(output):
    counts, details, problems = output.split("\n跑了超过", 1)[0].split("\n", 2)
    return literal_eval(counts.removeprefix("状态：")), details, problems


def test_empty_state_during_write_keeps_counts_and_stop_alert(tmp_path):
    make_line(tmp_path, "01-bugfix", "parked", {"STATE": "PENDING d1 author", "STOP": "paused"})
    make_line(tmp_path, "04-program-rebuild", "stopped", {"STATE": "PENDING d1 author", "STOP": ""})
    make_line(tmp_path, "04-program-rebuild", "writing", {"STATE": ""})

    counts, _, problems = report(tmp_path)

    assert counts == {"?": 1, "PARKED": 1, "STOP": 2}
    assert problems == "要处理的：\n  04/stopped 停着（STOP，没写理由）PENDING d1 author"


def test_04_counts_states_without_adding_unrelated_details(tmp_path):
    for category in ("01-bugfix", "04-program-rebuild"):
        make_line(tmp_path, category, "ready", {
            "STATE": "IDONE i1 audited=READY rc=0",
            "READY": "",
            "review/i1-READY": "",
        })
        make_line(tmp_path, category, "failed", {
            "STATE": "FAILED i1 rc=1 no-report",
            "review/d1-CONVERGED": "",
            ".retries": "2",
        })

    counts, details, problems = report(tmp_path)

    assert counts == {"FAILED i": 2, "READY": 2}
    assert details == "READY： ['01/ready']  | 收敛过的线： ['01/failed']"
    assert problems.splitlines() == [
        "要处理的：",
        "  01/failed FAILED FAILED i1 rc=1 no-report",
        "  01/failed 重试计数 2",
    ]


def test_paused_ready_04_line_alerts_without_changing_ready_precedence(tmp_path):
    make_line(tmp_path, "01-bugfix", "ready-stop", {
        "STATE": "IDONE i1 audited=READY rc=0",
        "READY": "",
        "STOP": "",
    })
    category = "04-program-rebuild"
    make_line(tmp_path, category, "ready-stop", {
        "STATE": "IDONE i1 audited=READY rc=0",
        "READY": "",
    })
    subprocess.run(
        ["bash", str(ROOT / "core/tools/pause_line.sh"), "ready-stop"],
        env={
            **os.environ,
            "LOOM_ROOT": str(tmp_path / category),
            "LOOM_CORE": str(ROOT / "core"),
            "LOOM_ADAPTER": str(ROOT / "adapters" / category),
        },
        check=True,
    )
    paused = tmp_path / category / "lines/ready-stop"
    assert (paused / "READY").is_file()
    assert (paused / "STOP").read_text(encoding="utf-8") == ""

    counts, details, problems = report(tmp_path)

    assert counts == {"READY": 2}
    assert details == "READY： ['01/ready-stop']  | 收敛过的线： 无"
    assert problems == "要处理的：\n  04/ready-stop 停着（STOP，没写理由）IDONE i1 audited=READY"

    (paused / "STOP").write_text("paused intentionally\n", encoding="utf-8")
    assert report(tmp_path) == (counts, details, "要处理的： 无")


@pytest.mark.parametrize(("category", "ready"), [
    ("01-bugfix", False),
    ("04-program-rebuild", False),
    ("04-program-rebuild", True),
])
def test_resume_before_stop_read_uses_resumed_state(tmp_path, monkeypatch, capsys, category, ready):
    files = {"STATE": "PENDING d1 author", "STOP": "maintenance\n"}
    if ready:
        files.update(STATE="IDONE i1 audited=READY rc=0", READY="")
    make_line(tmp_path, category, "resume-race", files)
    stop = tmp_path / category / "lines/resume-race/STOP"

    monkeypatch.setenv("LOOM_CAMPAIGNS", str(tmp_path))
    monkeypatch.setenv("LOOM_DOCKER_DATA", str(tmp_path))
    monkeypatch.setenv("LOOM_MODEL_URL", "")
    original_open = builtins.open

    def resume_before_open(path, *args, **kwargs):
        if path == str(stop):
            subprocess.run(
                ["bash", str(ROOT / "core/tools/resume_line.sh"), "resume-race"],
                env={
                    **os.environ,
                    "LOOM_ROOT": str(tmp_path / category),
                    "LOOM_CORE": str(ROOT / "core"),
                    "LOOM_ADAPTER": str(ROOT / "adapters" / category),
                },
                check=True,
                stdout=subprocess.DEVNULL,
            )
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", resume_before_open)
    runpy.run_path(str(ROOT / "tools/campaign_health.py"), run_name="__main__")
    assert not stop.exists()
    counts, _, problems = parse_report(capsys.readouterr().out)

    assert (counts, problems) == ({"READY" if ready else "PENDING d": 1}, "要处理的： 无")


@pytest.mark.parametrize(("category", "reason"), [
    ("01-bugfix", "maintenance"),
    ("04-program-rebuild", ""),
])
def test_unreadable_stop_keeps_other_lines_in_report(tmp_path, monkeypatch, capsys, category, reason):
    make_line(tmp_path, "01-bugfix", "unreadable", {
        "STATE": "PENDING d1 author",
        "STOP": "maintenance",
    })
    make_line(tmp_path, category, "control", {"STATE": "PENDING d1 author", "STOP": reason})
    unreadable = tmp_path / "01-bugfix/lines/unreadable/STOP"

    monkeypatch.setenv("LOOM_CAMPAIGNS", str(tmp_path))
    monkeypatch.setenv("LOOM_DOCKER_DATA", str(tmp_path))
    monkeypatch.setenv("LOOM_MODEL_URL", "")
    original_open = builtins.open

    def deny_stop_read(path, *args, **kwargs):
        if path == str(unreadable):
            raise PermissionError(path)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", deny_stop_read)
    runpy.run_path(str(ROOT / "tools/campaign_health.py"), run_name="__main__")
    counts, _, problems = parse_report(capsys.readouterr().out)

    assert "01/unreadable 停着（STOP，没写理由）" in problems
    if reason:
        assert counts == {"PARKED": 1, "STOP": 2}
        assert "01/control" not in problems
    else:
        assert counts == {"STOP": 2}
        assert "04/control 停着（STOP，没写理由）" in problems


def test_unreadable_04_state_keeps_stop_counts_and_alert(tmp_path, monkeypatch, capsys):
    make_line(tmp_path, "01-bugfix", "control", {"STATE": "PENDING d1 author", "STOP": "maintenance"})
    category = "04-program-rebuild"
    make_line(tmp_path, category, "stopped", {"STATE": "PENDING d1 author", "STOP": ""})
    make_line(tmp_path, category, "ready", {"STATE": "IDONE i1 audited=READY rc=0", "READY": "", "STOP": ""})
    make_line(tmp_path, category, "unknown", {"STATE": "PENDING d1 author"})
    unavailable = {
        str(tmp_path / category / "lines" / name / "STATE")
        for name in ("stopped", "ready", "unknown")
    }

    monkeypatch.setenv("LOOM_CAMPAIGNS", str(tmp_path))
    monkeypatch.setenv("LOOM_DOCKER_DATA", str(tmp_path))
    monkeypatch.setenv("LOOM_MODEL_URL", "")
    original_open = builtins.open

    def deny_state_read(path, *args, **kwargs):
        if path in unavailable:
            raise PermissionError(path)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", deny_state_read)
    runpy.run_path(str(ROOT / "tools/campaign_health.py"), run_name="__main__")
    counts, _, problems = parse_report(capsys.readouterr().out)

    assert counts == {"?": 1, "PARKED": 1, "READY": 1, "STOP": 2}
    assert problems.splitlines() == [
        "要处理的：",
        "  04/ready 停着（STOP，没写理由）",
        "  04/stopped 停着（STOP，没写理由）",
    ]


def test_04_non_utf8_paths_keep_stop_alerts_and_state_counts(tmp_path, monkeypatch):
    make_line(tmp_path, "01-bugfix", "control", {"STATE": "PENDING d1 author", "STOP": "maintenance"})
    category = "04-program-rebuild"
    make_line(tmp_path, category, "stopped", {"STOP": ""})
    make_line(tmp_path, category, "pending", {"STATE": "PENDING d1 author"})
    make_line(tmp_path, category, "parked", {"STATE": "PENDING d1 author", "STOP": "maintenance"})
    lines = tmp_path / category / "lines"
    prompt = os.fsencode(lines / "stopped") + b"/caf\xe9"
    with open(prompt, "wb"):
        pass
    (lines / "stopped/STATE").write_bytes(b"RUNNING d1 author 12:00:00 prompt=" + prompt)
    (lines / "pending/STATE").write_bytes(b"PENDING d1 author \xff")
    (lines / "parked/STOP").write_bytes(b"maintenance for " + prompt)
    monkeypatch.setenv("PYTHONUTF8", "1")

    counts, _, problems = report(tmp_path)

    assert counts == {"PARKED": 2, "PENDING d": 1, "STOP": 3}
    assert problems == "要处理的：\n  04/stopped 停着（STOP，没写理由）RUNNING d1 author"
