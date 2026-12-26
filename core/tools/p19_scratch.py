"""Per-role host scratch space and a helper for the station's filesystem allowlist."""
import functools
import hashlib
import os
from pathlib import Path
import stat
import sys


def role_directory(line, role, parent=None):
    line = Path(line)
    if (role not in ('author', 'reviewer') or not line.is_dir() or
            line.resolve(strict=True) != line or line.parent.name != 'lines'):
        raise ValueError('expected a canonical line directory and role')
    root = Path(parent) if parent else line
    if (root.resolve(strict=True) != root or not root.is_dir() or
            root.stat().st_uid != os.getuid() or stat.S_IMODE(root.stat().st_mode) & 0o022):
        raise ValueError('scratch parent must be an operator-owned, private directory')
    binding = hashlib.sha256(os.fsencode(line) + b'\x00' + role.encode()).hexdigest()[:24]
    path = root / ('.p19-' + binding)
    path.mkdir(mode=0o700, exist_ok=True)
    s = path.lstat()
    if (not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid() or
            stat.S_IMODE(s.st_mode) != 0o700 or path.resolve(strict=True) != path):
        raise ValueError('unexpected scratch owner, path or permissions')
    return path


def runtime_directory(line, role, parent=None):
    """Keep the per-role root private even when a tool changes its own TMPDIR."""
    root = role_directory(line, role, parent)
    for index in range(64):
        work = root / ('w' + str(index))
        work.mkdir(mode=0o700, exist_ok=True)
        s = work.lstat()
        if (not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid()
                or work.resolve(strict=True) != work):
            raise ValueError('unexpected runtime directory identity')
        mode = stat.S_IMODE(s.st_mode)
        if mode == 0o700:
            return work
        if mode not in (0o711, 0o755):
            raise ValueError('unexpected runtime directory permissions')
        # A previous probe made its own files traversable. Never reuse that
        # directory, change its contents or grant it to a new child process.
    raise ValueError('no private runtime directory available')


def readback_leaf(line, role, parent):
    """The station grants access only to this role's leaf before confinement."""
    root = Path(parent)
    s = root.lstat()
    if (not root.is_absolute() or root.resolve(strict=True) != root or
            not stat.S_ISDIR(s.st_mode) or not (
                (s.st_uid == os.getuid() and stat.S_IMODE(s.st_mode) == 0o700) or
                (s.st_uid == 0 and stat.S_IMODE(s.st_mode) == 0o1777))):
        raise ValueError('unsafe local scratch parent')
    owner = root / ('.loom-readback-' + str(os.getuid()))
    owner.mkdir(mode=0o700, exist_ok=True)
    s = owner.lstat()
    if (owner.resolve(strict=True) != owner or not stat.S_ISDIR(s.st_mode) or
            s.st_uid != os.getuid() or stat.S_IMODE(s.st_mode) != 0o700):
        raise ValueError('unexpected local scratch owner or permissions')
    return role_directory(line, role, owner)


# These host programs can signal every process owned by a shared account.
# Keep the restriction local to the author/reviewer Landlock policy. It is
# independent of the test container's process namespace and cleanup utilities.
_HOST_BULK_TOOLS = ('pkill', 'killall', 'killall5', 'skill')
_HOST_BIN_DIRS = ('/bin', '/sbin', '/usr/bin', '/usr/sbin',
                  '/usr/local/bin', '/usr/local/sbin')
_EXECUTE = 1


def bulk_signal_paths(directories=_HOST_BIN_DIRS):
    """Resolve tool aliases, including systems where pkill points at pgrep."""
    result = set()
    for folder in directories:
        for name in _HOST_BULK_TOOLS:
            leaf = Path(folder) / name
            try:
                target = leaf.resolve(strict=True)
            except (FileNotFoundError, NotADirectoryError):
                continue
            if not stat.S_ISREG(target.lstat().st_mode):
                raise ValueError('unexpected process utility')
            result.add(target)
    return frozenset(result)


def _grant(path, access, allow, denied):
    if not access:
        return
    if not (access & _EXECUTE) or not any(
            path == d or path in d.parents for d in denied):
        allow(path, access)
        return
    # Inherited grants cannot be subtracted. Only split execution, preserving
    # directory listing, ordinary reads and the current data permissions.
    if access & ~_EXECUTE:
        allow(path, access & ~_EXECUTE)
    if path in denied:
        return
    if path.is_symlink() or not path.is_dir():
        raise ValueError('invalid process utility parent')
    for child in path.iterdir():
        if not child.is_symlink():
            _grant(child, _EXECUTE, allow, denied)


@functools.lru_cache(maxsize=1)
def _host_tools():
    return bulk_signal_paths()


def allow_outside(path, access, allow, excluded):
    """Split a station's existing broad rule. Never enumerate the excluded subtrees.

    The caller retains its usual symlink and access checks, then grants the exact
    private temp leaf. A parent directory may no longer be listed after splitting.
    """
    if path in excluded:
        return
    if any(path in blocked.parents for blocked in excluded):
        if path.is_symlink() or not path.is_dir():
            raise ValueError('cannot split a non-directory access rule')
        for child in path.iterdir():
            allow_outside(child, access, allow, excluded)
    else:
        _grant(path, access, allow, _host_tools())


def main():
    line, role = sys.argv[1:]
    if Path(os.environ['LOOM_ROOT']).resolve(strict=True) / 'lines' != Path(line).parent:
        raise ValueError('unexpected campaign')
    print(runtime_directory(line, role, os.environ.get('LOOM_P19_TMP_ROOT')))


if __name__ == '__main__':
    main()
