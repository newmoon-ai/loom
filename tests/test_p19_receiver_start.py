"""Transient infrastructure recovery must stop at a provable pre-start failure."""
from pathlib import Path
import subprocess as sp
import sys
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'core/tools')]
import p19_host_versions as versions
import p19_receive as receiver


PING = b'ERROR: failed to build: NotFound: forwarding Ping: no such job abcde01234567890123456789\n'
COMMAND = ['docker', 'buildx', 'build', '--progress=plain', '--network=none', '--no-cache', '--load']


@pytest.fixture(autouse=True)
def backoff(monkeypatch):
    waits = []
    monkeypatch.setattr(receiver.time, 'sleep', waits.append)
    return waits


def attempt(tmp_path, monkeypatch, *, first=PING, code=1, repeat=False, changed=False,
            local=True, side_effect=None, wrong_cmd=False, timeout=False):
    runs = []
    def build(cmd, log, *, timeout=3600, env=None):
        assert timeout == 3600 and env == {'same': 'yes'} and cmd == COMMAND
        runs.append((cmd.copy(), log.name))
        if len(runs) == 1 or repeat:
            if side_effect in ('id', 'meta.json'):
                (tmp_path/side_effect).write_bytes(b'')
            if side_effect == 'symlink':
                (tmp_path/'id').symlink_to('absent')
            log.write(first)
            if times_out:
                raise sp.TimeoutExpired(cmd, 3600)
            raise sp.CalledProcessError(code, ['other'] if wrong_cmd else cmd)
        log.write(b'build OK\n')
    times_out = timeout
    monkeypatch.setattr(receiver.docker_admission, 'run', build)
    def go():
        receiver._build(COMMAND.copy(), tmp_path, {'same': 'yes'},
                        local_roundtrip=local, unchanged=lambda: not changed)
    return runs, go


def test_single_closed_build_failure_is_preserved(tmp_path, monkeypatch):
    runs, go = attempt(tmp_path, monkeypatch)
    go()
    assert len(runs) == 2 and runs[0] == runs[1]
    result = (tmp_path/'build.log').read_bytes()
    assert result.startswith(PING) and result.endswith(b'build OK\n')
    with pytest.raises(FileExistsError):
        go()
    assert len(runs) == 2


@pytest.mark.parametrize('bad', [
    {'first': b''}, {'first': PING[:-1]}, {'first': PING + PING},
    {'first': b'#1 resolving image\n' + PING}, {'first': PING + b'error\n'},
    {'first': PING.replace(b'Ping', b'Build')}, {'first': PING.replace(b'abcd', b'ABcd')},
    {'first': b'permission denied\n'}, {'first': b'failed to solve\n'},
    {'code': 75}, {'code': -9}, {'local': False}, {'changed': True}, {'wrong_cmd': True},
    {'side_effect': 'id'}, {'side_effect': 'meta.json'}, {'side_effect': 'symlink'},
    {'timeout': True},
])
def test_unsettled_or_different_failure_is_not_replayed(tmp_path, monkeypatch, bad):
    runs, go = attempt(tmp_path, monkeypatch, **bad)
    with pytest.raises(sp.TimeoutExpired if bad.get('timeout') else sp.CalledProcessError):
        go()
    assert len(runs) == 1
    assert (tmp_path/'build.log').read_bytes() == bad.get('first', PING)


def test_duplicate_job_failure_is_terminal(tmp_path, monkeypatch):
    runs, go = attempt(tmp_path, monkeypatch, repeat=True)
    with pytest.raises(sp.CalledProcessError):
        go()
    assert len(runs) == 2
    assert (tmp_path/'build.log').read_bytes().count(PING) == 2


@pytest.mark.parametrize('bad', [
    None, 'id', 'metadata', 'timeout', 'progress', 'old-log', 'rewrite', 'tail',
    'before-delay', 'during-delay', 'third-loss', 'replaced-log', 'hardlink', 'permission', 'incomplete', 'exit-code',
])
def test_two_distinct_prebuild_refusals(tmp_path, monkeypatch, backoff, bad):
    output = tmp_path/'build.log'
    second = PING.replace(b'abcde', b'pqrst')
    attempts = []

    def delayed(seconds):
        backoff.append(seconds)
        if seconds == 45 and bad == 'replaced-log':
            prior = output.rename(tmp_path/'closed')
            output.write_bytes(prior.read_bytes())
        if seconds == 45 and bad == 'hardlink':
            (tmp_path/'other').hardlink_to(output)
        if seconds == 45 and bad == 'tail':
            with output.open('ab') as stream:
                stream.write(b'unrelated\n')

    def build(cmd, log, *, timeout=3600, env=None):
        attempts.append(cmd.copy())
        assert cmd == COMMAND and log.name == str(output) and timeout == 3600
        if len(attempts) == 1:
            log.write(PING)
            raise sp.CalledProcessError(1, cmd)
        if len(attempts) == 2:
            if bad == 'id':
                (tmp_path/'id').symlink_to('absent')
            if bad == 'metadata':
                (tmp_path/'meta.json').touch()
            if bad == 'timeout':
                raise sp.TimeoutExpired(cmd, 3600)
            if bad == 'progress':
                log.write(b'#1 load build definition\n')
            if bad == 'old-log':
                log.seek(0)
            if bad == 'rewrite':
                log.seek(0)
                log.write(b'X')
                log.seek(0, 2)
            if bad == 'permission':
                raise PermissionError()
            log.write(second[:-1] if bad == 'incomplete' else second)
            raise sp.CalledProcessError(75 if bad == 'exit-code' else 1, cmd)
        if bad == 'third-loss':
            log.write(PING.replace(b'abcde', b'uvwxy'))
            raise sp.CalledProcessError(1, cmd)
        log.write(b'done\n')

    def stable():
        return not (len(attempts) == 2 and
                    (bad == 'before-delay' or (bad == 'during-delay' and len(backoff) == 2)))

    monkeypatch.setattr(receiver.time, 'sleep', delayed)
    monkeypatch.setattr(receiver.docker_admission, 'run', build)
    def run():
        receiver._build(COMMAND.copy(), tmp_path, {}, local_roundtrip=True, unchanged=stable)
    if bad:
        with pytest.raises({'timeout': sp.TimeoutExpired, 'permission': PermissionError}.get(
                bad, sp.CalledProcessError)):
            run()
    else:
        run()
        assert output.read_bytes() == PING + receiver._REBUILD + second + receiver._REBUILD + b'done\n'
    assert backoff == ([10, 45] if bad in (None, 'third-loss', 'tail', 'during-delay', 'replaced-log', 'hardlink') else [10])
    assert len(attempts) == (3 if bad in (None, 'third-loss') else 2)


def probe(monkeypatch, slow, fault):
    env = {'PATH': '/cli'}
    seen = []
    def version(argv, *, stdin, stdout, stderr, env, timeout):
        assert argv in (['harbor', '--version'], ['docker', 'compose', 'version'])
        assert env == {'PATH': '/cli'}
        assert stdin == sp.DEVNULL and stdout == stderr == sp.PIPE
        seen.append((argv[0], timeout))
        if argv[0] == slow:
            if (fault == 'late' and timeout == 45) or fault == 'timeout':
                raise sp.TimeoutExpired(argv, timeout)
            if fault == 'perm':
                raise PermissionError()
            if fault == 'blank':
                return sp.CompletedProcess(argv, 0, stdout=b' ')
            if fault == 'exit':
                return sp.CompletedProcess(argv, 75, stdout=b'error')
        return sp.CompletedProcess(argv, 0, stdout=b'version')
    monkeypatch.setattr(versions.shutil, 'which', lambda k, path: None if k == slow and fault == 'missing' else k)
    monkeypatch.setattr(versions.sp, 'run', version)
    return seen, lambda: versions.check_versions(env)


@pytest.mark.parametrize('slow', ['harbor', 'docker', None])
def test_only_readonly_version_probe_waits_once_more(monkeypatch, slow, capsys):
    seen, go = probe(monkeypatch, slow, 'late')
    go()
    assert seen == [(c, t) for c in ('harbor', 'docker') for t in ((45, 90) if c == slow else (45,))]
    assert capsys.readouterr().err.count('infra_preflight_timeout') == int(slow is not None)


@pytest.mark.parametrize('fault,count', [('timeout', 2), ('missing', 0), ('blank', 1), ('exit', 1), ('perm', 1)])
def test_bad_version_probe_keeps_block(monkeypatch, fault, count):
    seen, go = probe(monkeypatch, 'harbor', fault)
    with pytest.raises(SystemExit, match='infra_preflight_failed'):
        go()
    assert len(seen) == count
    assert all(c == 'harbor' for c, t in seen)
