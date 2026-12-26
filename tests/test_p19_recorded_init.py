from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from p19_recorded_init import recorded_init_only  # noqa: E402

TASK = "p19-06-demo__sample"
INIT = dict(type="system", subtype="init", messaging_socket_path="/tmp/cc-socks/42.sock")
NEXT = dict(type="assistant", message="done")


def _make(root, *rows, run="run-001"):
    session = root / TASK / "rollout" / run / "session.jsonl"
    session.parent.mkdir(parents=True, exist_ok=True)
    data = b"".join((json.dumps(r).encode() if isinstance(r, dict) else r) + b"\n"
                    for r in rows)
    session.write_bytes(data)
    return session, hashlib.sha256(data).hexdigest()


def _allow(root, path, digest, *, task=TASK, review=None):
    return recorded_init_only(path, archive_root=root, task=task,
                              published_sha256=digest, reviewed_sha256=review or digest)


def test_published_first_run_can_be_read_without_edit(tmp_path):
    p, before = _make(tmp_path, INIT, NEXT)
    assert _allow(tmp_path, p, before)
    assert hashlib.sha256(p.read_bytes()).hexdigest() == before


@pytest.mark.parametrize("rows", [
    [NEXT], [INIT, INIT], [b"not a row"], [b"[]"], [b"null"],
    [INIT, b'{"value":"old","value":""}'],
    [dict(INIT, subtype="tool")], [dict(INIT, type="user")],
    [dict(INIT, messaging_socket_path=None)], [dict(INIT, messaging_socket_path=42)],
    [dict(INIT, messaging_socket_path="/tmp/cc-socks/123.sock.tmp")],
    [dict(INIT, messaging_socket_path="/tmp/cc-socks/1234567890123.sock")],
    [dict(INIT, messaging_socket_path="/tmp/cc-socks/４.sock")],
    [INIT, dict(NEXT, body=INIT["messaging_socket_path"])],
    [INIT, dict(NEXT, nested=dict(messaging_token="placeholder"))],
    [INIT, dict(NEXT, data="claude_code_messaging_socket")],
    [INIT, br'{"message":"\u0063laude_code_messaging_token"}'],
    [INIT, br'{"nested":["\/tmp\/cc-socks\/4242.sock"]}'],
])
def test_conflicting_metadata_remains_blocked(tmp_path, rows):
    p, h = _make(tmp_path, *rows)
    assert not _allow(tmp_path, p, h)


def test_matches_both_receipts_and_the_exact_file(tmp_path):
    p, h = _make(tmp_path, INIT)
    assert not _allow(tmp_path, p, h, review="0" * 64)
    assert not _allow(tmp_path, p, "1" * 64)
    assert not _allow(tmp_path, p, h, task="p19-04-demo__sample")
    assert not _allow(tmp_path, p, h, task="../" + TASK)
    assert not _allow(tmp_path / "different", p, h)
    p.write_bytes(p.read_bytes() + b"{}\n")
    assert not _allow(tmp_path, p, h)


def test_other_runs_and_symlinks_are_never_grandfathered(tmp_path):
    alt, h = _make(tmp_path, INIT, run="run-002")
    assert not _allow(tmp_path, alt, h)
    p = alt.parents[1] / "run-001" / "session.jsonl"
    p.parent.mkdir()
    p.symlink_to(alt)
    assert not _allow(tmp_path, p, h)


def test_a_directory_listing_is_not_a_second_socket(tmp_path):
    directory = "drwx------ 2 actor actor 64 Dec 18 03:45 cc-socks"
    entry = dict(type="user", message={"content": ["other\n" + directory + "\nmore"]})
    p, h = _make(tmp_path, INIT, entry)
    assert _allow(tmp_path, p, h)
    for altered in [directory + "/3.sock", directory + " x", "echo cc-socks", "/cc-socks"]:
        p, h = _make(tmp_path, INIT, dict(entry, message=altered))
        assert not _allow(tmp_path, p, h)
    p, h = _make(tmp_path, INIT, dict(entry, type="assistant"))
    assert not _allow(tmp_path, p, h)
