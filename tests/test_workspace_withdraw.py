from pathlib import Path
import sys
import json
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_withdraw as op
from workspace.package import sha,save,read


@pytest.fixture()
def delivery(tmp_path,monkeypatch):
    line=tmp_path/'local/wave2/lanes/01/lines/p19-01-a__b'
    for name in ('gates','in','review'):(line/name).mkdir(parents=True)
    info={'pipeline':'01-bugfix'}
    payload=tmp_path/'local-results'/info['pipeline']/line.name
    (payload/'rollout/run-001').mkdir(parents=True)
    for name in op.p19_emit.FILES:(payload/name).write_text('proof '+name)
    files=op.p19_emit.file_set(payload)
    digest=files['task.tar']
    for name,value in [('IROUND','2'),('READY','i2 '+digest),('PUBLISH-HOLD','local'),
                       ('DELIVERED',digest),('STATE','IDONE i2 audited=READY rc=0 now'),
                       ('workspace-status.md','old'),('review/i2-READY','signed')]:
        (line/name).write_text(value+'\n')
    receipt=tmp_path/'acceptance'/info['pipeline']/(line.name+'.json')
    receipt.parent.mkdir(parents=True)
    save(receipt,dict(files=files))
    save(line/'gates/accepted.json',dict(archive=digest))
    finding=tmp_path/'acceptance/qa'/line.name/(digest+'.json')
    finding.parent.mkdir(parents=True)
    save(finding,dict(task=line.name,archive=digest,version='v3',issue=42,reason='missing result'))
    def check(root,task,adapter,deep):
        assert root==tmp_path and task==line and adapter==info and deep
        return dict(revision=2,archive=digest,version='v3',files=files)
    monkeypatch.setattr(op.p19_audit,'delivered',check)
    return line,info,digest,sha(finding)


def test_dry_then_withdraw_preserves_history_and_never_grants_new_trial(tmp_path,delivery):
    line,_,digest,_=delivery
    prior=op.withdraw(*delivery)
    assert not prior['applied'] and (line/'DELIVERED').exists()
    assert not (tmp_path/'acceptance/withdrawn').exists() and not (line/'in/i3.txt').exists()
    decision=op.withdraw(*delivery,apply=True)
    dest=tmp_path/'acceptance/withdrawn'/line.name/digest
    assert decision['applied'] and read(dest/'withdrawal.json')['prior']==prior['prior']
    assert read(dest/'accepted.json')['archive']==digest and (dest/'READY').is_file()
    assert (dest/'DELIVERED').is_file() and (dest/'STATE').read_bytes()==(line/'STATE').read_bytes()
    assert op.p19_emit.file_set(dest/'delivery')==read(dest/'receipt.json')['files']
    assert not any((line/k).exists() for k in ('READY','DELIVERED','gates/accepted.json','author-trials'))
    assert (line/'PUBLISH-HOLD').is_file() and (line/'review/i2-READY').read_text()=='signed\n'
    assert 'missing result' in (line/'in/i3.txt').read_text()
    with pytest.raises((ValueError,FileNotFoundError)):op.withdraw(*delivery,apply=True)


@pytest.mark.parametrize('bad',['missing-hold','active','reason','pair','queued'])
def test_withdraw_guard(tmp_path,delivery,bad):
    line,info,digest,finding=delivery
    if bad=='missing-hold':(line/'PUBLISH-HOLD').unlink()
    if bad=='active':(line/'STATE').write_text('RUNNING i3 author')
    if bad=='reason':finding='0'*64
    if bad=='queued':(line/'in/i3.txt').write_text('existing')
    if bad=='pair':
        pair=tmp_path/'acceptance/dedup/peer.json'
        pair.parent.mkdir()
        save(pair,dict(task='sibling',peer=line.name))
    with pytest.raises(ValueError):op.withdraw(line,info,digest,finding,apply=True)
    assert (line/'DELIVERED').exists() and (line/'READY').exists()
    assert not (tmp_path/'acceptance/withdrawn').exists()


def test_withdraw_rolls_back_if_release_fails(tmp_path,delivery,monkeypatch):
    line,info,digest,_=delivery
    orig=Path.rename
    def fail(src,dst):
        if src==line/'READY':raise OSError('release denied')
        return orig(src,dst)
    monkeypatch.setattr(Path,'rename',fail)
    with pytest.raises(OSError,match='release denied'):op.withdraw(*delivery,apply=True)
    assert (line/'READY').exists() and (line/'DELIVERED').exists()
    assert not (line/'in/i3.txt').exists() and (line/'workspace-status.md').read_text()=='old\n'
    assert sha(tmp_path/'local-results'/info['pipeline']/line.name/'task.tar')==digest
    assert read(line/'gates/accepted.json')['archive']==digest
    assert read(tmp_path/'acceptance'/info['pipeline']/(line.name+'.json'))['files']['task.tar']==digest


def as_secondary(tmp_path,delivery,monkeypatch):
    line,info,digest,_=delivery
    variant=line.with_name(line.name+'-q02')
    line.rename(variant)
    (variant/'DELIVERED').unlink()
    finding=tmp_path/'acceptance/qa'/variant.name/(digest+'.json')
    finding.parent.mkdir(parents=True)
    save(finding,dict(task=variant.name,archive=digest,version='v3',issue=42,reason='missing result'))
    payload=variant/'p19-source/v3/payload'
    payload.parent.mkdir(parents=True)
    (tmp_path/'local-results'/info['pipeline']/line.name).rename(payload)
    files=op.p19_emit.file_set(payload)
    proof=dict(version='v3',round=2,trial='t',replay='r',archive=digest,
               verify=files[op.p19_emit.D+'verify.json'],tests=5,passed=1,reward=0)
    (variant/'gates/accepted.json').unlink()
    save(variant/'gates/accepted.json',proof)
    monkeypatch.setenv('LOOM_CORE','before')
    monkeypatch.setattr(op.p19_audit.package,'verify',lambda *args:{})
    monkeypatch.setattr(op.p19_audit.evidence,'final',lambda *args:proof.copy())
    audit=dict(task='terminal-bench/'+variant.name,files=files,cases=5,**proof)
    monkeypatch.setattr(op.p19_audit.consumer,'audit',lambda folder:audit.copy() if folder==payload else None)
    return variant,dict(info,variant='-q02'),digest,sha(finding)


def test_signed_secondary_awaiting_peer_can_be_corrected(tmp_path,delivery,monkeypatch):
    task=as_secondary(tmp_path,delivery,monkeypatch)
    line,_,digest,_=task
    assert not op.withdraw(*task)['exported']
    assert (line/'READY').exists()
    decision=op.withdraw(*task,apply=True)
    dst=tmp_path/'acceptance/withdrawn'/line.name/digest
    assert decision['applied'] and not decision['exported']
    assert not (dst/'delivery').exists() and not (dst/'receipt.json').exists()
    assert (dst/'READY').exists() and not (line/'READY').exists()
    assert (line/'in/i3.txt').exists() and read(dst/'accepted.json')['archive']==digest
    assert sha(line/'p19-source/v3/payload/task.tar')==digest


@pytest.mark.parametrize('bad',['receipt','out','not-secondary','paired','signature','payload','mismatch'])
def test_unpaired_reopen_requires_clean_gap(tmp_path,delivery,monkeypatch,bad):
    line,info,digest,q=as_secondary(tmp_path,delivery,monkeypatch)
    if bad=='receipt':save(tmp_path/'acceptance'/info['pipeline']/(line.name+'.json'),{})
    if bad=='out':(tmp_path/'local-results'/info['pipeline']/line.name).mkdir()
    if bad=='not-secondary':info['variant']=''
    if bad=='paired':
        pair=tmp_path/'acceptance/dedup'/(line.name+'.json')
        pair.parent.mkdir()
        save(pair,dict(task=line.name,peer='main'))
    if bad=='signature':monkeypatch.setattr(op.p19_audit.evidence,'final',lambda *args:{})
    if bad=='payload':(line/'p19-source/v3/payload/task.tar').write_text('changed')
    if bad=='mismatch':
        audit=op.p19_audit.consumer.audit
        monkeypatch.setattr(op.p19_audit.consumer,'audit',lambda folder:dict(audit(folder),replay='other'))
    with pytest.raises(ValueError):op.withdraw(line,info,digest,q,apply=True)
    assert (line/'READY').exists() and (line/'gates/accepted.json').exists()
    assert not (line/'in/i3.txt').exists()

def second(tmp_path,delivery,monkeypatch):
    line,info,digest,_=delivery
    out=tmp_path/'local-results'/info['pipeline']
    sub=line.with_name(line.name+'-q02')
    line.rename(sub)
    (out/line.name).rename(out/sub.name)
    info['variant']='-q02'
    receipts=tmp_path/'acceptance'/info['pipeline']
    (receipts/(line.name+'.json')).rename(receipts/(sub.name+'.json'))
    prior=tmp_path/'acceptance/qa'/line.name/(digest+'.json')
    path=tmp_path/'acceptance/qa'/sub.name/(digest+'.json')
    path.parent.mkdir(parents=True)
    save(path,dict(read(prior),task=sub.name))
    pair=tmp_path/'acceptance/dedup'/(sub.name+'.json')
    pair.parent.mkdir()
    save(pair,dict(peer=line.name,task=sub.name,decision='independent',archive=digest))
    def check(root,task,adapter,deep):
        assert task==sub and deep and pair.exists()
        return dict(revision=2,archive=digest,version='v3',files=op.p19_emit.file_set(out/sub.name))
    monkeypatch.setattr(op.p19_audit,'delivered',check)
    (sub/'intake.json').write_text('{}')
    policy=dict(task=sub.name,prior_archive=digest,source_reviewed=True,use='training',intake=sha(sub/'intake.json'))
    return (sub,info,digest,sha(path)),pair,policy

@pytest.mark.parametrize('bad',['wrong-hash','wrong-subject','wrong-task','wrong-rev','extra','bad-policy','changed','pretend-primary','occupied'])
def test_keep_old_pair_by_default_and_on_conflict(tmp_path,delivery,monkeypatch,bad):
    task,pair,policy=second(tmp_path,delivery,monkeypatch)
    line=task[0]
    with pytest.raises(ValueError):op.withdraw(*task,apply=True)
    if bad=='wrong-subject':pair.write_text(json.dumps(dict(read(pair),peer='other')))
    if bad=='wrong-task':pair.write_text(json.dumps(dict(read(pair),task='other')))
    if bad=='wrong-rev':pair.write_text(json.dumps(dict(read(pair),archive='a'*64)))
    if bad=='extra':save(pair.with_name('another.json'),read(pair))
    if bad=='bad-policy':policy['prior_archive']='3'*64
    if bad=='changed':policy['source_reviewed']=False
    if bad=='pretend-primary':task[1].pop('variant')
    if bad=='occupied':(line/'in/dataset-review.json').touch()
    with pytest.raises(ValueError):
        op.withdraw(*task,apply=True,pair_hash='a'*64 if bad=='wrong-hash' else sha(pair),dataset_review=policy)
    assert (line/'DELIVERED').exists() and (line/'READY').exists() and pair.exists()

@pytest.mark.parametrize('fail',[True,False])
def test_exact_secondary_review_moves_with_unpublished_revision(tmp_path,delivery,monkeypatch,fail):
    task,pair,policy=second(tmp_path,delivery,monkeypatch)
    line,_,digest,_=task
    ref=sha(pair)
    opt=dict(pair_hash=ref,dataset_review=policy)
    plan=op.withdraw(*task,**opt)
    assert plan['retired_pair']==ref and pair.exists() and not (line/'in/dataset-review.json').exists()
    local=line/'in/dataset-review.json'
    central=tmp_path/'acceptance/dataset'/(line.name+'.json')
    if fail:
        orig=Path.rename
        def abort(src,dst):
            if src==line/'READY':raise OSError('injected')
            return orig(src,dst)
        monkeypatch.setattr(Path,'rename',abort)
        with pytest.raises(OSError):op.withdraw(*task,apply=True,**opt)
        assert not local.exists() and not central.exists() and sha(pair)==ref and (line/'READY').exists()
        return
    assert op.withdraw(*task,apply=True,**opt)['applied']
    dest=tmp_path/'acceptance/withdrawn'/line.name/digest
    assert not pair.exists() and sha(dest/'pair.json')==ref and (dest/'READY').is_file()
    assert read(local)==read(central)==policy and sha(local)==sha(central)


def companion(tmp_path,delivery,monkeypatch):
    import shutil
    main,base,original,disposition=delivery
    base.update(repo='a__b',variant='')
    sub=main.with_name(main.name+'-q02')
    shutil.copytree(main,sub)
    manifest=dict(base,variant='-q02')
    out=tmp_path/'local-results'/base['pipeline']
    shutil.copytree(out/main.name,out/sub.name)
    (out/sub.name/'task.tar').write_text('second task')
    files=op.p19_emit.file_set(out/sub.name)
    h=files['task.tar']
    (sub/'READY').write_text('i2 '+h+'\n')
    (sub/'gates/accepted.json').write_text(json.dumps({'archive':h}))
    save(sub/'intake.json',manifest)
    receipts=tmp_path/'acceptance'/base['pipeline']
    save(receipts/(sub.name+'.json'),dict(files=files))
    note=tmp_path/'acceptance/dedup'/(sub.name+'.json')
    note.parent.mkdir()
    save(note,dict(task=sub.name,archive=h,peer=main.name,peer_archive=original,decision='independent'))
    def check(root,task,adapter,deep,*,retiring_primary=None):
        assert retiring_primary==(None if task==main else (main.name,original,disposition))
        assert root==tmp_path and deep and (task==main or note.exists())
        assert (task,adapter) in ((sub,manifest),(main,base))
        obj=op.p19_emit.file_set(out/task.name)
        return dict(revision=2,archive=obj['task.tar'],version='v3',files=obj)
    def kept(root,task,adapter):
        assert root==tmp_path and task==sub and adapter==manifest
        assert not note.exists() and not (sub/'DELIVERED').exists()
        return dict(archive=h,files=files)
    monkeypatch.setattr(op.p19_audit,'delivered',check)
    monkeypatch.setattr(op.p19_audit.p19_input,'check',lambda line:base)
    monkeypatch.setattr(op,'unpaired',kept)
    return (sub,manifest,h,original,disposition,sha(note)),note,out


def test_recheck_only_the_pair_when_the_primary_changes(tmp_path,delivery,monkeypatch):
    args,note,out=companion(tmp_path,delivery,monkeypatch)
    sub,info,h,_,_,proof=args
    main=delivery[0]
    kept={key:sha(sub/key) for key in ('READY','gates/accepted.json','STATE','review/i2-READY')}
    before=op.p19_emit.file_set(out/sub.name)
    assert not op.pause_pair(*args)['applied']
    assert note.exists() and (sub/'DELIVERED').exists()
    assert op.pause_pair(*args,apply=True)['applied']
    history=tmp_path/'acceptance/pair-history'/sub.name/proof
    assert sha(history/'pair.json')==proof
    assert op.p19_emit.file_set(history/'delivery')==before==read(history/'pause.json')['files']
    assert (history/'DELIVERED').exists() and (history/'receipt.json').exists()
    assert all(sha(sub/key)==v for key,v in kept.items())
    assert (main/'DELIVERED').exists() and not (sub/'DELIVERED').exists()
    assert not (sub/'in/i3.txt').exists() and not (out/sub.name).exists()
    assert not (tmp_path/'acceptance/withdrawn').exists() and not note.exists()
    assert not op.p19_emit.distinct(sub,info,read(sub/'gates/accepted.json'))
    assert op.request(*delivery)['archive']==delivery[2]


@pytest.mark.parametrize('bad',[
    'archive','primary','finding','pair','published','missing-hold','not-idle',
    'another-pair','own-issue','another-sibling','changed-ready','missing-note','existing','rollback',
])
def test_conditional_pair_hold_is_fail_closed(tmp_path,delivery,monkeypatch,bad):
    args,note,out=companion(tmp_path,delivery,monkeypatch)
    args=list(args)
    main=delivery[0];sub=args[0];before=op.p19_emit.file_set(out/sub.name)
    keys=['archive','primary','finding','pair']
    if bad in keys:args[keys.index(bad)+2]='0'*64
    if bad=='published':(main/'PUBLISHED').touch()
    if bad=='missing-hold':(sub/'PUBLISH-HOLD').unlink()
    if bad=='not-idle':(main/'in/i3.txt').touch()
    if bad=='another-pair':save(note.with_name('other.json'),dict(task='other',peer=sub.name))
    if bad=='own-issue':
        f=tmp_path/'acceptance/qa'/sub.name/(args[2]+'.json')
        f.parent.mkdir()
        f.touch()
    if bad=='another-sibling':(out/(main.name+'-q03')).mkdir()
    if bad=='changed-ready':(sub/'READY').write_text('i3 '+args[2])
    if bad=='missing-note':note.unlink()
    if bad=='existing':(tmp_path/'acceptance/pair-history'/sub.name/args[-1]).mkdir(parents=True)
    if bad=='rollback':
        def abort(*a):raise ValueError('staged archive differs')
        monkeypatch.setattr(op,'unpaired',abort)
    with pytest.raises((ValueError,FileNotFoundError)):
        op.pause_pair(*args,apply=True)
    assert (sub/'DELIVERED').exists() and (main/'DELIVERED').exists()
    assert (tmp_path/'acceptance'/args[1]['pipeline']/(sub.name+'.json')).exists()
    assert op.p19_emit.file_set(out/sub.name)==before
    assert (sub/'gates/accepted.json').is_file() and note.exists()==(bad!='missing-note')


def refused_fixture(tmp_path,delivery,monkeypatch):
    line,info,digest,_=delivery
    (line/'DELIVERED').unlink()
    (tmp_path/'acceptance'/info['pipeline']/(line.name+'.json')).unlink()
    payload=line/'p19-source/v3/payload'
    payload.parent.mkdir(parents=True)
    (tmp_path/'local-results'/info['pipeline']/line.name).rename(payload)
    folder=payload/'rollout/run-001'
    (folder/'verify.json').unlink()
    save(folder/'verify.json',dict(archive_sha256=digest,trial='one',eval={'trial':'two'},
         session_sha256=sha(folder/'session.jsonl'),submission_sha256=sha(folder/'submission.tar.gz'),
         task_name='terminal-bench/'+line.name))
    proof=dict(version='v3',round=2,trial='one',replay='two',archive=digest,verify=sha(folder/'verify.json'))
    (line/'gates/accepted.json').unlink()
    save(line/'gates/accepted.json',proof)
    hold=line/'gates/i2-export-hold.txt'
    hold.write_text('ValueError local CLI credential in trace\n')
    finding=tmp_path/'acceptance/qa'/line.name/(digest+'.json')
    note=read(finding)
    finding.unlink()
    save(finding,dict(note,refused_trace=sha(hold)))
    monkeypatch.setenv('LOOM_CORE','before')
    monkeypatch.setattr(op.p19_audit.package,'verify',lambda *args:{})
    monkeypatch.setattr(op.p19_audit.evidence,'final',lambda *args:proof.copy())
    def denied(path):
        assert path==folder/'session.jsonl'
        raise ValueError('local CLI credential in trace')
    monkeypatch.setattr(op.p19_audit.package,'check_trace',denied)
    return line,info,digest,sha(finding)


def test_refused_primary_can_only_reopen_without_an_export(tmp_path,delivery,monkeypatch):
    task=refused_fixture(tmp_path,delivery,monkeypatch)
    line,info,digest,_=task
    assert not op.withdraw(*task)['applied']
    assert (line/'READY').exists()
    decision=op.withdraw(*task,apply=True)
    dst=tmp_path/'acceptance/withdrawn'/line.name/digest
    assert decision['applied'] and not decision['exported']
    assert not (dst/'delivery').exists() and not (dst/'receipt.json').exists()
    assert (dst/'READY').exists() and not (line/'READY').exists()
    assert (line/'in/i3.txt').exists()
    assert sha(dst/'export-hold.txt')==sha(line/'gates/i2-export-hold.txt')
    assert op.p19_emit.file_set(line/'p19-source/v3/payload')==decision['prior']['files']


@pytest.mark.parametrize('bad',['receipt','out','paired','signature','payload','marker','no-error','other-error','active'])
def test_privacy_hold_is_only_for_an_exact_reproduced_refusal(tmp_path,delivery,monkeypatch,bad):
    task=refused_fixture(tmp_path,delivery,monkeypatch)
    line,info,digest,_=task
    if bad=='receipt':save(tmp_path/'acceptance'/info['pipeline']/(line.name+'.json'),{})
    if bad=='out':(tmp_path/'local-results'/info['pipeline']/line.name).mkdir()
    if bad=='paired':
        pair=tmp_path/'acceptance/dedup/peer.json'
        pair.parent.mkdir()
        save(pair,dict(task='sibling',peer=line.name))
    if bad=='signature':monkeypatch.setattr(op.p19_audit.evidence,'final',lambda *a:{})
    if bad=='payload':(line/'p19-source/v3/payload/rollout/run-001/session.jsonl').write_text('drift')
    if bad=='marker':(line/'gates/i2-export-hold.txt').write_text('other')
    if bad=='no-error':monkeypatch.setattr(op.p19_audit.package,'check_trace',lambda *a:None)
    if bad=='other-error':
        def denied(*a):raise ValueError('malformed data')
        monkeypatch.setattr(op.p19_audit.package,'check_trace',denied)
    if bad=='active':(line/'STATE').write_text('RUNNING i3 author')
    with pytest.raises(ValueError):op.withdraw(*task,apply=True)
    assert (line/'READY').exists() and not (line/'in/i3.txt').exists()
