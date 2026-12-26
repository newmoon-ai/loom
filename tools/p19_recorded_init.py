"""Re-check a reviewed CLI startup field on an immutable original rollout.

Only the original, published session can use this check. New submissions and
subsequent runs still go through the ordinary export checks. The two digests
must come from independent, trusted ledgers, never from the session or its
adjacent metadata. No file in the release is rewritten.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re


def _unique(pairs):
    item = {}
    for key, value in pairs:
        if key in item:
            raise ValueError("ambiguous session row")
        item[key] = value
    return item


_DIRECTORY_ROW = re.compile(
    r"drwx------ +[0-9]+ +[a-z0-9_-]+ +[a-z0-9_-]+ +[0-9]+ +"
    r"[A-Z][a-z]{2} +[0-9]{1,2} +[0-9]{2}:[0-9]{2} cc-socks"
)


def _other_socket_text(value) -> bool:
    """An ls directory name in existing tool output is not a socket path."""
    if isinstance(value, dict):
        return any(_other_socket_text(k) or _other_socket_text(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_other_socket_text(v) for v in value)
    if not isinstance(value, str) or "cc-socks" not in value.lower():
        return False
    return any("cc-socks" in line.lower() and not _DIRECTORY_ROW.fullmatch(line)
               for line in value.split("\n"))


def _valid_row(row: bytes) -> int:
    item = json.loads(row, object_pairs_hook=_unique)
    if not isinstance(item, dict):
        raise ValueError("expected an event")
    startup = int("messaging_socket_path" in item)
    if startup:
        path = item.pop("messaging_socket_path")
        if (item.get("type") != "system" or item.get("subtype") != "init"
                or not isinstance(path, str)
                or not re.fullmatch(r"/tmp/cc-socks/[0-9]{1,12}\.sock", path)):
            raise ValueError("unexpected startup metadata")
    other = json.dumps(item, ensure_ascii=False).lower().replace("\\/", "/")
    if "cc-socks" in other and (item.get("type") != "user" or _other_socket_text(item)):
        raise ValueError("unapproved socket metadata")
    if any(field in other for field in ("claude_code_messaging_", "messaging_socket_path",
                                         "messaging_token")):
        raise ValueError("unapproved IPC metadata")
    return startup


def recorded_init_only(session: Path, *, archive_root: Path, task: str,
                       reviewed_sha256: str, published_sha256: str) -> bool:
    """Check a canonical run-001 under the read-only archive root, fail closed."""
    if not (re.fullmatch(r"[a-f0-9]{64}", reviewed_sha256)
            and reviewed_sha256 == published_sha256
            and re.fullmatch(r"p19-(?:0[1-9]|10)-[A-Za-z0-9_.-]+", task)):
        return False
    expected = archive_root / task / "rollout" / "run-001" / "session.jsonl"
    if not expected.is_absolute() or expected != session:
        return False
    try:
        if expected.resolve(strict=True) != expected or not expected.is_file():
            return False
        digest = hashlib.sha256()
        startups = 0
        with expected.open("rb") as events:
            for row in events:
                digest.update(row)
                startups += _valid_row(row)
        return startups == 1 and digest.hexdigest() == published_sha256
    except (ValueError, KeyError, OSError, RuntimeError, TypeError):
        return False
