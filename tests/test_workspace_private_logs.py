from pathlib import Path
import hashlib
import json
import os
import subprocess as sp
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import package, private_logs as logs, private_transfer, receiver, runner, selftest_time


def launch_script(root):
    script = logs.SEND.replace("os.open('/logs', flags)", "os.open("+repr(str(root))+", flags)")
    assert script != logs.SEND
    return [sys.executable, '-I', '-S', '-B', '-c', script]


def emit(parts):
    body = logs.HEADER.pack(b'LGP1', *map(len, parts)) + b''.join(parts)
    return body + hashlib.sha256(body).digest()


def fixture(root, parts):
    d = root/'verifier'
    d.mkdir()
    for name, data in zip(logs.NAMES, parts, strict=True):
        (d/name).write_bytes(data)
    return d


@pytest.mark.parametrize('bad', ['symlink', 'mode', 'unknown', 'long', 'hardlink', 'ok'])
def test_exact_operator_opt_in(tmp_path, monkeypatch, bad):
    mark = tmp_path/'mark'
    monkeypatch.setattr(logs, 'POLICY', mark)
    assert logs.enabled() is False
    package.save(mark, {'version': logs.VERSION})
    mark.chmod(0o600)
    if bad == 'ok':
        assert logs.enabled() is True
        return
    if bad == 'mode':
        mark.chmod(0o644)
    if bad == 'symlink':
        mark.rename(tmp_path/'m')
        mark.symlink_to(tmp_path/'m')
    if bad == 'hardlink':
        os.link(mark, tmp_path/'alias')
    if bad == 'unknown':
        mark.write_text('{"version":"future"}')
    if bad == 'long':
        mark.write_bytes(b' '*300)
    with pytest.raises(ValueError):
        logs.enabled()


@pytest.mark.parametrize('parts', [
    [b'', b'', b''], [b'{}', b'1.000\n', bytes(range(256))*791],
    [b'x'*(logs.LIMIT-2), b'0', b'y'],
])
def test_local_binary_roundtrip(tmp_path, parts):
    fixture(tmp_path, parts)
    wire = logs._stream(launch_script(tmp_path), 10)
    assert wire == emit(parts)
    assert logs._decode(wire) == dict(zip(logs.NAMES, parts))


@pytest.mark.parametrize('other', ['missing', 'extra', 'large'])
def test_nonstandard_layout_only_requests_normal_copy(tmp_path, other):
    d = fixture(tmp_path, [b'{}', b'1', b'log'])
    if other == 'extra':
        (d/'invalid.json').write_bytes(b'{}')
    if other == 'large':
        (d/'verifier.log').write_bytes(b'#'*logs.LIMIT)
    if other == 'missing':
        (d/'reward.txt').unlink()
    wire = logs._stream(launch_script(tmp_path), 10)
    assert wire == b'other\n'
    assert logs._decode(wire) is None


@pytest.mark.parametrize('kind', ['symlink', 'directory', 'hardlink', 'fifo', 'parent'])
def test_invalid_special_files_are_fatal(tmp_path, kind):
    d = fixture(tmp_path, [b'{}', b'1', b'log'])
    target = d/'reward.txt'
    target.unlink()
    if kind == 'parent':
        target.write_text('1')
        d.rename(tmp_path/'old')
        d.symlink_to(tmp_path/'old')
    if kind == 'symlink':
        target.symlink_to(d/'ctrf.json')
    if kind == 'directory':
        target.mkdir()
    if kind == 'hardlink':
        os.link(d/'ctrf.json', target)
    if kind == 'fifo':
        os.mkfifo(target)
    with pytest.raises(ValueError, match='command failed'):
        logs._stream(launch_script(tmp_path), 10)


def test_child_limits():
    with pytest.raises(sp.TimeoutExpired):
        logs._stream([sys.executable, '-c', 'import time;time.sleep(3)'], .05)
    with pytest.raises(ValueError, match='oversize'):
        logs._stream([sys.executable, '-c', 'import sys;sys.stdout.buffer.write(b"!"*(2<<20))'], 10)
    with pytest.raises(ValueError, match='command failed'):
        logs._stream([sys.executable, '-c', 'print("other");raise SystemExit(1)'], 10)


def target(root):
    check = root/'check'
    check.mkdir()
    package.save(root/'diagnostic.json', {'kind':'private-example', 'signable':False})
    return check


@pytest.mark.parametrize('problem', ['digest', 'short', 'long', 'extra', 'badlength', 'magic', 'alias', 'child'])
def test_failed_stream_never_publishes_files(tmp_path, monkeypatch, problem):
    d = target(tmp_path)
    wire = emit([b'',b'1',b''])
    def fake(*args):
        if problem == 'child':
            raise sp.TimeoutExpired(['docker'], 2)
        return {'digest': wire[:-1]+bytes([wire[-1]^1]),
                'short': wire[:20], 'long': wire+b'x', 'extra': b'other\n\n',
                'badlength': logs.HEADER.pack(b'LGP1',2,0,0)+wire[16:],
                'magic': b'XXXX'+wire[4:], 'alias': wire}[problem]
    monkeypatch.setattr(logs, '_stream', fake)
    if problem == 'alias':
        (d/'.verifier-pending').symlink_to(tmp_path)
    with pytest.raises((ValueError, FileExistsError, sp.TimeoutExpired)):
        logs.collect('a'*64, d, 10)
    assert not (d/'verifier').exists()
    assert not (tmp_path/'reward.txt').exists()
    assert json.loads((d/'docker.steps.jsonl').read_text())['exit_code'] is None


@pytest.mark.parametrize('wrong', ['id','other','path','alias','signed'])
def test_output_scope_is_local_and_non_signable(tmp_path, monkeypatch, wrong):
    d = target(tmp_path)
    cid = 'a'*64
    if wrong == 'alias':
        (d/'verifier').symlink_to(tmp_path/'missing')
    if wrong == 'signed':
        (tmp_path/'diagnostic.json').write_text('{"kind":"private-example","signable":true}')
    if wrong == 'id':
        cid = '1'
    if wrong == 'other':
        (tmp_path/'diagnostic.json').write_text('{"kind":"real","signable":false}')
    if wrong == 'path':
        d = tmp_path
    monkeypatch.setattr(logs, '_stream', lambda *args: pytest.fail('must refuse before transfer'))
    with pytest.raises(ValueError):
        logs.collect(cid, d, 10)


@pytest.mark.parametrize('variant', ['private', 'legacy', 'malformed', 'disabled', 'judge_error', 'oracle', 'nop'])
def test_dispatch_scopes_and_timing(tmp_path, monkeypatch, variant):
    cid, iid = 'a'*64, 'sha256:'+'1'*64
    arm = variant if variant in ('oracle','nop') else 'submission'
    private = arm == 'submission'
    pkg = tmp_path/'pkg'
    pkg.mkdir()
    (pkg/'tests').mkdir()
    (pkg/'task.toml').write_text('[environment]\ncpus=1\nmemory_mb=500\n[agent]\ntimeout_sec=60\n[verifier]\ntimeout_sec=100\n')
    source = tmp_path/'source'
    source.mkdir()
    check = tmp_path/'check'
    answer = {'dir':source, 'hash':runner.native.tree_hash(source)} if private else None
    if private:
        package.save(tmp_path/'diagnostic.json', {'kind':'private-example', 'signable':False,
                     'workspace':answer['hash'], 'image':iid})
    calls = []
    parts = [b'{}', b'1\n', b'\0log\n']
    def docker(argv, **kwargs):
        calls.append(argv)
        if argv[-1] == '/tests/test.sh' and variant == 'judge_error':
            raise RuntimeError('judge failed')
        if argv[:2] == ['cp',cid+':/logs/verifier']:
            fixture(check, parts)
    monkeypatch.setattr(receiver, 'docker', docker)
    monkeypatch.setattr(receiver, '_launch', lambda *args: cid.encode())
    monkeypatch.setattr(receiver, 'read_score', lambda *args: 1)
    monkeypatch.setattr(runner, 'checked_cases', lambda *args: {})
    monkeypatch.setattr(private_transfer, 'upload', lambda *args: None)
    monkeypatch.setattr(private_transfer, 'compare', lambda fn,cid,k,h,*a: h)
    def opt_in():
        assert private
        return variant != 'disabled'
    monkeypatch.setattr(logs, 'enabled', opt_in)
    def stream(cmd, timeout):
        assert private and variant not in ('disabled','judge_error')
        assert cmd[:7] == ['docker','exec','--user','0:0','--workdir','/',cid]
        assert cmd[-5:] == ['-I','-S','-B','-c',logs.SEND]
        assert timeout == receiver._TRANSFER_LIMIT and str(tmp_path) not in repr(cmd)
        if variant == 'malformed':
            return b'bad'
        return b'other\n' if variant == 'legacy' else emit(parts)
    monkeypatch.setattr(logs, '_stream', stream)
    def run():
        return receiver.check_in_container(pkg,iid,arm,check,answer,private_example=private)
    if variant in ('judge_error','malformed'):
        with pytest.raises(RuntimeError if variant == 'judge_error' else ValueError):
            run()
        assert not (check/'observed.json').exists()
    else:
        observation = run()
        assert observation.get('private_logs') == (logs.VERSION if variant == 'private' else None)
        assert observation.get('signable') is (False if private else None)
        assert [p.read_bytes() for p in (check/'verifier'/n for n in logs.NAMES)] == parts
    assert calls[-1] == ['stop','-t','2',cid]
    assert sum(a[-1]=='/tests/test.sh' for a in calls)==1
    assert sum(a[:2]==['cp',cid+':/logs/verifier'] for a in calls)==int(variant not in ('private','malformed'))
    if variant == 'private':
        timer = json.loads((check/'docker.steps.jsonl').read_text())
        assert timer['exit_code']==0 and timer['step']=='private-read-logs'
        rows = [dict(step=k, elapsed=1, exit_code=0) for k in ('run','/tests/test.sh','stop')]
        rows.insert(2,timer)
        state, totals = selftest_time._step_log(b''.join((json.dumps(q)+'\n').encode() for q in rows))
        assert state=='complete' and totals['copy']==timer['elapsed']
