"""Offline test relay. Deliberately never connects to a provider."""
from contextlib import closing,contextmanager
import http.server
from pathlib import Path
import json
import os
import secrets
import socketserver
import sys
import tempfile
import threading
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import harbor,solver_socket as local


class Sink(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a):
        pass
    def do_POST(self):
        data=self.rfile.read(int(self.headers['content-length']))
        self.server.captures.append((self.path,self.headers,data))
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.end_headers()
        self.wfile.write(b'data: alpha\n\n')
        self.wfile.flush()
        self.wfile.write(b'data: omega\n\n')


@contextmanager
def echo():
    with tempfile.TemporaryDirectory(dir='/tmp',prefix='test-p19-') as name:
        p=Path(name)/'s'
        with socketserver.UnixStreamServer(str(p),Sink) as backend:
            backend.captures=[]
            worker=threading.Thread(target=backend.serve_forever,args=(0.05,),daemon=True)
            worker.start()
            try:
                yield p,backend.captures
            finally:
                backend.shutdown()
                worker.join()


@pytest.fixture
def local_route(monkeypatch):
    with echo() as (socket,captures):
        marker=secrets.token_hex(24)
        for k,v in dict(LOOM_SOLVE_KEY=marker,LOOM_CLI='/bin/false',
                LOOM_SOLVE_URL='http://localhost',LOOM_SOLVE_SOCKET=str(socket),
                ANTHROPIC_AUTH_TOKEN=marker,ANTHROPIC_API_KEY=marker,LOOM_MODEL_KEY=marker).items():
            monkeypatch.setenv(k,v)
        yield harbor.host_env(solve=True),captures,marker


def post(address,path='/v1/messages',body=b'{}',**headers):
    with closing(local.Connection(address)) as c:
        c.request('POST',path,body=body,headers=headers)
        with c.getresponse() as r:
            return r.status,r.read()


@pytest.mark.parametrize('auth',['x-api-key','authorization'])
@pytest.mark.parametrize('path',['/v1/messages?beta=true','/v1/messages/count_tokens'])
def test_local_scoped_forwarding(local_route,auth,path):
    env,seen,sample=local_route
    with local.bridge(env) as scoped:
        assert sample not in json.dumps(scoped)
        assert not {'LOOM_MODEL_KEY','LOOM_SOLVE_KEY','ANTHROPIC_AUTH_TOKEN'}.intersection(scoped)
        address=Path(scoped['LOOM_SOLVE_SOCKET'])
        assert address.is_socket() and address.parent.stat().st_mode&0o777==0o700
        assert scoped['ANTHROPIC_API_KEY']==local.MARKER
        headers={auth:('Bearer ' if auth=='authorization' else '')+local.MARKER}
        body=b'{"model":"test","stream":true}'
        code,data=post(address,path,body,**headers,**{'X-Drop':'not-forwarded','Anthropic-Beta':'sample'})
        assert code==200 and data==b'data: alpha\n\ndata: omega\n\n'
        assert len(seen)==1
        destination,request,received=seen[0]
        assert destination==path and received==body and request['X-Api-Key']==sample
        assert 'X-Drop' not in request and 'authorization' not in request and request['anthropic-beta']=='sample'
    assert not address.exists() and not address.parent.exists() and Path(env['LOOM_SOLVE_SOCKET']).is_socket()


def test_reject_out_of_scope_and_missing_marker(local_route):
    env,seen,_=local_route
    with local.bridge(env) as scoped:
        addr=scoped['LOOM_SOLVE_SOCKET']
        # These malformed requests are rejected from headers alone. Sending a body
        # after an immediate close races the test server's rejection.
        headers={'x-api-key':local.MARKER,'body':b''}
        assert post(addr,'/v1/models',**headers)[0]==404
        assert post(addr,'https://example.invalid/v1/messages',**headers)[0]==404
        assert post(addr,body=b'',**{'authorization':'Bearer wrong'})[0]==403
        assert post(addr,**headers)[0]==413
        assert post(addr,**{'transfer-encoding':'chunked'},**headers)[0]==400
        assert not seen


def test_separate_instances_and_cleanup(local_route):
    env,_,_=local_route
    with local.bridge(env) as left:
        with pytest.raises(RuntimeError):
            with local.bridge(env) as right:
                r=Path(right['LOOM_SOLVE_SOCKET'])
                assert r!=Path(left['LOOM_SOLVE_SOCKET'])
                raise RuntimeError('interrupted')
        assert not r.exists()
        assert Path(left['LOOM_SOLVE_SOCKET']).is_socket()


def test_no_shared_relay_key_in_caller(local_route):
    env,_,sample=local_route
    for extra in ({'ANTHROPIC_API_KEY':sample},{'OTHER':sample}):
        with pytest.raises(ValueError,match='invalid solver environment'),local.bridge(dict(env,**extra)):
            pass
    parent=Path(env['LOOM_SOLVE_SOCKET']).parent
    try:
        parent.chmod(0o750)
        with pytest.raises(ValueError,match='untrusted solver relay'),local.bridge(env):
            pass
    finally:
        parent.chmod(0o700)


def test_no_automatic_fallback_or_duplicate_request(local_route):
    env,seen,_=local_route
    with local.bridge(env) as scoped:
        Path(env['LOOM_SOLVE_SOCKET']).unlink()
        assert post(scoped['LOOM_SOLVE_SOCKET'],**{'x-api-key':local.MARKER})[0]==502
        assert seen==[]


@pytest.mark.parametrize('which',['normal','resume','raise','short','long-utf8'])
def test_launch_in_private_scratch_with_nested_probe(local_route,monkeypatch,which):
    import hashlib
    import p19_author
    from workspace import trial
    env,_,_=local_route
    with tempfile.TemporaryDirectory(dir='/tmp',prefix='test-p19-') as name:
        line=Path(name)/'lines/example'
        digest=hashlib.sha256(os.fsencode(line)+b'\x00author').hexdigest()[:24]
        root=Path(name)/('.p19-'+digest);root.mkdir(mode=0o700)
        scratch=root/'w0';scratch.mkdir(mode=0o700)
        probe=scratch/('界'*14 if which=='long-utf8' else 'probe.'+'x'*26)
        probe.mkdir(mode=0o700)
        assert len(os.fsencode(scratch))<=80<len(os.fsencode(probe))
        start=str(scratch if which=='short' else probe)
        monkeypatch.setenv('TMPDIR',start)
        monkeypatch.setattr(tempfile,'tempdir',start)
        opts={'resume_controls':True} if which=='resume' else {}
        calls=[]
        def once(p,version,record,**kw):
            calls.append((p,version,record,kw))
            assert tempfile.gettempdir()==os.environ['TMPDIR']==str(scratch)
            with local.bridge(env) as scoped:
                address=Path(scoped['LOOM_SOLVE_SOCKET'])
                assert address.is_socket() and address.parent.parent==scratch
                if which=='raise':raise RuntimeError('stopped')
                return 'done'
        monkeypatch.setattr(trial,'run',once)
        if which=='raise':
            with pytest.raises(RuntimeError,match='stopped'):
                p19_author.official_run(line,'v1',{},**opts)
        else:
            assert p19_author.official_run(line,'v1',{},**opts)=='done'
        assert calls==[(line,'v1',{},opts)]
        assert os.environ['TMPDIR']==tempfile.gettempdir()==start
        assert list(scratch.iterdir())==[probe]


@pytest.mark.parametrize('bad',['different-line','wrong-role','root-mode','child-mode','w64','symlink','oversize','absent'])
def test_invalid_scratch_is_detected_before_consuming_trial(monkeypatch,bad):
    import hashlib
    import p19_author
    from workspace import trial
    with tempfile.TemporaryDirectory(dir='/tmp',prefix='test-p19-') as name:
        line=Path(name)/'lines/example'
        tag=b'reviewer' if bad=='wrong-role' else b'author'
        digest=hashlib.sha256(os.fsencode(line)+b'\x00'+tag).hexdigest()[:24]
        root=Path(name)/('.p19-'+digest)
        if bad=='oversize':root=root.parent/('a'*42)/root.name
        root.mkdir(mode=0o700,parents=True)
        scratch=root/('w64' if bad=='w64' else 'w1');scratch.mkdir(mode=0o700)
        if bad=='root-mode':root.chmod(0o755)
        if bad=='child-mode':scratch.chmod(0o711)
        probe=scratch/('probe.'+'x'*28)
        if bad=='symlink':probe.symlink_to(scratch,target_is_directory=True)
        elif bad!='absent':probe.mkdir(mode=0o700)
        if bad=='different-line':line=line.parent/'other'
        monkeypatch.setenv('TMPDIR',str(probe))
        monkeypatch.setattr(tempfile,'tempdir',str(probe))
        def forbid(*args,**kwargs):pytest.fail('consumed permit')
        monkeypatch.setattr(trial,'run',forbid)
        with pytest.raises((ValueError,FileNotFoundError)):
            p19_author.official_run(line,'v1',{})
        assert os.environ['TMPDIR']==tempfile.gettempdir()==str(probe)
