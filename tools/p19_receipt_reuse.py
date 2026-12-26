"""Reuse immutable download receipts when advancing a private publication.

The index format stays one JSON file per path. A new or edited artifact must
still be fetched at the new revision. Unchanged paths can share only read-only
receipt files. The repository payloads themselves are never linked here.
"""
import errno
import hashlib
import json
import os
from pathlib import Path
import stat


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _path(folder, key):
    return folder / (hashlib.sha256(key.encode()).hexdigest() + '.json')


def _read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as f:
        meta = os.fstat(fd)
        _check(stat.S_ISREG(meta.st_mode) and meta.st_uid == os.getuid()
               and not meta.st_mode & 0o077 and meta.st_size <= 1024 * 1024,
               'expected a private regular receipt')
        raw = f.read(1024 * 1024 + 1)
        _check(len(raw) == meta.st_size and os.path.samestat(meta, path.lstat()),
               'receipt changed while reading')
        return raw, meta


def _publish(source, target, raw, meta):
    if not os.path.lexists(target):
        linked = False
        if stat.S_IMODE(meta.st_mode) == 0o400:
            try:
                os.link(source, target, follow_symlinks=False)
                linked = True
            except OSError as exc:
                if exc.errno not in (errno.EXDEV, errno.EMLINK, errno.EPERM, errno.EOPNOTSUPP):
                    raise
        if not linked:
            # Never change permissions of a previous publication. Make a sealed
            # copy once, then future revisions may link that copy.
            tmp = target.with_name('.receipt-' + os.urandom(16).hex())
            fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o400)
            try:
                with os.fdopen(fd, 'wb') as f:
                    f.write(raw)
                os.link(tmp, target, follow_symlinks=False)
            finally:
                tmp.unlink()
    _check(_read(target)[0] == raw, 'different receipt already present')


def carry_forward(previous, destination, prior_tree, current_tree, changed, roots, expected):
    """Check all prior receipts against the sealed index before carrying any over."""
    previous, destination = Path(previous).absolute(), Path(destination).absolute()
    for folder in (previous, destination):
        meta = folder.lstat()
        _check(folder.resolve(strict=True) == folder and stat.S_ISDIR(meta.st_mode)
               and meta.st_uid == os.getuid() and not meta.st_mode & 0o077,
               'expected a private receipt directory')
    _check(not previous.samefile(destination), 'separate revisions required')
    pending = []
    hashes = []
    keep = set(current_tree) - set(changed) - set(roots)
    _check(keep <= set(prior_tree), 'unlisted new receipt')
    for key in prior_tree:
        source = _path(previous, key)
        raw, meta = _read(source)
        hashes.append(hashlib.sha256(raw).hexdigest())
        if key not in keep:
            continue
        row = json.loads(raw)
        _check(row['path'] == key and all(
            blob['Size'] == row['size'] and blob['Sha256'] == row['sha256']
            for blob in (prior_tree[key], current_tree[key])
        ), 'receipt identity mismatch')
        pending.append((source, destination / source.name, raw, meta))
    digest = hashlib.sha256(''.join(sorted(hashes)).encode()).hexdigest()
    _check(digest == expected, 'previous readback digest mismatch')
    for values in pending:
        _publish(*values)
    return len(pending)
