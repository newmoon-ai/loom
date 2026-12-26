"""Run the documented quickstart twice, checking only the fixture in this tree."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/quickstart"


def test_packaged_quickstart_is_reproducible(tmp_path):
    record = json.loads((DEMO / "example.json").read_bytes())
    for name in ("first", "second"):
        output = tmp_path / name
        command = [sys.executable, "-ISB", str(DEMO / "demo.py"), str(output)]
        subprocess.run(command, cwd=tmp_path, check=True, timeout=60, capture_output=True)
        result = json.loads((output / "results.json").read_bytes())
        archive = output / "task.tar"
        actual = hashlib.sha256(archive.read_bytes()).hexdigest()
        assert actual == result["sha256"] == record["task_sha256"]
        assert set(result["controls"]) == {"starter", "partial", "reference"}
        for role, expected in record["controls"].items():
            row = result["controls"][role]
            assert row["passed"] == sum(row["cases"].values()) == expected["passed"]
            assert row["tests"] == len(row["cases"]) == record["checks"]
            assert row["reward"] == expected["reward"]
        with tarfile.open(archive, "r:") as task:
            names = {path.name for path in task if path.isfile()}
            assert {p for p in names if p.startswith("pkg/environment/")} == {
                "pkg/environment/Dockerfile", "pkg/environment/workspace/choose.py"}
            assert {"pkg/solution/solve.sh", "pkg/tests/test.sh", "pkg/tests/checks.py"} <= names
        repeat = subprocess.run(command, cwd=tmp_path, timeout=60, capture_output=True)
        assert repeat.returncode and hashlib.sha256(archive.read_bytes()).hexdigest() == actual
