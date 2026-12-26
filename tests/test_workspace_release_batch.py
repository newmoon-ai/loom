from pathlib import Path
import copy
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_audit
import p19_emit
from workspace import release_batch as batch
from workspace.package import sha,save


def sample(lane='01-bugfix',slot='a'):
    name='p19-'+lane[:2]+'-test__'+slot
    record=dict(task=name,accepted=True,stage='delivered',path='local/lanes/'+lane[:2]+'/lines/'+name,adapter=lane,
                repo='test__'+slot,files={'task.tar':slot*64},archive=slot*64,origin={'instance_id':name+'-sample'},
                receipts=[dict(roundtrip=True,receipt='0'*64,series='receive1',image='image-'+slot)],trial='solve-'+slot,
                replay='eval-'+slot,oracle_passed=3,nop_passed=0,cases=3)
    return record


def audit(rows):
    return dict(deep=True,tasks=rows,isolation=[dict(task=r['task'],archive=r['archive'],signals=[])
                                              for r in rows if r['accepted']])


@pytest.mark.parametrize('bad',['id','path','lane','digest','task_sha','no_receipt','receiver_path','partial','trial','replay',
                                'stage','shallow','controls','no_origin','isolation','unknown','duplicate','instance','hold'])
def test_bad_plan_fails_before_batch_writes(bad):
    a=sample();b=sample('05-spec-to-repo','b')
    s=audit([a,b])
    keys=[]
    if bad=='id':b['task']=a['task']
    if bad=='path':b['path']='/tmp/'+b['task']
    if bad=='lane':b['adapter']='04-program-rebuild'
    if bad=='digest':b['archive']=a['archive']
    if bad=='task_sha':b['files']['task.tar']='c'*64
    if bad=='no_receipt':b['receipts']=[]
    if bad=='receiver_path':b['receipts'][0]['series']='..'
    if bad=='partial':b['receipts'][0]['roundtrip']=False
    if bad=='trial':b['trial']=a['replay']
    if bad=='replay':b['trial']=b['replay']
    if bad=='stage':b['stage']='receiver_invalid'
    if bad=='shallow':s['deep']=False
    if bad=='controls':b['nop_passed']=3
    if bad=='no_origin':b['origin']=None
    if bad=='isolation':s['isolation'][1]['archive']='c'*64
    if bad=='unknown':keys=['p19-09-other']
    if bad=='duplicate':keys=[a['task'],a['task']]
    if bad=='instance':b['origin']=a['origin']
    if bad=='hold':
        b['accepted']=False
        keys=[b['task']]
        s=audit([a,b])
    with pytest.raises(ValueError):batch.choose(s,keys)


@pytest.mark.parametrize('lane',list(batch.lanes.LANES))
def test_wave_paths_and_selection(lane):
    r=sample(lane)
    r['path']=r['path'].replace('local/','local/wave4/')
    assert batch.choose(audit([r]),[r['task']])[0][0]==r


@pytest.fixture
def job(tmp_path,monkeypatch):
    root=tmp_path/'campaign';engine=root/'engine';engine.mkdir(parents=True)
    monkeypatch.setattr(p19_audit,'ENGINE',engine)
    a=sample();b=sample('05-spec-to-repo','b')
    s=audit([a,b,dict(accepted=False,task='p19-06-test__pending')])
    store=root/'receiver'
    out=root/'v2';evid=root/'proof'
    for r in (a,b):
        line=root/r['path'];line.mkdir(parents=True)
        for marker in ('PUBLISH-HOLD','DELIVERED'):(line/marker).touch()
        src=root/'local-results'/r['adapter']/r['task'];src.mkdir(parents=True)
        rec=r['receipts'][0]
        path=store/rec['series']/r['task'];path.mkdir(parents=True)
        f=path/'match.json';save(f,{'source':r['archive']})
        rec['receipt']=sha(f)
    snap=root/'snapshot.json';save(snap,s)
    records={r['task']:r for r in (a,b)}
    def original(p):return records[p.name]
    def fresh(_,line,info,deep):return copy.deepcopy(original(line))
    def export(src,dst,receipt,proof):
        r=original(src)
        dst.mkdir();proof.mkdir()
        (dst/'data').write_text(r['archive'])
        save(proof/'delivery.json',dict(mode='docker-load',receipt=sha(receipt/'match.json')))
    def recheck(dst,proof):
        r=original(dst)
        if (dst/'data').read_text()!=r['archive']:raise ValueError('bad projection')
        return dict(source={'files':r['files']},card=dict(docker_image_id=r['receipts'][0]['image'],
                    instance_id=r['origin']['instance_id']),files={'task.tar':'a1'*32})
    monkeypatch.setattr(p19_audit.p19_input,'check',lambda p:dict(pipeline=original(p)['adapter'],repo=original(p)['repo']))
    monkeypatch.setattr(p19_audit,'delivered',fresh)
    monkeypatch.setattr(p19_emit,'file_set',lambda p:original(p)['files'])
    monkeypatch.setattr(batch.isolation,'audit_line',lambda _,r:next(q for q in s['isolation'] if q['task']==r['task']))
    monkeypatch.setattr(batch.trial,'check_available',lambda p,h:None)
    monkeypatch.setattr(batch.release,'export',export)
    monkeypatch.setattr(batch.release,'recheck',recheck)
    return (snap,sha(snap),store,out,evid),a,b


def test_capacity_wait_is_still_blocked(job,monkeypatch):
    args,a,b=job
    export=batch.release.export
    def paused(source,staging,*rest):
        if source.name==a['task']:
            raise batch.docker_admission.AdmissionStopped(['docker','image','load'],'load',75,12)
        return export(source,staging,*rest)
    monkeypatch.setattr(batch.release,'export',paused)
    one=batch.run(*args,workers=2)
    assert one['counts']==dict(blocked=1,created=1)
    row=one['tasks'][0]
    assert row['reason']=='host_admission' and row['stage']=='load' and row['archive']==a['archive']
    assert (row['disk_percent'],row['inode_percent'])==(75,12)
    assert not (args[3]/a['task']).exists() and one['publishable'] is False
    assert (args[3]/b['task']).is_dir()


def test_order_counts_and_safe_resume(job,monkeypatch):
    args,a,b=job
    one=batch.run(*args,workers=2)
    assert (one['opened'],one['selected'],one['signed_and_received'],one['publishable'])==(3,2,2,False)
    assert one['counts']==dict(created=2)
    assert [r['task'] for r in one['tasks']]==[a['task'],b['task']]
    monkeypatch.setattr(batch.release,'export',lambda *a:pytest.fail('duplicate creation'))
    two=batch.run(*args,only=[b['task']],workers=1)
    assert two['counts']==dict(verified=1) and two['opened']==3
    (args[3]/b['task']/'data').write_text('changed')
    three=batch.run(*args,workers=2,verify_only=True)
    assert three['counts']==dict(verified=1,blocked=1)
    assert (args[3]/b['task']/'data').read_text()=='changed'


@pytest.mark.parametrize('reason',['source','stop','hold','partial','trial','receiver','missing','race','proof','changed'])
def test_unready_task_does_not_override_or_stop_other_results(job,reason,monkeypatch):
    args,a,b=job
    snap,digest,store,out,evid=args
    line=snap.parent/a['path']
    if reason=='source':a['files']['task.tar']='c'*64
    if reason=='stop':(line/'STOP').touch()
    if reason=='hold':(line/'PUBLISH-HOLD').unlink()
    if reason=='partial':(evid/a['task']).mkdir(parents=True)
    if reason=='trial':a['trial']='different'
    if reason=='receiver':(store/'receive1'/a['task']/'match.json').write_text('{}')
    if reason=='missing':(line/'DELIVERED').unlink()
    if reason=='proof':a['receipts'][0]['image']='other'
    if reason=='changed':
        fn=batch.isolation.audit_line
        monkeypatch.setattr(batch.isolation,'audit_line',lambda root,r:({} if r['task']==a['task'] else fn(root,r)))
    if reason=='race':
        fn=batch.release.export
        def race(*params):
            fn(*params)
            if params[0].name==a['task']:(line/'STOP').touch()
        monkeypatch.setattr(batch.release,'export',race)
    check=batch.run(*args,workers=2)
    assert check['counts']==dict(blocked=1,created=1)
    assert check['tasks'][0]['status']=='blocked'
    assert not (out/a['task']).exists() and (out/b['task']/'data').exists()


def test_never_build_in_verification_mode(job):
    args,_,_=job
    assert batch.run(*args,verify_only=True)['counts']=={'blocked':2}
    assert not args[3].exists() and not args[4].exists()


@pytest.mark.parametrize('problem',['root','inside','target','receipt','digest','workers','link'])
def test_preflight_guards(job,problem):
    args,_,_=job
    snap,digest,store,out,evid=args
    if problem=='root':out=snap.parent/'local'
    if problem=='inside':out=(snap.parent/'acceptance'/'private')
    if problem=='target':evid=out/'proof'
    if problem=='receipt':out=store
    if problem=='link':out.symlink_to(store,target_is_directory=True)
    if problem=='digest':digest='f'*64
    with pytest.raises(ValueError):
        batch.run(snap,digest,store,out,evid,workers=0 if problem=='workers' else 1)
