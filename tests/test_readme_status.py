"""Check both README editions against one frozen, aggregate-only data snapshot."""
import csv
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "data"
COUNTS = ("tasks", "delivered_runs", "training_sessions")
LANES = [f"{number:02d}" for number in range(1, 11)]


def rows(filename):
    with (DATA / filename).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def metrics():
    return json.loads((DATA / "snapshot.json").read_text(encoding="utf-8"))


def visible(text):
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<details\b[^>]*>.*?</details>", "", text, flags=re.I | re.S)
    return re.sub(r"^(~~~|\x60\x60\x60).*?^\1\s*$", "", text, flags=re.M | re.S)


def check_table(text):
    """Require exactly one visible, ordered row per lane and a matching total."""
    lines = visible(text).splitlines()
    table = []
    for line in lines:
        if not re.match(r"^\|\s*\d\d\s", line):
            continue
        row = [x.strip() for x in line[1:-1].split("|")]
        assert line.endswith("|") and len(row) == 5
        assert row[0][3:].strip() and row[1]
        table.append((row[0][:2], *row[2:]))
    expected = [(item["pipeline"], *(format(int(item[k]), ",") for k in COUNTS))
                for item in rows("pipelines.csv")]
    assert table == expected, "The README mixes task counts and run counts, or omits a lane"
    snap = metrics()
    total = "| " + " | ".join(f"**{snap[k]:,}**" for k in COUNTS) + " |"
    assert sum(line.endswith(total) and str(snap["source_repositories"]) in line
               for line in lines) == 1
    for key in ("five_run_tasks", "one_run_tasks", "additional_reverified_sessions",
                "full_score_sessions"):
        assert f"{snap[key]:,}" in visible(text)
    assert f"{snap['training_sessions'] - snap['full_score_sessions']:,}" in visible(text)
    assert snap["snapshot"].replace("-", "/") in text


def check_merged_table(text):
    """Require one visible, ordered 6-column row per lane and a matching total."""
    lines = visible(text).splitlines()
    pipelines = rows("pipelines.csv")
    snap = metrics()
    table = []
    pct_sum = 0.0
    for line in lines:
        if not re.match(r"^\|\s*\d\d\s", line):
            continue
        row = [x.strip() for x in line[1:-1].split("|")]
        assert line.endswith("|") and len(row) == 6
        assert row[0][3:].strip()
        table.append((row[0][:2], row[1], row[2], row[3], row[4], row[5]))
    assert len(table) == len(pipelines), "The README omits or duplicates a lane"
    for got, item in zip(table, pipelines):
        lane, adapter_cell, req_cell, scoring_cell, tasks_cell, pct_cell = got
        expected_scoring = "`ratio`" if item["pipeline"] in {"04", "05"} else "`binary`"
        expected_adapter = f"adapters/{item['pipeline']}-{item['category']}/ADAPTER.toml"
        expected_pct = f"{int(item['tasks']) / snap['tasks'] * 100:.1f}%"
        assert lane == item["pipeline"]
        assert expected_adapter in adapter_cell
        assert "tools/workspace/lanes.json" in req_cell
        assert scoring_cell == expected_scoring
        assert tasks_cell == format(int(item["tasks"]), ",")
        assert pct_cell == expected_pct
        pct_sum += float(pct_cell[:-1])
    assert abs(pct_sum - 100.0) < 1e-9, f"Displayed percentages sum to {pct_sum}"
    total = f"| **{snap['tasks']:,}** | **100.0%** |"
    assert sum(line.endswith(total) and str(snap["source_repositories"]) in line
               for line in lines) == 1
    assert snap["snapshot"].replace("-", "/") in text


def test_snapshot_arithmetic_and_coverage():
    snap = metrics()
    pipelines = rows("pipelines.csv")
    tags = rows("languages.csv")
    assert [r["pipeline"] for r in pipelines] == LANES
    assert {r["pipeline"] + "-" + r["category"] for r in pipelines} == set(
        json.loads((ROOT / "tools/workspace/lanes.json").read_text(encoding="utf-8")))
    assert len({r["language"] for r in tags}) == len(tags)
    for group in (pipelines, tags):
        for key in COUNTS:
            assert sum(int(x[key]) for x in group) == snap[key]
        for x in group:
            assert 0 < int(x["source_repositories"]) <= int(x["tasks"])
            assert int(x["tasks"]) <= int(x["delivered_runs"]) <= int(x["training_sessions"])
    for key in ("full_score_runs", "full_score_sessions", "five_run_tasks"):
        assert sum(int(x[key]) for x in pipelines) == snap[key]
    for x in pipelines:
        assert int(x["delivered_runs"]) == int(x["tasks"]) + 4 * int(x["five_run_tasks"])
        extra = int(x["training_sessions"]) - int(x["delivered_runs"])
        assert 0 <= int(x["full_score_sessions"]) - int(x["full_score_runs"]) <= extra
        assert 0 <= int(x["full_score_runs"]) <= int(x["delivered_runs"])
    assert snap["tasks"] == snap["five_run_tasks"] + snap["one_run_tasks"]
    assert snap["tasks"] == snap["oracle_full_score"] == snap["empty_below_full_score"]
    assert snap["training_sessions"] == snap["delivered_runs"] + snap["additional_reverified_sessions"]
    assert re.fullmatch(r"[a-f0-9]{40}", snap["source_revision"])


@pytest.mark.parametrize("filename", ["README.md", "README.zh-CN.md"])
def test_readme_status(filename):
    text = (ROOT / filename).read_text(encoding="utf-8")
    if filename == "README.zh-CN.md":
        check_merged_table(text)
    else:
        check_table(text)
    anchors = set(re.findall(r'<details id="([^"]+)">', text))
    anchors.update(re.sub(r"\s+", "-", heading.lower())
                   for heading in re.findall(r"^#{2,3} (.+)$", text, flags=re.M))
    links = re.findall(r'(?:\]\(|(?:href|src|srcset)=")([^\s)"]+)', text)
    assert "docs/data/pipelines.csv" in links and "docs/data/languages.csv" in links
    for link in links:
        if link.startswith("#"):
            assert link[1:] in anchors
        elif not link.startswith("https://"):
            name, _, query = link.split("#", 1)[0].partition("?")
            path = ROOT / name
            assert not query or (query == "raw=true" and path.suffix == ".mp4"), link
            assert path.resolve().is_relative_to(ROOT) and path.exists(), link
            if path.suffix == ".svg":
                assert ET.parse(path).getroot().tag.endswith("}svg")


def test_readme_status_detects_drift_and_missing_rows():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    line = next(line for line in text.splitlines() if line.startswith("| 04 "))
    for bad in ("", line + "\n" + line, line.rsplit("|", 2)[0] + "| 0 |",
                "<!-- " + line + " -->", "~~~\n" + line + "\n~~~",
                "<details>\n" + line + "\n</details>"):
        with pytest.raises(AssertionError):
            check_table(text.replace(line, bad))
    zh_text = (ROOT / "README.zh-CN.md").read_text(encoding="utf-8")
    zh_line = next(line for line in zh_text.splitlines() if line.startswith("| 04 "))
    for bad in ("", zh_line + "\n" + zh_line, zh_line.rsplit("|", 2)[0] + "| 0.0% |",
                "<!-- " + zh_line + " -->", "~~~\n" + zh_line + "\n~~~",
                "<details>\n" + zh_line + "\n</details>"):
        with pytest.raises(AssertionError):
            check_merged_table(zh_text.replace(zh_line, bad))


if __name__ == "__main__":
    test_snapshot_arithmetic_and_coverage()
    for name in ("README.md", "README.zh-CN.md"):
        test_readme_status(name)
    test_readme_status_detects_drift_and_missing_rows()
    print("Both README editions match the ten pipelines and the data snapshot.")
