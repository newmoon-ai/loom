"""The private copy keeps original bytes, child files and the scored trial together."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import p19_native_sessions as native


SID = "81993ad6-1831-45f2-ae1c-eb75279f2760"
OTHER = "61268b5d-d05f-4439-98b1-38868fbf7840"


def records(child=False):
    events = [
        dict(type="attachment", attachment={"type": "session_context"}),
        dict(type="api-request-shape", shape={"system": [], "tools": []}),
        dict(type="user", message={"content": "样例é"}),
        dict(type="api-request", id="first"),
        dict(type="api-request", id="repeat", base="first"),
        dict(type="assistant", requestRef="repeat", message={"content": [
            dict(type="thinking", thinking=""),
            dict(type="thinking", thinking="fixture"),
            dict(type="tool_use", id="tool", name="Read"),
        ]}),
        dict(type="user", message={"content": [
            dict(type="tool_result", tool_use_id="tool", content="fixture file"),
        ]}),
        dict(type="future-event", test_child=child),
    ]
    return b" \r\n\r\n".join(
        json.dumps(dict(row, sessionId=SID), ensure_ascii=False).encode()
        for row in events
    )


@pytest.fixture
def fixture(tmp_path):
    trial = tmp_path / "example_trial"
    scored = tmp_path / "scored"
    workspace = trial / "agent/sessions/projects/-workspace"
    directory = workspace / SID / "subagents"
    directory.mkdir(parents=True)
    (workspace / (SID + ".jsonl")).write_bytes(records())
    (workspace / (OTHER + ".jsonl")).write_bytes(b"unrelated")
    (directory / "agent-abc.jsonl").write_bytes(records(True))
    (directory / "agent-abc.meta.json").write_bytes(b"{}")
    log = trial / "agent/claude-code.txt"
    init = dict(type="system", subtype="init", session_id=SID, model="fixture")
    log.write_bytes(b"booting\n" + json.dumps(init).encode() + b"\n")
    scored.mkdir()
    (scored / native.SESSION).write_bytes(b"cli projection")
    (scored / native.SUBMISSION).write_bytes(b"original submission")
    meta = dict(agent="claude-code", valid=True, model=init["model"], trial=trial.name,
                raw_cli_sha256=native.digest(log), session_sha256=native.digest(scored / native.SESSION),
                submission_sha256=native.digest(scored / native.SUBMISSION),
                tool_calls=2, passed=2, tests=3, reward=2 / 3)
    (scored / native.VERIFY).write_text(json.dumps(meta, indent=2) + "\n")
    return trial, scored, tmp_path / "run-001", workspace


def checksums(run):
    path = run.parent / "SHA256SUMS"
    path.write_text("0" * 64 + "  task.tar\n" + "".join(
        f"{native.digest(f)}  rollout/{run.name}/{f.relative_to(run)}\n"
        for f in sorted(run.rglob("*")) if f.is_file()
    ))
    return path


def test_bytes_identity_no_fallback_and_no_overwrite(fixture):
    trial, scored, dest, _ = fixture
    before = {p: p.read_bytes() for p in scored.iterdir()}
    result = native.export(trial, scored, dest)
    assert result["compared_to_trial"] and result["session_id"] == SID
    assert result["requests_without_direct_reply"] == 1
    assert result["total_tool_calls"] == 2
    assert result["thinking_blocks"] == 2 and result["nonempty_thinking_blocks"] == 1
    assert (dest / native.SESSION).read_bytes() == records()
    assert (dest / "subagents/agent-abc.jsonl").read_bytes() == records(True)
    assert (dest / native.SUBMISSION).read_bytes() == before[scored / native.SUBMISSION]
    meta = before[scored / native.VERIFY]
    assert (dest / native.VERIFY).read_bytes() == meta.replace(
        native.digest(scored / native.SESSION).encode(), hashlib.sha256(records()).hexdigest().encode())
    assert {p: p.read_bytes() for p in scored.iterdir()} == before
    assert native.verify(dest, trial, checksums(dest))["compared_to_checksums"]
    with pytest.raises(ValueError):
        native.export(trial, scored, dest)


@pytest.mark.parametrize("fault", [
    "missing", "foreign", "link", "extra", "log", "scored_jsonl",
    "submission", "unknown_child", "wrong_trial", "projected", "broken",
])
def test_rejects_ambiguous_or_mismatched_sources(fixture, fault):
    trial, scored, dest, workspace = fixture
    primary = workspace / (SID + ".jsonl")
    if fault == "missing":
        primary.unlink()
    elif fault == "foreign":
        primary.write_bytes(records().replace(SID.encode(), OTHER.encode()))
    elif fault == "link":
        primary.rename(workspace / "other")
        primary.symlink_to(workspace / "other")
    elif fault == "extra":
        (workspace / SID / "subagents/agent-second.jsonl").write_bytes(records(True))
    elif fault == "log":
        (trial / "agent/claude-code.txt").write_bytes(b"wrong process")
    elif fault == "scored_jsonl":
        (scored / native.SESSION).write_bytes(b"stale source")
    elif fault == "submission":
        (scored / native.SUBMISSION).write_bytes(b"changed")
    elif fault == "unknown_child":
        (workspace / SID / "unexpected.jsonl").write_bytes(records())
    elif fault == "wrong_trial":
        p = scored / native.VERIFY
        p.write_bytes(p.read_bytes().replace(trial.name.encode(), b"other_trial"))
    elif fault == "projected":
        primary.write_bytes(b'{"type":"user","session_id":"custom","message":{"content":"x"}}')
    else:
        primary.write_bytes(records() + b"\nbroken")
    with pytest.raises(ValueError):
        native.export(trial, scored, dest)
    assert not dest.exists()


@pytest.mark.parametrize("file", [native.SESSION, native.SUBMISSION, native.VERIFY,
                                  "subagents/agent-abc.jsonl"])
def test_checksums_detect_any_changed_file(fixture, file):
    trial, scored, dest, _ = fixture
    native.export(trial, scored, dest)
    path = checksums(dest)
    f = dest / file
    f.write_bytes(f.read_bytes() + b"\n")
    with pytest.raises(ValueError):
        native.verify(dest, checksums=path)
    if file.startswith("subagents/"):
        with pytest.raises(ValueError):
            native.verify(dest, trial)


def test_cli_inspects_without_printing_messages(fixture):
    trial, scored, dest, _ = fixture
    native.export(trial, scored, dest)
    for args in [["inspect", dest / native.SESSION],
                 ["verify", dest, "--checksums", checksums(dest), "--trial", trial]]:
        out = subprocess.check_output([sys.executable, "-IB", native.__file__, *args])
        assert json.loads(out)["session_id"] == SID
        assert b"fixture" not in out and b"future-event" not in out
