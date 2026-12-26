"""Receipt-driven admission and release accounting for P19.

A worker may process a signed archive only while holding its work lock. Checks
and packaging are resumable at durable success receipts, never at launch marks.
Publishing is acknowledged separately by a revision-bound remote readback.
"""
from collections import Counter
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from p19_sampling import require, validate
from p19_rollout_set import row_map


ROLLOUT = frozenset('rollout/run-001/' + n for n in ('session.jsonl', 'submission.tar.gz', 'verify.json'))
EIGHT = ROLLOUT | {'task.tar', 'README.md', 'image.tar.gz', 'SHA256SUMS', 'task.json'}
SHA = re.compile('[a-f0-9]{64}')
REV = re.compile('[a-f0-9]{40}')


def _regular(path):
    s = path.lstat()
    require(stat.S_ISREG(s.st_mode) and path.resolve() == path.absolute()
            and s.st_nlink == 1, 'unsafe receipt')
    return s


def _read(path):
    before = _regular(path)
    body = path.read_bytes()
    after = _regular(path)
    require((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_dev, after.st_ino, len(body), after.st_mtime_ns), 'changed receipt')
    return body


@contextmanager
def claim(directory):
    """False means another worker is responsible. Never overwrite its status."""
    path = Path(directory) / 'work.lock'
    require(path.parent.resolve() == path.parent.absolute(), 'unsafe claim path')
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        require(os.path.samestat(os.fstat(fd), _regular(path)), 'changed work lock')
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            require(os.path.samestat(os.fstat(fd), _regular(path)), 'changed work lock')
            yield True
    finally:
        os.close(fd)


def receipt(logs, job):
    """Absent is the only safe launch state. A partial exit requires reconciliation."""
    require(re.fullmatch('[a-z0-9-]+', job), 'invalid job name')
    paths = {k: Path(logs) / (job + '.' + k) for k in ('started', 'rc', 'finished', 'out', 'fixture.py')}
    exists = {k for k, f in paths.items() if os.path.lexists(f)}
    if not exists:
        return 'absent'
    for k in exists:
        _regular(paths[k])
    if set(paths) != exists:
        return 'unsettled'
    require(_read(paths['started']).strip() and _read(paths['finished']).strip()
            and _regular(paths['fixture.py']).st_size > 0, 'empty execution evidence')
    code = _read(paths['rc']).strip()
    require(re.fullmatch(rb'-?(0|[1-9]\d*)', code), 'invalid exit code')
    return 'complete' if code == b'0' else 'failed'


def execute_once(logs, job, launch):
    """The caller holds the per-archive claim and the launcher creates an exclusive started receipt."""
    state = receipt(logs, job)
    if state == 'absent':
        rc = launch()
        state = receipt(logs, job)
        require(type(rc) is int and (rc == 0) == (state == 'complete'), 'inconsistent launch result')
    return state


def confirmed(root, proofs, logs, task, archive, source, quality):
    """Check delivery identity across repackaging. Only task.tar is rewritten to name its image."""
    validate(task, archive)
    require(set(source) == ROLLOUT | {'task.tar'} and source['task.tar'] == archive,
            'signed input identity mismatch')
    home = Path(root) / archive
    record = json.loads(_read(home / 'confirmed.json'))
    require(record['archive'] == archive and record['task'] == task, 'wrong packaged version')
    job = record['proof']
    require(receipt(logs, job) == 'complete', 'unsettled packaging job')
    proof = Path(proofs) / job / task
    admission = _read(proof / 'admission.json')
    delivery = _read(proof / 'delivery.json')
    require(record['admission'] == hashlib.sha256(admission).hexdigest()
            and record['delivery'] == hashlib.sha256(delivery).hexdigest(), 'changed packaging proof')
    gate = json.loads(admission)
    issue = json.loads(delivery)
    require(gate['identity'] == record['delivery'] and gate['archive'] == archive
            and gate['quality'] == quality and quality['archive'] == archive and quality['task'] == task
            and (quality['mode'] == 'reviewed' or
                 (quality['mode'] == 'not_sampled' and quality['sampled'] is False)),
            'different or unresolved review')
    files = record['files']
    require(set(files) == EIGHT and files == issue['files'] and source == issue['source']['files']
            and all(files[f] == source[f] for f in ROLLOUT), 'incomplete package or changed rollout')
    for f, h in files.items():
        path = home / task / f
        require(SHA.fullmatch(h) and path.resolve() == path.absolute()
                and path.is_file() and path.stat().st_size > 0, 'missing delivery file')
    # File digests are computed by the image roundtrip and again during transfer.
    return job


def released(manifest, readback, repo, revision, *, parent=None):
    """Return {task: signed archive} only when the private readback covers the entire pinned tree.

    The caller authenticates the readback and supplies the expected repository and revision.
    The two repository-level files are tracked separately from task payloads.
    """
    require(isinstance(manifest, bytes) and isinstance(readback, bytes), 'raw receipts required')
    batch = json.loads(manifest)
    mark = json.loads(readback)
    require(mark['repo'] == repo and mark['commit'] == revision and REV.fullmatch(revision)
            and mark['visibility'] == 'private' and mark['guest'] in (401, 403, 404)
            and not mark['removed'] and SHA.fullmatch(mark['tree_sha256']) and SHA.fullmatch(mark['read_sha256'])
            and mark['manifest'] == hashlib.sha256(manifest).hexdigest(), 'wrong remote readback')
    if parent is not None:
        require(REV.fullmatch(parent) and mark['previous'] == parent and parent != revision,
                'wrong release parent')
    tasks = {}
    sessions = set()
    count_files = 0
    counts = Counter()
    size = 0
    for row in batch['tasks']:
        task, digest, lane = row['task'], row['archive'], row['lane']
        validate(task, digest)
        require(re.fullmatch(task[4:6] + r'-[^/\\\x00]+', lane) and task not in tasks,
                'wrong lane or duplicate task')
        tasks[task] = digest
        counts[lane] += 1
        files = row_map(row, sessions)
        count_files += len(files)
        size += sum(entry['size'] for entry in files.values())
    require(tasks and len(tasks) == mark['tasks'] == batch['count']
            and counts == mark['counts'] == batch['counts'] and size == mark['size'] == batch['total']
            and mark['files'] == batch['n'] == count_files == mark['server_count'] - 2
            and mark['fetched'] + mark['reused'] == mark['server_count']
            and 0 <= mark['changed'] <= mark['fetched'] <= mark['server_count']
            and mark['reused'] >= 0 and mark['server_bytes'] >= size, 'incomplete remote readback')
    return tasks


def next_batch(published, candidates, now, *, capacity=26, minimum=15, max_wait=150):
    """Select the oldest ready archives without duplicating or replacing an existing task."""
    require(type(capacity) is int and 1 <= minimum <= capacity <= 31 and max_wait >= 0,
            'invalid batch limits')
    rows = []
    seen = set()
    for created, task, archive in candidates:
        validate(task, archive)
        require(task not in seen and 0 < created <= now, 'duplicate or invalid queue entry')
        seen.add(task)
        if task in published:
            require(published[task] == archive, 'published archive conflict')
            continue
        rows.append((created, task, archive))
    rows.sort()
    if not rows or (len(rows) < minimum and now - rows[0][0] < max_wait):
        return {}
    return {task: archive for _, task, archive in rows[:capacity]}
