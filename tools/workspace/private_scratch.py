"""Small non-signable examples can use a fresh, memory-bounded workspace."""
from pathlib import Path
import os
import stat

from . import package
from .package import need


POLICY = Path(__file__).resolve().parents[1] / 'p19-station-example-scratch.json'
VERSION = 'example-tmpfs-v1'
MIN_MEMORY_MB = 4096
MAX_NODES = 16384
MAX_INPUT = 64 * 1024**2
SIZE = 256 * 1024**2
MOUNT = ('--tmpfs', f'/workspace:rw,nosuid,nodev,exec,size={SIZE},mode=0755')

# Run before restoring any files. Check the effective mount, not just the CLI.
CHECK = r"""
test "$(stat -fc %T /workspace)" = tmpfs
read -r block count < <(stat -fc '%S %b' /workspace)
test "$((block * count))" -eq 268435456
awk '$5=="/workspace" {
    n++
    if ($6 ~ /(^|,)rw(,|$)/ && $6 ~ /(^|,)nosuid(,|$)/ &&
        $6 ~ /(^|,)nodev(,|$)/ && $6 !~ /(^|,)noexec(,|$)/) ok++
} END {exit (n!=1 || ok!=1)}' /proc/self/mountinfo
"""


def enabled():
    if not os.path.lexists(POLICY):
        return False
    s = POLICY.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_uid == os.geteuid()
         and stat.S_IMODE(s.st_mode) == 0o600 and 0 < s.st_size <= 256
         and POLICY.resolve() == POLICY, 'invalid private scratch policy')
    need(package.read(POLICY) == {'version': VERSION}, 'unknown private scratch policy')
    return True


def eligible(root, memory_mb):
    return enabled() and memory_mb >= MIN_MEMORY_MB and within_limit(root)


def within_limit(root):
    """Bound traversal without following links. This is not a content check."""
    need(root.resolve() == root and root.is_dir(), 'invalid snapshot root')
    # The receiver independently hashes and validates the whole stream.
    # This estimate only decides whether to choose the smaller mount.
    size = nodes = 0
    pending = [root]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                nodes += 1
                s = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(s.st_mode):
                    pending.append(entry.path)
                else:
                    need(stat.S_ISREG(s.st_mode) and s.st_nlink == 1,
                         'unexpected private workspace entry')
                    size += (s.st_size + 4095) // 4096 * 4096
                if size > MAX_INPUT or nodes > MAX_NODES:
                    return False
    return True


def valid_example(observed):
    """Read old reports regardless of the current station setting."""
    if 'private_storage' not in observed:
        return observed.get('empty_anonymous_volume') is True
    return (observed['private_storage'] == VERSION
            and observed.get('empty_anonymous_volume') is False
            and observed.get('signable') is False
            and observed.get('arm') == 'submission'
            and observed.get('private_transfer') == 'exec-v1')
