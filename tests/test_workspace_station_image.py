from pathlib import Path
import json
import subprocess as sp
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import harbor,isolation,station_image as si,toolchains


@pytest.fixture
def local(tmp_path,monkeypatch):
    cfg=tmp_path/'operator.json'
    cfg.write_text(json.dumps(dict(version='image-only-v1',lanes=['04'],arms=['nop','oracle','solve'])))
    cfg.chmod(0o600)
    monkeypatch.setattr(si,'POLICY',cfg)
    monkeypatch.setattr(toolchains,'selected',lambda p:'go')
    monkeypatch.setattr(harbor,'cached',lambda key:None)
    def base(cmd,**kwargs):
        assert cmd==['docker','image','inspect','--format','{{json .Config.Volumes}}',
                     toolchains.settings('go')['config']]
        assert kwargs['timeout']==20
        return 'null\n'
    monkeypatch.setattr(si.sp,'check_output',base)
    def setup(arm,folder=None,name='p19-04-demo__demo',archive='a'*64):
        if not folder:folder='session' if arm in ('solve','eval') else 'jobs'
        home=tmp_path/name/'public-trials'/archive/folder/arm
        env=home/'task/pkg/environment'
        (env/'workspace').mkdir(parents=True)
        (env/'workspace/hello').write_text('source')
        (env/'Dockerfile').write_text('FROM local\n')
        return home
    return setup


def record(home,delete):
    env=dict(type='docker',force_build=True,extra_docker_compose=[str(home/'offline.yaml')])
    if delete is not None:env.update(delete=delete)
    for sub in ('job','job/trial'):
        d=home/sub
        d.mkdir(exist_ok=True)
        (d/'config.json').write_text(json.dumps(dict(environment=env)))


@pytest.mark.parametrize('arm',['nop','oracle'])
def test_retain_initial_image_only(local,arm):
    home=local(arm)
    assert harbor.args(home)==['--extra-docker-compose',str(home/'offline.yaml'),'--no-delete']
    overlay=home/'offline.yaml'
    data=json.loads(overlay.read_bytes())
    main=data['services']['main']
    tag=main['image']
    assert tag.startswith('localhost/loom-p19-harbor/ctx:')
    assert 'volumes' not in main and main['network_mode']==main['build']['network']=='none'
    assert main['dns']==['127.0.0.1']
    record(home,False)
    si.POLICY.unlink()
    assert isolation.review(home,arm)['network']=='none'
    for k,value in [('image','localhost/wrong:tag'),('network_mode','bridge'),('dns',[]),
                    ('volumes',['/tmp:/tmp']),('pull_policy','always')]:
        overlay.write_text(json.dumps({'services':{'main':dict(main,**{k:value})}}))
        with pytest.raises(ValueError):isolation.review(home,arm)
    overlay.write_text(json.dumps(data))
    for value in (None,0,True):
        record(home,value)
        with pytest.raises(ValueError):isolation.review(home,arm)
    record(home,False)
    (home/'task/pkg/environment/workspace/hello').write_text('new')
    with pytest.raises(ValueError,match='overlay'):isolation.review(home,arm)


def test_same_bound_context(local):
    def name(p):
        harbor.args(p)
        return json.loads((p/'offline.yaml').read_bytes())['services']['main']['image']
    first=name(local('nop'))
    assert first==name(local('solve'))==name(local('oracle'))
    assert first!=name(local('nop',archive='b'*64))
    assert first!=name(local('nop',name='p19-04-other__demo'))


@pytest.mark.parametrize('reason',['file','link','permission','volume','inherited','timeout','root','role','archive','lane','setting'])
def test_default_cleanup(local,tmp_path,monkeypatch,reason):
    home=local('nop')
    if reason=='file':si.POLICY.unlink()
    elif reason=='link':
        alt=si.POLICY.rename(tmp_path/'moved')
        si.POLICY.symlink_to(alt)
    elif reason=='permission':si.POLICY.chmod(0o666)
    elif reason=='volume':(home/'task/pkg/environment/Dockerfile').write_text('FROM local\n  vOlUme ["/temp"]')
    elif reason=='inherited':monkeypatch.setattr(si.sp,'check_output',lambda *a,**k:'{"/stuff": {}}')
    elif reason=='timeout':
        def no_answer(*a,**k):raise sp.TimeoutExpired('inspect',20)
        monkeypatch.setattr(si.sp,'check_output',no_answer)
    elif reason=='root':home=local('nop',folder='private')
    elif reason=='role':home=local('unknown')
    elif reason=='archive':home=local('nop',archive='partial')
    elif reason=='lane':home=local('nop',name='p19-05-demo__demo')
    elif reason=='setting':si.POLICY.write_text('{}')
    assert '--no-delete' not in harbor.args(home)
    assert 'image' not in json.loads((home/'offline.yaml').read_bytes())['services']['main']


def test_anonymous_replay_keeps_full_deletion(local):
    home=local('eval')
    assert '--no-delete' not in harbor.args(home,fresh_workspace=True)
    record(home,False)
    with pytest.raises(ValueError,match='image retention'):isolation.review(home,'eval')
    record(home,None)
    assert isolation.review(home,'eval')['isolated_replay'] is True
    assert '--no-delete' not in harbor.args(local('solve'),fresh_workspace=True)
