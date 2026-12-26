import importlib.util
import json
import os
from pathlib import Path
import socket
import contextlib
import tempfile
import ssl
import threading
import pytest


ROOT=Path(__file__).resolve().parents[1]/'core/tools'


def module(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/(name+'.py'))
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


relay=module('p19_role_relay')
tls=module('p19_model_tls')
pytestmark=pytest.mark.skipif(not hasattr(socket,'SO_PEERCRED'),reason='Linux operator sockets')


def lane(tmp_path):
    root=tmp_path/('lane'*29)
    line=root/'lines'/'case'
    line.mkdir(parents=True)
    root.chmod(0o700)
    env={'LOOM_BATCH':'P19-checkpoint','LOOM_ROOT':str(root),'LOOM_MODEL':'demo',
         'LOOM_MODEL_KEY':'base','LOOM_SOLVE_KEY':'solve','LOOM_SOLVE_SOCKET':'original',
         'ANTHROPIC_AUTH_TOKEN':'old'}
    return root,line,env


def serve(root, change, mode=0o600):
    sock=socket.socket(socket.AF_UNIX)
    fd=os.open(root,os.O_RDONLY)
    try:
        sock.bind('/proc/self/fd/%s/%s'%(fd,relay.CONTROL))
        (root/relay.CONTROL).chmod(mode)
    finally:
        os.close(fd)
    sock.settimeout(1)
    sock.listen()
    with socket.socket() as probe:
        probe.bind(('127.0.0.1',0))
        port=probe.getsockname()[1]
    payload=dict(root=str(root),schema=relay.SCHEMA,model='demo',port=port,pid=os.getpid(),token='a'*48)
    payload.update(change)
    def reply():
        with sock:
            try:
                c,_=sock.accept()
                with c:
                    assert relay.peer(c)==os.getpid()
                    c.sendall(json.dumps(payload).encode()+b'\n')
            except (TimeoutError,BrokenPipeError):
                return
    t=threading.Thread(target=reply)
    t.start()
    return t,port


@pytest.mark.parametrize('role',['author','reviewer'])
def test_private_round_with_unchanged_solve(tmp_path,role):
    root,line,env=lane(tmp_path)
    before=env.copy()
    t,port=serve(root,{})
    assert relay.select(line,role,env)
    t.join(3)
    assert env==dict(before,ANTHROPIC_API_KEY='a'*48,ANTHROPIC_AUTH_TOKEN='a'*48,
                     ANTHROPIC_BASE_URL='http://127.0.0.1:%d'%port)


@pytest.mark.parametrize('change',[{'schema':'x'},{'port':80},{'port':65536},{'port':'3000'},
        {'root':'/other'},{'model':'different'},{'pid':-1},{'token':'abc'},{'token':'a'*48+'\n'},
        {'x':'unused'},{'url':'https://example.invalid'},{'token':'a'*5000}])
def test_bad_registration_is_ignored(tmp_path,change):
    root,line,env=lane(tmp_path)
    before=env.copy()
    t,_=serve(root,change)
    assert not relay.select(line,'author',env)
    assert before==env
    t.join(3)


def test_absent_stale_wrong_role_and_unsafe(tmp_path):
    root,line,env=lane(tmp_path)
    before=env.copy()
    assert not relay.select(line,'author',env)
    with socket.socket(socket.AF_UNIX) as s:
        fd=os.open(root,os.O_RDONLY)
        try:
            s.bind('/proc/self/fd/%s/%s'%(fd,relay.CONTROL))
        finally:
            os.close(fd)
    (root/relay.CONTROL).chmod(0o600)
    assert not relay.select(line,'author',env)
    assert not relay.select(line,'solve',env)
    assert not relay.select(line,'reviewer',dict(env,LOOM_BATCH='other'))
    assert not relay.select(line,'reviewer',dict(env,LOOM_ROOT='/other'))
    (root/relay.CONTROL).chmod(0o660)
    with pytest.raises(ValueError):
        relay.registration(root,'demo')
    root.chmod(0o755)
    assert not relay.select(line,'reviewer',env) and env==before


def test_pre_http_fallback_only(monkeypatch):
    logs=[]; opened=[]
    c=tls.ModelTransport('test.invalid',['first','second'],observe=lambda *args:logs.append(args))
    fake=object()
    def connect(p):
        opened.append(p.name)
        if p.name=='first':
            raise TimeoutError()
        return fake
    monkeypatch.setattr(c,'_open',connect)
    c.connect()
    assert opened==['first','second'] and c.sock is fake
    assert [r[:2] for r in logs]==[(0,'TimeoutError'),(1,'connected')]
    with pytest.raises(RuntimeError):
        c.connect()
    assert opened==['first','second']


@pytest.mark.parametrize('exc',[PermissionError,ssl.SSLCertVerificationError])
def test_never_bypass_tls_or_ownership(monkeypatch,exc):
    paths=[]
    def fail(p):
        paths.append(p.name)
        raise exc('stop')
    c=tls.ModelTransport('test.invalid',['first','second'],observe=lambda *args:None)
    monkeypatch.setattr(c,'_open',fail)
    assert c._context.check_hostname and c._context.verify_mode==ssl.CERT_REQUIRED
    with pytest.raises(exc):
        c.connect()
    assert paths==['first']


def test_no_transport_retry_after_send(monkeypatch):
    events=[]
    class Network:
        def sendall(self,wire):
            events.append('write')
            raise BrokenPipeError()
        def close(self):
            pass
    c=tls.ModelTransport('test.invalid',['first','second'],observe=lambda *args:None)
    def connect(p):
        events.append(p.name)
        return Network()
    monkeypatch.setattr(c,'_open',connect)
    with pytest.raises(BrokenPipeError):
        c.request('POST','/example',body=b'example')
    assert events==['first','write']


def test_cli_wrapper_retains_scope():
    s=(ROOT/'run_agent.sh').read_text()
    assert '-S "$P/.p19-role.sock"' in s
    lines=[line for line in s.splitlines() if 'P19_RELAY[@]' in line]
    assert len(lines)==1 and lines[0].index('P19_RELAY')<lines[0].index('P19_SCOPE')<lines[0].index('LOOM_CLI')


@contextlib.contextmanager
def private_solve(root, change=None, mode=0o600):
    """Two private sockets. Simulate an empty probe, never a real model request."""
    with tempfile.TemporaryDirectory(dir='/tmp',prefix='test-p19-') as d:
        endpoint=Path(d)/'service'
        with socket.socket(socket.AF_UNIX) as backend:
            backend.bind(str(endpoint))
            endpoint.chmod(mode)
            backend.listen(1)
            with socket.socket(socket.AF_UNIX) as control:
                fd=os.open(root,os.O_RDONLY)
                try:
                    control.bind('/proc/self/fd/%s/%s'%(fd,relay.SOLVE_CONTROL))
                finally:
                    os.close(fd)
                (root/relay.SOLVE_CONTROL).chmod(0o600)
                control.listen(1)
                control.settimeout(1)
                wire=dict(root=str(root),schema=relay.SOLVE_SCHEMA,model='demo',
                          endpoint=str(endpoint),pid=os.getpid(),token='d'*48)
                wire.update(change or {})
                def register():
                    try:
                        c,_=control.accept()
                        with c:
                            c.sendall(json.dumps(wire).encode()+b'\n')
                    except (TimeoutError,BrokenPipeError):
                        return
                t=threading.Thread(target=register,daemon=True)
                t.start()
                try:
                    yield endpoint,backend
                finally:
                    t.join(2)
                    (root/relay.SOLVE_CONTROL).unlink()


def test_explicit_solver_registration_only_updates_solver(tmp_path):
    root,line,env=lane(tmp_path)
    env.update(LOOM_SOLVE_MODEL='demo',LOOM_SOLVE_URL='http://localhost')
    original=env.copy()
    assert not relay.select_solver(line,'author',env)
    with private_solve(root) as (endpoint,backend):
        assert not relay.select_solver(line,'reviewer',env)
        assert not relay.select_solver(line,'author',dict(env,LOOM_MODEL='other'))
        assert not relay.select_solver(line,'author',dict(env,LOOM_ROOT='/other'))
        assert not relay.select_solver(line,'author',dict(env,LOOM_BATCH='other'))
        assert env==original
        assert relay.select_solver(line,'author',env)
        assert env==dict(original,LOOM_SOLVE_SOCKET=str(endpoint),LOOM_SOLVE_KEY='d'*48)
        backend.settimeout(1)
        peer,_=backend.accept()
        with peer:
            assert peer.recv(1)==b''


@pytest.mark.parametrize('bad',[
    {'token':'short'}, {'model':'different'}, {'schema':relay.SCHEMA},
    {'pid':-1}, {'root':'/'}, {'endpoint':'relative'},
    {'endpoint':'/missing/no-such-directory/status'}, {'endpoint':None},
    {'port':1234}, {'endpoint':'a'*110},
])
def test_bad_solver_registration_never_changes_environment(tmp_path,bad):
    root,line,env=lane(tmp_path)
    env.update(LOOM_SOLVE_MODEL='demo')
    original=env.copy()
    with private_solve(root, bad):
        assert not relay.select_solver(line,'author',env)
    assert env==original


def test_reject_broad_backend_socket(tmp_path):
    root,line,env=lane(tmp_path)
    env.update(LOOM_SOLVE_MODEL='demo')
    original=env.copy()
    with private_solve(root,mode=0o666):
        assert not relay.select_solver(line,'author',env)
    assert env==original


@pytest.mark.parametrize('role', ['author', 'reviewer'])
@pytest.mark.parametrize('previous,expected', [
    (None, '4194304'), ('', '4194304'), ('262144', '4194304'),
    ('4194304', '4194304'), ('131072', '131072'), ('8388608', '8388608'),
])
def test_local_role_keeps_cumulative_cli_usage_off_the_native_window(tmp_path, role, previous, expected):
    root, line, env = lane(tmp_path)
    env.update(LOOM_MODEL='gpt-6.3-astra', LOOM_CTX='262144', LOOM_EFFORT='low',
               LOOM_SOLVE_MODEL='deepseek-v4.1-flash')
    if previous is not None:
        env['CLAUDE_CODE_MAX_CONTEXT_TOKENS'] = previous
    before = env.copy()
    t, port = serve(root, {'model': env['LOOM_MODEL']})
    assert relay.select(line, role, env)
    t.join(3)
    assert env == dict(before, ANTHROPIC_API_KEY='a'*48, ANTHROPIC_AUTH_TOKEN='a'*48,
                       ANTHROPIC_BASE_URL='http://127.0.0.1:%d' % port,
                       CLAUDE_CODE_MAX_CONTEXT_TOKENS=expected)


@pytest.mark.parametrize('model,registered,active', [
    ('deepseek-v4.1-flash', 'deepseek-v4.1-flash', True),
    ('gpt-6.3-astra', 'other', False),
    ('gpt-6.3-astra', None, False),
])
def test_no_context_change_on_direct_or_unrelated_roles(tmp_path, model, registered, active):
    root, line, env = lane(tmp_path)
    env.update(LOOM_MODEL=model, CLAUDE_CODE_MAX_CONTEXT_TOKENS='262144')
    before = env.copy()
    if registered:
        t, _ = serve(root, {'model': registered})
    assert relay.select(line, 'author', env) is active
    if registered:
        t.join(3)
    assert env['CLAUDE_CODE_MAX_CONTEXT_TOKENS'] == '262144'
    if not active:
        assert env == before
