"""Portable receiver evidence and admission accounting. No engine or API access."""
from pathlib import Path
import json
import shutil
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_emit
import p19_audit
from workspace import receipts as rc
from workspace.package import read,save,sha


def amend(path,**values):
    data=read(path)
    path.write_text(json.dumps(dict(data,**values)))


@pytest.fixture
def sample(tmp_path):
    root=tmp_path.resolve()
    name='p19-03-demo__example'
    line='local/lanes/03/lines/'+name
    folder=root/'local-results/03-terminal'/name
    roll=folder/rc.RUN
    roll.mkdir(parents=True)
    (folder/'task.tar').write_bytes(b'task')
    (roll/'submission.tar.gz').write_bytes(b'answer')
    (roll/'session.jsonl').write_bytes(b'session')
    h=sha(folder/'task.tar')
    proof=root/'receiver'/'new'/name
    b=proof/'build'
    b.mkdir(parents=True)
    image='sha256:'+'1'*64
    storage='e'*64
    parent=rc.toolchains.settings('go')
    for f in ('save.log','build.log'):(b/f).write_text(f)
    (b/'id').write_text(image)
    (b/'load.log').write_text('Loaded image ID: '+image+'\n')
    save(b/'meta.json',{'containerimage.config.digest':image})
    trip=dict(image=image,layers=4,temporary_archive_sha256='0'*64,load=sha(b/'load.log'),save=sha(b/'save.log'))
    git=dict(commit='6'*40,tree='4'*40,files=1)
    build=dict(image=image,task='terminal-bench/'+name,archive_sha256=h,metadata=sha(b/'meta.json'),
               build=sha(b/'build.log'),loaded=True,started=True,no_cache=True,user=2000,
               toolchain='go',git=git,public_pull=False,base_resolution='verified-cache',
               parent_config=parent['config'],public_index=parent['pin'],roundtrip=trip)
    save(b/'receiver.json',build)
    arms={}
    controls={}
    for i,arm in enumerate(rc.ARMS,1):
        a=proof/arm
        v=a/'verifier'
        v.mkdir(parents=True)
        passed=2 if arm=='oracle' else 1
        reward=float(passed==2)
        tests=[dict(name='one',status='passed'),dict(name='two',status='passed' if reward else 'failed')]
        summary=dict(tests=2,passed=passed,failed=2-passed)
        save(v/'ctrf.json',dict(results=dict(tests=tests,summary=summary)))
        (v/'reward.txt').write_text(str(int(reward)))
        (v/'verifier.log').write_text(arm)
        score=dict(**summary,test_results=tests,reward=reward)
        fresh=arm=='submission'
        if fresh:save(roll/'verify.json',dict(**score,archive_sha256=h,workspace_sha256=storage))
        else:controls[arm]=dict(**score,archive_sha256=h,valid=True)
        observed=dict(**score,arm=arm,image=image,container=str(i)*64,launcher_exit=0,
                      empty_anonymous_volume=fresh,ctrf_sha256=sha(v/'ctrf.json'),
                      verifier_log=sha(v/'verifier.log'),
                      workspace=dict(before=storage,after=storage) if fresh else {})
        save(a/'observed.json',observed)
        calls=['run']+(['/solution/solve.sh'] if arm=='oracle' else [])+['/tests/test.sh','stop']
        (a/'docker.steps.jsonl').write_text(''.join(json.dumps(dict(step=k,exit_code=0))+'\n' for k in calls))
        arms[arm]=dict(passed=passed,tests=2,reward=reward,evidence=sha(a/'observed.json'))
    trial=root/line/'public-trials'/h
    trial.mkdir(parents=True)
    save(trial/'controls.json',controls)
    files=p19_emit.file_set(folder)
    row=dict(task=name,adapter='03-terminal',path=line,files=files,toolchain='go',
             archive=h,base=parent['pin'],git=git,accepted=True,stage='delivered')
    save(proof/'match.json',dict(archive=h,technical=False,task=name,files=files,at='2026-02-01T04:05:06+00:00',
          built=sha(b/'receiver.json'),submission=files[rc.RUN+'submission.tar.gz'],arms=arms))
    return root,proof,row,read(roll/'verify.json'),controls


def check(sample,required=True):
    root,proof,row,expected,controls=sample
    return rc.confirm(proof,row,expected,controls=controls,require_load=required)


def alter_arm(proof,arm,/,**update):
    p=proof/arm/'observed.json'
    amend(p,**update)
    f=proof/'match.json'
    m=read(f)['arms']
    m[arm]['evidence']=sha(p)
    amend(f,arms=m)


def alter_build(proof,**changes):
    p=proof/'build/receiver.json'
    amend(p,**changes)
    amend(proof/'match.json',built=sha(p))


def test_recheck_keeps_a_real_zero_and_valid_controls(sample):
    root,p,row,expected,ctrl=sample
    assert expected['reward']==0
    data=check(sample)
    assert data['receipt']==sha(p/'match.json') and data['roundtrip'] and not data['public_pull']
    assert len(set(data['containers']))==3
    rc.qualify(root,root/'receiver',[row])
    assert row['exported'] and row['accepted'] and row['receipts'][0]['receipt']==data['receipt']


@pytest.mark.parametrize('bad',('archive','task','technical','submission','files','arms','at','built'))
def test_stale_or_partial_receipt(sample,bad):
    p=sample[1]
    amend(p/'match.json',**{bad:'2026-01-01' if bad=='at' else 'wrong'})
    with pytest.raises(ValueError):check(sample)


@pytest.mark.parametrize('field,value',[
    ('public_index','wrong'),('public_pull',0),('toolchain','rust'),('parent_config','bad'),
    ('base_resolution','wrong'),('loaded',1),('started',False),('user',0),('no_cache',False),
    ('git',dict(files=True,commit='6'*40,tree='4'*40)),('image','bad'),('task','other'),
    ('archive_sha256','bad'),('metadata','bad'),('roundtrip',None)])
def test_wrong_build_even_if_resigned_locally(sample,field,value):
    alter_build(sample[1],**{field:value})
    with pytest.raises(ValueError):check(sample)


def test_connected_proof_and_optional_load(sample):
    p=sample[1]
    alter_build(p,public_pull=True,base_resolution='public-digest',parent_config=None)
    assert check(sample)['public_pull']
    path=p/'build/receiver.json'
    data=read(path)
    del data['roundtrip']
    path.write_text(json.dumps(data))
    amend(p/'match.json',built=sha(path))
    assert check(sample,False)['roundtrip'] is False
    with pytest.raises(ValueError):check(sample)


@pytest.mark.parametrize('name',('id','meta.json','build.log','save.log','load.log'))
def test_changed_build_logs(sample,name):
    f=sample[1]/'build'/name
    f.write_text('other')
    with pytest.raises(ValueError):check(sample)


@pytest.mark.parametrize('bad',('load','layer-count','archive','temp','different-config'))
def test_qualified_load(sample,bad):
    p=sample[1]
    b=p/'build'
    trip=read(b/'receiver.json')['roundtrip']
    if bad=='load':
        (b/'load.log').write_text('unexpected image '+trip['image'])
        trip['load']=sha(b/'load.log')
    elif bad=='layer-count':trip['layers']=True
    elif bad=='archive':trip['temporary_archive_sha256']='x'*64
    elif bad=='temp':
        (b/'saved').mkdir()
        (b/'saved/image.tar').touch()
    else:
        amend(b/'meta.json',**{'containerimage.config.digest':'sha256:'+'2'*64})
        alter_build(p,metadata=sha(b/'meta.json'))
    alter_build(p,roundtrip=trip)
    with pytest.raises(ValueError):check(sample)


@pytest.mark.parametrize('bad',('invalid','ctrf','log','reward','start','stop','solver','repeat','oracle','exit','boolean'))
def test_disagreement_with_raw_verifier(sample,bad):
    p=sample[1]
    v=p/'submission/verifier'
    if bad=='invalid':(v/'invalid.json').write_text('{}')
    elif bad=='ctrf':(v/'ctrf.json').write_text('{}')
    elif bad=='log':(v/'verifier.log').write_text('other')
    elif bad=='reward':(v/'reward.txt').write_text('1')
    elif bad=='oracle':(p/'oracle/docker.steps.jsonl').write_bytes((p/'nop/docker.steps.jsonl').read_bytes())
    else:
        log=p/'submission/docker.steps.jsonl'
        lines=log.read_text().splitlines()
        if bad=='start':lines.pop(0)
        elif bad=='stop':lines.pop()
        elif bad=='repeat':lines.insert(1,lines[1])
        elif bad=='solver':lines.insert(1,json.dumps(dict(step='/solution/solve.sh',exit_code=0)))
        else:lines[1]=json.dumps(dict(step='/tests/test.sh',exit_code=False if bad=='boolean' else 70))
        log.write_text('\n'.join(lines))
    with pytest.raises((KeyError,ValueError)):check(sample)


@pytest.mark.parametrize('field,value',[
    ('reward',False),('launcher_exit',False),('tests',1),('arm','nop'),('ctrf_sha256','other'),
    ('workspace',{}),('container','3'*64),('image','new'),('empty_anonymous_volume',1)])
def test_resigned_measurement_still_checked(sample,field,value):
    alter_arm(sample[1],'submission',**{field:value})
    with pytest.raises(ValueError):check(sample)


def test_same_pass_count_different_failed_control(sample):
    sample[4]['nop']['test_results'].reverse()
    with pytest.raises(ValueError,match='different control'):check(sample)


@pytest.mark.parametrize('partial',['absent','old','steps','missing-arm','different','other-version','again'])
def test_proof_search_never_shrinks_denominator(sample,partial):
    root,p,row,_,_=sample
    if partial=='absent':shutil.rmtree(p)
    if partial=='old':
        m=read(p/'match.json')
        del m['files']
        (p/'match.json').write_text(json.dumps(m))
    if partial=='steps':
        for a in rc.ARMS:(p/a/'docker.steps.jsonl').unlink()
    if partial=='missing-arm':(p/'nop/docker.steps.jsonl').unlink()
    if partial=='different':(root/'local-results/03-terminal'/row['task']/rc.RUN/'session.jsonl').write_text('other')
    if partial=='other-version':amend(p/'match.json',archive='9'*64)
    if partial=='again':shutil.copytree(p,root/'receiver/other'/row['task'])
    other=dict(task='hold',accepted=False,adapter='03-terminal',stage='design')
    items=[row,other]
    assert p19_audit.tally(items)['total']['accepted']==1
    rc.qualify(root,root/'receiver',items)
    assert p19_audit.tally(items)['total']['opened']==2
    assert not row['accepted'] and row['exported'] and other['stage']=='design'
    assert row['stage']==('receiver_invalid' if partial in ('missing-arm','different','again') else 'receiver_pending')


def test_missing_receiver_root_rejected(sample):
    root,p,row,_,_=sample
    with pytest.raises(ValueError):rc.qualify(root,root/'local-results',[row])
    with pytest.raises(ValueError):rc.qualify(root,root/'absent',[row])
    assert row['accepted']


def test_legacy_record_remains_incomplete_after_new_check(sample):
    root,p,row,_,_=sample
    initial=root/'receiver'/'previous'/row['task']
    initial.mkdir(parents=True)
    save(initial/'match.json',dict(task=row['task'],archive=row['archive']))
    rc.qualify(root,root/'receiver',[row])
    assert row['accepted'] and row['incomplete_receipts']==['previous']
    assert [r['series'] for r in row['receipts']]==['new']


def test_recheck_portable_compare_and_detect_intervening_change(sample,monkeypatch):
    root,p,row,expected,ctrl=sample
    folder=root/'local-results'/row['adapter']/row['task']
    files=row['files']
    monkeypatch.setattr(rc.consumer,'audit',lambda folder:dict(task='terminal-bench/'+folder.name,files=files))
    monkeypatch.setattr(rc.package,'unpack',lambda archive,dest:dest)
    monkeypatch.setattr(rc.toolchains,'selected',lambda folder:row['toolchain'])
    monkeypatch.setattr(rc.package,'git_proof',lambda folder:row['git'])
    before={f:sha(f) for f in p.rglob('*') if f.is_file()}
    assert rc.recheck(folder/'task.tar',p,require_load=True)==check(sample)
    assert before=={f:sha(f) for f in p.rglob('*') if f.is_file()}
    with pytest.raises(ValueError):rc.recheck(folder/'task.tar',folder,require_load=True)
    with pytest.raises(ValueError):rc.recheck(folder/'other.tar',p,require_load=True)
    (folder/rc.RUN/'session.jsonl').write_text('different')
    with pytest.raises(ValueError,match='delivery changed'):rc.recheck(folder/'task.tar',p,require_load=True)


@pytest.mark.parametrize('which',['not-deep','pending','invalid','verified'])
def test_optional_cohort_receipt_mode(sample,monkeypatch,which):
    root,p,row,_,_=sample
    if which=='pending':shutil.rmtree(p)
    if which=='invalid':(p/'nop/verifier/reward.txt').write_text('1')
    roster=root/'records.json'
    save(roster,[dict(task=row['task'],path=row['path'])])
    out=root/'tally.json'
    monkeypatch.setattr(p19_audit,'ENGINE',root/'engine')
    monkeypatch.setattr(p19_audit,'check_all',lambda *args:[row])
    argv=['audit',str(roster),'--sha256',sha(roster),'--out',str(out),'--receiver-root',str(root/'receiver')]
    if which!='not-deep':argv.append('--deep')
    monkeypatch.setattr(sys,'argv',argv)
    if which=='not-deep':
        with pytest.raises(SystemExit):p19_audit.main()
        assert not out.exists()
        return
    assert p19_audit.main()==dict(pending=2,invalid=1,verified=0)[which]
    report=read(out)
    assert report['export_totals']['total']['accepted']==1
    assert report['totals']['total']['opened']==1
    assert report['totals']['total']['accepted']==int(which=='verified')


@pytest.fixture
def verified_receiver(sample,monkeypatch):
    from workspace import release
    root,original,row,verify,controls=sample
    folder=root/'local-results'/row['adapter']/row['task']
    proof=root/'release';proof.mkdir()
    pkg=root/'restored'
    pin=sha(original/'match.json')
    source=dict(task='terminal-bench/'+folder.name,archive=row['archive'],files=row['files'])
    digest=read(original/'build/receiver.json')['image']
    card=dict(docker_image='offline:demo',docker_image_id=digest,signed_task_sha256=row['archive'],
              image_sha256='5'*64,judge='binary',controls={k:release.docs.score(v) for k,v in controls.items()})
    calls=[]
    def load(path,ref,iid,archive,dest,tree):
        assert (path,ref,iid,archive,dest,tree)==(folder/'image.tar.gz','offline:demo',digest,'5'*64,proof,row['git'])
        calls.append('load')
        save(proof/'isolated.json',dict(image=digest,interfaces=['lo'],network='none',privileged=False,
                                         user='2000:2000',mounts=[]))
        (proof/'load.log').write_text('fresh image import')
        return dict(image=digest,tag=ref,isolation=sha(proof/'isolated.json'),load=sha(proof/'load.log'))
    monkeypatch.setattr(release.images,'load_image',load)
    monkeypatch.setattr(release.package,'git_proof',lambda *a:row['git'])
    monkeypatch.setattr(rc.toolchains,'selected',lambda *a:'go')
    monkeypatch.setattr(release.receiver,'replay_controls',lambda *a:pytest.fail('duplicate replay'))
    summary=dict(task=folder.name,files=row['files'],source=source,card=card)
    monkeypatch.setattr(release,'validate',lambda *a,**kw:(summary,pkg))
    return release,(folder,pkg,proof,source,card,original,pin),calls,summary


def test_reuse_loads_the_exact_image_and_keeps_a_portable_copy(verified_receiver):
    r,args,calls,summary=verified_receiver
    folder,_,proof,source,card,original,pin=args
    (original/'unrelated.log').write_bytes(b'private')
    row=r._reuse_controls(*args)
    assert calls==['load'] and row['mode']=='docker-load'
    assert row['controls_from']['method']=='verified-receiver-v1'
    assert row['controls_from']['match']==pin and row['arms']==read(original/'match.json')['arms']
    assert not (proof/'verified-receiver/unrelated.log').exists()
    assert not any((proof/k).exists() for k in rc.ARMS)
    save(proof/'delivery.json',dict(**summary,**row,receipt=pin))
    original.rename(original.parent/'offline')
    assert r.recheck(folder,proof)==summary
    assert row['arms']['submission']['reward']==0 and row['arms']['oracle']['reward']==1


@pytest.mark.parametrize('bad',['changed_source','other_image','wrong_task','wrong_rollout','wrong_signature',
                                'no_save','changed_build','truncated','journal','verifier','controls','alias',
                                'invalid','duplicate_arm','wrong_pin','other_mode','hidden_layer','unbound_steps'])
def test_reuse_rejects_mismatched_independent_measurements(verified_receiver,bad):
    r,args,calls,summary=verified_receiver
    folder,pkg,proof,source,card,original,pin=args
    if bad=='changed_source':source['files']['task.tar']='a'*64
    if bad=='other_image':
        load=r.images.load_image
        def wrong(*a):return dict(load(*a),image='sha256:'+'f'*64)
        r.images.load_image=wrong
    if bad=='wrong_task':source['task']='terminal-bench/another'
    if bad=='wrong_rollout':(folder/rc.RUN/'session.jsonl').write_text('new content')
    if bad=='wrong_signature':card['signed_task_sha256']='b'*64
    if bad=='no_save':(original/'build/save.log').unlink()
    if bad=='changed_build':(original/'build/build.log').write_text('different')
    if bad=='truncated':(original/'oracle/observed.json').write_text('{}')
    if bad=='journal':(original/'nop/docker.steps.jsonl').write_text('{"step":"stop","exit_code":0}\n')
    if bad=='verifier':(original/'submission/verifier/reward.txt').write_text('1')
    if bad=='controls':card['controls']['nop']['passed']=2
    if bad=='alias':(original/'copy').hardlink_to(original/'match.json')
    if bad=='invalid':(original/'nop/verifier/invalid.json').touch()
    if bad=='duplicate_arm':
        alter_arm(original,'oracle',container='1'*64)
        pin=sha(original/'match.json')
    if bad=='wrong_pin':pin='6'*64
    if bad=='other_mode':amend(original/'match.json',technical=True);pin=sha(original/'match.json')
    if bad=='hidden_layer':alter_arm(original,'nop',private_transfer=True);pin=sha(original/'match.json')
    if bad=='unbound_steps':(original/'oracle/docker.steps.jsonl').write_text('')
    with pytest.raises((KeyError,ValueError,OSError)):
        r._reuse_controls(folder,pkg,proof,source,card,original,pin)
    assert not (proof/'delivery.json').exists()


@pytest.mark.parametrize('bad',['ambiguous','restore','missing','disposition','case','record','pin','index','log'])
def test_portable_control_link_cannot_be_substituted(verified_receiver,bad):
    r,args,calls,summary=verified_receiver
    folder,_,proof,source,card,original,pin=args
    report=dict(**summary,**r._reuse_controls(*args),receipt=pin)
    if bad=='ambiguous':(proof/'oracle').mkdir()
    if bad=='restore':report['mode']='other'
    if bad=='missing':del report['controls_from']
    if bad=='disposition':report['controls_from']['method']='other'
    if bad=='case':(proof/'verified-receiver/nop/verifier/ctrf.json').write_text('{}')
    if bad=='record':report['arms']['oracle']['passed']=0
    if bad=='pin':report['receipt']='4'*64
    if bad=='index':report['controls_from']['index']='9'*64
    if bad=='log':
        f=proof/'verified-receiver/oracle/docker.steps.jsonl'
        f.write_bytes(f.read_bytes().replace(b'0',b'1',1))
    save(proof/'delivery.json',report)
    with pytest.raises((ValueError,KeyError,OSError)):r.recheck(folder,proof)


def test_opt_in_is_an_exact_receipt_pin(verified_receiver,monkeypatch):
    r,args,_,_=verified_receiver
    folder,_,proof,source,card,original,pin=args
    monkeypatch.setattr(r.receipts,'recheck',lambda *a,**kw:dict(image=card['docker_image_id'],receipt=pin,roundtrip=True))
    monkeypatch.setenv('LOOM_P19_VERIFIED_RECEIVER_SHA256','true')
    with pytest.raises(ValueError,match='pinned independent roundtrip'):
        r.export(folder,proof/'out'/folder.name,original,proof/'replay')
    assert not (proof/'out'/folder.name).exists()
