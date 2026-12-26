"""Exercise receipt routing through the batch CLI with local gate and rollout fixtures."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

BATCH_CHECK = Path(__file__).resolve().parents[1] / "tools" / "batch_check.py"
ARMS = ("solution", "empty", "determinism", "reverse")


class Batch:
    def __init__(self, root):
        self.root = root
        self.packages = root / "input packages"
        code = root / "code"
        tools = code / "tools"
        tools.mkdir(parents=True)
        self.env = dict(os.environ, CODE=str(code), LOOM_PY=sys.executable)
        self.write_tool(tools / "check_delivery.py", 'print("== 闸门版本 fixture\\nOVERALL PASS " + marker)\n')
        (tools / "leakscan.sh").write_text(
            'printf "LEAKSCAN PASS %s\\n" "$(basename "$(dirname "$1")")"\n', encoding="utf-8"
        )
        self.write_tool(tools / "run_arms.py", f"""
out.mkdir(parents=True)
for arm in {ARMS!r}:
    (out / arm).write_text(marker)
print("verdict=PASS " + marker)
""")
        self.write_tool(tools / "rollout.py", """
out.mkdir(parents=True)
(out / "attempt.txt").write_text(marker)
print(marker + " attempt1 reward=1 valid=True agent_end=success")
""")

    @staticmethod
    def write_tool(path, body):
        path.write_text(
            'import sys\n'
            'from pathlib import Path\n'
            'marker = Path(sys.argv[1]).parent.name\n'
            'if "--out" in sys.argv:\n'
            '    out = Path(sys.argv[sys.argv.index("--out") + 1])\n'
            + body,
            encoding="utf-8",
        )

    def package(self, batch_name, name):
        pkg = self.packages / batch_name / name
        pkg.mkdir(parents=True)
        content = ('[task]\nname="' + batch_name + '"\n').encode()
        (pkg / "task.toml").write_bytes(content)
        (pkg / "SHA256SUMS").write_text(hashlib.sha256(content).hexdigest() + "  task.toml\n")
        return pkg

    def run(self, *options, packages=None):
        return subprocess.run(
            [sys.executable, str(BATCH_CHECK), str((packages or self.packages).relative_to(self.root)),
             "--gates", "--rollout", "1", *options],
            cwd=self.root, env=self.env, text=True, capture_output=True, timeout=20,
        )


def assert_receipts(batch, out, packages, result):
    assert result.returncode == 0, result.stdout + result.stderr
    rows = json.loads(out.read_text(encoding="utf-8"))
    assert len(rows) == len(packages)
    expected = {str(pkg.relative_to(batch.root)): pkg.parent.name for pkg in packages}
    assert {row["pkg"] for row in rows} == expected.keys()
    dirs = {Path(row["receipt_dir"]) for row in rows}
    assert len(dirs) == len(rows)
    assert {receipt.parent for receipt in dirs} == {Path(str(out) + ".d")}
    assert len(list(Path(str(out) + ".d").rglob("rollout.txt"))) == len(rows)
    for row in rows:
        marker = expected[row["pkg"]]
        receipt = Path(row["receipt_dir"])
        assert str(receipt) in result.stdout
        assert row["fmt"] == row["leak"] == row["arms"] == "PASS"
        assert row["seal_drift"] == "0"
        assert row["rollout_rewards"] == [1.0]
        assert (receipt / "pkg.txt").read_text(encoding="utf-8").splitlines()[-1] == "OVERALL PASS " + marker
        assert (receipt / "leak.txt").read_text().strip() == "LEAKSCAN PASS " + marker
        assert (receipt / "arms.txt").read_text().strip() == "verdict=PASS " + marker
        assert (receipt / "rollout.txt").read_text().strip() == marker + " attempt1 reward=1 valid=True agent_end=success"
        assert (receipt / "rollout" / "attempt.txt").read_text() == marker
        for arm in ARMS:
            assert (receipt / "arms" / arm).read_text() == marker
    return {row["name"]: Path(row["receipt_dir"]) for row in rows}


@pytest.mark.parametrize("options", [(), ("--jobs", "2")], ids=["serial", "parallel"])
def test_same_name_receipts(tmp_path, options):
    batch = Batch(tmp_path)
    packages = [batch.package(label, "sample") for label in ("run-A", "run-B")]
    result = batch.run("--out", "summary.json", *options)
    assert_receipts(batch, tmp_path / "summary.json", packages, result)


def test_different_name_receipts(tmp_path):
    batch = Batch(tmp_path)
    packages = [batch.package("run-A", "sample-a"), batch.package("run-B", "sample-b")]
    result = batch.run("--out", "summary.json")
    dirs = assert_receipts(batch, tmp_path / "summary.json", packages, result)
    assert dirs == {pkg.name: tmp_path / "summary.json.d" / pkg.name for pkg in packages}


def test_duplicate_receipts_reserve_unique_package_names(tmp_path):
    batch = Batch(tmp_path)
    packages = [batch.package(label, "sample") for label in ("run-A", "run-B")]
    packages.append(batch.package("run-C", "receipt-1"))
    result = batch.run("--out", "summary.json", "--jobs", "2")
    dirs = assert_receipts(batch, tmp_path / "summary.json", packages, result)
    assert dirs["receipt-1"] == tmp_path / "summary.json.d" / "receipt-1"


def snapshot(packages):
    return {p.relative_to(packages): p.read_bytes() if p.is_file() else None
            for p in packages.rglob("*")}


def test_receipts_leave_inputs_read_only(tmp_path):
    batch = Batch(tmp_path)
    packages = [batch.package(label, "sample") for label in ("run-A", "run-B")]
    before = snapshot(batch.packages)
    result = batch.run("--out", "summary.json", "--jobs", "2")
    assert_receipts(batch, tmp_path / "summary.json", packages, result)
    assert snapshot(batch.packages) == before


def test_default_receipts_stay_outside_direct_input_package(tmp_path):
    batch = Batch(tmp_path)
    pkg = batch.package("run-A", "sample")
    before = snapshot(pkg)
    result = batch.run(packages=pkg)
    assert result.returncode == 0, result.stdout + result.stderr
    out, = pkg.parent.glob("batch-*.json")
    assert_receipts(batch, out, [pkg], result)
    assert snapshot(pkg) == before


def test_rejects_output_inside_input_package(tmp_path):
    batch = Batch(tmp_path)
    pkg = batch.package("run-A", "sample")
    before = snapshot(pkg)
    result = batch.run("--out", str(pkg / "summary.json"))
    assert result.returncode != 0
    assert "题包目录之外" in result.stderr
    assert snapshot(pkg) == before


def test_failed_workers_still_report_distinct_receipt_paths(tmp_path):
    batch = Batch(tmp_path)
    packages = [batch.package(label, "sample") for label in ("run-A", "run-B")]
    batch.env["LOOM_PY"] = str(tmp_path / "missing-python")
    result = batch.run("--out", "summary.json", "--jobs", "2")
    assert result.returncode == 1
    rows = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert len(rows) == len(packages)
    assert {row["pkg"] for row in rows} == {str(pkg.relative_to(tmp_path)) for pkg in packages}
    assert len({row["receipt_dir"] for row in rows}) == len(rows)
    for row in rows:
        assert "error" in row
        assert Path(row["receipt_dir"]).is_dir()
        assert row["receipt_dir"] in result.stdout
