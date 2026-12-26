from pathlib import Path
import json
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import examples,package,receiver,runner


def fixture(tmp_path,monkeypatch,role='author',task='task'):
    line=tmp_path/task
    home=line/('work' if role=='author' else 'review/ws')
    src=home/'my sample'
    src.mkdir(parents=True)
    (src/'script.py').write_text('print(1)\n')
    (src/'script.py').chmod(0o755)
    monkeypatch.chdir(home)
    (line/'STATE').write_text('RUNNING i1 '+role+' turn')
    archive=line/'task.tar'
    archive.write_text('fixture')
    binding=dict(task_name='terminal-bench/'+task,archive_sha256=package.sha(archive),
                 inventory_sha256=package.digest({}),image='tag',git={'commit':'a'})
    monkeypatch.setattr(package,'check_image',lambda _:binding['git'])
    def unpack(_,root):
        pkg=root/'pkg'
        pkg.mkdir(parents=True)
        return pkg
    monkeypatch.setattr(package,'unpack',unpack)
    return line,archive,binding,src


@pytest.mark.parametrize('fault',['none','zero','image','tree','volume','entry','source','permit','log','stale','timing'])
@pytest.mark.parametrize('role',['author','auditor'])
def test_private_measurement_is_bound_and_not_reused(tmp_path,monkeypatch,role,fault):
    line,archive,binding,src=fixture(tmp_path,monkeypatch,role)
    calls=[]
    def invoke(pkg,iid,arm,proof,answer,*,private_example):
        assert private_example is True
        calls.append(arm)
        assert answer['dir']!=src and src not in answer['dir'].parents
        assert answer['hash']==runner.tree_hash(src)==runner.tree_hash(answer['dir'])
        assert (answer['dir']/'script.py').stat().st_mode&0o111==0o111
        proof.mkdir()
        state=dict(before=answer['hash'],after='bad' if fault=='tree' else answer['hash'])
        score=int(fault!='zero')
        record=dict(arm=arm,image=iid if fault!='image' else 'unrelated',
                    empty_anonymous_volume=fault!='volume',workspace=state,
                    launcher_exit=False if fault=='entry' else 0,
                    passed=score,tests=1,reward=score)
        package.save(proof/'observed.json',record if fault!='log' else {})
        if fault!='timing':(proof/'docker.steps.jsonl').write_text('{}\n')
        if fault=='source':(src/'script.py').write_text('changed')
        if fault=='permit':
            (line/'author-trials').mkdir()
            (line/'author-trials'/(binding['archive_sha256']+'.permit.json')).touch()
        if fault=='stale':archive.write_text('different')
        return record
    monkeypatch.setattr(receiver,'check_in_container',invoke)
    def run():return examples.check(line,'v1',archive,binding,Path('my sample'))
    if fault in ('none','zero'):
        report=run()
        assert report['reward']==int(fault!='zero') and report['signable'] is False
        with pytest.raises(ValueError,match='already attempted'):run()
    else:
        with pytest.raises(ValueError):run()
    proof,=(src.parent/'p19-probes').glob('example-*')
    assert package.read(proof/'diagnostic.json')['signable'] is False
    assert (proof/'report.json').exists()==(fault in ('none','zero'))
    assert calls==['submission']
    assert not any((line/k).exists() for k in ('READY','gates','public-trials','DELIVERED'))


@pytest.mark.parametrize('case',['outside','own-root','proofs','symlink','link-in-tree','linked-file',
                                 'empty','cache','trial','permit','held','signed','bad-name','bad-archive'])
def test_invalid_example_stops_before_docker(tmp_path,monkeypatch,case):
    line,archive,binding,src=fixture(tmp_path,monkeypatch)
    def no(*a,**kw):pytest.fail('must refuse before invocation')
    monkeypatch.setattr(receiver,'check_in_container',no)
    monkeypatch.setattr(package,'check_image',no)
    if case=='outside':src=line
    if case=='own-root':src=src.parent
    if case=='proofs':
        src=src.rename(src.parent/'p19-probes')
    if case=='symlink':
        alias=src.parent/'alias'
        alias.symlink_to(src,target_is_directory=True)
        src=alias
    if case=='link-in-tree':(src/'other').symlink_to(archive)
    if case=='linked-file':(src/'other').hardlink_to(archive)
    if case=='empty':(src/'script.py').unlink()
    if case=='cache':(src/'.git').mkdir()
    if case=='trial':(line/'public-trials'/binding['archive_sha256']).mkdir(parents=True)
    if case=='permit':
        (line/'author-trials').mkdir()
        (line/'author-trials'/(binding['archive_sha256']+'.permit.json')).touch()
    if case=='held':(line/'STOP').touch()
    if case=='signed':(line/'READY').touch()
    if case=='bad-name':binding['task_name']='terminal-bench/other'
    if case=='bad-archive':binding['archive_sha256']='a'*64
    with pytest.raises(ValueError):examples.check(line,'v1',archive,binding,src)
    assert not list(line.rglob('report.json'))


def example_record(src,binding,name,states,owner=False,version='v1',ratio=False):
    from workspace import diagnostics
    import shutil
    home=src.parent
    line=home.parent if home.name=='work' else home.parent.parent
    dest=diagnostics.destination(line,version,binding['archive_sha256'])
    (src/'script.py').write_text('print('+repr(name)+')\n')
    key=runner.tree_hash(src)
    root=dest.with_name('example-'+dest.name+'-'+key+('-owner' if owner else ''))
    log=root/'check'
    v=log/'verifier'
    v.mkdir(parents=True)
    shutil.copytree(src,root/'source')
    if owner:(root/'source').chmod(0o700)
    meta=dict(archive=binding['archive_sha256'],image=binding['image'],kind='private-example',workspace=key,
              task=binding['task_name'],private_modes=owner,signable=False)
    package.save(root/'diagnostic.json',meta)
    tests=[dict(name=k,status='passed' if value else 'failed') for k,value in states.items()]
    n=sum(states.values())
    package.save(v/'ctrf.json',dict(results=dict(summary=dict(tests=len(states),passed=n,failed=len(states)-n),tests=tests)))
    score=n/len(states) if ratio else int(n==len(states))
    (v/'reward.txt').write_text(str(score))
    (v/'verifier.log').write_text('completed')
    (log/'docker.steps.jsonl').write_text('{}\n')
    package.save(log/'observed.json',dict(arm='submission',image=binding['image'],workspace=dict(before=key,after=key),
          empty_anonymous_volume=True,launcher_exit=0,reward=score,verifier_log=package.sha(v/'verifier.log'),
          **runner.checked_cases(log,score,'ratio' if ratio else 'binary')))
    package.save(root/'report.json',dict(meta,passed=n,tests=len(states),reward=score,
          evidence=package.sha(log/'observed.json'),timings=package.sha(log/'docker.steps.jsonl')))
    return key,root


@pytest.mark.parametrize('role',['author','auditor'])
@pytest.mark.parametrize('owner',[False,True])
@pytest.mark.parametrize('different',[False,True])
def test_existing_example_contrast_rechecks_case_transitions_without_dispatch(tmp_path,monkeypatch,role,owner,different):
    line,arc,b,src=fixture(tmp_path,monkeypatch,role)
    origin=dict(a=1,b=not different,c=1,d=not different)
    altered=dict(d=not different,b=1,a=not different,c=1)
    first,one=example_record(src,b,'base',origin,owner)
    second,two=example_record(src,b,'other',altered,owner)
    monkeypatch.setattr(receiver,'docker',lambda *a,**k:pytest.fail('unexpected Docker invocation'))
    initial=sorted(line.rglob('*'))
    result=examples.compare(line,'v1',arc,b,first,second,private_modes=owner)
    assert result['passed_to_failed']==(['a'] if different else [])
    assert result['failed_to_passed']==(['b'] if different else [])
    assert result['both_passed']==(1 if different else 4) and result['both_failed']==int(different)
    assert result['paths']==['script.py'] and result['changed_files']==1
    assert result['signable'] is False and sorted(line.rglob('*'))==initial


@pytest.mark.parametrize('case',['changed','again','perms','scope','trial','names','bad-digest','mirror','entry',
                                 'trace','invalid','log','skipped','report','linked','timing','mixed'])
def test_private_contrast_fails_closed_on_incomplete_or_unrelated_observations(tmp_path,monkeypatch,case):
    line,arc,b,src=fixture(tmp_path,monkeypatch)
    first,one=example_record(src,b,'base',dict(a=1,b=1))
    second,two=example_record(src,b,'other',dict(a=1,c=0) if case=='names' else dict(a=1,b=0),case=='mixed')
    v=two/'check/verifier'
    def change(f,k,value):
        d=package.read(f);d[k]=value;f.write_text(json.dumps(d))
    if case=='changed':(two/'source/script.py').write_text('changed')
    if case=='again':second=first
    if case=='perms':change(two/'diagnostic.json','private_modes',0)
    if case=='scope':change(two/'diagnostic.json','task','different')
    if case=='trial':(line/'public-trials'/b['archive_sha256']).mkdir(parents=True)
    if case=='bad-digest':second='../abc'
    if case=='mirror':change(two/'check/observed.json','arm','oracle')
    if case=='entry':change(two/'check/observed.json','launcher_exit',False)
    if case=='trace':change(two/'check/observed.json','test_results',[])
    if case=='invalid':(v/'invalid.json').write_text('{}')
    if case=='log':(v/'verifier.log').write_text('different')
    if case=='skipped':change(v/'ctrf.json','results',dict(tests=[dict(name='a',status='skipped')]))
    if case=='report':change(two/'report.json','signable',True)
    if case=='linked':
        (v/'ctrf.json').unlink();(v/'ctrf.json').symlink_to(one/'check/verifier/ctrf.json')
    if case=='timing':(two/'check/docker.steps.jsonl').write_text('other')
    with pytest.raises(ValueError):examples.compare(line,'v1',arc,b,first,second)



@pytest.mark.parametrize('lane',['04','05'])
def test_partial_example_contrast_rechecks_nonbinary_rewards(tmp_path,monkeypatch,lane):
    line,arc,b,src=fixture(tmp_path,monkeypatch,task='p19-'+lane+'-one__demo')
    first,_=example_record(src,b,'base',dict(a=0,b=1,c=0),ratio=True)
    second,proof=example_record(src,b,'other',dict(a=1,b=1,c=0),ratio=True)
    result=examples.compare(line,'v1',arc,b,first,second)
    assert result['failed_to_passed']==['a'] and result['both_failed']==1
    assert result['both_passed']==1 and not result['passed_to_failed']
    assert result['signable'] is False
    (proof/'check/verifier/reward.txt').write_text('0')
    with pytest.raises(ValueError,match='score disagrees'):
        examples.compare(line,'v1',arc,b,first,second)


def recorded_revision(src,line,version,changed,*,base=True,owner=False,env='same',git='same'):
    dest=line/'p19-source'/version
    pkg=dest/'build/unpacked/pkg'
    (pkg/'environment/workspace').mkdir(parents=True)
    (pkg/'environment/Dockerfile').write_text(env)
    (pkg/'tests').mkdir()
    (pkg/'tests/checks.py').write_text(version)
    (pkg/'task.toml').write_text('[environment]\ncpus=1\n')
    (dest/'payload').mkdir()
    inv=package.inventory(pkg)
    archive=dest/'payload/task.tar'
    key=package.pack(pkg,archive,inv)
    rec=dict(task_name='terminal-bench/'+line.name,image='image-'+version,git={'tree':git},
             inventory_sha256=package.digest(inv),archive_sha256=key)
    proof=dest/'build/build.json'
    package.save(proof,rec)
    package.save(dest/'sealed.json',dict(archive=key,task=line.name,receipt=package.sha(proof)))
    a,one=example_record(src,rec,'base',{version:base,'stable':True},owner,version)
    b,two=example_record(src,rec,'other',{version:changed,'stable':True},owner,version)
    return a,b,one,two,rec


@pytest.mark.parametrize('old,updated',[(True,True),(True,False),(False,True),(False,False)])
@pytest.mark.parametrize('role,owner',[('author',False),('auditor',True)])
def test_rescore_existing_sample_pairs_without_dispatch(tmp_path,monkeypatch,old,updated,role,owner):
    line,_,_,src=fixture(tmp_path,monkeypatch,role)
    x,y,*_=recorded_revision(src,line,'v2',old,owner=owner)
    a,b,*_=recorded_revision(src,line,'v10',updated,owner=owner)
    assert (x,y)==(a,b)
    monkeypatch.setattr(receiver,'docker',lambda *a,**k:pytest.fail('unexpected Docker invocation'))
    def snapshot():
        return {f:(f.stat().st_mode,package.sha(f) if f.is_file() else None) for f in line.rglob('*')}
    initial=snapshot()
    r=examples.compare_revisions(line,'v10','v2',a,b,private_modes=owner)
    assert r['before']['archive']!=r['after']['archive']
    assert r['no_longer_detected']==(not old and updated)
    assert r['newly_detected']==(old and not updated)
    assert r['previous_failure_names_only']==([] if old else ['v2'])
    assert r['current_failure_names_only']==([] if updated else ['v10'])
    assert r['signable'] is r['reuse_trial'] is False
    assert snapshot()==initial


@pytest.mark.parametrize('case',['prior-fail','new-fail','environment','git','mode','archive','input',
                                 'trial','permit','revoked','flipped','same','swap','unrelated','missing'])
def test_only_compare_two_intact_pairs_and_working_baselines(tmp_path,monkeypatch,case):
    line,_,_,src=fixture(tmp_path,monkeypatch)
    a,b,one,two,rec=recorded_revision(src,line,'v1',False,base=case!='prior-fail',owner=case=='mode')
    recorded_revision(src,line,'v2',True,base=case!='new-fail',
                      env='changed' if case=='environment' else 'same',git='other' if case=='git' else 'same')
    first='v1'
    last='v2'
    prior=line/'p19-source/v1'
    h=rec['archive_sha256']
    if case=='archive':(prior/'payload/task.tar').write_bytes(b'changed')
    if case=='input':(prior/'build/unpacked/pkg/tests/checks.py').write_bytes(b'changed')
    if case=='trial':(line/'public-trials'/h).mkdir(parents=True)
    if case=='permit':
        (line/'author-trials').mkdir();(line/'author-trials'/(h+'.permit.json')).touch()
    if case=='revoked':
        original=examples.compare
        def withdraw(*a,**k):
            result=original(*a,**k)
            if a[1]=='v2':(line/'public-trials'/h).mkdir(parents=True)
            return result
        monkeypatch.setattr(examples,'compare',withdraw)
    if case=='flipped':first,last=last,first
    if case=='same':first=last
    if case=='swap':a,b=b,a
    if case=='unrelated':first='../v1'
    if case=='missing':(two/'report.json').unlink()
    with pytest.raises((OSError,ValueError)):
        examples.compare_revisions(line,last,first,a,b)


@pytest.mark.parametrize('expected,base,sample,status',[
    ('full',4,4,'as-expected'),('full',4,3,'unexpected-loss'),
    ('loss',4,3,'as-expected'),('loss',4,4,'unexpected-full-score'),
    ('full',3,4,'check-baseline'),('loss',3,3,'check-baseline'),
    ('loss',None,4,'unexpected-full-score'),('full',None,3,'unexpected-loss'),
])
def test_example_contrast_is_private_and_directional(expected,base,sample,status):
    import io,copy
    if base is None:
        row=dict(tests=4,passed=sample,signable=False)
    else:
        row=dict(tests=4,both_passed=min(base,sample),both_failed=4-max(base,sample),
                 passed_to_failed=['a'] if base>sample else [],failed_to_passed=['b'] if base<sample else [],
                 signable=False)
    old=copy.deepcopy(row)
    out=io.StringIO()
    assert examples.show_contrast(row,None,out) is row and not out.getvalue()
    report=examples.show_contrast(row,expected,out)
    assert '私有对照' in out.getvalue() and report['signable'] is False
    assert report['contrast']==dict(expected=expected,baseline_passed=base,passed=sample,
                                     tests=4,outcome=status,signable=False)
    assert row==old


def test_private_revisions_keep_expectations_separate():
    old=dict(both_passed=1,both_failed=0,passed_to_failed=['x'],failed_to_passed=[],
             tests=2,signable=False)
    new=dict(old,both_passed=2,passed_to_failed=[])
    pair=dict(before=old,after=new,signable=False)
    full=examples.contrast(pair,'full')
    loss=examples.contrast(pair,'loss')
    assert full['before']['outcome']=='unexpected-loss'
    assert loss['after']['outcome']=='unexpected-full-score'
    assert full['after']['outcome']==loss['before']['outcome']=='as-expected'
    assert full['signable'] is loss['signable'] is False
    for changes in (dict(signable=True),dict(tests=False),dict(tests=0),dict(both_passed=True),
                    dict(passed_to_failed=['x','x']),dict(both_failed=1),dict(failed_to_passed=['x']),
                    dict(passed_to_failed='x'),dict(failed_to_passed=[None])):
        with pytest.raises(ValueError):examples.contrast(dict(old,**changes),'full')
    with pytest.raises(ValueError):examples.contrast(old,'pass')
    with pytest.raises(ValueError):examples.contrast(dict(tests=4,passed=True,signable=False),'loss')

@pytest.mark.parametrize('bad',['none','version','same','archive','task','config','file','git','receipt',
                               'evidence','trial','agent','tree','link','invalid','wrong-name'])
def test_private_prior_oracle_bound_to_evidence(tmp_path,monkeypatch,bad):
    from workspace import revision,trial
    line=tmp_path/'task'
    first='a'*64
    second='b'*64
    inv={'environment/Dockerfile':['code',False],'environment/workspace':['d',False]}
    prev=dict(inv)
    if bad=='file':prev['environment/workspace/sample']=['other',False]
    def inspect(root,v):
        assert root==line and v in ('v1','v2')
        return (first if v=='v1' else second,prev if v=='v1' else inv,
                {'environment':{'ram':2 if v=='v1' and bad=='config' else 1}})
    monkeypatch.setattr(revision,'inspect',inspect)
    for v in ('v1','v2'):
        h,tree,_=inspect(line,v)
        d=line/'p19-source'/v/'build'
        d.mkdir(parents=True)
        binding=dict(task_name='terminal-bench/task',archive_sha256=h,inventory_sha256=package.digest(tree),
                     git={'start':'old' if v=='v1' and bad=='git' else 'ok'})
        package.save(d/'build.json',binding)
    base=line/'public-trials'/first
    source=base/'jobs/oracle/job/pkg__123/artifacts/workspace'
    source.mkdir(parents=True)
    (source/'demo').write_text('ordinary reference example')
    result=dict(oracle=dict(agent='oracle' if bad!='agent' else 'submission',
                            task_name='other' if bad=='wrong-name' else 'terminal-bench/task',
                            trial='../pkg__123' if bad=='trial' else 'pkg__123',valid=bad!='invalid',
                            reward=1,archive_sha256=second if bad=='archive' else first,
                            workspace_sha256=runner.tree_hash(source)))
    package.save(base/'controls.json',result if bad!='evidence' else {'oracle':{}})
    package.save(base/'started.json',dict(harbor='test'))
    monkeypatch.setattr(trial,'controls',lambda *args:result)
    if bad=='tree':(source/'demo').write_text('drift')
    if bad=='task':binding['task_name']='terminal-bench/other'
    if bad=='receipt':binding['extra']='bad'
    if bad=='link':
        source.rename(line/'moved')
        source.symlink_to(line/'moved',target_is_directory=True)
    def grab():
        return examples.prior_reference(line,'v2',{'same':'v2','version':'../v1'}.get(bad,'v1'),binding)
    if bad!='none':
        with pytest.raises(ValueError):grab()
    else:
        folder,note=grab()
        assert folder==source and note['signable'] is False
        assert note['archive']==first and note['controls_sha256']==package.sha(base/'controls.json')
        assert not (line/'author-trials').exists()

@pytest.mark.parametrize('bad',['none','unchanged','swapped','reused','unbound','after-permit'])
@pytest.mark.parametrize('role',['author','auditor'])
def test_private_regression_example_is_independent(tmp_path,monkeypatch,bad,role):
    line,archive,binding,src=fixture(tmp_path,monkeypatch,role)
    origin=line/'archive'
    src.rename(origin)
    trial_hash=runner.tree_hash(origin)
    prior=dict(workspace=trial_hash,signable=False,archive='f'*64,version='v1',controls_sha256='e'*64)
    def lookup(p,v,old,b):
        assert (p,v,old,b)==(line,'v2','v1',binding)
        return origin,dict(prior)
    monkeypatch.setattr(examples,'prior_reference',lookup)
    called=[]
    def invoke(pkg,iid,arm,proof,answer,*,private_example):
        assert private_example is True
        called.append(arm)
        assert answer['dir']!=origin and runner.tree_hash(answer['dir'])==trial_hash
        proof.mkdir()
        state=dict(before=trial_hash,after=trial_hash)
        score=int(bad=='unchanged')
        record=dict(arm=arm,image=iid,empty_anonymous_volume=True,workspace=state,
                    launcher_exit=0,passed=score,tests=1,reward=score)
        package.save(proof/'observed.json',record)
        (proof/'docker.steps.jsonl').write_text('{}\n')
        if bad=='swapped':prior['controls_sha256']='a'*64
        if bad=='after-permit':
            (line/'author-trials').mkdir()
            (line/'author-trials'/(binding['archive_sha256']+'.permit.json')).touch()
        return record
    monkeypatch.setattr(receiver,'check_in_container',invoke)
    if bad=='unbound':prior['workspace']='c'*64
    def run():return examples.check(line,'v2',archive,binding,None,prior_oracle='v1')
    if bad in ('swapped','unbound','after-permit'):
        with pytest.raises(ValueError):run()
    else:
        report=run()
        assert report['prior_reference']==prior and report['signable'] is False
        assert report['passed']==int(bad=='unchanged')
        if bad=='reused':
            with pytest.raises(ValueError,match='already attempted'):run()
    assert called==([] if bad=='unbound' else ['submission'])
    assert runner.tree_hash(origin)==trial_hash
    with pytest.raises(ValueError):examples.check(line,'v2',archive,binding,origin,prior_oracle='v1')


@pytest.mark.parametrize('bad',['ok','grade','steps','source','permit','link','metadata','copy-tests','attempt','changed'])
def test_private_setup_recheck_is_explicit_bound_and_limited(tmp_path,monkeypatch,bad):
    line,archive,binding,src=fixture(tmp_path,monkeypatch)
    calls=[]
    def invoke(pkg,iid,arm,proof,answer,*,private_example):
        assert private_example is True
        proof.mkdir()
        calls.append(proof.parent)
        labels=['run','exec','cp','exec','exec','stop']
        if bad=='copy-tests':labels.insert(-1,'cp')
        if bad=='steps':labels[-1]='/tests/test.sh'
        (proof/'docker.steps.jsonl').write_text(''.join(json.dumps(dict(step=k,elapsed=1.0,exit_code=0))+'\n' for k in labels))
        (proof/'docker.log').write_text('setup\n')
        if len(calls)==1:
            if bad=='grade':(proof/'observed.json').write_text('{}')
            if bad=='source':(answer['dir']/'script.py').write_text('changed')
            if bad=='permit':
                (line/'author-trials').mkdir()
                (line/'author-trials'/(binding['archive_sha256']+'.permit.json')).touch()
            if bad=='metadata':(proof.parent/'diagnostic.json').write_text('{}')
            if bad=='link':
                log=proof/'docker.log'
                log.rename(tmp_path/'old')
                log.symlink_to(tmp_path/'old')
            if bad=='attempt':proof.parent.with_name(proof.parent.name+'-readback').mkdir()
            raise ValueError('setup aborted')
        if bad=='changed':(calls[0]/'check/docker.log').write_text('changed')
        state=dict(before=answer['hash'],after=answer['hash'])
        record=dict(arm=arm,image=iid,empty_anonymous_volume=True,workspace=state,
                    launcher_exit=0,passed=1,tests=1,reward=1)
        package.save(proof/'observed.json',record)
        return record
    monkeypatch.setattr(receiver,'check_in_container',invoke)
    def run():return examples.check(line,'v1',archive,binding,Path('my sample'))
    with pytest.raises(ValueError,match='setup aborted'):run()
    assert len(calls)==1 and not (calls[0]/'report.json').exists()
    if bad not in ('ok','changed'):
        with pytest.raises(ValueError):run()
        assert len(calls)==1
        return
    if bad=='changed':
        with pytest.raises(ValueError,match='inconsistent readback history'):run()
        assert len(calls)==2 and not (calls[1]/'report.json').exists()
        return
    before=package.digest(package.inventory(calls[0]))
    assert run()['signable'] is False
    assert package.digest(package.inventory(calls[0]))==before
    assert calls[0]!=calls[1] and (calls[1]/'setup-history.json').is_file()
    with pytest.raises(ValueError,match='already attempted'):run()
    assert len(calls)==2
