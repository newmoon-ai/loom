"""Threaded test with fake transport. No request goes to an upstream server."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
import os
import socket
import sys
import tempfile
import threading
import pytest


ROOT=Path(__file__).resolve().parents[1]/'core/tools'
sys.path.insert(0,str(ROOT))
import p19_model_tls
from p19_initial_channels import initial_channels


@pytest.fixture
def channel(monkeypatch):
    stack=ExitStack()
    with stack:
        root=Path(stack.enter_context(tempfile.TemporaryDirectory(dir='/tmp'))).resolve()
        paths=[root/name for name in 'rsb']
        for path in paths:
            sock=stack.enter_context(socket.socket(socket.AF_UNIX))
            sock.bind(str(path))
            path.chmod(0o600)
        reports=[]
        probes=[]
        options=SimpleNamespace(fail=None)
        class Fake:
            def __init__(self,host,routes,observe,**kw):
                assert host=='test.invalid'
                self.routes=routes
                self.observe=observe
                self.sock=self
                self.closed=False
            def connect(self):
                assert len(self.routes)==1
                probes.append(self)
                self.observe(0,'probe',0)
                if self.routes[0]==options.fail:raise TimeoutError()
            def getpeercert(self):return {} if options.fail=='certificate' else {'ok':True}
            def close(self):self.closed=True
        monkeypatch.setattr(p19_model_tls,'ModelTransport',Fake)
        def old():return 'old'
        class Endpoint:
            def handle(self,barrier=None):
                if hasattr(self,'barrier'):self.barrier.wait(timeout=7)
                if hasattr(self,'throw'):raise RuntimeError('injected')
                return relay.connect().routes
        relay=SimpleNamespace(DS=paths[2],HOST='test.invalid',Endpoint=Endpoint,connect=old)
        yield relay,paths,options,reports,probes
        assert relay.connect is old and all(p.closed for p in probes)


def channels(data):
    relay,paths,_,reports,_=data
    return initial_channels(relay,*paths[:2],observe=lambda *args:reports.append(args))


def test_concurrent_first_dispatch_and_unchanged_solver(channel):
    relay,paths,_,reports,probes=channel
    role,solver,backup=paths
    assert relay.connect()=='old'
    barrier=threading.Barrier(6)
    with channels(channel) as handler:
        assert len(probes)==2 and all(p.closed for p in probes)
        assert [x[0] for x in reports]==['role','solve']
        def run(i):
            endpoint=(handler if i%2 else relay.Endpoint)()
            endpoint.barrier=barrier
            assert endpoint.handle()==(role if i%2 else solver,backup)
            assert relay.connect().routes==(solver,backup)
        with ThreadPoolExecutor(6) as pool:list(pool.map(run,range(12)))
        error=handler()
        error.throw=True
        with pytest.raises(RuntimeError,match='injected'):error.handle()
        assert relay.connect().routes==(solver,backup)
        assert len(probes)==2
    assert relay.connect()=='old'


@pytest.mark.parametrize('bad',['absent','open','file','linked','symlink','same','backup','certificate','role','solver'])
def test_error_before_first_dispatch(channel,bad):
    relay,paths,opt,_,probes=channel
    a,b,c=paths
    if bad=='absent':a.unlink()
    if bad=='open':a.chmod(0o660)
    if bad=='file':a.unlink();a.write_bytes(b'')
    if bad=='linked':a.unlink();os.link(b,a)
    if bad=='symlink':a.unlink();a.symlink_to(b)
    if bad=='same':paths[0]=b
    if bad=='backup':paths[1]=c
    opt.fail=dict(certificate='certificate',role=a,solver=b).get(bad)
    with pytest.raises((OSError,ValueError)):
        with channels(channel):pytest.fail('premature listener')
    assert len(probes)=={'role':1,'solver':2,'certificate':1}.get(bad,0)
    assert relay.connect()=='old'


def test_identity_change_fails_before_activation(channel,monkeypatch):
    import p19_initial_channels as pc
    relay,paths,*_=channel
    old=pc.identity
    calls=[]
    def changed(path):
        calls.append(path)
        a,b=old(path)
        return (a,b+1) if len(calls)==5 else (a,b)
    monkeypatch.setattr(pc,'identity',changed)
    with pytest.raises(RuntimeError,match='changed'):
        with channels(channel):pytest.fail('changed route accepted')
    assert relay.connect()=='old'
