from ast import literal_eval
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def make_line(campaigns, adapter, name):
    line = campaigns / adapter / "lines" / name
    line.mkdir(parents=True)
    (line / "STATE").write_text("PENDING d1 author\n", encoding="utf-8")
    return line


def report(campaigns):
    output = subprocess.check_output(
        [sys.executable, str(ROOT / "tools" / "campaign_progress.py")],
        env={**os.environ, "LOOM_CAMPAIGNS": str(campaigns)},
        encoding="utf-8",
    )
    body, counts = output.split("\n合计：", 1)
    sections = {}
    for line in body.splitlines():
        if line.startswith("    "):
            rows.append(line.split())
        elif line:
            category = line.split()[0]
            rows = sections[category] = []
    return sections, literal_eval(counts.strip())


def test_04_and_05_count_main_and_smoke_candidates(tmp_path):
    for adapter in ("04-program-rebuild", "05-spec-to-repo"):
        make_line(tmp_path, adapter, "sample")
        make_line(tmp_path, adapter, "sample-smoke")

    sections, counts = report(tmp_path)

    for category in ("04", "05"):
        assert sections[category] == [
            ["sample", "候选第1轮·作者"],
            ["sample-smoke", "⚙", "候选第1轮·作者"],
        ]
    assert counts == {"主线·候选": 2, "smoke·候选": 2}


def test_report_includes_every_formal_adapter(tmp_path):
    # Use the adapter manifests so a missing report entry cannot shrink the fixture.
    adapters = sorted(
        manifest.parent.name
        for manifest in (ROOT / "adapters").glob("*/ADAPTER.toml")
        if manifest.parent.name != "TEMPLATE"
    )
    assert adapters, "No formal adapter manifests found"
    for adapter in adapters:
        make_line(tmp_path, adapter, f"sample-{adapter}")

    sections, counts = report(tmp_path)

    expected = {adapter[:2]: [[f"sample-{adapter}", "候选第1轮·作者"]] for adapter in adapters}
    missing = expected.keys() - sections.keys()
    assert not missing, f"Missing campaign categories: {', '.join(sorted(missing))}"
    assert sections == expected
    assert counts == {"主线·候选": len(adapters)}


def test_stopped_candidates_resume_when_marker_is_removed(tmp_path):
    first = make_line(tmp_path, "08-ci-gates", "first")
    second = make_line(tmp_path, "08-ci-gates", "second")
    for line in (first, second):
        (line / "STOP").write_text("等待 CI 资源\n", encoding="utf-8")

    sections, counts = report(tmp_path)

    assert sections["08"] == [["first", "停止"], ["second", "停止"]]
    assert counts == {"停线": 2}

    (second / "STOP").unlink()
    sections, counts = report(tmp_path)

    assert sections["08"] == [["first", "停止"], ["second", "候选第1轮·作者"]]
    assert counts == {"停线": 1, "主线·候选": 1}


def test_empty_stop_marker_suspends_smoke_implementation(tmp_path):
    line = make_line(tmp_path, "08-ci-gates", "sample-smoke")
    (line / "STATE").write_text("PENDING i2 reviewer\n", encoding="utf-8")
    (line / "STOP").touch()

    sections, counts = report(tmp_path)

    assert sections["08"] == [["sample-smoke", "⚙", "停止"]]
    assert counts == {"停线": 1}

    (line / "STOP").unlink()
    sections, counts = report(tmp_path)

    assert sections["08"] == [["sample-smoke", "⚙", "实现第2轮·审计"]]
    assert counts == {"smoke·实现": 1}


def test_terminal_counts_are_shared_and_ready_takes_precedence(tmp_path):
    for suffix in ("", "-smoke"):
        ready = make_line(tmp_path, "04-program-rebuild", f"accepted{suffix}")
        (ready / "READY").touch()
        abandoned = make_line(tmp_path, "04-program-rebuild", f"rejected{suffix}")
        for line in (ready, abandoned):
            (line / "STOP").touch()
            (line / "review").mkdir()
            (line / "review" / "d1-ABANDON").touch()

    sections, counts = report(tmp_path)

    assert [row[:-1] for row in sections["04"]] == [
        ["accepted", "READY"],
        ["accepted-smoke", "⚙", "READY"],
        ["rejected", "ABANDON"],
        ["rejected-smoke", "⚙", "ABANDON"],
    ]
    assert counts == {"READY": 2, "ABANDON": 2}
