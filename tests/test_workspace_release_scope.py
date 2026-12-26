"""Audit one installed snapshot while unfinished tasks keep moving."""
from pathlib import Path
import json
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import p19_audit
from workspace import package,release,release_scope as rs


def put(file,text='ok'):
    file.parent.mkdir(parents=True,exist_ok=True)
    file.write_text(text)


def install(root,folder,key):
    p=folder/key
    for name in rs.arc.ALL:
        put(p/name)
    put(p/'task.json',json.dumps(dict(schema=rs.arc.FORMAT,task_id=key,signed_task_sha256='a'*64)))
    d=root/'local'/key
    for n in ('READY','DELIVERED','gates/accepted.json'):
        put(d/n)
    put(root/'acceptance/lane'/(key+'.json'))


@pytest.fixture
def batch(tmp_path,monkeypatch):
    folder=tmp_path/'tasks'
    rows=[]
    for i in range(3):
        task='p19-05-owner__sample'+str(i)
        line=tmp_path/'local'/task
        put(line/'intake.json','{}')
        put(line/'STATE','IDONE i2')
        record=dict(task=task,path='local/'+task,adapter='lane',image='pin',repo=task,commit='rev',
                    intake=package.sha(line/'intake.json'))
        rows.append(record)
    monkeypatch.setattr(p19_audit.p19_input,'check',
                        lambda line:dict(pipeline='lane',config_digest='pin',repo=line.name,commit='rev'))
    def checks(root,line,info,deep):
        assert deep and line.name==rows[0]['task']
        return dict(archive='a'*64,trial='one',replay='two',files={'orig':'sha'})
    monkeypatch.setattr(p19_audit,'delivered',checks)
    monkeypatch.setattr(p19_audit.trial,'check_available',lambda *args:None)
    def validate(path,tmp,scan):
        assert (path/'task.json').is_file() and tmp.is_dir()
        return dict(task=path.name,source=dict(archive='a'*64,files={'orig':'sha'}),files={'one':'digest'}),None
    monkeypatch.setattr(release,'validate',validate)
    install(tmp_path,folder,rows[0]['task'])
    return tmp_path,folder,rows


def opened(batch):
    root,folder,rows=batch
    scope=rs.start(*batch)
    result=p19_audit.check_all(root,rows,True,installed=scope['entries'])
    assert result[0]['accepted']
    result[0]['receipts']=[1]
    return root,folder,rows,scope,result


def test_late_arrival_and_uninstalled_withdrawal_leave_denominator(batch):
    root,folder,rows=batch
    second,third=rows[1]['task'],rows[2]['task']
    put(root/'local'/second/'DELIVERED')
    scope=rs.start(*batch)
    install(root,folder,third)
    (root/'local'/second/'DELIVERED').unlink()
    result=p19_audit.check_all(root,rows,True,installed=scope['entries'])
    assert [z['stage'] for z in result]==['delivered','pending_release','pending_release']
    assert [z['task'] for z in result]==[z['task'] for z in rows]
    assert p19_audit.tally(result)['total']['opened']==3
    assert p19_audit.tally(result)['total']['accepted']==1
    result[0]['receipts']=[1]
    summary=rs.finish(root,scope,result)
    assert summary['arrived_after_start']==[third] and not summary['complete']


@pytest.mark.parametrize('which',['unsigned','receipt','archive','payload','card','approval','raw','withdraw','added','link','unknown'])
def test_scope_rejects_changes(batch,which):
    root,folder,rows,scope,result=opened(batch)
    first=rows[0]['task']
    task=folder/first
    if which=='unsigned':result[0]['accepted']=False
    if which=='receipt':result[0]['receipts']=[]
    if which=='archive':result[0]['archive']='b'*64
    if which=='raw':result[0]['files']['orig']='other'
    if which=='payload':put(task/'image.tar.gz','new')
    if which=='card':put(task/'task.json','changed')
    if which=='approval':put(root/'local'/first/'gates/accepted.json','revoked')
    if which=='withdraw':put(root/'acceptance/qa'/first/('a'*64+'.json'))
    if which=='added':put(task/'extra.md')
    if which=='link':(root/'more').hardlink_to(task/'task.tar')
    if which=='unknown':(folder/'not-in-cohort').mkdir()
    with pytest.raises(ValueError):
        rs.finish(root,scope,result)


def test_wrong_roster_is_not_silently_excluded(batch):
    root,folder,rows=batch
    scope=rs.start(*batch)
    put(root/'local'/rows[2]['task']/'intake.json','replaced')
    result=p19_audit.check_all(root,rows,True,installed=scope['entries'])
    assert result[2]['stage']=='invalid' and not result[2]['accepted']


@pytest.mark.parametrize('action',['empty','foreign','symlink','wrong-name','extra','missing','hardlink'])
def test_untrusted_root_is_rejected(batch,action):
    root,folder,rows=batch
    k=rows[0]['task']
    if action=='empty':folder.rename(root/'old');folder.mkdir()
    if action=='foreign':put(folder/'unknown')
    if action=='symlink':(folder/rows[1]['task']).symlink_to(folder/k,target_is_directory=True)
    if action=='wrong-name':put(folder/k/'task.json',json.dumps(dict(schema=rs.arc.FORMAT,task_id='wrong')))
    if action=='extra':put(folder/k/'other')
    if action=='missing':(folder/k/'image.tar.gz').unlink()
    if action=='hardlink':(root/'another').hardlink_to(folder/k/'task.tar')
    with pytest.raises(ValueError):rs.start(root,folder,rows)


def test_default_and_pinned_called_separately(batch):
    root,folder,rows=batch
    rows=rows[:1]
    scope=rs.start(root,folder,rows)
    normal=p19_audit.check_all(root,rows,True)
    result=p19_audit.check_all(root,rows,True,installed=scope['entries'])
    assert normal==result
    result[0]['receipts']=[1]
    assert rs.finish(root,scope,result)['complete']


def test_cli_rejects_unqualified_scope(tmp_path,monkeypatch):
    monkeypatch.setattr(sys,'argv',['p19_audit',str(tmp_path/'cohort'),'--sha256','a'*64,'--release-scope',str(tmp_path)])
    with pytest.raises(SystemExit) as exc:p19_audit.main()
    assert exc.value.code==2
