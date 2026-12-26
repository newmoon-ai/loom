"""Optional private, round-scoped transport for P19 author and reviewer traffic.

A local operator can provision a private AF_UNIX control socket in the lane
root. A missing, stale or invalid registration leaves the usual client intact.
An independent, opt-in solver service can provision a second identity for
the author round. A role-only registration cannot change the solver route.
No model requests travel over the registration sockets.
"""
from pathlib import Path
import json
import os
import re
import socket
import stat
import struct
import sys

CONTROL = '.p19-role.sock'
SCHEMA = 'p19-role-relay/v1'
SOLVE_CONTROL = '.p19-solve.sock'
SOLVE_SCHEMA = 'p19-solve-relay/v1'


def _check(ok):
    if not ok:
        raise ValueError('invalid role transport')


def _private(path, expected):
    info = path.lstat()
    _check(expected(info.st_mode) and info.st_uid == os.getuid()
           and not info.st_mode & 0o077)
    return (info.st_dev, info.st_ino)


def peer(sock):
    raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
    pid, uid, _ = struct.unpack('3i', raw)
    _check(uid == os.getuid() and pid > 0)
    return pid


def _registration(root, model, name, schema, field):
    _check(root.is_absolute() and root.resolve(strict=True) == root)
    _private(root, stat.S_ISDIR)
    path = root / name
    pin = _private(path, stat.S_ISSOCK)
    # Deep operator roots can exceed sockaddr_un.sun_path.
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_RDONLY)
    try:
        with socket.socket(socket.AF_UNIX) as control:
            control.settimeout(2)
            control.connect('/proc/self/fd/%d/%s' % (fd, name))
            pid = peer(control)
            _check(_private(path, stat.S_ISSOCK) == pin)
            with control.makefile('rb') as src:
                wire = src.readline(4097)
                _check(len(wire) <= 4096 and wire.endswith(b'\n'))
                config = json.loads(wire)
    finally:
        os.close(fd)
    _check(isinstance(config, dict) and set(config) == {'schema','root','model','pid',field,'token'})
    _check(config['schema'] == schema and config['root'] == str(root)
           and config['model'] == model and model and config['pid'] == pid)
    token = config['token']
    _check(isinstance(token, str) and re.fullmatch('[a-f0-9]{48}', token))
    return config


def registration(root, model):
    config = _registration(root, model, CONTROL, SCHEMA, 'port')
    token, port = config['token'], config['port']
    _check(type(port) is int and 1024 <= port <= 65535)
    return {'ANTHROPIC_BASE_URL': 'http://127.0.0.1:%d' % port,
            'ANTHROPIC_API_KEY': token, 'ANTHROPIC_AUTH_TOKEN': token}


def select(line, role, env):
    if env.get('LOOM_BATCH') != 'P19-checkpoint' or role not in ('author','reviewer'):
        return False
    root = line.parent.parent
    try:
        if not (root / CONTROL).is_socket():
            return False
        _check(line.parent.name == 'lines' and line.resolve(strict=True) == line)
        _check(str(root) == env.get('LOOM_ROOT'))
        config = registration(root, env.get('LOOM_MODEL'))
    except (OSError, ValueError, UnicodeError, RecursionError, AttributeError):
        return False
    # The Astra sidecar reports the sum of native input tokens over a
    # whole role, including cache reads, in its final usage event. A
    # resumed CLI would otherwise compact a *new* brief before handing
    # it to the sidecar. This threshold is for the outer CLI only. The
    # native model window, raw usage, and solver settings stay separate.
    if (env.get('LOOM_MODEL') == 'gpt-6.3-astra' and
            env.get('CLAUDE_CODE_MAX_CONTEXT_TOKENS') in (None, '', '262144')):
        config['CLAUDE_CODE_MAX_CONTEXT_TOKENS'] = '4194304'
    env.update(config)
    return True


def solve_registration(root, model):
    config = _registration(root, model, SOLVE_CONTROL, SOLVE_SCHEMA, 'endpoint')
    endpoint = config['endpoint']
    _check(isinstance(endpoint, str) and 0 < len(os.fsencode(endpoint)) < 108)
    path = Path(endpoint)
    _check(path.is_absolute() and path.resolve(strict=True) == path)
    _private(path.parent, stat.S_ISDIR)
    pin = _private(path, stat.S_ISSOCK)
    _check(path != root / CONTROL and path != root / SOLVE_CONTROL)
    # No HTTP request here. Check that the actual serving peer owns the
    # registration as well. This happens before the first model call.
    with socket.socket(socket.AF_UNIX) as probe:
        probe.settimeout(2)
        probe.connect(endpoint)
        _check(peer(probe) == config['pid'])
    _check(_private(path, stat.S_ISSOCK) == pin)
    return {'LOOM_SOLVE_SOCKET': endpoint, 'LOOM_SOLVE_KEY': config['token']}


def select_solver(line, role, env):
    """Bind only a new author dispatch. A stale service leaves both fields unchanged."""
    if role!='author' or env.get('LOOM_BATCH')!='P19-checkpoint':
        return False
    root = line.parent.parent
    try:
        if not (root / SOLVE_CONTROL).is_socket():
            return False
        _check(line.parent.name=='lines' and line.resolve(strict=True)==line)
        _check(str(root)==env.get('LOOM_ROOT'))
        _check(env.get('LOOM_SOLVE_MODEL')==env.get('LOOM_MODEL'))
        _check(all(env.get(k) for k in ('LOOM_SOLVE_KEY','LOOM_SOLVE_SOCKET')))
        config = solve_registration(root, env.get('LOOM_SOLVE_MODEL'))
    except (OSError, ValueError, UnicodeError, RecursionError, AttributeError, TypeError):
        return False
    env.update(config)
    return True


# Keep a single host-side probe from exhausting shared memory. The CLI
# reserves a large sparse address space, so do not cap RLIMIT_AS or time.
HOST_DATA_BYTES = 16 * 1024**3


def bound_host_data(role, env):
    """Lower only the current Linux role's soft data limit before exec."""
    if (sys.platform != "linux" or env.get("LOOM_BATCH") != "P19-checkpoint"
            or role not in ("author", "reviewer")
            or env.get("LOOM_P19_ROLE") != role):
        return None
    import resource
    soft, hard = resource.getrlimit(resource.RLIMIT_DATA)
    if soft != resource.RLIM_INFINITY and soft <= HOST_DATA_BYTES:
        return soft
    ceiling = HOST_DATA_BYTES if hard == resource.RLIM_INFINITY else min(hard, HOST_DATA_BYTES)
    resource.setrlimit(resource.RLIMIT_DATA, (ceiling, hard))
    return ceiling


# This is a per-command default for candidate experiments. Deliberately
# leave the CLI maximum and the whole round budget alone.
CANDIDATE_COMMAND_MS = 15 * 60 * 1000


def candidate_command_timeout(line, role, env):
    """Only specialize the stock timeout of a live private design round."""
    if (env.get('LOOM_BATCH') != 'P19-checkpoint'
            or role not in ('author', 'reviewer') or env.get('LOOM_P19_ROLE') != role
            or env.get('LOOM_BASH_DEFAULT_MS')
            or env.get('BASH_DEFAULT_TIMEOUT_MS') != '7200000'
            or line.parent.name != 'lines' or not line.name.startswith('p19-')
            or str(line.parent.parent) != env.get('LOOM_ROOT')):
        return None
    maximum = env.get('BASH_MAX_TIMEOUT_MS', '')
    if not re.fullmatch('[1-9][0-9]{0,11}', maximum):
        return None
    try:
        # Never change an implementation timeout, even if a stale STATE
        # survives a transition. A bad or changing state means no override.
        if (line.resolve(strict=True) != line or not (line / 'PUBLISH-HOLD').is_file()
                or os.path.lexists(line / 'author-trials/permit.json')
                or os.path.lexists(line / 'public-trials')):
            return None
        state = line / 'STATE'
        info = state.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_size > 8192
                or info.st_nlink != 1 or info.st_uid != os.getuid()):
            return None
        fd = os.open(state, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            if not os.path.samestat(info, os.fstat(fd)):
                return None
            parts = os.read(fd, 8193).decode().split()
        finally:
            os.close(fd)
        if (len(parts) < 3 or parts[0] != 'RUNNING' or parts[2] != role
                or not re.fullmatch('d[1-9][0-9]*', parts[1])):
            return None
    except (OSError, UnicodeError, RuntimeError):
        return None
    return min(CANDIDATE_COMMAND_MS, int(maximum))


def main():
    if len(sys.argv) < 4:
        raise SystemExit(2)
    limit = bound_host_data(sys.argv[2], os.environ)
    if limit is not None:
        print('host_data_limit_bytes=%d' % limit, file=sys.stderr, flush=True)
    ms = candidate_command_timeout(Path(sys.argv[1]), sys.argv[2], os.environ)
    if ms is not None:
        os.environ['BASH_DEFAULT_TIMEOUT_MS'] = str(ms)
        print('candidate_command_ms=%d' % ms, file=sys.stderr, flush=True)
    active = select(Path(sys.argv[1]), sys.argv[2], os.environ)
    if sys.argv[2]=='author':
        bound = select_solver(Path(sys.argv[1]), sys.argv[2], os.environ)
        print('solve_transport=' + ('dedicated' if bound else 'original'),
              file=sys.stderr, flush=True)
    print('role_transport=' + ('dedicated' if active else 'original'),
          file=sys.stderr, flush=True)
    # Preserve the full scope wrapper and CLI argv, inherited fds and process id.
    os.execvp(sys.argv[3], sys.argv[3:])


if __name__ == '__main__':
    main()
