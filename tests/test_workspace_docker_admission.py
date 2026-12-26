from pathlib import Path
import subprocess as sp
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import docker_admission as guard

NOTICE=b'forge: disk 75%, inode 12%, admission stopped\n'


@pytest.mark.parametrize('operation,raw,code,expected',[
    ('buildx build',NOTICE,75,(75,12,'build')),
    ('build',NOTICE,75,(75,12,'build')),
    ('build',b'build already started\n'+NOTICE,75,None),
    ('build',NOTICE,1,None),
    ('build-unknown',NOTICE,75,None),
    ('image load',NOTICE,75,(75,12,'load')),
    ('image load',NOTICE.replace(b'75%',b'1%').replace(b'12%',b'90%'),75,(1,90,'load')),
    ('image load',NOTICE.replace(b'75%',b'100%'),75,(100,12,'load')),
    ('image load',NOTICE.replace(b'75%',b'74%'),75,None),
    ('image load',NOTICE.replace(b'75%',b'101%'),75,None),
    ('image load',b'prefix\n'+NOTICE,75,None),
    ('image load',NOTICE+b'more',75,None),
    ('image load',NOTICE+b'x'*500,75,None),
    ('image load',NOTICE[:-1],75,None),
    ('image load',b'',75,None),
    ('image load',NOTICE,1,None),
    ('image save',NOTICE,75,None),
    ('run',NOTICE,75,None)])
def test_exact_admission_marker_only(tmp_path,monkeypatch,operation,raw,code,expected):
    calls=[]
    cmd=['docker',*operation.split(),'private-argument']
    error=sp.CalledProcessError(code,cmd)
    def runner(args,*,check,stdout,stderr,timeout,env):
        assert check is True and args==cmd and timeout==42 and env=={'key':'value'} and stderr==sp.STDOUT
        calls.append(True)
        stdout.write(raw)
        raise error
    monkeypatch.setattr(guard.sp,'run',runner)
    with (tmp_path/'log').open('x+b') as out,pytest.raises(sp.CalledProcessError) as caught:
        guard.run(cmd,out,timeout=42,env={'key':'value'})
    assert calls==[True] and (tmp_path/'log').read_bytes()==raw
    exc=caught.value
    if expected is None:
        assert exc is error
    else:
        assert type(exc) is guard.AdmissionStopped and exc.returncode==75
        assert 'private-argument' not in str(exc) and exc.__cause__ is error
        assert (exc.disk,exc.inodes,exc.phase)==expected


def test_success_does_not_read_output_or_retry(tmp_path,monkeypatch):
    done=object()
    def runner(args,*,stdout,**kw):
        stdout.write(NOTICE)
        return done
    monkeypatch.setattr(guard.sp,'run',runner)
    with (tmp_path/'log').open('x+b') as log:
        assert guard.run(['docker','image','load'],log,timeout=1) is done


def test_timeout_stays_timeout(tmp_path,monkeypatch):
    def runner(args,*,stdout,**kw):
        stdout.write(NOTICE)
        raise sp.TimeoutExpired(args,4)
    monkeypatch.setattr(guard.sp,'run',runner)
    with (tmp_path/'log').open('x+b') as log,pytest.raises(sp.TimeoutExpired):
        guard.run(['docker','image','load'],log,timeout=4)


def policy(tmp_path,monkeypatch):
    cfg=tmp_path/'policy'
    monkeypatch.setattr(guard,'POLICY',cfg)
    cfg.write_text(guard.json.dumps(dict(version='build-v1',mount=str(tmp_path))))
    cfg.chmod(0o600)
    return cfg


@pytest.mark.parametrize('used,free,expect',[(74,26,74),(741,259,75),(0,1,0),(1,0,100),
                                             (89,11,89),(891,109,90),(2**62,2**62,50)])
def test_usage_rounding(used,free,expect):
    assert guard._used(used,free)==expect


@pytest.mark.parametrize('used,free',[(0,0),(-1,4),(1,-1)])
def test_missing_counters(used,free):
    with pytest.raises(ValueError):
        guard._used(used,free)


def test_no_station_policy(tmp_path,monkeypatch):
    monkeypatch.setattr(guard,'POLICY',tmp_path/'absent')
    monkeypatch.setattr(guard.os,'statvfs',lambda p:pytest.fail('not opted in'))
    guard.before_prepare()


@pytest.mark.parametrize('case',['symlink','writable','malformed','mount','schema','oversized'])
def test_bad_station_policy(tmp_path,monkeypatch,case):
    cfg=policy(tmp_path,monkeypatch)
    if case=='symlink':
        cfg.rename(tmp_path/'moved')
        cfg.symlink_to(tmp_path/'moved')
    if case=='writable':cfg.chmod(0o666)
    if case=='malformed':cfg.write_text('[]')
    if case=='mount':cfg.write_text('{"mount":".","version":"build-v1"}')
    if case=='schema':cfg.write_text('{"mount":"/","version":"abc"}')
    if case=='oversized':cfg.write_text(' '*1025)
    with pytest.raises(ValueError):
        guard.before_prepare()


@pytest.mark.parametrize('blocks,avail,inodes,held',[(740,260,890,False),(741,259,890,True),
        (740,259,890,True),(1,999,891,True),(2,998,900,True),(760,240,950,True)])
def test_live_guard_before_any_version(tmp_path,monkeypatch,blocks,avail,inodes,held):
    from types import SimpleNamespace
    from workspace import package
    cfg=policy(tmp_path,monkeypatch)
    status=SimpleNamespace(f_blocks=1100,f_bfree=1100-blocks,f_bavail=avail,
                           f_files=1000,f_ffree=1000-inodes)
    calls=[]
    def sample(mount):
        assert mount==tmp_path
        calls.append(mount)
        return status
    monkeypatch.setattr(guard.os,'statvfs',sample)
    if not held:
        guard.before_prepare()
    else:
        with pytest.raises(RuntimeError,match='same version'):
            package.prepare(tmp_path/'source',tmp_path/'version',{},'test')
        assert not (tmp_path/'version').exists()
    assert len(calls)==1


def test_capacity_lost_during_source_check(tmp_path,monkeypatch):
    from workspace import package,fixture_seal
    src=tmp_path/'source'
    (src/'environment').mkdir(parents=True)
    dest=tmp_path/'frozen'
    seen=[]
    def before():
        seen.append(1)
        if len(seen)==2:raise RuntimeError('station capacity hold')
    monkeypatch.setattr(guard,'before_prepare',before)
    monkeypatch.setattr(fixture_seal,'seal_inputs',lambda *a:None)
    monkeypatch.setattr(package.toolchains,'selected',lambda *a:'go')
    monkeypatch.setattr(package,'recipe',lambda *a:'FROM fake')
    monkeypatch.setattr(package,'check',lambda *a,**kwargs:[])
    with pytest.raises(RuntimeError,match='capacity hold'):
        package.prepare(src,dest,{'dockerfile_sha256':'test'},'x')
    assert not dest.exists() and len(seen)==2


@pytest.mark.parametrize('limit,used,inodes,ok',[(75,75,10,False),(80,75,10,True),(80,79,10,True),
                                               (80,80,10,False),(80,75,90,False),
                                               (88,80,1,True),(88,85,89,True),(88,87,1,True),
                                               (88,88,1,False),(88,85,90,False),(88,89,1,False)])
def test_station_v2(tmp_path,monkeypatch,limit,used,inodes,ok):
    import json
    from types import SimpleNamespace
    policy=tmp_path/'local.json'
    policy.write_text(json.dumps(dict(version='build-v2',mount=str(tmp_path),disk_limit=limit)))
    monkeypatch.setattr(guard,'POLICY',policy)
    usage=SimpleNamespace(f_blocks=100,f_bfree=100-used,f_bavail=100-used,f_files=100,f_ffree=100-inodes)
    monkeypatch.setattr(guard.os,'statvfs',lambda mount:usage)
    if ok:guard.before_prepare()
    else:
        with pytest.raises(RuntimeError,match='station capacity hold'):guard.before_prepare()


@pytest.mark.parametrize('limit',[True,80.0,'80',88.0,'88',87,89,90,74,None])
def test_bad_limit(tmp_path,monkeypatch,limit):
    import json
    policy=tmp_path/'local.json'
    policy.write_text(json.dumps(dict(version='build-v2',mount=str(tmp_path),disk_limit=limit)))
    monkeypatch.setattr(guard,'POLICY',policy)
    with pytest.raises(ValueError):guard.before_prepare()


@pytest.mark.parametrize('used,inodes,available',[(78,10,True),(79,89,True),(80,1,False),(78,90,False)])
def test_capacity_is_read_only_and_fresh(tmp_path,monkeypatch,used,inodes,available):
    from types import SimpleNamespace
    import json
    cfg=tmp_path/'policy'
    monkeypatch.setattr(guard,'POLICY',cfg)
    assert guard.capacity_status()=={'managed':False}
    cfg.write_text(json.dumps(dict(version='build-v2',mount=str(tmp_path),disk_limit=80)))
    usage=SimpleNamespace(f_blocks=100,f_bfree=100-used,f_bavail=100-used,f_files=100,f_ffree=100-inodes)
    monkeypatch.setattr(guard.os,'statvfs',lambda mount:usage)
    assert guard.capacity_status()==dict(managed=True,disk_percent=used,disk_limit=80,inode_percent=inodes,
                                         inode_limit=90,available=available)
    cfg.write_text(json.dumps(dict(version='build-v1',mount=str(tmp_path))))
    assert not guard.capacity_status()['available']
    with pytest.raises(RuntimeError,match=r'disk < 75%.*p19 capacity'):guard.before_prepare()
    cfg.write_text(json.dumps(dict(version='build-v2',mount=str(tmp_path),disk_limit=80)))
    usage.f_bfree=usage.f_bavail=20
    with pytest.raises(RuntimeError,match=r'disk < 80%.*p19 capacity'):guard.before_prepare()
    usage.f_bfree=usage.f_bavail=26
    usage.f_ffree=20
    guard.before_prepare()
    assert list(tmp_path.iterdir())==[cfg]


@pytest.mark.parametrize('arg',['valid','version','workspace','against'])
def test_capacity_cli_is_scoped(tmp_path,monkeypatch,capsys,arg):
    import p19_author,json
    cfg=tmp_path/'absent'
    monkeypatch.setattr(guard,'POLICY',cfg)
    calls=[]
    def context(write):
        assert write is False
        calls.append(True)
        return tmp_path,{}
    monkeypatch.setattr(p19_author,'context',context)
    extra={'valid':[], 'version':['v2'], 'workspace':['--workspace','.'], 'against':['--against','v2']}
    monkeypatch.setattr(sys,'argv',['p19','capacity',*extra[arg]])
    if arg=='valid':
        p19_author.main()
        assert calls==[True]
        assert json.loads(capsys.readouterr().out)=={'managed':False}
    else:
        with pytest.raises(SystemExit) as exc:p19_author.main()
        assert exc.value.code==2
    assert not list(tmp_path.iterdir())
