"""Bundle or run the Task's one Claude Code rollout and its verifier. Python 3.11+."""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess as sp
import sys
import tarfile
import tempfile
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
HEX = r"[0-9a-f]{64}"
PUBLIC = ("session.jsonl", "submission.tar.gz", "verify.json")
AGENT = "claude-code"
PLUGIN = '''from pathlib import Path
import os, json
from harbor.agents.base import BaseAgent
from harbor.agents.installed.claude_code import ClaudeCode

class RecordedClaude(ClaudeCode):
    def render_instruction(self, instruction):
        actual = super().render_instruction(instruction)
        # Harbor passes the rendered string through printf to claude's stdin.
        with Path(os.environ["FORGE_CLI_INPUT"]).open("xb") as f:
            f.write(actual.encode("utf-8"))
        return actual

class Submission(BaseAgent):
    @staticmethod
    def name():
        return "submission"
    def version(self):
        return "1"
    async def setup(self, environment):
        pass
    async def run(self, instruction, environment, context):
        src = Path(os.environ["FORGE_SUBMISSION"])
        for row in json.loads((src / "manifest.json").read_text())["entries"]:
            target = row["source"]
            item = src / row["path"]
            if item.is_dir():
                result = await environment.empty_dirs([target], chmod=True)
                if result is not None and result.return_code:
                    raise RuntimeError("Cannot initialize the submission directory")
                await environment.upload_dir(source_dir=item, target_dir=target)
            else:
                parent = str(Path(target).parent)
                if parent != "/":
                    await environment.ensure_dirs([parent], chmod=True)
                await environment.upload_file(source_path=item, target_path=target)
'''


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    need(path.is_file() and not path.is_symlink(), f"bad file {path.name}")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def pairs(items):
    obj = dict(items)
    need(len(items) == len(obj), "duplicate JSON key")
    return obj


def loads(data):
    return json.loads(data, object_pairs_hook=pairs, parse_constant=lambda x: need(False, x))


def read(p):
    need(p.is_file() and not p.is_symlink() and 0 < p.stat().st_size <= 16*1024**2, f"invalid JSON {p.name}")
    return loads(p.read_bytes())


def line(data):
    return (json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode()


def save(p, obj):
    with p.open("xb") as f:
        f.write(line(obj))


def identity(name):
    need(isinstance(name, str) and name.strip(), "missing Task name")
    return name.rsplit("/", 1)[-1]


def workspace_api(archive):
    # The source-only path never embeds a copy of the runner or calls load.sh.
    if not (HERE / "workspace/consumer.py").is_file():
        return None
    sys.path.insert(0,str(HERE))
    from workspace import consumer
    return consumer if consumer.is_workspace(archive) else None


def runners():
    scripts = {op + ".sh": ('#!/usr/bin/env bash\nset -euo pipefail\n'
               'here=$(cd -- "$(dirname -- "$0")" && pwd)\n'
               'exec python3 -I "$here/harbor_once.py" ' + op + ' "$@"\n').encode()
               for op in ("rollout", "eval")}
    return {**scripts, "harbor_once.py": Path(__file__).read_bytes()}


def embed(root):
    need((root / "pkg/task.toml").is_file(), "use the directory containing pkg/")
    for n, data in runners().items():
        p = root / n
        if p.exists() or p.is_symlink():
            need(not p.is_symlink() and p.read_bytes() == data, f"existing entry differs: {n}")
    for n, data in runners().items():
        p = root / n
        if not p.exists():
            with p.open("xb") as f:
                f.write(data)
        p.chmod(0o755 if n.endswith(".sh") else 0o644)


def inspect_archive(archive, target=None):
    workspace = workspace_api(archive)
    if workspace:
        return workspace.inspect(archive, target)
    required = runners()
    seen = set()
    name = None
    with tarfile.open(archive, "r:*") as t:
        for m in t:
            if m.isdir():
                continue
            n = m.name.removeprefix("./")
            p = Path(n)
            need(m.isfile() and n not in seen and not p.is_absolute() and ".." not in p.parts
                 and p.parts and str(p) == n, "unsafe or duplicate Task member")
            seen.add(n)
            if n in required:
                need(m.size == len(required[n]) and t.extractfile(m).read() == required[n],
                     f"unrecognized in-package entry {n}")
            if n == "pkg/task.toml":
                need(m.size < 1024**2, "oversized task.toml")
                name = tomllib.loads(t.extractfile(m).read().decode())["task"]["name"]
            if target and (p.parts[0] == "pkg" or n == "harbor.SHA256SUMS"):
                dest = target / p
                dest.parent.mkdir(parents=True, exist_ok=True)
                with t.extractfile(m) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out, length=1024**2)
                dest.chmod(0o755 if m.mode & 0o111 else 0o644)
    need(required.keys() <= seen and {"pkg/instruction.md", "pkg/environment/load.sh"} <= seen,
         "embed rollout.sh and eval.sh before freezing task.tar")
    identity(name)
    return name


def task_name(archive):
    return inspect_archive(archive)


def public(obj):
    # Keep visible CLI records, including tool I/O, system events, errors and usage.
    if isinstance(obj, dict):
        if obj.get("type") in ("thinking", "redacted_thinking", "thinking_delta", "signature_delta"):
            return {"type": "withheld_private_reasoning"}
        return {k: ("[REDACTED]" if k.lower() in ("authorization", "api_key", "x-api-key",
                  "access_token", "auth_token", "password", "thinking", "signature", "reasoning_content")
                    else public(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [public(v) for v in obj]
    return obj


_CLI_MARKER=re.compile(rb"(?i)(?:\bbearer\s+[a-z0-9_.-]{12,}|sk-(?:ant-)?[a-z0-9_-]{18,}|"
                       rb"-----BEGIN [A-Z ]*PRIVATE KEY-----)")


def _disk_check(raw,hit):
    """Reviewed CI labels contain the marker inside the word 'disk' (#406).

    Require one complete field with known boundaries. Keep scanning the rest of the same event,
    including subsequent matches. A prefix, suffix or unknown label fails closed.
    """
    i,j=hit.start()-2,hit.end()
    # Exact quoted fixture and inline documentation names. Keep the token
    # marker active for every string outside these observed boundaries.
    if i>=2 and raw[i:j]==b'disk-sparse-uses-blocks':
        return raw[i-2:i]==b'\\"' and raw[j:j+2]==b'\\"'
    if i>0 and raw[i:j] in (b'disk-directories-excluded-errors',b'task-synchronous-subtasks'):
        return raw[i-1:i]==raw[j:j+1]==b'\x60'
    if i>0 and raw[i:j]==b'disk-auto-excludes-dirs':
        # Literal fixture key, escaped listing rows, directory paths or inline code.
        before=raw[i-1:i]
        after=raw[j:j+1]
        if i>=2 and raw[i-2:i]==b'\\n':before=b'\\n'
        if after==b'\\':after=raw[j:j+2]
        return (before,after) in {
            (b'"',b'\\"'),(b'\x60',b'\x60'),(b' ',b','),(b' ',b'\\n'),
            (b'/',b'\\n'),(b'/',b' '),(b'\\n',b' ')}
    return (i>0 and raw[i-1:i] in (b',',b'"') and
            raw[i:j] in (b'disk-hardlinks-multiroot',b'disk-hardlink-repeated-root') and
            (raw[j:j+1] in (b',',b'"') or raw[j:j+2] in (b'\\"',b'\\n')))


def safe(raw):
    for hit in _CLI_MARKER.finditer(raw):
        need(_disk_check(raw,hit),"possible secret in CLI trace")


def checked_export_prefix(partial,complete):
    """Bind the unmodified short export to the first previously refused record."""
    n=0
    with partial.open('rb') as old, complete.open('rb') as new:
        for record in old:
            need(record.endswith(b'\n') and record==new.readline() and not _CLI_MARKER.search(record),
                 'export prefix mismatch')
            n+=1
        stopped=new.readline()
        need(n>=1 and _CLI_MARKER.search(stopped) is not None,'not a marker interruption')
        safe(stopped)
        event=loads(stopped)
        need(isinstance(event,dict) and event.get('type') in ('user','assistant'),
             'different interrupted event')
        return dict(prefix_lines=n,first_omitted_sha256=hashlib.sha256(stopped).hexdigest())


# The CLI passes a short-lived local IPC credential to its child processes.
# This projection is selected by the signed runtime digest. Historical audits
# reproduce the older projection, while admission checks apply to every version.
IPC_PROJECTION = "ipc-v1"
_IPC_FIELD_V1 = re.compile(rb'CLAUDE_CODE_MESSAGING_(?:TOKEN|SOCKET)(?:\s*=\s*|\\?"\s*:\s*\\?")')
# Child processes can print a Ruby Hash, a Python dict, or a quoted
# object nested in another JSON string. Consume the delimiter before "="
# can incorrectly match only the first character of "=>".
_IPC_FIELD = re.compile(
    rb"""CLAUDE_CODE_MESSAGING_(?:TOKEN|SOCKET)(?:\\*["'])?\s*(?:=>|=|:)\s*(?:\\*["'])?""")
_IPC_TOKEN = re.compile(rb'[0-9a-fA-F]{32}(?![a-zA-Z0-9_.+/=-])')
_IPC_SOCKET = re.compile(rb'/tmp/cc-socks/[0-9]{1,12}\.sock(?![a-zA-Z0-9_./-])')
_IPC_MASK = b'[REDACTED]'


def _ipc_bytes(data):
    # JSON may spell even an ASCII variable name or slash with escapes.
    if b'\\u00' in data or b'\\/' in data:
        try:
            return line(loads(data))
        except json.JSONDecodeError:
            pass
    return data


def check_ipc(data):
    """Reject unmasked assignments even in legacy public archives."""
    if b'CLAUDE_CODE_MESSAGING_' not in data and b'\\u00' not in data:
        return
    for raw in data.splitlines():
        content = _ipc_bytes(raw)
        for marker in _IPC_FIELD.finditer(content):
            start = marker.end()
            if content[start:start+2] == b'\\"':
                start += 2
            elif content[start:start+1] in (b'"', b"'"):
                start += 1
            need(content.startswith(_IPC_MASK, start) and
                 content[start+len(_IPC_MASK):start+len(_IPC_MASK)+1] in
                 (b'', b'"', b"'", b'\\', b' ', b',', b';', b'\t', b'}', b']'),
                 "local CLI credential in trace")


def _ipc_values(stream, *, mappings=True):
    # One extra streaming pass catches earlier echoes of the same value.
    field = _IPC_FIELD if mappings else _IPC_FIELD_V1
    values = set()
    with stream.open('rb') as src:
        for record in src:
            raw = _ipc_bytes(record)
            if b'messaging_socket_path' in raw:
                values.update(_IPC_SOCKET.findall(raw))
            for marker in field.finditer(raw):
                start = marker.end()
                if raw[start:start+2] == b'\\"':
                    start += 2
                elif raw[start:start+1] in (b'"', b"'"):
                    start += 1
                kind = _IPC_TOKEN if b'_TOKEN' in marker[0] else _IPC_SOCKET
                match = kind.match(raw, start)
                if match:
                    values.add(match[0])
            need(len(values) <= 16, 'ambiguous CLI credential capture')
    return sorted(values, key=len, reverse=True)


def _redact_ipc(data, values):
    content = _ipc_bytes(data)
    for value in values:
        content = content.replace(value, _IPC_MASK)
        data = data.replace(value, _IPC_MASK)
    if _ipc_bytes(data) != content:
        data = content
    check_ipc(data)
    safe(data)
    return data


# Only project the private path list in a mirrored root mount diagnostic.
# Never touch inputs, ordinary paths in tool results, assistant text or commands.
MOUNT_PROJECTION = "ipc-v1+mount-v1"
MAP_PROJECTION = "ipc-v2+mount-v1"
_ROOT_MOUNT = re.compile(
    r'(?:overlay on / type overlay \(|/[ \t]+overlay[ \t]+overlay[ \t]+)'
    r'(?:rw|ro),(?:[a-z_]+,){0,12}lowerdir='
    r'(?P<lower>(?P<base>/(?:[A-Za-z0-9._-]{1,96}/){1,5}forge-infra/'
    r'(?:[A-Za-z0-9._-]{1,96}/){1,6}overlay2/)l/[0-9A-Z]{26}'
    r'(?::(?P=base)l/[0-9A-Z]{26}){0,127}),upperdir='
    r'(?P<upper>(?P=base)(?P<id>[0-9a-f]{64})/diff),workdir='
    r'(?P<work>(?P=base)(?P=id)/work)(?:,[a-z_]+){0,16}\)?')


def _redact_overlay(data):
    if b'lowerdir=' not in data or b'overlay2' not in data:
        return data
    record=loads(data)
    if not isinstance(record,dict) or record.get('type')!='user':
        return data
    message=record.get('message')
    result=record.get('tool_use_result')
    if not isinstance(message,dict) or not isinstance(result,dict):
        return data
    blocks=message.get('content')
    if not isinstance(blocks,list) or len(blocks)!=1 or not isinstance(blocks[0],dict):
        return data
    block=blocks[0]
    content=block.get('content')
    if block.get('type')!='tool_result' or not isinstance(content,str):
        return data
    matches=[]
    for raw in content.split('\n'):
        hit=_ROOT_MOUNT.fullmatch(raw)
        if hit:
            mirrors=[k for k in ('stdout','stderr') if isinstance(result.get(k),str)
                     and raw in result[k].split('\n')]
            if len(mirrors)==1:
                matches.append((mirrors[0],hit))
    if len(matches)!=1:
        return data
    key,hit=matches[0]
    projected=data
    masked=hit[0]
    for part in ('lower','upper','work'):
        path=hit[part].encode('ascii')
        if projected.count(path)!=2:
            return data
        projected=projected.replace(path,_IPC_MASK)
        masked=masked.replace(hit[part],_IPC_MASK.decode('ascii'))
    block['content']=content.replace(hit[0],masked,1)
    result[key]=result[key].replace(hit[0],masked,1)
    # Byte-for-byte preservation of all other fields, regardless of CLI formatting.
    if loads(projected)!=record:
        return data
    safe(projected)
    return projected


# Linux can print the same root in both /proc/mounts and /proc/self/mountinfo.
# Limit this projection to the two recognized records in a single stdout capture.
_PROC_MOUNTS = re.compile(
    r'overlay / overlay rw,relatime,(lowerdir=.+/work),nouserxattr 0 0')
_PROC_INFO = re.compile(
    r'[0-9]{1,10} [0-9]{1,10} [0-9]{1,10}:[0-9]{1,10} / / rw,relatime '
    r'- overlay overlay rw,(lowerdir=.+/work),nouserxattr')


def _redact_proc_overlay(data):
    if b'lowerdir=' not in data or b'overlay2' not in data:
        return data
    record=loads(data)
    if not isinstance(record,dict) or record.get('type')!='user':
        return data
    message=record.get('message')
    result=record.get('tool_use_result')
    if not isinstance(message,dict) or not isinstance(result,dict):
        return data
    blocks=message.get('content')
    if not isinstance(blocks,list) or len(blocks)!=1 or not isinstance(blocks[0],dict):
        return data
    block=blocks[0]
    content=block.get('content')
    if (block.get('type')!='tool_result' or not isinstance(content,str) or
            result.get('stdout')!=content or result.get('stderr')!=''):
        return data
    if any(content.count(key)!=2 for key in ('lowerdir=','upperdir=','workdir=')):
        return data
    rows=[raw for raw in content.split('\n') if 'lowerdir=' in raw]
    if len(rows)!=2:
        return data
    mounts,info=_PROC_MOUNTS.fullmatch(rows[0]),_PROC_INFO.fullmatch(rows[1])
    if not mounts or not info or mounts[1]!=info[1]:
        return data
    # Inherit the root, layer count, path alphabet and shared overlay ID checks.
    hit=_ROOT_MOUNT.fullmatch('overlay on / type overlay (rw,'+mounts[1]+')')
    if not hit:
        return data
    projected=data
    masked=content
    for part in ('lower','upper','work'):
        path=hit[part].encode('ascii')
        if projected.count(path)!=4:
            return data
        projected=projected.replace(path,_IPC_MASK)
        masked=masked.replace(hit[part],_IPC_MASK.decode('ascii'))
    block['content']=result['stdout']=masked
    if loads(projected)!=record:
        return data
    safe(projected)
    return projected


def checked_mount_export(original,complete):
    """Prove that exactly one mirrored diagnostic changed, with no truncation."""
    from itertools import zip_longest
    from workspace import package
    for path in (original,complete):
        need(path.resolve()==path and path.is_file() and path.stat().st_nlink==1,
             'linked mount export')
    change=None
    with original.open('rb') as old, complete.open('rb') as new:
        for i,(before,after) in enumerate(zip_longest(old,new),1):
            need(before and after and before.endswith(b'\n') and after.endswith(b'\n'),
                 'mount export length differs')
            if before==after:
                continue
            need(i>1 and change is None and package.storage_material(before) and
                 _redact_proc_overlay(before)==after,'unreviewed mount export change')
            change=dict(masked_line=i,original_record_sha256=hashlib.sha256(before).hexdigest(),
                        projected_record_sha256=hashlib.sha256(after).hexdigest())
    need(change is not None, 'no mount export change')
    package.check_trace(complete)
    return dict(capture_lines=i,**change)


def export_stream(prompt, stream, dest, meta, *, redact_ipc=True, redact_mounts=False, redact_maps=True):
    need(prompt.is_file() and not prompt.is_symlink() and stream.is_file() and not stream.is_symlink(),
         "missing captured stdin or native claude-code.txt")
    text = prompt.read_bytes().decode("utf-8")
    need(text.strip(), "empty CLI input")
    header = dict(type="stdin", text=text, agent=AGENT, model=meta["model"], trial=meta["trial"],
                  task_name=meta["task_name"], archive_sha256=meta["archive_sha256"],
                  task_checksum=meta["task_checksum"], started_at=meta["started_at"])
    ipc = _ipc_values(stream, mappings=redact_maps) if redact_ipc else ()
    with dest.open("xb") as out, stream.open("rb") as src:
        safe(line(header))
        if redact_ipc:
            check_ipc(line(header))
            need(not any(value in line(header) for value in ipc), "local credential in CLI input")
        out.write(line(header))
        for raw in src:
            try:
                event = loads(raw)
            except json.JSONDecodeError:
                need(not raw.lstrip().startswith(b"{"), "broken native CLI event")
                event = None
            if not isinstance(event, dict) or not event.get("type"):
                data = line({"type": "cli_output", "text": raw.decode("utf-8")})
            else:
                visible = public(event)
                data = (raw if raw.endswith(b"\n") else raw + b"\n") if visible == event else line(visible)
            safe(data)
            if redact_ipc:
                data = _redact_ipc(data, ipc)
            if redact_mounts:
                data = _redact_proc_overlay(_redact_overlay(data))
            out.write(data)
    return audit_stream(dest, meta)


def audit_stream(path, meta):
    calls, results = set(), set()
    response = finish = init = 0
    session = None
    with path.open("rb") as f:
        header = loads(f.readline())
        need(header["type"] == "stdin" and header["text"].strip() and all(header[k] == meta[k] for k in
             ("agent", "model", "trial", "task_name", "archive_sha256", "task_checksum", "started_at")),
             "input/score identity mismatch")
        for i, raw in enumerate(f, 1):
            safe(raw)
            event = loads(raw)
            need(public(event) == event, "private data in exported stream")
            t = event["type"]
            need(t != "stdin", "multiple inputs")
            if t == "system" and event.get("subtype") == "init":
                init += 1
                session = event.get("session_id")
            if t in ("assistant", "user"):
                need(not finish, "events after final result")
                content = event["message"]["content"]
                if t == "assistant":
                    response += 1
                for block in content if isinstance(content, list) else []:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "tool_use":
                        k = block["id"]
                        need(k and k not in calls and block["name"] and "input" in block, "duplicate or invalid call")
                        calls.add(k)
                    if block.get("type") == "tool_result":
                        k = block["tool_use_id"]
                        need(k in calls and k not in results and "content" in block, "unmatched tool result")
                        results.add(k)
            if t == "result":
                finish += 1
                need(event.get("subtype") == "success" and event.get("is_error") is False
                     and (not session or session == event.get("session_id")), "unsuccessful CLI session")
    need(init == finish == 1 and response and calls == results, "incomplete CLI trace")
    return {"output_records": i, "tool_calls": len(calls), "input_sha256": hashlib.sha256(header["text"].encode()).hexdigest()}


def valid_score(score):
    return type(score) in (float, int) and 0 <= score <= 1


def validate(folder, archive_sha=None, name=None):
    need(folder.is_dir() and not folder.is_symlink() and {p.name for p in folder.iterdir()} == set(PUBLIC),
         "rollout/ must contain only session.jsonl, submission.tar.gz, verify.json")
    r = read(folder / "verify.json")
    need(r["valid"] is True and valid_score(r["reward"]) and r["agent"] == AGENT and r["model"]
         and r["trial"] and r["started_at"] and r["finished_at"] and r["harbor_version"],
         "invalid or unfinished trial")
    if archive_sha is not None:
        need(r["archive_sha256"] == archive_sha and r["task_name"] == name, "wrong frozen Task")
    for k in ("task_checksum", "trial_sha256", "reward_sha256", "verifier_log_sha256", "raw_cli_sha256"):
        need(re.fullmatch(HEX, r[k]), f"missing {k}")
    path = folder / "session.jsonl"
    need(sha(path) == r["session_sha256"], "trace/score hash mismatch")
    need(all(r[k] == v for k, v in audit_stream(path, r).items()), "CLI record counts or input differ")
    need(sha(folder / "submission.tar.gz") == r["submission_sha256"], "wrong submission")
    need(r["verifier_result"]["rewards"]["reward"] == r["reward"], "verifier result disagrees")
    return r

def contract(pkg):
    cfg = tomllib.loads((pkg / "task.toml").read_text())
    allowed = {"/logs/artifacts"}
    for entry in cfg.get("artifacts", []):
        if isinstance(entry, dict):
            need(entry.get("service") in (None, "main"), "cannot replay sidecar artifacts")
            entry = entry["source"]
        entry = entry.rstrip("/")
        p = Path(entry)
        need(p.is_absolute() and ".." not in p.parts and str(p) == entry and not entry.startswith("//")
             and entry != "/" and len(p.parts) > 1, "invalid declared submission path")
        allowed.add(entry)
    return allowed


def relative(n):
    p = Path(n)
    need(p.parts and not p.is_absolute() and ".." not in p.parts and str(p) == n
         and "\\" not in n and "\x00" not in n, "unsafe submission path")
    return p


def tree_hash(root):
    # Include the directory layout, all file bytes and executable bits.
    h = hashlib.sha256()
    items = [root]
    if root.is_dir():
        items.extend(sorted(root.rglob("*")))
    for p in items:
        need(not p.is_symlink() and (p.is_dir() or p.is_file()), "unsupported link or special artifact")
        h.update(line([str(p.relative_to(root)), "dir" if p.is_dir() else sha(p),
                       p.stat().st_mode & 0o111 if p.is_file() else 0]))
    return h.hexdigest()


def collected(trial, allowed):
    result = {}
    manifest = read(trial / "artifacts/manifest.json")
    for item in manifest:
        src = item["source"].rstrip("/")
        need(src in allowed and item.get("service") in (None, "main"), "undeclared source")
        if item["status"] == "empty" and src == "/logs/artifacts":
            continue
        need(item["status"] in ("ok", "empty") and src not in result, "artifact collection failed")
        dest = relative(item["destination"])
        need(dest.parts[0] == "artifacts" and len(dest.parts) > 1, "invalid artifact destination")
        p = trial / dest
        need(p.resolve() == p and p.exists(), "missing or linked artifact")
        result[src] = (p, tree_hash(p))
    need(result and allowed - {"/logs/artifacts"} <= result.keys(), "missing submission")
    return result


def pack_submission(trial, allowed, meta, dest):
    entries = []
    with tarfile.open(dest, "x:gz", compresslevel=4, dereference=True) as tar:
        for i, (src, (path, digest)) in enumerate(sorted(collected(trial, allowed).items())):
            n = "files/" + str(i)
            entries.append({"source": src, "path": n, "tree_sha256": digest})
            def portable(m):
                need(m.isfile() or m.isdir(), "unsupported artifact")
                m.uid = m.gid = 0
                m.uname = m.gname = ""
                m.mode &= 0o777
                return m
            tar.add(path, arcname=n, filter=portable)
        manifest = {k: meta[k] for k in ("trial", "archive_sha256", "task_name", "task_checksum")}
        raw = line(dict(manifest, entries=entries))
        item = tarfile.TarInfo("manifest.json")
        item.size = len(raw)
        tar.addfile(item, io.BytesIO(raw))


def unpack_submission(path, dest, allowed, name, archive_sha, *, directory_modes=False):
    dest.mkdir(mode=0o700)
    directories = {}
    seen, size = set(), 0
    with tarfile.open(path, "r|gz") as t:
        for m in t:
            p = relative(m.name)
            size += m.size
            need(p not in seen and (m.isfile() or m.isdir()) and size <= 64 * 1024**3
                 and (m.name == "manifest.json" or p.parts[0] == "files"), "unexpected submission member")
            seen.add(p)
            target = dest / p
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
                if directory_modes:
                    # Do not let the receiving host's umask open an originally
                    # private tree or hide traverse permissions on a shared one.
                    directories[target] = 0o700 | (m.mode & 0o055)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with t.extractfile(m) as src, target.open("xb") as out:
                    shutil.copyfileobj(src, out, length=1024**2)
                target.chmod(m.mode & 0o777)
    if directory_modes:
        # Keep the extraction root private. P19 exports explicit entries for
        # the workspace and every descendant directory, never for files/ itself.
        for folder in (dest / "files").rglob("*"):
            if folder.is_dir():
                need(folder in directories, "missing explicit submission directory")
                folder.chmod(directories[folder])
    man = read(dest / "manifest.json")
    need(man["task_name"] == name and (not archive_sha or man["archive_sha256"] == archive_sha),
         "submission is for another task version")
    sources = {}
    for i, r in enumerate(man["entries"]):
        src = r["source"]
        need(src in allowed and src not in sources and r["path"] == f"files/{i}", "bad submission mapping")
        need(tree_hash(dest / r["path"]) == r["tree_sha256"], "submission tree hash mismatch")
        sources[src] = r["tree_sha256"]
    need(sources and allowed - {"/logs/artifacts"} <= sources.keys()
         and {p.name for p in (dest / "files").iterdir()} == {str(i) for i in range(len(sources))},
         "submission does not cover the task contract")
    return man, sources


def checked_trial(job, name, agent, archive_sha, version):
    summary = read(job / "result.json")
    stats = summary["stats"]
    need(summary["finished_at"] and summary["n_total_trials"] == stats["n_completed_trials"] == 1
         and not any(stats.get(k, 0) for k in ("n_errored_trials", "n_cancelled_trials", "n_retries")),
         "expected one completed trial")
    result, = job.glob("*/result.json")
    trial = result.parent
    doc = read(result)
    v = trial / "verifier"
    reward, log = v / "reward.txt", v / "verifier.log"
    need(not (trial/"agent/exit-code.txt").exists(), "agent command failed")
    need(not doc.get("exception_info") and doc["task_name"] == name and doc["agent_info"]["name"] == agent
         and doc["trial_name"] == trial.name and doc["finished_at"] and doc["started_at"]
         and re.fullmatch(HEX, doc["task_checksum"]), "invalid trial identity")
    need(not (v / "invalid.json").exists() and log.stat().st_size and 0 < reward.stat().st_size < 128,
         "invalid verifier outcome")
    score = doc["verifier_result"]["rewards"]["reward"]
    need(valid_score(score) and float(reward.read_text()) == score, "invalid or inconsistent grade")
    meta = dict(task_name=name, task_checksum=doc["task_checksum"], archive_sha256=archive_sha,
                started_at=doc["started_at"], finished_at=doc["finished_at"], trial=trial.name,
                agent=agent, valid=True, reward=score, verifier_result=doc["verifier_result"],
                trial_sha256=sha(result), reward_sha256=sha(reward), verifier_log_sha256=sha(log),
                harbor_version=version)
    return trial, meta


def cli_mounts(work, env):
    """Provide an installed standalone CLI and a scoped local model socket to the solver only."""
    socket = Path(env["LOOM_SOLVE_SOCKET"])
    cli = shutil.which(env.get("LOOM_CLI","claude"), path=env["PATH"])
    need(socket.is_absolute() and socket.is_socket() and cli,"missing socket or Claude Code CLI")
    binary = Path(cli).resolve(strict=True)
    need(binary.is_file() and os.access(binary,os.X_OK),"executable required")
    launcher = work / "launch"
    launcher.write_text('#!/bin/sh\nset -eu\nexport ANTHROPIC_UNIX_SOCKET=/tmp/loom-dashscope.sock\n'
                        'export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 DISABLE_AUTOUPDATER=1 DISABLE_TELEMETRY=1\n'
                        'export CLAUDE_CODE_EFFORT_LEVEL=max CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1\n'
                        'exec /usr/local/bin/loom-claude --disallowedTools=Monitor "$@"\n')
    launcher.chmod(0o755)
    return [dict(type="bind", source=str(p),target=dst,read_only=True) for p,dst in (
            (launcher,"/usr/local/bin/claude"),(binary,"/usr/local/bin/loom-claude"),(socket,"/tmp/loom-dashscope.sock"))]

def execute(work, pkg, name, digest, version, submission=None, model=None):
    work.mkdir(parents=True, exist_ok=False, mode=0o700)
    (work / "forge_task_agent.py").write_text(PLUGIN)
    env = dict(os.environ, PYTHONPATH=str(work), PYTHONDONTWRITEBYTECODE="1", HARBOR_TELEMETRY="0")
    plugin = "forge_task_agent:" + ("Submission" if submission else "RecordedClaude")
    cmd = ["harbor", "run", "-p", str(pkg), "-a", plugin, "--force-build", "--jobs-dir", str(work),
           "--job-name", "job", "-n", "1", "-k", "1", "--max-retries", "0"]
    if submission:
        man, expected = unpack_submission(submission, work / "submitted", contract(pkg), name, digest)
        env["FORGE_SUBMISSION"] = str(work / "submitted")
    else:
        env["FORGE_CLI_INPUT"] = str(work / "stdin.txt")
        cmd += ["-m", model]
        if env.get("LOOM_SOLVE_SOCKET"):
            cmd += ["--mounts", json.dumps(cli_mounts(work, env))]

    with (work / "harbor.log").open("xb") as out:
        sp.run(cmd, check=True, stdout=out, stderr=sp.STDOUT, cwd=work, env=env)
    trial, meta = checked_trial(work / "job", name, "submission" if submission else AGENT, digest, version)
    if submission:
        need(man["task_checksum"] == meta["task_checksum"], "Harbor task checksum changed")
        got = collected(trial, contract(pkg))
        need({k: v[1] for k, v in got.items()} == expected, "replayed submission changed")
        meta.update(submission_sha256=sha(submission), source_trial=man["trial"])
    return trial, meta


def runs(root):
    need(root.is_dir() and not root.is_symlink(), "invalid rollout path")
    entries = list(root.iterdir())
    expected = [f"run-{i:03d}" for i in range(1, len(entries)+1)]
    need(entries and {p.name for p in entries} == set(expected), "expected consecutive run-001, run-002, ...")
    return expected


def validate_all(root, archive_sha=None, name=None):
    trials, result = set(), {}
    for run in runs(root):
        data = validate(root / run, archive_sha, name)
        need(data["trial"] not in trials, "repeated trial")
        trials.add(data["trial"])
        need(data["eval"]["reward"] == data["reward"] and data["eval"]["valid"] is True
             and data["eval"]["task_checksum"] == data["task_checksum"]
             and data["eval"]["source_trial"] == data["trial"]
             and data["eval"]["submission_sha256"] == data["submission_sha256"], "missing direct regrade")
        result[run] = data
    return result


def publish_run(root, work, pkg, name, digest, version, model):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if any(root.iterdir()):
        validate_all(root, digest, name)
    trial, meta = execute(work / "solve", pkg, name, digest, version, model=model)
    raw = trial / "agent/claude-code.txt"
    meta.update(model=model, raw_cli_sha256=sha(raw))
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp)
        session = stage / "session.jsonl"
        submission = stage / "submission.tar.gz"
        meta.update(export_stream(work / "solve/stdin.txt", raw, session, meta))
        pack_submission(trial, contract(pkg), meta, submission)
        meta.update(session_sha256=sha(session), submission_sha256=sha(submission))
        _, check = execute(work / "eval", pkg, name, digest, version, submission=submission)
        need(meta["reward"] == check["reward"], "replayed score differs")
        def read_cases(trial_dir):
            rows = read(trial_dir / "verifier" / "ctrf.json")["results"]["tests"]
            pairs = sorted((t["name"], t["status"]) for t in rows)
            need(pairs and all(n and st in {"passed","failed","skipped","pending","other"} for n,st in pairs), "missing test results")
            return pairs
        pair = read_cases(trial)
        need(pair == read_cases(work/"eval"/"job"/check["trial"]), "replayed cases differ")
        meta["test_results"] = [{"name": n,"status": st} for n,st in pair]
        meta["eval"] = {k: check[k] for k in ("trial", "valid", "reward", "source_trial", "task_checksum",
                        "submission_sha256", "trial_sha256", "verifier_log_sha256")}
        save(stage / "verify.json", meta)
        validate(stage, digest, name)
        import fcntl
        fd = os.open(root, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            prior = validate_all(root, digest, name) if any(root.iterdir()) else {}
            need(all(v["trial"] != meta["trial"] for v in prior.values()), "trial already exists")
            dest = root / f"run-{len(prior)+1:03d}"
            stage.rename(dest)
        finally:
            os.close(fd)
    return dict(directory=str(dest), reward=meta["reward"], valid=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="op", required=True)
    subs.add_parser("embed").add_argument("root", type=Path)
    for op in ("rollout", "eval"):
        sub = subs.add_parser(op)
        sub.add_argument("--archive", type=Path, help="frozen task.tar (auto-detected beside this runner)")
        sub.add_argument("--private", type=Path, help="new directory for Harbor jobs")
        if op == "rollout":
            sub.add_argument("--model", default=os.environ.get("HARBOR_MODEL"))
            sub.add_argument("--out", type=Path, default=Path("rollout"))
        else:
            sub.add_argument("submission", type=Path)
    a = parser.parse_args()
    if a.op == "embed":
        embed(a.root)
        return
    if a.op == "rollout":
        need(a.model and "://" not in a.model and re.fullmatch(r"[a-zA-Z0-9._/:-]+", a.model), "set HARBOR_MODEL")
    os.environ["HARBOR_TELEMETRY"] = "0"
    if a.private:
        work = a.private.resolve()
        work.mkdir(parents=True, mode=0o700)
    else:
        work = Path(tempfile.mkdtemp(prefix="forge-trial-")).resolve()
    print("Private jobs", work, file=sys.stderr)
    archive = a.archive or next((p for p in (HERE / "task.tar", HERE.parent / "task.tar")
                                if p.is_file()), None)
    workspace = workspace_api(archive) if archive else None
    if workspace:
        need(a.op=="eval","workspace solve requires p19_author.py run and a signed permit")
        print(json.dumps(workspace.replay(archive,a.submission,work),ensure_ascii=False,allow_nan=False))
        return
    if archive:
        digest = sha(archive)
        name = inspect_archive(archive, work / "task")
        pkg = work / "task/pkg"
    else:
        digest = None
        pkg = HERE / "pkg"
        name = tomllib.loads((pkg / "task.toml").read_text())["task"]["name"]
    version = sp.check_output(["harbor", "--version"], text=True).strip()
    with (work / "load.log").open("xb") as out:
        sp.run(["bash", "environment/load.sh"], cwd=pkg, stdout=out, stderr=sp.STDOUT, check=True)
    if a.op == "eval":
        _, result = execute(work / "eval", pkg, name, digest, version, submission=a.submission.resolve())
    else:
        result = publish_run(a.out.resolve(), work, pkg, name, digest, version, a.model)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, tarfile.TarError, sp.CalledProcessError) as err:
        sys.exit(f"STOP {err}")
