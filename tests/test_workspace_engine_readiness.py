"""Host readiness is checked without resubmitting any trial or model call."""
from pathlib import Path
import subprocess as sp
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import harbor,trial


@pytest.mark.parametrize('outcomes,tries,waits',[
    ([0],1,[]),
    ([1,0],2,[2]),
    ([None,1,None,0],4,[2,4,8]),
    ([None]*4,4,[2,4,8]),
    ([1]*4,4,[2,4,8]),
])
def test_probe_only_read_operations(outcomes,tries,waits,monkeypatch,capsys):
    results=list(outcomes)
    calls=[];pauses=[]
    monkeypatch.setenv('LOOM_SOLVE_KEY','synthetic-private')
    monkeypatch.setenv('DOCKER_HOST','unix:///private/test-only.sock')
    def fake(cmd,**kwargs):
        calls.append(cmd)
        assert kwargs['env']['DOCKER_HOST']=='unix:///private/test-only.sock'
        assert 'LOOM_SOLVE_KEY' not in kwargs['env']
        assert kwargs['timeout']<10
        assert all(kwargs[key] == sp.DEVNULL for key in ('stdin','stdout','stderr'))
        rc=results.pop(0)
        if rc is None:raise sp.TimeoutExpired(cmd,8,stderr=b'private-output')
        return sp.CompletedProcess(cmd,rc,stderr=b'private-output')
    monkeypatch.setattr(harbor.sp,'run',fake)
    monkeypatch.setattr(time,'sleep',pauses.append)
    if outcomes[-1]==0:
        harbor.engine_ready()
    else:
        with pytest.raises(RuntimeError,match='No trial was started'):
            harbor.engine_ready()
    assert calls==[['docker','info']]*tries and pauses==waits
    err=capsys.readouterr().err
    assert 'private' not in err


def test_not_installed_is_not_retried(monkeypatch):
    def missing(*_,**__):raise FileNotFoundError
    monkeypatch.setattr(harbor.sp,'run',missing)
    monkeypatch.setattr(time,'sleep',lambda n:pytest.fail('not a transient failure'))
    with pytest.raises(FileNotFoundError):harbor.engine_ready()


@pytest.mark.parametrize('changed',['unready','permit','archive','concurrent'])
def test_guard_precedes_claim(tmp_path,monkeypatch,changed):
    import socket
    from tempfile import TemporaryDirectory
    dest=tmp_path/'build'
    (dest/'payload').mkdir(parents=True)
    file=dest/'payload/task.tar'
    file.write_bytes(b'archive')
    line=tmp_path/'line';line.mkdir()
    key=harbor.sha(file);binding=dict(archive_sha256=key)
    base=line/'public-trials'/key
    monkeypatch.setattr(trial,'paths',lambda *args:(tmp_path,dest))
    monkeypatch.setattr(trial,'permit',lambda *args,**kw:{'approved':True})
    monkeypatch.setattr(harbor,'version',lambda:'0.23.0')
    monkeypatch.setattr(trial.package,'cached',lambda *_:None)
    monkeypatch.setattr(trial.package.toolchains,'selected',lambda *_:'test')
    monkeypatch.setattr(harbor,'control',lambda *args:pytest.fail('control ran'))
    def check():
        assert not base.exists()
        if changed=='unready':raise RuntimeError('not ready')
        elif changed=='permit':
            monkeypatch.setattr(trial,'permit',lambda *args,**kw:{'approved':False})
        elif changed=='archive':file.write_bytes(b'changed')
        elif changed=='concurrent':base.mkdir(parents=True)
    monkeypatch.setattr(harbor,'engine_ready',check)
    with TemporaryDirectory(dir='/tmp') as root, socket.socket(socket.AF_UNIX) as control:
        p=str(Path(root)/'u.sock')
        control.bind(p)
        for k,v in dict(LOOM_SOLVE_URL='http://localhost',LOOM_SOLVE_SOCKET=p,LOOM_SOLVE_KEY='fake',
                        LOOM_SOLVE_MODEL=trial.runner.MODEL).items():
            monkeypatch.setenv(k,v)
        with pytest.raises((FileExistsError,ValueError,RuntimeError)):
            trial.run(line,'v1',binding)
        assert not (base/'started.json').exists()
        assert not (base/'interruption.json').exists()
        assert not base.exists() or changed=='concurrent'
