"""Read tracked material from a pinned, offline Git image without a guest interpreter.

The caller supplies a limited, noninteractive Git runner in the original
container. Only object IDs cross stdin. No tree is extracted or executed.
"""
from collections import Counter
import hashlib
from pathlib import PurePosixPath
import re

_MAX_INDEX = 16 * 1024 * 1024
_MAX_DATA = 32 * 1024 * 1024
# This expression is also used in images that do provide Python.
NOTICE_NAME = (
    r'(?:mit[._-]|bsd(?:[._-][23][._-]clause)?[._-]|apache(?:[._-]2(?:[.]0)?)?[._-])?'
    r'licen[cs]e(?:s|[._-].*)?|copying.*|copyright.*|notice(?:[._-].*)?|'
    r'unlicense|authors(?:[._-].*)?'
)
_NOTICE = re.compile(NOTICE_NAME, re.I)
_REVIEW = re.compile(r'do not use.{0,40}train|no (?:use for )?(?:ai|model) train|prohibit.{0,40}machin[e] learning', re.I)


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _oid(value):
    return isinstance(value, str) and re.fullmatch(r'(?:[a-f0-9]{40}|[a-f0-9]{64})', value)


def inventory(git, commit):
    """Return all tracked paths. Keep links and submodules in the count only."""
    _require(_oid(commit), 'expected a pinned revision')
    data = git(['ls-tree', '-rz', '--long', '--full-tree', commit], b'', _MAX_INDEX)
    _require(0 < len(data) <= _MAX_INDEX and data.endswith(b'\0'), 'incomplete Git tree')
    rows = {}
    for entry in data[:-1].split(b'\0'):
        head, sep, name = entry.partition(b'\t')
        path = name.decode('utf-8')
        _require(sep and all(part not in ('', '.', '..', '.git') for part in path.split('/'))
                 and path not in rows, 'invalid or repeated Git path')
        mode, kind, oid, size = head.decode('ascii').split()
        _require(_oid(oid) and len(oid) == len(commit), 'invalid object identity')
        if mode == '160000':
            _require(kind == 'commit' and size == '-', 'invalid submodule')
            rows[path] = None
            continue
        _require(mode in ('100644', '100755', '120000') and kind == 'blob' and
                 re.fullmatch('[0-9]{1,18}', size), 'invalid Git entry')
        rows[path] = None if mode == '120000' else (oid, int(size))
    return rows


def contents(git, rows, names):
    """Read the selected blobs once. Check order, size and Git identity."""
    selection = {}
    for name in names:
        _require(rows.get(name) is not None and name not in selection, 'expected a regular tracked file')
        oid, size = rows[name]
        _require(_oid(oid) and type(size) is int and 0 <= size <= _MAX_DATA, 'invalid blob request')
        selection[name] = (oid, size)
    if not selection:
        return {}
    limit = sum(size + len(oid) + len(str(size)) + 8 for oid, size in selection.values())
    _require(limit <= _MAX_DATA, 'material exceeds read budget')
    request = ''.join(oid + '\n' for oid, _ in selection.values()).encode('ascii')
    raw = git(['cat-file', '--batch'], request, limit)
    _require(len(raw) == limit, 'unexpected Git response length')
    cursor = 0
    bodies = {}
    for name, (oid, size) in selection.items():
        head = f'{oid} blob {size}\n'.encode('ascii')
        _require(raw.startswith(head, cursor), 'unexpected Git object')
        cursor += len(head)
        body = raw[cursor:cursor + size]
        cursor += size
        _require(raw[cursor:cursor + 1] == b'\n', 'incomplete Git object')
        cursor += 1
        algorithm = 'sha1' if len(oid) == 40 else 'sha256'
        actual = hashlib.new(algorithm, f'blob {size}\0'.encode('ascii') + body).hexdigest()
        _require(actual == oid, 'changed Git blob')
        bodies[name] = body
    return bodies


def notices(git, rows):
    """Match the normal license manifest and preserve training restrictions."""
    counts = Counter(PurePosixPath(name).suffix.lower() for name in rows)
    files, review, names = {}, [], []
    for path, item in rows.items():
        if not _NOTICE.fullmatch(PurePosixPath(path).name):
            continue
        if item is None or item[1] > 3 * 1024 * 1024:
            review.append(path)
            continue
        names.append(path)
    for name, body in contents(git, rows, names).items():
        text = body.decode('utf-8', 'replace')
        if _REVIEW.search(text) or text.encode('utf-8') != body:
            review.append(name)
        files[name] = dict(bytes=len(body), sha256=hashlib.sha256(body).hexdigest(), text=text)
    return dict(files=files, extensions=dict(counts), total=len(rows), review=review)
