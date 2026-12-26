"""目录验收使用镜像所在轮次的证据包，可以离线执行。"""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile

import pytest


CHECKER = Path(__file__).resolve().parents[1] / "tools" / "check_superset.py"


def _pack(path, members):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, "w:gz") as archive:
        for name, value in members.items():
            data = json.dumps(value).encode("utf-8")
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "example__sample"
    config = {"architecture": "amd64", "os": "linux",
              "rootfs": {"type": "layers", "diff_ids": []}}
    digest = hashlib.sha256(json.dumps(config).encode("utf-8")).hexdigest()
    config_name = digest + ".json"
    images = repo / "run-A" / "images" / ("sha256-" + digest)
    manifest = [{"Config": config_name, "RepoTags": ["example/sample:preview"], "Layers": []}]
    _pack(images / "image.tar.gz", {config_name: config, "manifest.json": manifest})
    (images / "sealed.json").write_text(json.dumps({
        "config_digest": "sha256:" + digest,
        "manifest_digest": "sha256:" + hashlib.sha256(json.dumps(manifest).encode("utf-8")).hexdigest(),
        "pipeline_tag": "preview",
    }), encoding="utf-8")
    (tmp_path / "inventory.json").write_text(json.dumps([
        {"repo": repo.name, "bytes": (images / "image.tar.gz").stat().st_size}
    ]), encoding="utf-8")
    return repo


def _write_evidence(run, commit="a" * 40):
    _pack(run / "records" / "evidence-bundle.tar.gz", {
        "contracts/spec.json": {
            "repo": {"url": "https://example.org/example/sample", "commit": commit},
            "probes": [{"command": "python3 --version"}],
        },
    })


def _check(repo, *python_args):
    return subprocess.run(
        [sys.executable, *python_args, CHECKER, repo],
        capture_output=True, text=True, timeout=15,
    )


def test_evidence_must_be_in_the_archive_run(repo):
    _write_evidence(repo / "run-B")

    result = _check(repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert any(
        line.startswith("FAIL 有 records/evidence-bundle.tar.gz") and "run-A" in line
        for line in result.stdout.splitlines()
    ), result.stdout
    assert "OVERALL FAIL" in result.stdout, result.stdout

    (repo / "run-B" / "records").rename(repo / "run-A" / "records")
    result = _check(repo)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OVERALL PASS" in result.stdout, result.stdout


def test_valid_sibling_evidence_cannot_mask_invalid_same_run_evidence(repo):
    _write_evidence(repo / "run-B")
    _write_evidence(repo / "run-A", commit="invalid")

    result = _check(repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FAIL contracts/spec.json 的 repo.commit" in result.stdout, result.stdout
    assert "OVERALL FAIL" in result.stdout, result.stdout


def test_missing_evidence_bundle_fails(repo):
    result = _check(repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FAIL 有 records/evidence-bundle.tar.gz" in result.stdout, result.stdout
    assert "OVERALL FAIL" in result.stdout, result.stdout


def test_directory_check_runs_without_network_or_external_commands(repo):
    _write_evidence(repo / "run-A")
    result = _check(repo, "-c", """
import runpy
import sys

blocked_events = []

def audit(event, args):
    if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn"}:
        blocked_events.append(event)
        raise RuntimeError(event)

sys.addaudithook(audit)
checker = sys.argv.pop(1)
try:
    runpy.run_path(checker, run_name="__main__")
finally:
    if blocked_events:
        raise RuntimeError(f"Unexpected network or external command: {blocked_events}")
""")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OVERALL PASS" in result.stdout, result.stdout
