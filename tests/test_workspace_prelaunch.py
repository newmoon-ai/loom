"""One proven unstarted control can be supplied once. A failed trial cannot be retried."""
from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_control_repair as operator
from workspace import foreground, package, prelaunch, presolve, trial
from workspace.package import read, save, sha


@pytest.fixture
def held(tmp_path, monkeypatch):
    line = tmp_path/'local/wave6/lanes/04/lines/p19-04-demo'
    for name in ('p19-source/v2/payload','work/source/v2/pkg','gates','review','snap/i5',
                 'work/out','author-trials','in'):
        (line/name).mkdir(parents=True,exist_ok=True)
    (line/'PUBLISH-HOLD').touch()
    (line/'COORD-RULING').write_text('external inspection')
    (line/'STATE').write_text('IDONE i5 audited=BLOCKED rc=0 held\n')
    (line/'IROUND').write_text('5\n')
    (line/'work/out/VERSION').write_text('v2\n')
    save(line/'intake.json',{})
    archive = line/'p19-source/v2/payload/task.tar'
    archive.write_text('frozen')
    key = sha(archive)
    binding = dict(archive_sha256=key,task_name='terminal-bench/'+line.name)
    base = line/'public-trials'/key
    old = base/'jobs/oracle'
    job = old/'job'
    root = job/'pkg__abc'
    for rel in ('agent','verifier','artifacts/logs/artifacts'):
        (root/rel).mkdir(parents=True)
    (old/'task').mkdir()
    (base/'jobs/nop').mkdir()
    for part in ('offline.yaml','harbor.log','job/config.json','job/lock.json',
                 'job/job.log','job/pkg__abc/config.json','job/pkg__abc/lock.json'):
        (old/part).write_text('unchanged')
    save(root/'artifacts/manifest.json', [
        dict(source='/logs/artifacts',status='empty'),dict(source='/workspace',status='failed')])
    err = ('Docker compose command failed for environment demo. Command: docker compose '
           'up --detach --wait. Return code: 1. Stdout:\nNotFound: forwarding Ping: no such job '
           + 'z'*25 + '\n')
    for f in ('exception.txt','trial.log'):
        (root/f).write_text(err)
    save(root/'result.json',dict(task_name=binding['task_name'],trial_name=root.name,
         task_checksum='a'*64,agent_info=dict(name='oracle',model_info=None),
         config=dict(agent=dict(name='oracle')),environment_setup=dict(started_at='t1',finished_at='t2'),
         agent_setup=None,agent_execution=None,agent_result=None,verifier=None,verifier_result=None,
         exception_info=dict(exception_type='RuntimeError',exception_message=err),finished_at='t3'))
    save(job/'result.json',dict(finished_at='t3',n_total_trials=1,stats=dict(
         n_completed_trials=1,n_errored_trials=1,n_running_trials=0,n_pending_trials=0,
         n_cancelled_trials=0,n_retries=0,n_input_tokens=None,n_cache_tokens=None,n_output_tokens=None)))
    grant = dict(task=line.name,version='v2',round=2,archive_sha256=key)
    save(line/'author-trials/permit.json',grant)
    save(base/'started.json',dict(permit=grant,harbor='0.23.0',at='original'))
    save(base/'interruption.json',dict(phase='nop',first_failure='oracle',exception='ValueError',
        failures=dict(oracle=dict(exception='RuntimeError',exception_sha256=sha(root/'result.json')))))
    save(line/'gates/i2-permit.json',dict(permit=grant))
    save(line/'gates/i2-workspace.json',dict(binding=binding))
    gate = line/'gates/i5-workspace.json'
    save(gate,dict(phase='revision',status='FAIL',error='ValueError held trial requires inspection'))
    save(line/'gates/i5-audit.json',dict(gate=sha(gate)))
    for f in ('review/i2-TRIAL','review/i5-BLOCKED','review/i5-request.md',
              'review/i5-findings.md','snap/i5/i5-report.md'):
        (line/f).write_text('BLOCKED '+key)
    controls=dict(oracle=dict(passed=3,tests=3,reward=1),nop=dict(
        passed=1,tests=3,reward=0,task_checksum='a'*64))
    monkeypatch.setattr(trial.runner,'measurement',lambda *a:(None,controls['nop']))
    monkeypatch.setattr(trial,'controls',lambda *a:controls)
    monkeypatch.setattr(trial,'permit',lambda *a,**kw:grant)
    monkeypatch.setattr(package,'verify',lambda *a:binding)
    monkeypatch.setattr(operator.harbor,'version',lambda:'0.23.0')
    monkeypatch.setattr(operator.harbor,'engine_ready',lambda:None)
    monkeypatch.setattr(operator.docker_admission,'before_trial',lambda:None)
    def forbid(*a,**kw):
        pytest.fail('must never enter solver')
    monkeypatch.setattr(trial.runner,'single',forbid)
    calls=[]
    def control(a, d, arm):
        assert a==archive and d==old and arm=='oracle'
        assert (base/'interruption.json').exists()
        d.mkdir()
        (d/'new').write_text(arm)
        calls.append(arm)
    monkeypatch.setattr(operator.harbor,'control',control)
    plan,b,g = operator.inspect(line,'v2',5)
    assert b==binding and g==grant
    return line,base,binding,grant,package.digest(plan),calls


def rewrite(f,obj):
    f.unlink()
    save(f,obj)


def authorize(held):
    line,base,binding,grant,pin,calls=held
    record=operator.complete(line,'v2',5,pin)
    assert calls==['oracle']
    assert (line/'COORD-RULING').exists()
    assert record['attempt_round']==5 and record['next_round']==6
    presolve.witness(line,record,operator=True)
    (line/'COORD-RULING').unlink()
    (line/'in/i6.txt').write_text('reviewed')
    (line/'STATE').write_text('RUNNING i6 author resumed\n')
    return record


def test_one_missing_control_and_exact_first_claim(held):
    line,base,binding,grant,pin,calls=held
    orig=prelaunch.snapshot(base/'jobs/oracle')
    nop=prelaunch.snapshot(base/'jobs/nop')
    incident=sha(base/'interruption.json')
    record=authorize(held)
    assert prelaunch.snapshot(base/prelaunch.FOLDER/'oracle')==orig
    assert sha(base/prelaunch.FOLDER/'interruption.json')==incident
    assert prelaunch.snapshot(base/'jobs/nop')==nop
    env=dict(LOOM_BATCH='P19-checkpoint', BASH_DEFAULT_TIMEOUT_MS='2h',BASH_MAX_TIMEOUT_MS='24h')
    assert foreground.select(line,'author',line/'in/i6.txt',env)=='24h'
    assert foreground.select(line,'author',line/'in/i7.txt',env)=='2h'
    args=line,'v2',binding,grant,'0.23.0'
    assert presolve.claim(*args)['nop']['passed']==1
    assert foreground.select(line,'author',line/'in/i6.txt',env)=='2h'
    with pytest.raises(ValueError):
        presolve.claim(*args)
    assert read(base/presolve.NAME)==record
    save(base/'finished.json',dict(continued_before_solve=sha(base/presolve.NAME)))
    assert presolve.check(*args[:-1],operator=True)['continued_before_solve']==sha(base/presolve.NAME)
    (base/prelaunch.FOLDER/'oracle/harbor.log').write_text('tampered')
    with pytest.raises(ValueError):
        presolve.check(*args[:-1],operator=True)


@pytest.mark.parametrize('which',[
    'extra','solver','payload','claim','active','pause','permit','command','agent','verifier',
    'artifacts','hash','old','link','different','failed_nop','completed','next','nohold',
    'audit','nonce','incident','retries','started','agent_result','verifier_result','pending',
    'no_build','prior_claim','round','prelaunch','wrong_hash','ruling','judge','truncated'])
def test_ambiguous_evidence_never_starts_anything(held,which,monkeypatch):
    line,base,binding,grant,pin,calls=held
    failed=base/'jobs/oracle/job/pkg__abc'
    incident=base/'interruption.json'
    if which in ('agent','verifier','artifacts'):
        (failed/which/'entry').touch()
    elif which in ('agent_result','verifier_result','started','no_build','different','judge'):
        obj=read(failed/'result.json')
        if which=='started':obj['agent_execution']={'started_at':'now'}
        elif which=='judge':obj['verifier']={'started_at':'now'}
        elif which=='no_build':obj['exception_info']['exception_message']='some other problem'
        elif which=='different':obj['task_checksum']='0'*64
        else:obj[which]={}
        rewrite(failed/'result.json',obj)
        inc=read(incident)
        inc['failures']['oracle']['exception_sha256']=sha(failed/'result.json')
        rewrite(incident,inc)
    elif which in ('retries','pending'):
        f=failed.parent/'result.json'
        obj=read(f)
        obj['stats']['n_retries' if which=='retries' else 'n_pending_trials']=1
        rewrite(f,obj)
    elif which=='incident':
        x=read(incident)
        x['phase']='solver-or-regrade'
        rewrite(incident,x)
    elif which=='link':(base/'jobs/nop/other').symlink_to(base)
    elif which=='failed_nop':monkeypatch.setattr(trial.runner,'measurement',lambda *a:(None,dict(reward=1)))
    elif which=='nonce':pin='0'*64
    elif which=='nohold':(line/'PUBLISH-HOLD').unlink()
    elif which=='ruling':(line/'COORD-RULING').unlink()
    elif which=='prior_claim':presolve.authority(line,binding['archive_sha256']).mkdir(parents=True)
    elif which=='round':(line/'IROUND').write_text('4')
    elif which=='active':(line/'.running').write_text(str(prelaunch.os.getpid()))
    elif which=='truncated':(failed/'trial.log').write_text('')
    else:
        f={'extra':base/'jobs/other','solver':base/'session','payload':line/'p19-source/v2/payload/rollout',
           'claim':base/presolve.NAME,'pause':line/'PAUSE','permit':line/'gates/i5-permit.json',
           'command':failed/'exception.txt','hash':line/'review/i5-request.md',
           'old':base/'jobs/oracle/harbor.log','completed':base/'finished.json',
           'next':line/'in/i6.txt','audit':line/'gates/i5-workspace.json',
           'prelaunch':base/prelaunch.FOLDER,'wrong_hash':line/'p19-source/v2/payload/task.tar'}[which]
        f.write_text('{}')
    with pytest.raises((ValueError, KeyError, OSError)):
        operator.complete(line,'v2',5,pin)
    assert calls==[] and not (base/'controls.json').exists()


@pytest.mark.parametrize('which',['failed','wrong','nop','drift'])
def test_no_retry_if_replacement_fails(held,monkeypatch,which):
    line,base,binding,grant,pin,calls=held
    def fail(*a):
        calls.append('oracle')
        if which=='failed':raise RuntimeError('failed control')
        a[1].mkdir()
        if which=='drift': (base/'jobs/nop/new').touch()
        if which=='wrong':monkeypatch.setattr(trial,'controls',lambda *a:dict(oracle=dict(passed=2,tests=3)))
        if which=='nop':monkeypatch.setattr(trial,'controls',lambda *a:dict(
            oracle=dict(passed=3,tests=3),nop=dict(passed=2,tests=3)))
    monkeypatch.setattr(operator.harbor,'control',fail)
    with pytest.raises((RuntimeError, ValueError)):
        operator.complete(line,'v2',5,pin)
    assert (base/'interruption.json').exists() and (base/prelaunch.FOLDER/'oracle').is_dir()
    with pytest.raises((OSError,ValueError)):
        operator.complete(line,'v2',5,pin)
    assert calls==['oracle']
    assert not list(presolve.authority(line,binding['archive_sha256']).iterdir())


@pytest.mark.parametrize('changed',[
    'jobs/oracle/new','jobs/nop/new','prelaunch-oracle/decision.json',
    'prelaunch-oracle/oracle/job/job.log','prelaunch-oracle/interruption.json',
    'controls.json','started.json','prelaunch-oracle/other'])
def test_tampering_blocks_first_solver(held,changed):
    line,base,binding,grant,pin,calls=held
    authorize(held)
    (base/changed).write_text('{}')
    with pytest.raises((ValueError,KeyError,OSError)):
        presolve.claim(line,'v2',binding,grant,'0.23.0')
    assert not (base/presolve.NAME).exists()


def buildkit(held, arm, monkeypatch, fault=''):
    line,base,binding,grant,_,calls=held
    area=base/'jobs'
    original=area/'oracle'
    if arm=='nop':
        (area/'nop').rmdir()
        original.rename(area/'nop')
        (original/'agent').mkdir(parents=True)
        log=original/'agent/oracle.txt'
        log.write_text('oracle completed')
        good=dict(passed=3,tests=3,reward=1,task_checksum='a'*64)
        if fault=='partial':good.update(passed=2)
        if fault=='wrong-reference':good.update(task_checksum='b'*64)
        if fault=='missing-log':log.unlink()
        child=original
        monkeypatch.setattr(trial.runner,'measurement',lambda *a:(child,good))
        def controls(*a):
            return dict(oracle=dict(good,oracle_log_sha256=sha(log)),nop=dict(
                passed=3 if fault=='empty-full' else 1,tests=3,reward=0,task_checksum='a'*64))
        monkeypatch.setattr(trial,'controls',controls)
        def control(archive,dest,name):
            assert name=='nop' and dest==area/'nop' and log.exists()
            dest.mkdir()
            (dest/'new').write_text(name)
            calls.append(name)
        monkeypatch.setattr(operator.harbor,'control',control)
    if arm=='eval':
        original.rename(area/'eval')
        (area/'eval/submitted').mkdir()
        (area/'eval/forge_task_agent.py').touch()
    d=area/arm
    root=d/'job/pkg__abc'
    action='up --detach --wait' if arm=='eval' else 'build'
    if fault=='command':action='start'
    err=('Docker compose command failed for environment demo. Command: docker compose '
         '-f /tmp/docker-compose-mounts.json '+action+'. Return code: 1. Stdout: '
         '#1 [internal] load local bake definitions\n#1 reading from stdin 1.15kB done\n'
         '#1 DONE 0.0s\nNotFound: forwarding Ping: no such job '+'q'*25+'\n\n. Stderr: None. ')
    if fault=='late':err=err.replace('#1 DONE 0.0s\n','#1 DONE 0.0s\n#2 RUN make\n')
    if fault=='mixed':err+='unexpected output'
    for f in ('exception.txt','trial.log'):
        (root/f).write_text(err)
    info=read(root/'result.json')
    info['agent_info']['name']='submission' if arm=='eval' else arm
    info['config']['agent']['name']='forge_task_agent:Submission' if arm=='eval' else arm
    if fault=='solver':info['config']['agent']['name']='forge_task_agent:RecordedClaude'
    if fault=='ran':info['agent_execution']=dict(started_at='t2')
    if fault=='verifier':info['verifier_result']={}
    if fault=='empty-setup':info['environment_setup']['finished_at']=None
    if fault=='retry':
        summary=d/'job/result.json'
        content=read(summary)
        content['stats']['n_retries']=1
        rewrite(summary,content)
    info['exception_info']['exception_message']=err
    rewrite(root/'result.json',info)
    incident=base/'interruption.json'
    event=dict(phase='solver-or-regrade' if arm=='eval' else 'nop',first_failure=arm,
        exception='ValueError',failures={arm:dict(exception='RuntimeError',exception_sha256=sha(root/'result.json'))})
    if fault=='extra':event['failures']['solve']=None
    rewrite(incident,event)
    return d,incident


@pytest.mark.parametrize('arm',['oracle','nop','eval'])
def test_buildkit_before_launch_only(held,monkeypatch,arm):
    line,base,binding,grant,_,calls=held
    failed,incident=buildkit(held,arm,monkeypatch)
    assert prelaunch.failure(failed,incident,binding,arm)=='a'*64
    if arm=='eval':
        with pytest.raises(ValueError):operator.inspect(line,'v2',5)
        assert not calls
        return
    other='nop' if arm=='oracle' else 'oracle'
    kept=prelaunch.snapshot(base/'jobs'/other)
    plan,b,g=operator.inspect(line,'v2',5)
    assert b==binding and g==grant and prelaunch.missing(plan)==arm
    record=operator.complete(line,'v2',5,package.digest(plan))
    assert calls==[arm] and prelaunch.snapshot(base/'jobs'/other)==kept
    presolve.witness(line,record,operator=True)
    (line/'COORD-RULING').unlink()
    (line/'in/i6.txt').write_text('reviewed')
    (line/'STATE').write_text('RUNNING i6 author resumed\n')
    assert presolve.claim(line,'v2',binding,grant,'0.23.0')['nop']['passed']==1
    with pytest.raises(ValueError):
        presolve.claim(line,'v2',binding,grant,'0.23.0')
    (base/(prelaunch.NOP_FOLDER if arm=='oracle' else prelaunch.FOLDER)).mkdir()
    with pytest.raises(ValueError):presolve.registration(line,'v2',binding,grant)


@pytest.mark.parametrize('arm',['oracle','nop','eval'])
@pytest.mark.parametrize('fault',['command','late','solver','ran','verifier','empty-setup','retry','extra'])
def test_buildkit_no_ambiguous_retry(held,monkeypatch,arm,fault):
    d,incident=buildkit(held,arm,monkeypatch,fault)
    with pytest.raises(ValueError):prelaunch.failure(d,incident,held[2],arm)
    assert not held[-1]


@pytest.mark.parametrize('fault',['partial','wrong-reference','missing-log','empty-full'])
def test_keep_valid_reference_only(held,monkeypatch,fault):
    line,base,binding,grant,_,calls=held
    buildkit(held,'nop',monkeypatch,fault)
    if fault=='empty-full':
        plan,_,_=operator.inspect(line,'v2',5)
        with pytest.raises(ValueError):operator.complete(line,'v2',5,package.digest(plan))
        assert calls==['nop'] and not (base/'controls.json').exists()
    else:
        with pytest.raises((ValueError,FileNotFoundError)):operator.inspect(line,'v2',5)
        assert not calls
    assert (base/'interruption.json').exists() and not (base/'session').exists()


@pytest.mark.parametrize('arm',['oracle','nop','eval'])
@pytest.mark.parametrize('fault',['command','late','solver','ran','verifier','empty-setup','retry','extra','mixed','ok'])
def test_inline_recovery_is_stricter_than_legacy(held,monkeypatch,arm,fault):
    from workspace import build_start
    line,base,binding,grant,_,_=held
    d,incident=buildkit(held,arm,monkeypatch,fault)
    event=read(incident)
    if fault=='ok':
        assert prelaunch.observed(d,event,binding,arm)=='a'*64
    else:
        with pytest.raises(ValueError):prelaunch.observed(d,event,binding,arm)
    assert build_start.detect(base,event['phase'],ValueError('expected one completed trial'),
                              binding,'now') is None  # a recorded hold is never reopened


def test_inline_recovery_ignores_legacy_and_other_errors(held):
    from workspace import build_start
    line,base,binding,grant,_,_=held
    record=read(base/'interruption.json')
    with pytest.raises(ValueError):
        prelaunch.observed(base/'jobs/oracle',record,binding,'oracle')
    (base/'interruption.json').unlink()
    for failure in (ValueError('expected one completed trial'),TimeoutError(),
                    ValueError('control failed'),RuntimeError('expected one completed trial')):
        assert build_start.detect(base,'nop',failure,binding,'now') is None


@pytest.mark.parametrize('arm',['oracle','nop','eval'])
@pytest.mark.parametrize('fault',['ok','second-error','changed-permit','wrong-peer','executed'])
def test_inline_environment_transaction(held,monkeypatch,arm,fault):
    from workspace import build_start,layer_replay,replay_preflight
    line,base,binding,grant,_,_=held
    d,incident=buildkit(held,arm,monkeypatch,'ran' if fault=='executed' else '')
    old=line/'stopped'
    d.rename(old)
    (base/'interruption.json').unlink()
    (base/'started.json').unlink()
    (base/'jobs').rename(line/'other-jobs')
    base.rmdir()
    (line/'COORD-RULING').unlink()
    (line/'STATE').write_text('RUNNING i5 author current')
    monkeypatch.setattr(package,'cached',lambda *a:None)
    monkeypatch.setattr(package.toolchains,'selected',lambda *a:'go')
    monkeypatch.setattr(Path,'is_socket',lambda path:True)
    monkeypatch.setenv('LOOM_SOLVE_MODEL',trial.runner.MODEL)
    monkeypatch.setenv('LOOM_SOLVE_SOCKET','/test/example.sock')
    monkeypatch.setenv('LOOM_SOLVE_URL','http://localhost')
    monkeypatch.setenv('LOOM_SOLVE_KEY','local-test')
    monkeypatch.setattr(presolve,'authority',lambda *a:line/'never-authorized')
    if fault=='changed-permit':
        monkeypatch.setattr(trial,'permit',lambda *a,**kw:dict(grant,round=9)
                            if (base/'started.json').exists() and not old.exists() else grant)
    calls=[]
    def record(name):
        return dict(trial='new-'+name,passed=1 if name=='nop' else 3,tests=3,reward=int(name!='nop'),
                    valid=True,task_checksum='a'*64,test_results=[dict(name='case')])
    def measurement(root,bind,name,hv):
        result=record(name)
        if fault=='wrong-peer' and name=='nop' and arm=='oracle':result['passed']=3
        if fault=='wrong-peer' and name=='oracle' and arm=='nop':result['passed']=0
        return root,result
    monkeypatch.setattr(trial.runner,'measurement',measurement)
    def controls(b,bind,hv):
        if arm!='eval' and (old.exists() or calls.count(arm)<2):
            raise ValueError('expected one completed trial')
        result=dict(oracle=record('oracle'),nop=record('nop'))
        result['oracle']['oracle_log_sha256']=sha(b/'jobs/oracle/agent/oracle.txt')
        return result
    monkeypatch.setattr(trial,'controls',controls)
    def control(archive,dest,name):
        calls.append(name)
        dest.parent.mkdir(parents=True,exist_ok=True)
        if name==arm and old.exists():old.rename(dest);return
        if name==arm and fault=='second-error':raise ValueError('expected one completed trial')
        dest.mkdir()
        if name=='oracle':
            (dest/'agent').mkdir()
            (dest/'agent/oracle.txt').write_text('verified')
    monkeypatch.setattr(trial.harbor,'control',control)
    payload=line/'p19-source/v2/payload'
    answer=record('solve')
    final=dict(answer,eval=record('eval'))
    def finish(root,work,bind,hv,meta):
        calls.append('eval')
        assert meta==answer==read(work/'solve.json')
        if fault=='second-error' and arm=='eval':raise ValueError('expected one completed trial')
        assert not (work/'eval').exists()
        (work/'eval').mkdir()
        (root/'rollout').mkdir()
        (work/'captured').rename(root/'rollout/run-001')
        save(root/'rollout/run-001/verify.json',final)
        return final
    def single(root,work,bind,hv):
        calls.append('solve')
        (work/'captured').mkdir(parents=True)
        (work/'solve').mkdir()
        (work/'captured/submission.tar.gz').write_text('a')
        (work/'captured/session.jsonl').write_text('b')
        save(work/'solve.json',answer)
        if arm=='eval':
            calls.append('eval')
            old.rename(work/'eval')
            raise ValueError('expected one completed trial')
        return finish(root,work,bind,hv,answer)
    monkeypatch.setattr(trial.runner,'single',single)
    monkeypatch.setattr(trial.runner,'finish_capture',finish)
    monkeypatch.setattr(trial.runner,'audit',lambda *a:final)
    monkeypatch.setattr(trial.runner,'verified_capture',lambda *a:{} if fault=='wrong-peer' else answer)
    monkeypatch.setattr(layer_replay,'plugin',lambda:'')
    def original(stopped,solve,meta,captured,*,build_failure):
        assert read(build_failure)['first_failure']=='eval'
        assert captured.read_text()=='a' and solve==base/'session/solve'
        return dict(tree=prelaunch.snapshot(stopped))
    monkeypatch.setattr(replay_preflight,'original',original)
    args=(line,'v2',binding)
    if fault!='ok':
        with pytest.raises(ValueError):trial.run(*args)
        assert not (base/'finished.json').exists() and (base/'interruption.json').exists()
        assert calls.count('solve')==int(arm=='eval')
        assert calls.count(arm)==(2 if fault=='second-error' else 1)
        return
    trial.run(*args)
    assert calls.count('solve')==1 and calls.count(arm)==2 and len(calls)==5
    folder=base/build_start.FOLDER
    assert sha(folder/'decision.json')==read(base/'finished.json')[build_start.MARKER]
    assert trial.audit(*args)['passed']==3
    with pytest.raises(ValueError):trial.run(*args)
    assert len(calls)==5
    (folder/'first/harbor.log').write_text('tampered')
    with pytest.raises(ValueError):trial.audit(*args)


def both_unstarted(held, monkeypatch, fault=''):
    import shutil
    line,base,binding,grant,_,calls=held
    area=base/'jobs'
    root,incident=buildkit(held,'oracle',monkeypatch)
    (area/'nop').rmdir()
    shutil.copytree(root,area/'nop')
    old=area/'nop/job/pkg__abc'
    new=old if fault=='same-trial' else old.with_name('pkg__def')
    if new!=old:old.rename(new)
    f=new/'result.json'
    result=read(f)
    result['trial_name']=new.name
    result['agent_info']['name']=result['config']['agent']['name']='nop'
    if fault=='ran':result['agent_execution']=dict(started_at='t2')
    if fault=='graded':result['verifier_result']=dict(score=0)
    if fault=='input':result['task_checksum']='b'*64
    if fault=='command':
        result['exception_info']['exception_message']=result['exception_info']['exception_message'].replace('build.', 'start.')
    rewrite(f,result)
    data=read(incident)
    data['failures']['nop']=dict(exception='RuntimeError',exception_sha256=sha(f))
    if fault=='third':data['failures']['solve']=None
    if fault=='wrong-first':data['first_failure']='nop'
    if fault=='hash':data['failures']['oracle']['exception_sha256']=sha(f)
    rewrite(incident,data)
    grant.update(round=4)
    for name in ('review/i2-TRIAL','gates/i2-permit.json'):
        (line/name).rename(line/name.replace('i2','i4'))
    for name in ('author-trials/permit.json','gates/i4-permit.json'):
        rewrite(line/name,grant if name.startswith('author') else dict(permit=grant))
    rewrite(base/'started.json',dict(permit=grant,harbor='0.23.0',at='original'))
    if fault!='filled':(line/'review/i5-BLOCKED').write_text('')
    if fault=='findings':(line/'review/i5-findings.md').write_text('BLOCKED')
    if fault=='report':(line/'snap/i5/i5-report.md').write_text('no archive')
    if fault=='solver':(base/'session').mkdir()
    if fault=='hold':(line/'review/i5-BLOCKED').write_text('other')
    def controls(*args):
        return dict(oracle=dict(passed=3,tests=3,reward=1,trial='pkg__ghi',task_checksum='a'*64),
                    nop=dict(passed=3 if fault=='full' else 1,tests=3,reward=0,
                             trial='pkg__def' if fault=='reused' else 'pkg__jkl',
                             task_checksum=('b' if fault=='replacement' else 'a')*64))
    def control(archive,dest,name):
        assert archive==line/'p19-source/v2/payload/task.tar'
        assert (base/'interruption.json').exists()
        assert {k.name for k in (base/prelaunch.PAIR_FOLDER).iterdir()}=={'oracle','nop',prelaunch.LEDGER}
        assert dest==area/name
        dest.mkdir()
        (dest/'new').write_text(name)
        calls.append(name)
        if name=='oracle' and fault=='mutation':(base/'session').mkdir()
        if name=='nop' and fault=='broken':raise RuntimeError('replacement failed')
    monkeypatch.setattr(trial,'controls',controls)
    monkeypatch.setattr(operator.harbor,'control',control)
    monkeypatch.setattr(trial.runner,'measurement',lambda *a:pytest.fail('not a completed control'))
    return line,base,binding,grant,calls


@pytest.mark.parametrize('fault',['','filled'])
def test_two_closed_bake_failures_before_one_first_claim(held,monkeypatch,fault):
    line,base,binding,grant,calls=both_unstarted(held,monkeypatch,fault)
    plan,_,_=operator.inspect(line,'v2',5)
    assert plan['schema']==prelaunch.PAIR_SCHEMA and set(plan['original'])=={'oracle','nop'}
    record=operator.complete(line,'v2',5,package.digest(plan))
    assert calls==['oracle','nop']
    presolve.witness(line,record,operator=True)
    assert not (base/'interruption.json').exists() and (line/'COORD-RULING').exists()
    for arm in prelaunch.ARMS:
        assert prelaunch.snapshot(base/prelaunch.PAIR_FOLDER/arm)==plan['original'][arm]
    (line/'COORD-RULING').unlink()
    (line/'in/i6.txt').write_text('reviewed')
    (line/'STATE').write_text('RUNNING i6 author resumed\n')
    assert presolve.claim(line,'v2',binding,grant,'0.23.0')==read(base/'controls.json')
    with pytest.raises(ValueError):presolve.claim(line,'v2',binding,grant,'0.23.0')


@pytest.mark.parametrize('fault',['ran','graded','input','same-trial','command','third','wrong-first',
                                  'hash','findings','report','solver','hold'])
def test_pair_requires_independent_evidence_before_reservation(held,monkeypatch,fault):
    line,base,_,_,calls=both_unstarted(held,monkeypatch,fault)
    with pytest.raises((ValueError,KeyError,OSError)):operator.inspect(line,'v2',5)
    assert not calls and not (base/prelaunch.PAIR_FOLDER).exists()


@pytest.mark.parametrize('fault',['broken','mutation','full','reused','replacement'])
def test_no_retry_of_partially_replaced_pair(held,monkeypatch,fault):
    line,base,binding,grant,calls=both_unstarted(held,monkeypatch,fault)
    plan,_,_=operator.inspect(line,'v2',5)
    for _ in range(2):
        with pytest.raises((ValueError,OSError,RuntimeError)):
            operator.complete(line,'v2',5,package.digest(plan))
    assert calls==(['oracle'] if fault=='mutation' else ['oracle','nop'])
    assert (base/'interruption.json').exists() and not (base/'controls.json').exists()
    assert not list(presolve.authority(line,binding['archive_sha256']).iterdir())


@pytest.mark.parametrize('name',['jobs/nop/new','jobs/oracle/new','prelaunch-controls/decision.json',
                                'prelaunch-controls/nop/harbor.log','prelaunch-controls/oracle/job/job.log',
                                'prelaunch-controls/interruption.json'])
def test_paired_record_binds_both_originals_and_replacements(held,monkeypatch,name):
    line,base,binding,grant,calls=both_unstarted(held,monkeypatch)
    plan,_,_=operator.inspect(line,'v2',5)
    operator.complete(line,'v2',5,package.digest(plan))
    (base/name).write_text('{}')
    with pytest.raises((ValueError,OSError,KeyError)):
        record=presolve.registration(line,'v2',binding,grant)
        presolve.witness(line,record,operator=True)
