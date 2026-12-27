"""Export or verify one private Claude Code rollout without rewriting any JSONL.

Signed evaluation evidence stays in place. The source trial, the scored run
and the private export are different directories. No network access is used.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

SESSION = "session.jsonl"
SUBMISSION = "submission.tar.gz"
VERIFY = "verify.json"
UUID = re.compile(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}")
CHILD = re.compile(r"agent-[A-Za-z0-9_-]+\.jsonl")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def regular(path):
    require(path.is_file() and path.absolute() == path.resolve(), "expected an ordinary file")
    return path


def directory(path):
    require(path.is_dir() and path.absolute() == path.resolve(), "expected an ordinary directory")
    return path


def digest(path):
    with regular(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def identity(trial, meta):
    """Use the init event of the exact scored CLI stream, never mtime or a glob."""
    require(trial.name == meta["trial"] and meta["agent"] == "claude-code"
            and meta["valid"] is True, "not the scored Claude Code trial")
    log = regular(trial / "agent/claude-code.txt")
    require(digest(log) == meta["raw_cli_sha256"], "CLI digest mismatch")
    with log.open("rb") as f:
        for line in f:
            try:
                event = json.loads(line)
            except (UnicodeError, ValueError):
                continue  # CLI progress and stderr can share the output stream.
            if (isinstance(event, dict) and event.get("type") == "system"
                    and event.get("subtype") == "init"):
                sid = event.get("session_id")
                require(isinstance(sid, str) and UUID.fullmatch(sid)
                        and event.get("model") == meta["model"], "invalid CLI identity")
                return sid
    raise ValueError("no Claude Code init event in the scored trial")


def locate(trial, sid):
    root = directory(trial / "agent/sessions/projects/-workspace")
    main = regular(root / (sid + ".jsonl"))
    mapping = {SESSION: main}
    nested = root / sid
    require(not nested.is_symlink(), "linked session directory")
    if nested.exists():
        directory(nested)
        for child in sorted(nested.rglob("*")):
            require(not child.is_symlink(), "linked child entry")
            if child.suffix == ".jsonl":
                require(child.parent == nested / "subagents" and CHILD.fullmatch(child.name),
                        "unknown child log layout")
                mapping["subagents/" + child.name] = regular(child)
    return mapping


def describe(path, sid=None):
    """Count recorded events without emitting the content or filling in blanks."""
    counts = Counter()
    session_ids = set()
    requests, replies = set(), set()
    calls, results = set(), set()
    summary = hashlib.sha256()
    with regular(path).open("rb") as stream:
        for raw in stream:
            summary.update(raw)
            if not raw.strip():
                continue
            event = json.loads(raw)
            require(isinstance(event, dict) and isinstance(event.get("type"), str),
                    "invalid session event")
            if event.get("sessionId"):
                session_ids.add(event["sessionId"])
            kind = event["type"]
            counts["events"] += 1
            if kind == "api-request":
                requests.add(event["id"])
            if kind not in ("assistant", "user"):
                continue
            counts[kind] += 1
            if kind == "assistant" and event.get("requestRef"):
                replies.add(event["requestRef"])
            blocks = event["message"].get("content")
            if not isinstance(blocks, list):
                continue
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                if kind == "assistant" and block.get("type") == "tool_use":
                    calls.add(block["id"])
                elif kind == "user" and block.get("type") == "tool_result":
                    results.add(block["tool_use_id"])
                elif kind == "assistant" and block.get("type") == "thinking":
                    counts["thinking_blocks"] += 1
                    if (block.get("thinking") or "").strip():
                        counts["nonempty_thinking_blocks"] += 1
    require(len(session_ids) == 1, "missing or mixed session identity")
    actual = session_ids.pop()
    require(isinstance(actual, str) and UUID.fullmatch(actual) and (sid is None or sid == actual),
            "wrong session identity")
    require(counts["user"] and counts["assistant"], "missing conversation events")
    return dict(session_id=actual, sha256=summary.hexdigest(), bytes=path.stat().st_size,
                events=counts["events"], requests=len(requests),
                requests_without_direct_reply=len(requests - replies),
                tool_calls=len(calls), calls_without_results=len(calls - results),
                thinking_blocks=counts["thinking_blocks"],
                nonempty_thinking_blocks=counts["nonempty_thinking_blocks"])


def compare_checksums(run, checksums, paths):
    """Verify every file in this attempt, including the complete child file set."""
    require(re.fullmatch(r"run-[0-9]{3}", run.name), "invalid run name")
    prefix = "rollout/" + run.name + "/"
    expected = {}
    for line in regular(checksums).read_text(encoding="utf-8").splitlines():
        value, sep, path = line.partition("  ")
        require(sep and re.fullmatch(r"[a-f0-9]{64}", value), "invalid checksum entry")
        if path.startswith(prefix):
            rel = path[len(prefix):]
            require(rel not in expected, "duplicate checksum entry")
            expected[rel] = value
    require(paths == expected, "run differs from the supplied checksum list")


def verify(run, trial=None, checksums=None):
    """Check a downloaded run, optionally against the producing trial as well."""
    directory(run)
    require({p.name for p in run.iterdir()} in
            ({SESSION, VERIFY, SUBMISSION}, {SESSION, VERIFY, SUBMISSION, "subagents"}),
            "unexpected run files")
    meta = json.loads(regular(run / VERIFY).read_bytes())
    require(meta["valid"] is True and meta["agent"] == "claude-code", "invalid score record")
    main = describe(run / SESSION)
    require(main["sha256"] == meta["session_sha256"], "session digest mismatch")
    require(digest(run / SUBMISSION) == meta["submission_sha256"], "submission digest mismatch")
    sid = main["session_id"]
    paths = {SESSION: main["sha256"]}
    children = []
    if (run / "subagents").exists() or (run / "subagents").is_symlink():
        for child in sorted(directory(run / "subagents").iterdir()):
            require(CHILD.fullmatch(child.name), "unexpected subagent filename")
            data = describe(child, sid)
            rel = "subagents/" + child.name
            children.append(dict(path=rel, **data))
            paths[rel] = data["sha256"]
        require(children, "empty subagents directory")
    total = main["tool_calls"] + sum(c["tool_calls"] for c in children)
    require(total == meta["tool_calls"], "tool count differs from the scored CLI stream")
    if trial is not None:
        require(identity(directory(trial), meta) == sid, "different CLI session")
        originals = locate(trial, sid)
        require(paths == {p: digest(f) for p, f in originals.items()},
                "delivered JSONL differs from CLI files")
    if checksums is not None:
        compare_checksums(run, checksums, {
            **paths, SUBMISSION: meta["submission_sha256"], VERIFY: digest(run / VERIFY),
        })
    return dict(main, source_relative=sid + ".jsonl", subagents=children,
                compared_to_checksums=checksums is not None,
                total_tool_calls=total, compared_to_trial=trial is not None)


def export(trial, scored, destination):
    """Stage an unused run directory. Preserve each file's bytes and original source."""
    directory(trial)
    directory(scored)
    directory(destination.parent)
    require(not os.path.lexists(destination)
            and not any(destination.absolute().is_relative_to(path.resolve())
                        for path in (trial, scored)), "use a new, separate destination")
    original = regular(scored / VERIFY).read_bytes()
    meta = json.loads(original)
    sid = identity(trial, meta)
    mapping = locate(trial, sid)
    require(digest(scored / SESSION) == meta["session_sha256"], "old session changed")
    require(digest(scored / SUBMISSION) == meta["submission_sha256"], "old submission changed")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        staged = Path(temp) / "run"
        staged.mkdir(mode=0o700)
        for relative, src in {**mapping, SUBMISSION: scored / SUBMISSION}.items():
            target = staged / relative
            target.parent.mkdir(mode=0o700, exist_ok=True)
            with regular(src).open("rb") as inp, target.open("xb") as out:
                shutil.copyfileobj(inp, out, length=1024 * 1024)
            target.chmod(0o600)
        old = meta["session_sha256"].encode("ascii")
        require(original.count(old) == 1, "ambiguous session digest")
        new = digest(staged / SESSION)
        updated = original.replace(old, new.encode("ascii"))
        require(json.loads(updated) == dict(meta, session_sha256=new),
                "changed scoring evidence")
        (staged / VERIFY).write_bytes(updated)
        (staged / VERIFY).chmod(0o600)
        result = verify(staged, trial)
        require((scored / VERIFY).read_bytes() == original, "score changed during export")
        require(not os.path.lexists(destination), "destination already exists")
        staged.rename(destination)
    return dict(result, verify_sha256=hashlib.sha256(updated).hexdigest(),
                source_verify_sha256=hashlib.sha256(original).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="op", required=True)
    capture = commands.add_parser("export", help="copy original JSONL into a new private run")
    for key in ("trial", "scored", "destination"):
        capture.add_argument(key, type=Path)
    check = commands.add_parser("verify", help="check a native rollout directory")
    check.add_argument("run", type=Path)
    check.add_argument("--trial", type=Path)
    check.add_argument("--checksums", type=Path, help="trusted task SHA256SUMS")
    inspect = commands.add_parser("inspect", help="show counts and digest for one JSONL")
    inspect.add_argument("file", type=Path)
    opts = parser.parse_args()
    if opts.op == "export":
        result = export(opts.trial, opts.scored, opts.destination)
    elif opts.op == "verify":
        result = verify(opts.run, opts.trial, opts.checksums)
    else:
        result = describe(opts.file)
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
