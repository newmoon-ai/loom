from pathlib import Path
from types import SimpleNamespace
import asyncio
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import harbor, isolation, layer_replay as layer, private_scratch, runner
from workspace import station_image, toolchains
from workspace.package import read, sha


def put(path,data):
    path.write_text(json.dumps(data))
    path.chmod(0o600)


@pytest.fixture
def lane(tmp_path,monkeypatch):
    cfg=tmp_path/'operator.json'
    put(cfg,dict(version=layer.VERSION,lanes=['05']))
    monkeypatch.setattr(layer,'POLICY',cfg)
    monkeypatch.setattr(toolchains,'selected',lambda p:'go')
    monkeypatch.setattr(harbor,'cached',lambda key:None)
    monkeypatch.setattr(station_image,'eligible',lambda home,arm,settings:arm=='solve')
    parent=tmp_path/'p19-05-example__app'/'public-trials'/('a'*64)/'session'
    home=parent/'eval'
    solve=parent/'solve'
    for p in (solve,home):
        context=p/'task/pkg/environment'
        (context/'workspace').mkdir(parents=True)
        (context/'Dockerfile').write_text('FROM example\n')
        (context/'workspace/start').write_text('original')
    harbor.args(solve)
    answer=home/'submitted/files/0'
    answer.mkdir(parents=True)
    (answer/'changed').write_text('new content')
    captured=parent/'captured/submission.tar.gz'
    captured.parent.mkdir()
    captured.write_bytes(b'captured-answer')
    manifest=dict(trial='example-1',archive_sha256='a'*64,
                  task_name='terminal-bench/p19-05-example__app',task_checksum='b'*64)
    digest=runner.tree_hash(answer)
    put(parent/'solve.json',dict(manifest,submission_sha256=sha(captured),
                                workspace_sha256=digest,harbor_version='0.23.0'))
    put(home/'submitted/manifest.json',dict(manifest,entries=[
        dict(source='/workspace',path='files/0',tree_sha256=digest)]))
    return home,captured


def launch(home,captured):
    return harbor.args(home,fresh_workspace=True,submission=captured)


def record(home,retain=True):
    env=dict(type='docker',force_build=True,extra_docker_compose=[str(home/'offline.yaml')])
    if retain:env['delete']=False
    (home/'job/test-job').mkdir(parents=True,exist_ok=True)
    for p in [home/'job/config.json',home/'job/test-job/config.json']:
        put(p,dict(environment=env))


def simulate(home,monkeypatch,error_at=None):
    f=home/'forge_task_agent.py'
    f.write_text(layer.plugin())
    monkeypatch.setitem(sys.modules,'harbor.agents.base',SimpleNamespace(BaseAgent=object))
    monkeypatch.setenv('FORGE_SUBMISSION',str(home/'submitted'))
    ns={}
    exec(compile(f.read_text(),str(f),'exec'),ns)
    calls=[]
    uploads=[]
    class Env:
        async def exec(self,*,command,user):
            calls.append((command,user))
            return SimpleNamespace(return_code=int(len(calls)==error_at))
        async def upload_dir(self,*,source_dir,target_dir):
            assert (home/layer.MARKER).exists() and len(calls)==1
            uploads.append((source_dir,target_dir))
    task=ns['Submission']().run('',Env(),None)
    if error_at:
        with pytest.raises(RuntimeError):asyncio.run(task)
    else:
        asyncio.run(task)
    assert uploads==([] if error_at==1 else [(home/'submitted/files/0','/workspace')])
    assert len(calls)==(error_at or 3) and calls[0][1]=='root'
    assert 'mountinfo' in calls[0][0] and 'find -P /workspace' in calls[0][0]
    if not error_at:assert calls[-1][1]=='2000:2000'


def test_private_replay(lane,monkeypatch):
    h,c=lane
    assert launch(h,c)==['--extra-docker-compose',str(h/'offline.yaml'),'--no-delete']
    assert read(h/'offline.yaml')==read(h.parent/'solve/offline.yaml')
    assert 'volumes' not in read(h/'offline.yaml')['services']['main']
    record(h)
    with pytest.raises(ValueError,match='image retention'):isolation.review(h,'eval')
    simulate(h,monkeypatch)
    layer.POLICY.unlink()
    assert isolation.review(h,'eval')['isolated_replay'] is True
    assert 'layer-ready' not in runner.PLUGIN


@pytest.mark.parametrize('bad',[1,2,3])
def test_precheck_or_ownership_refusal(lane,monkeypatch,bad):
    h,c=lane
    launch(h,c)
    simulate(h,monkeypatch,bad)
    assert (h/layer.MARKER).exists()==(bad!=1)


@pytest.mark.parametrize('why',['absent','empty','lane','not-retained','large','many','old'])
def test_fallback(lane,monkeypatch,why):
    h,c=lane
    if why=='absent':layer.POLICY.unlink()
    if why=='empty':put(layer.POLICY,dict(version=layer.VERSION,lanes=[]))
    if why=='lane':put(layer.POLICY,dict(version=layer.VERSION,lanes=['04']))
    if why=='not-retained':monkeypatch.setattr(station_image,'eligible',lambda *a:False)
    if why=='large':monkeypatch.setattr(private_scratch,'MAX_INPUT',8)
    if why=='many':monkeypatch.setattr(private_scratch,'MAX_NODES',0)
    if why=='old':
        f=h.parent/'solve/offline.yaml'
        data=read(f);data['services']['main'].pop('image');put(f,data)
    assert '--no-delete' not in launch(h,c)
    assert read(h/'offline.yaml')['services']['main']['volumes']==isolation.ANONYMOUS
    record(h,False)
    assert isolation.review(h,'eval')['isolated_replay'] is True
    (h/layer.MARKER).touch()
    with pytest.raises(ValueError,match='receipt'):isolation.review(h,'eval')


@pytest.mark.parametrize('why',['mode','symlink','version','bad-lane','extra','link','duplicate'])
def test_invalid_policy(lane,why):
    cfg=layer.POLICY
    if why=='mode':cfg.chmod(0o644)
    if why=='symlink':cfg.symlink_to(cfg.rename(cfg.with_name('real')))
    if why=='version':put(cfg,dict(version='v2',lanes=['05']))
    if why=='bad-lane':put(cfg,dict(version=layer.VERSION,lanes=['11']))
    if why=='extra':put(cfg,dict(version=layer.VERSION,lanes=['05'],bypass=True))
    if why=='link':os.link(cfg,cfg.with_name('other'))
    if why=='duplicate':put(cfg,dict(version=layer.VERSION,lanes=['05','05']))
    with pytest.raises(ValueError):launch(*lane)


@pytest.mark.parametrize('why',['workspace','dockerfile','submission','solver','checksum','job',
                                'name','capture-path','link','volume','setup','version','not-fresh'])
def test_drift_rejected(lane,why):
    h,c=lane
    if why=='workspace':(h/'submitted/files/0/changed').chmod(0o755)
    if why=='dockerfile':(h/'task/pkg/environment/Dockerfile').write_text('FROM other\n')
    if why=='submission':c.write_bytes(b'other answer')
    if why=='solver':(h.parent/'solve/task/pkg/environment/workspace/start').write_text('changed')
    if why in ['checksum','job','name','version']:
        p=h.parent/'solve.json'
        key=dict(checksum='task_checksum',job='trial',name='task_name',version='harbor_version')[why]
        put(p,dict(read(p),**{key:'changed'}))
    if why=='capture-path':c=c.rename(c.with_name('other'))
    if why=='link':(h/'submitted/files/0/fake').symlink_to(c)
    if why=='volume':
        for root in (h,h.parent/'solve'):
            (root/'task/pkg/environment/Dockerfile').write_text('FROM example\nVOLUME /x\n')
    if why=='setup':
        f=h.parent/'solve/offline.yaml'
        d=read(f);d['services']['main']['network_mode']='bridge';put(f,d)
    with pytest.raises(ValueError):
        if why=='not-fresh':harbor.args(h,submission=c)
        else:launch(h,c)
    assert not (h/'offline.yaml').exists()


@pytest.mark.parametrize('why',['overlay','job','marker','script','delete','perms','contents','solver'])
def test_postflight(lane,monkeypatch,why):
    h,c=lane
    launch(h,c)
    simulate(h,monkeypatch)
    record(h)
    if why=='overlay':
        f=h/'offline.yaml'
        d=read(f);d['services']['main']['volumes']=['/tmp:/workspace'];put(f,d)
    if why=='job':put(h/'job/config.json',dict(environment={}))
    if why=='marker':put(h/layer.MARKER,{})
    if why=='script':(h/'forge_task_agent.py').write_text(runner.PLUGIN)
    if why=='delete':record(h,False)
    if why=='perms':(h/layer.MARKER).chmod(0o644)
    if why=='contents':(h/'submitted/files/0/changed').write_text('after')
    if why=='solver':put(h.parent/'solve.json',{})
    with pytest.raises(ValueError):isolation.review(h,'eval')


def test_clear_only_in_container():
    subprocess.run(['bash','-n'],input=layer.CLEAR,text=True,check=True)
    before,after=layer.CLEAR.split('find -P /workspace -xdev -depth -mindepth 1 -delete')
    for word in ('/.dockerenv','readlink -f','stat -c','test ! -L','mountinfo','roots!=1','submount'):
        assert word in before
    assert 'ls -Aq' in after and 'test -z' in after


@pytest.mark.parametrize('key',['php','javascript','java','csharp'])
def test_private_replay_uses_both_pinned_bases(lane,monkeypatch,key):
    home,captured=lane
    monkeypatch.setattr(toolchains,'selected',lambda p:key)
    solve=home.parent/'solve'
    (solve/'offline.yaml').unlink()
    harbor.args(solve)
    base=toolchains.settings(key)
    expected={'TOOLCHAIN_BASE':base['alias'],'RUNTIME_BASE':base['runtime']['alias']}
    actual=read(solve/'offline.yaml')['services']['main']
    assert actual['build']==dict(args=expected,network='none')
    assert '--no-delete' in launch(home,captured)
    assert read(home/'offline.yaml')==read(solve/'offline.yaml')
    simulate(home,monkeypatch)
    record(home)
    assert isolation.review(home,'eval')['isolated_replay'] is True


@pytest.mark.parametrize('bad',['missing','changed','extra','root','network','dns','tag','service'])
def test_runtime_replay_refuses_mismatched_solver_configuration(lane,monkeypatch,bad):
    home,captured=lane
    monkeypatch.setattr(toolchains,'selected',lambda p:'php')
    solve=home.parent/'solve'
    cfg=solve/'offline.yaml'
    cfg.unlink()
    harbor.args(solve)
    data=read(cfg)
    main=data['services']['main']
    args=main['build']['args']
    if bad=='missing':del args['RUNTIME_BASE']
    elif bad=='changed':args['RUNTIME_BASE']=toolchains.settings('javascript')['runtime']['alias']
    elif bad=='extra':args['EXTRA']='1'
    elif bad=='root':args['TOOLCHAIN_BASE']=args['RUNTIME_BASE']
    elif bad=='network':main['build']['network']='default'
    elif bad=='dns':main['dns']=[]
    elif bad=='tag':main['image']='other'
    elif bad=='service':data['services']['extra']=dict(main)
    put(cfg,data)
    with pytest.raises(ValueError,match='matching isolated solver context'):
        launch(home,captured)
    assert not (home/'offline.yaml').exists()
