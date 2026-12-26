from pathlib import Path
import json
import runpy
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import workspace_coordinator as co
from workspace import evidence,package,docker_admission as guard,station_wait

HELD=dict(managed=True,disk_limit=80,disk_percent=81,inode_percent=15,inode_limit=90,available=False)
OPEN=dict(HELD,disk_percent=76,available=True)
SID='original-author'
REQUEST="P19_CAPACITY_WAIT v1"


def write(p,v):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(v)


def draft(tmp_path,monkeypatch):
    line=tmp_path/'local/lanes/01/lines/work'
    monkeypatch.setenv('LOOM_BATCH','P19-checkpoint')
    monkeypatch.delenv('LOOM_P19_ROLE',raising=False)
    monkeypatch.setattr(guard,'capacity_status',lambda:dict(HELD))
    pkg=line/'work/source/v1/pkg'
    (pkg/'environment/workspace').mkdir(parents=True)
    info={'repo':'repo','config_digest':'image'}
    write(pkg/'task.toml','task\n')
    write(pkg/'instruction.md','Help\n')
    write(line/'PUBLISH-HOLD','Local checkpoint.')
    write(line/'STATE','RUNNING i1 author test')
    write(line/'ROUND','1')
    write(line/'snap/d1/candidate.json',json.dumps(dict(line_id='work',verdict='PROPOSE',repo_id='repo',superset_id='image')))
    write(line/'gates/d1-schema.txt','OVERALL PASS')
    write(line/'review/d1-CONVERGED','approved')
    write(line/'review/d1-findings.md','satisfactory')
    write(line/'intake.json',json.dumps(info))
    write(line/'session.author',SID)
    write(line/'session.reviewer','other-session')
    write(line/'in/i1.txt','original')
    prompt=line/'in/with-inbox-author-r1.txt'
    write(prompt,'actual')
    package.save(prompt.with_suffix('.binding.json'),dict(original='i1.txt',prompt_sha256=package.sha(prompt),
        original_sha256=package.sha(line/'in/i1.txt'),role='author',round=1))
    write(line/'rounds/author-r1.meta',f'role=author round=1 rc=0 start=now end=then session={SID} resumed=no result=success done prompt={prompt}')
    stream(line)
    return line,info


def stream(line,*,cmd='p19 prepare v1',request=REQUEST,error=True,closed=True,background=False,
           version='v1',exit_code=75,extra=False,refused=True):
    call=dict(type='tool_use',id='a',name='Bash',input=dict(command=cmd,run_in_background=background))
    output=f'Exit code {exit_code}\nP19_PREPARE_HOLD {version}\nstation capacity hold before prepare'
    result=dict(type='tool_result',tool_use_id='a',content=output if refused else 'unrelated',is_error=error)
    items=[dict(type='system',subtype='init',session_id=SID),
           dict(type='assistant',message={'content':[call]})]
    if closed:items.append(dict(type='user',message={'content':[result]}))
    if extra:
        items.append(dict(type='assistant',message={'content':[dict(call,id='b')]}))
        items.append(dict(type='user',message={'content':[dict(result,tool_use_id='b',content='other')]}))
    items.append(dict(type='result',session_id=SID,is_error=False,subtype='success',result=request))
    write(line/'rounds/author-r1.jsonl',''.join(json.dumps(r)+'\n' for r in items))


@pytest.mark.parametrize('cmd',['p19 prepare v1','cd "$LINE_DIR/work" && p19 prepare v1'])
def test_release_only_same_draft_after_fresh_station_check(tmp_path,monkeypatch,cmd):
    line,info=draft(tmp_path,monkeypatch)
    stream(line,cmd=cmd)
    before={f:package.sha(line/f) for f in ('session.author','session.reviewer','rounds/author-r1.jsonl','in/i1.txt')}
    co.finish(line,info,1,0)
    state=evidence.text(line/'STATE')
    ticket=line/'gates/i1-station-r1.json'
    assert state=='STATION-HOLD i1 author '+package.sha(ticket)
    assert package.read(ticket)['binding']['draft']=='v1' and not co.wake_draft(line,info,1)
    assert evidence.text(line/'STATE')==state
    assert not any((line/k).exists() for k in ('IROUND','snap/i1','gates/i1-workspace.json','gates/i1-audit.json',
                                            'author-trials','public-trials','p19-source','READY','STOP','COORD-RULING'))
    monkeypatch.setattr(guard,'capacity_status',lambda:dict(OPEN))
    assert co.wake_draft(line,info,1)
    assert evidence.text(line/'STATE')=='DONE d1 reviewed=CONVERGED station-released=i1'
    assert all(package.sha(line/k)==h for k,h in before.items()) and not (line/'IROUND').exists()
    with pytest.raises(ValueError):
        co.wake_draft(line,info,1)


@pytest.mark.parametrize('args',[dict(closed=False),dict(cmd='p19 prepare v1 &'),dict(cmd='p19 run v1'),
    dict(cmd='printf fake'),dict(error=False),dict(background=True),dict(version='v2'),
    dict(exit_code=1),dict(extra=True),dict(refused=False)])
def test_wrong_or_unsettled_hold_never_accepted(tmp_path,monkeypatch,args):
    line,info=draft(tmp_path,monkeypatch);stream(line,**args)
    with pytest.raises(ValueError):
        co.park_draft(line,info,1)
    assert not (line/'gates/i1-station-r1.json').exists()


@pytest.mark.parametrize('reason',['ordinary','P19_CAPACITY_WAIT v0','I saw P19_CAPACITY_WAIT v1',
                                   'P19_CAPACITY_WAIT ../../','P19_CAPACITY_WAIT v1\nchange'])
def test_unrequested_hold_not_inferred_from_logs(tmp_path,monkeypatch,reason):
    line,info=draft(tmp_path,monkeypatch);stream(line,request=reason)
    assert not co.park_draft(line,info,1)


@pytest.mark.parametrize('changed',['STOP','READY','PAUSE','in/i2.txt','in/i1.txt','review/d1-findings.md',
    'work/source/v1/pkg/instruction.md','work/out/i1-report.md','COORD-RULING','IROUND','snap/i1',
    'p19-source/v1','gates/i1-permit.json','public-trials/new/started.json','gates/i1-station-r1.json',
    'rounds/author-r1.jsonl','session.author','STATE'])
def test_drift_while_held_cannot_release(tmp_path,monkeypatch,changed):
    line,info=draft(tmp_path,monkeypatch)
    assert co.park_draft(line,info,1)
    write(line/changed,'changed')
    monkeypatch.setattr(guard,'capacity_status',lambda:dict(OPEN))
    with pytest.raises(ValueError):
        co.wake_draft(line,info,1)
    assert 'station-released' not in evidence.text(line/'STATE')


def test_capacity_is_not_a_build_failure(tmp_path,monkeypatch):
    monkeypatch.setattr(guard,'capacity_status',lambda:dict(HELD))
    with pytest.raises(guard.CapacityHold):
        guard.before_prepare()
    assert not issubclass(guard.AdmissionStopped,guard.CapacityHold)
    line,info=draft(tmp_path,monkeypatch)
    monkeypatch.setenv('LOOM_P19_ROLE','author')
    with pytest.raises(ValueError,match='coordinator only'):
        co.finish(line,info,1,0)
    with pytest.raises(ValueError,match='coordinator only'):
        co.wake_draft(line,info,1)


def test_refuse_release_on_admission_change(tmp_path,monkeypatch):
    line,info=draft(tmp_path,monkeypatch)
    assert co.park_draft(line,info,1)
    choices=iter((OPEN,HELD))
    monkeypatch.setattr(guard,'capacity_status',lambda:next(choices))
    assert not co.wake_draft(line,info,1)
    assert evidence.text(line/'STATE').startswith('STATION-HOLD ')


@pytest.mark.parametrize('ready,batch,rc,expect',[(True,'P19-checkpoint',0,1),(True,'P19-checkpoint',75,1),
    (False,'P19-checkpoint',0,0),(True,'ordinary',0,0)])
def test_daemon_checks_wait_without_spending_an_attempt(tmp_path,monkeypatch,ready,batch,rc,expect):
    from types import SimpleNamespace
    line,info=draft(tmp_path,monkeypatch)
    assert co.park_draft(line,info,1)
    monkeypatch.setenv('LOOM_BATCH',batch)
    monkeypatch.setenv('P',str(line.parents[1]))
    monkeypatch.setenv('CODE',str(ROOT/'core'))
    daemon=runpy.run_path(str(ROOT/'core/tools/loomd.py'))
    daemon['_CAN_LAUNCH'][0]=ready
    seen=[]
    def release(args,**kw):
        assert args[-3:]==['station-release',str(line),'1']
        seen.append(args)
        return SimpleNamespace(returncode=rc)
    monkeypatch.setattr(daemon['subprocess'],'run',release)
    assert daemon['step'](str(line)) is None and len(seen)==expect
    assert not (line/'.retries').exists() and not (line/'IROUND').exists()


@pytest.mark.parametrize('feedback',[False,True])
def test_real_cli_message_only_before_version_creation(tmp_path,monkeypatch,capsys,feedback):
    import p19_author
    from workspace import scaffold,dataset,provenance,incident
    line,info=draft(tmp_path,monkeypatch)
    if feedback:write(line/'in/COORD-FEEDBACK.md','Remember the previous decision.\n')
    monkeypatch.setattr(p19_author,'context',lambda **kw:(line,info))
    for module,attr in [(scaffold,'sync_judge'),(dataset,'check'),(provenance,'check'),(incident,'check')]:
        monkeypatch.setattr(module,attr,lambda *a:None)
    monkeypatch.setattr(sys,'argv',['p19','prepare','v1'])
    with pytest.raises(SystemExit) as exc:
        p19_author.main()
    assert exc.value.code==75 and not (line/'p19-source/v1').exists()
    msg=capsys.readouterr().err
    raw=line/'rounds/author-r1.jsonl'
    events=[json.loads(s) for s in raw.read_text().splitlines()]
    events[2]['message']['content'][0]['content']='Exit code 75\n'+msg
    raw.write_text(''.join(json.dumps(r)+'\n' for r in events))
    assert co.park_draft(line,info,1)
    (line/'p19-source/v1').mkdir(parents=True)
    with pytest.raises(ValueError,match='already frozen'):
        p19_author.main()


@pytest.mark.parametrize('prefix',[
    station_wait.LAUNCH,station_wait.CD+station_wait.LAUNCH,
    station_wait.FORWARD+'\n'+station_wait.CD+'p19',
    station_wait.CD+station_wait.FORWARD+'; p19'])
def test_exact_cli_and_literal_forwarder(tmp_path,monkeypatch,prefix):
    line,info=draft(tmp_path,monkeypatch)
    stream(line,cmd=prefix+' prepare v1')
    assert co.park_draft(line,info,1)
    monkeypatch.setattr(guard,'capacity_status',lambda:dict(OPEN))
    assert co.wake_draft(line,info,1)


@pytest.mark.parametrize('suffix',['; echo $?',' && :',' >out',' 2>&1',' | cat',' &','\ntrue',' # comment','; exit $?'])
@pytest.mark.parametrize('action',['prepare','hold-draft'])
def test_no_shell_wrappers_with_hidden_status(tmp_path,monkeypatch,suffix,action):
    line,info=draft(tmp_path,monkeypatch)
    stream(line,cmd=station_wait.CD+station_wait.LAUNCH+' '+action+' v1'+suffix)
    with pytest.raises(ValueError,match='not a direct'):
        co.park_draft(line,info,1)


@pytest.mark.parametrize('cmd',[
    'cd "$LINE_DIR" && p19 prepare v1','p19() { true; }; p19 prepare v1',
    'true\np19 prepare v1','python p19_author.py prepare v1','p19 prepare v11',
    station_wait.LAUNCH.replace('-IB','-B')+' prepare v1','p19 prepare $(echo v1)'])
def test_no_unrecognized_direct_commands(cmd):
    assert station_wait.direct(cmd,'v1') is None


def invoke_hold(monkeypatch,line,info):
    import p19_author
    def actor(*,write):
        assert write is True
        return line,info
    monkeypatch.setattr(p19_author,'context',actor)
    monkeypatch.setattr(sys,'argv',['p19','hold-draft','v1'])
    return p19_author.main()


def test_explicit_read_only_status_is_bound_to_matching_call(tmp_path,monkeypatch,capsys):
    line,info=draft(tmp_path,monkeypatch)
    def snapshot():
        return {f.relative_to(line):package.sha(f) if f.is_file() else None for f in line.rglob('*')}
    before=snapshot()
    monkeypatch.setattr(package,'prepare',lambda *a:pytest.fail('must not prepare'))
    with pytest.raises(SystemExit) as exc:invoke_hold(monkeypatch,line,info)
    content=capsys.readouterr().err
    assert exc.value.code==75 and snapshot()==before
    assert content.startswith('P19_DRAFT_HOLD v1\nstation capacity hold before prepare')
    def send(action):
        stream(line,cmd=station_wait.CD+station_wait.LAUNCH+' '+action+' v1')
        f=line/'rounds/author-r1.jsonl'
        rows=[json.loads(s) for s in f.read_text().splitlines()]
        rows[2]['message']['content'][0]['content']='Exit code 75\n'+content
        f.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    send('prepare')
    with pytest.raises(ValueError,match='unconfirmed station'):co.park_draft(line,info,1)
    send('hold-draft')
    assert co.park_draft(line,info,1)
    monkeypatch.setattr(guard,'capacity_status',lambda:dict(OPEN))
    assert co.wake_draft(line,info,1)
    assert not (line/'p19-source').exists() and not (line/'IROUND').exists()


@pytest.mark.parametrize('bad',['STOP','PAUSE','READY','COORD-RULING','work/out/i1-report.md',
    'work/out/i1-alignment.md','snap/i1','gates/i1-permit.json','gates/i1-workspace.json','p19-source/v1'])
def test_refuse_read_only_hold_when_conflicting(tmp_path,monkeypatch,bad):
    line,info=draft(tmp_path,monkeypatch)
    write(line/bad,'existing')
    with pytest.raises(ValueError):invoke_hold(monkeypatch,line,info)
    assert not (line/'gates/i1-station-r1.json').exists()


@pytest.mark.parametrize('availability',[OPEN,{'managed':False}])
def test_no_hold_without_a_station_refusal(tmp_path,monkeypatch,availability,capsys):
    line,info=draft(tmp_path,monkeypatch)
    monkeypatch.setattr(guard,'capacity_status',lambda:dict(availability))
    assert invoke_hold(monkeypatch,line,info) is None
    result=capsys.readouterr()
    assert result.out.startswith('No capacity refusal') and 'P19_DRAFT_HOLD' not in result.err
    assert not (line/'p19-source').exists()


def signed_trial(tmp_path,monkeypatch):
    """Retain a real initial signature and unused permit across a later author hold."""
    from workspace import trial
    import p19_author
    line,info=draft(tmp_path,monkeypatch)
    write(line/'IROUND','1')
    write(line/'STATE','RUNNING i2 author test')
    write(line/'work/out/VERSION','v1')
    write(line/'in/i2.txt','original trial')
    prompt=line/'in/with-inbox-author-r1.txt'
    link=prompt.with_suffix('.binding.json')
    dispatch=package.read(link)
    dispatch.update(original='i2.txt',original_sha256=package.sha(line/'in/i2.txt'))
    link.write_text(json.dumps(dispatch))
    dest=line/'p19-source/v1'
    archive=dest/'payload/task.tar'
    write(archive,'verified archive')
    digest=package.sha(archive)
    binding={'archive_sha256':digest}
    write(line/'snap/i1/VERSION','v1')
    report=line/'snap/i1/i1-report.md'
    write(report,'the unmodified original')
    gate=line/'gates/i1-workspace.json'
    package.save(gate,dict(phase='initial',version='v1',status='PASS',binding=binding,report=package.sha(report)))
    package.save(line/'gates/i1-audit.json',dict(gate=package.sha(gate)))
    write(line/'review/i1-findings.md','PUBLIC_TRIAL '+digest)
    write(line/'review/i1-TRIAL','')
    grant=trial.permit_record(line,'v1',binding,1)
    (line/'author-trials').mkdir()
    for f in ('permit.json',digest+'.permit.json'):
        package.save(line/'author-trials'/f,grant)
    monkeypatch.setattr(trial,'review_record',lambda *a:line/'qa-hold.json')
    monkeypatch.setattr(package,'verify',lambda *a:dict(archive_sha256=package.sha(archive)))
    monkeypatch.setattr(p19_author,'context',lambda *,write:(line,info))
    return line,info,binding


def trial_reply(monkeypatch,capsys,line,action='run',*,override=None,feedback=False):
    import p19_author
    if feedback:
        write(line/'in/COORD-FEEDBACK.md','prior note')
    monkeypatch.setattr(sys,'argv',['p19',action,'v1'])
    with pytest.raises(SystemExit) as exc:p19_author.main()
    assert exc.value.code==75
    content=capsys.readouterr()
    assert not content.out and 'P19_TRIAL_WAIT v1' in content.err
    cmd=station_wait.CD+station_wait.LAUNCH+' '+action+' v1'
    stream(line,cmd=override or cmd,request='P19_TRIAL_WAIT v1')
    f=line/'rounds/author-r1.jsonl'
    rows=[json.loads(s) for s in f.read_text().splitlines()]
    rows[2]['message']['content'][0]['content']='Exit code 75\n'+content.err
    f.write_text(''.join(json.dumps(r)+'\n' for r in rows))


@pytest.mark.parametrize('action',['run','hold-trial'])
@pytest.mark.parametrize('feedback',[False,True])
def test_sealed_wait_preserves_transaction_and_does_not_run_tools(tmp_path,monkeypatch,capsys,action,feedback):
    from workspace import trial
    line,info,binding=signed_trial(tmp_path,monkeypatch)
    monkeypatch.setattr(trial.harbor,'version',lambda:pytest.fail('must not launch Harbor'))
    monkeypatch.setattr(trial.runner,'single',lambda *a:pytest.fail('must not invoke solver'))
    before=trial.unused(line,'v1',binding)
    trial_reply(monkeypatch,capsys,line,action,feedback=feedback)
    co.finish(line,info,2,0)
    ticket=line/'gates/i2-station-r1.json'
    record=package.read(ticket)
    assert record['binding']['permit']==before and record['binding']['archive']==binding['archive_sha256']
    assert evidence.text(line/'STATE')=='STATION-HOLD i2 author '+package.sha(ticket)
    assert not co.wake_draft(line,info,2)
    monkeypatch.setattr(guard,'capacity_status',lambda:dict(OPEN))
    assert co.wake_draft(line,info,2)
    assert 'station-released=i2' in evidence.text(line/'STATE')
    assert trial.unused(line,'v1',binding)==before and evidence.text(line/'IROUND')=='1'
    assert not any((line/k).exists() for k in ('gates/i2-workspace.json','snap/i2',
                                               'public-trials','in/i3.txt','READY','COORD-RULING'))


@pytest.mark.parametrize('change',['READY','work/out/i2-report.md','work/out/i2-alignment.md',
    'COORD-RULING','qa-hold.json','author-trials/permit.json','session.reviewer','rounds/author-r1.jsonl',
    'snap/i1/i1-report.md','review/i1-findings.md','p19-source/v1/payload/task.tar',
    'work/out/VERSION','in/i2.txt','IROUND','trial-dir','trial-started','broken-link'])
def test_frozen_wait_rechecks_the_permit_and_every_boundary(tmp_path,monkeypatch,capsys,change):
    line,info,binding=signed_trial(tmp_path,monkeypatch)
    trial_reply(monkeypatch,capsys,line)
    assert co.park_draft(line,info,2)
    state=evidence.text(line/'STATE')
    base=line/'public-trials'/binding['archive_sha256']
    if change=='trial-dir':base.mkdir(parents=True)
    elif change=='trial-started':write(base/'started.json','{}')
    elif change=='broken-link':
        base.parent.mkdir()
        base.symlink_to('missing')
    else:write(line/change,'9')
    monkeypatch.setattr(guard,'capacity_status',lambda:dict(OPEN))
    with pytest.raises((ValueError,TypeError,KeyError,AttributeError)):co.wake_draft(line,info,2)
    assert evidence.text(line/'STATE')==state


@pytest.mark.parametrize('wrong',['p19 prepare v1','p19 run v2','p19 resume-controls v1',
    'p19 run v1 | tee log','p19 run v1 && true','p19 hold-trial v1','p19 run v1 &'])
def test_wrong_transaction_command_does_not_park(tmp_path,monkeypatch,capsys,wrong):
    line,info,_=signed_trial(tmp_path,monkeypatch)
    trial_reply(monkeypatch,capsys,line,override=wrong)
    with pytest.raises(ValueError):co.park_draft(line,info,2)
    assert not (line/'public-trials').exists()


@pytest.mark.parametrize('action',['run','hold-trial'])
def test_existing_attempt_never_parked(tmp_path,monkeypatch,action):
    import p19_author
    line,info,binding=signed_trial(tmp_path,monkeypatch)
    base=line/'public-trials'/binding['archive_sha256']
    write(base/'started.json','{}')
    monkeypatch.setattr(sys,'argv',['p19',action,'v1'])
    with pytest.raises(ValueError,match='attempt exists'):p19_author.main()
    assert (base/'started.json').read_text()=='{}' and not (base/'interruption.json').exists()


def test_station_closes_while_engine_probe_runs(tmp_path,monkeypatch):
    from workspace import trial
    import socket
    import tempfile
    line,info,binding=signed_trial(tmp_path,monkeypatch)
    monkeypatch.setattr(guard,'capacity_status',lambda:dict(OPEN))
    monkeypatch.setattr(trial.harbor,'version',lambda:'test-version')
    monkeypatch.setattr(trial.harbor,'engine_ready',
                        lambda:monkeypatch.setattr(guard,'capacity_status',lambda:dict(HELD)))
    monkeypatch.setattr(package,'cached',lambda *a:None)
    monkeypatch.setattr(package.toolchains,'selected',lambda *a:'test')
    with socket.socket(socket.AF_UNIX) as sock,tempfile.TemporaryDirectory(dir='/tmp') as td:
        path=Path(td)/'s'
        sock.bind(str(path))
        monkeypatch.setenv('LOOM_SOLVE_MODEL',trial.runner.MODEL)
        monkeypatch.setenv('LOOM_SOLVE_SOCKET',str(path))
        monkeypatch.setenv('LOOM_SOLVE_URL','http://localhost')
        monkeypatch.setenv('LOOM_SOLVE_KEY','unit-test')
        with pytest.raises(guard.TrialCapacityHold):trial.run(line,'v1',binding)
    assert not (line/'public-trials').exists()


def test_hold_trial_is_read_only_even_when_open(tmp_path,monkeypatch,capsys):
    import p19_author
    line,info,_=signed_trial(tmp_path,monkeypatch)
    monkeypatch.setattr(guard,'capacity_status',lambda:dict(OPEN))
    monkeypatch.setattr(sys,'argv',['p19','hold-trial','v1'])
    assert p19_author.main() is None
    content=capsys.readouterr()
    assert content.out.startswith('No capacity refusal') and not content.err
    assert not (line/'public-trials').exists()


@pytest.mark.parametrize('name',['task.toml','instruction.md','LICENSE.md','solution/solve.sh','tests/checks.py'])
def test_unfinished_scaffold_is_parkable_but_never_buildable(tmp_path,monkeypatch,name):
    line,info=draft(tmp_path,monkeypatch)
    pkg=line/'work/source/v1/pkg'
    write(pkg/name,'P19_REPLACE_ME\n')
    before=package.draft_digest(pkg)
    with pytest.raises(ValueError,match='replace the template'):
        package.inventory(pkg)
    assert co.park_draft(line,info,1)
    ticket=package.read(line/'gates/i1-station-r1.json')
    assert ticket['binding']['source']==before
    assert not (line/'IROUND').exists() and not (line/'p19-source').exists()
    monkeypatch.setattr(guard,'capacity_status',lambda:dict(OPEN))
    assert co.wake_draft(line,info,1)
    assert package.draft_digest(pkg)==before
    with pytest.raises(ValueError,match='replace the template'):package.inventory(pkg)
    assert not any((line/k).exists() for k in ('IROUND','snap/i1','gates/i1-workspace.json',
                                               'author-trials','public-trials','p19-source','READY'))


@pytest.mark.parametrize('kind',['content','executable','replaced'])
def test_partial_draft_changed_while_held_is_refused(tmp_path,monkeypatch,kind):
    line,info=draft(tmp_path,monkeypatch)
    part=line/'work/source/v1/pkg/solution/solve.sh'
    write(part,'P19_REPLACE_ME\n')
    part.chmod(0o644)
    assert co.park_draft(line,info,1)
    state=evidence.text(line/'STATE')
    if kind=='executable':part.chmod(0o755)
    elif kind=='content':write(part,'P19_REPLACE_ME\nchanged\n')
    else:write(part,'implemented\n')
    monkeypatch.setattr(guard,'capacity_status',lambda:dict(OPEN))
    with pytest.raises(ValueError,match='changed'):co.wake_draft(line,info,1)
    assert state==evidence.text(line/'STATE')


@pytest.mark.parametrize('name',['environment/workspace/demo.py','tests/judge.py','extra',
                                  'environment/Dockerfile','tests/__pycache__/x.pyc'])
def test_draft_exception_is_for_the_five_scaffold_files_only(tmp_path,monkeypatch,name):
    line,info=draft(tmp_path,monkeypatch)
    write(line/'work/source/v1/pkg'/name,'P19_REPLACE_ME\n')
    with pytest.raises(ValueError):co.park_draft(line,info,1)
    assert not (line/'gates/i1-station-r1.json').exists()


def test_draft_digest_preserves_prior_bindings_and_file_guards(tmp_path,monkeypatch):
    line,info=draft(tmp_path,monkeypatch)
    pkg=line/'work/source/v1/pkg'
    assert package.draft_digest(pkg)==package.digest(package.inventory(pkg))
    target=pkg/'instruction.md'
    target.unlink()
    target.symlink_to('task.toml')
    with pytest.raises(ValueError,match='linked'):package.draft_digest(pkg)
