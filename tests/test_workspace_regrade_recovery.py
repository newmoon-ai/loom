from pathlib import Path
import copy
import json
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_finish_regrade as op
from workspace import package,runner,regrade_recovery as recovery


def timeout_events():
    command=dict(type='tool_use',name='Bash',id='tool',input={'command':recovery._COMMAND+'v3'})
    detail=recovery._TIMEOUT+'interrupted'
    reply=dict(type='tool_result',tool_use_id='tool',content=detail,is_error=True)
    return [
        dict(type='assistant',session_id='session',timestamp='2025-01-02T03:04:05Z',message=dict(content=[command])),
        dict(type='user',session_id='session',timestamp='2025-01-02T05:04:05Z',
             message=dict(content=[reply]),tool_use_result='Error: '+detail)]


def events(path,rows):
    path.write_text(''.join(json.dumps(row)+'\n' for row in rows))
    return recovery.timeout_pair(path,'session','v3')


def test_timeout_exact_call(tmp_path):
    pair=events(tmp_path/'trace',timeout_events())
    assert [row[0] for row in pair]==[1,2]
    assert all(len(row[1])==64 for row in pair)


@pytest.mark.parametrize('bad', [
    'missing','duplicate','second_reply','wrong_session','nest','changed_id','time','not_error','timeout',
    'version','result','other_command','background','swapped','multiple','tool','raw','user'])
def test_timeout_rejects_ambiguous_evidence(tmp_path,bad):
    rows=timeout_events()
    call,reply=[row['message']['content'][0] for row in rows]
    if bad=='missing':rows.pop()
    elif bad=='duplicate':rows+=copy.deepcopy(rows)
    elif bad=='second_reply':rows.append(copy.deepcopy(rows[1]))
    elif bad=='wrong_session':rows[0]['session_id']='another'
    elif bad=='nest':rows[0]['parent_tool_use_id']='outer'
    elif bad=='changed_id':reply['tool_use_id']='different'
    elif bad=='time':rows[1]['timestamp']=rows[0]['timestamp']
    elif bad=='not_error':reply['is_error']=False
    elif bad=='timeout':call['input']['timeout']=7200000
    elif bad=='version':call['input']['command']=recovery._COMMAND+'v4'
    elif bad=='result':reply['content']='Exit code 143'
    elif bad=='other_command':call['input']['command']+=' && echo done'
    elif bad=='background':call['input']['run_in_background']=True
    elif bad=='swapped':rows.reverse()
    elif bad=='multiple':rows[0]['message']['content'].append(dict(type='text',text='unrelated'))
    elif bad=='tool':call['name']='Read'
    elif bad=='raw':rows[1]['tool_use_result']='other result'
    elif bad=='user':rows[1]['type']='assistant'
    with pytest.raises(ValueError):
        events(tmp_path/'trace',rows)


def partial_job(root):
    job=root/'job'
    child=job/'pkg__a'
    verify=child/'verifier'
    verify.mkdir(parents=True)
    tests=[dict(name='visible behavior',status='passed')]
    stats=dict(n_completed_trials=0,n_running_trials=1,n_retries=0,n_errored_trials=0,
               n_cancelled_trials=0,n_pending_trials=0)
    package.save(job/'result.json',dict(started_at='start',finished_at=None,n_total_trials=1,stats=stats))
    name='terminal-bench/p19-10-example__history'
    package.save(child/'result.json',dict(agent_info={'name':'submission'},task_name=name,trial_name=child.name,
             task_checksum='f'*64,started_at='a',finished_at='b',verifier_result={'rewards':{'reward':1}}))
    package.save(verify/'ctrf.json',dict(results=dict(tests=tests,summary=dict(tests=1,passed=1,failed=0))))
    (verify/'reward.txt').write_text('1\n')
    (verify/'verifier.log').write_text('completed')
    for f in (child/'trial.log',job/'job.log'):
        f.write_text('Cleanup interrupted for pkg__a, but agent environment stop is shielded and will complete\n')
    folder=child/'artifacts/workspace'
    folder.mkdir(parents=True)
    (folder/'a').write_text('answer')
    package.save(child/'artifacts/manifest.json',
                 [dict(source='/workspace',status='ok',destination='artifacts/workspace')])
    return child,dict(trial='other',task_name=name,task_checksum='f'*64,workspace_sha256=runner.native.tree_hash(folder),
                      test_results=tests,passed=1,failed=0,tests=1,reward=1)


def update(path,**kw):
    path.write_text(json.dumps({**package.read(path),**kw}))


def test_interrupted_evidence_survives_rename(tmp_path):
    stage=tmp_path/'eval'
    child,meta=partial_job(stage)
    before=recovery.halted(stage,meta)
    retired=tmp_path/'interrupted-eval'
    stage.rename(retired)
    assert recovery.halted(retired,meta)==before
    (retired/'job/pkg__a/verifier/verifier.log').write_text('different')
    assert recovery.halted(retired,meta)['tree']!=before['tree']


@pytest.mark.parametrize('bad', ['final','cancelled','retry','more','agent','start','exception','invalid',
                                 'trial','checksum','log','job_log','workspace','case','reward','link',
                                 'failed','score','extra_trial','hardlink','artifact','identity'])
def test_reject_other_interruptions(tmp_path,bad):
    stage=tmp_path/'eval'
    child,meta=partial_job(stage)
    job=stage/'job'
    doc=child/'result.json'
    if bad=='final':update(job/'result.json',finished_at='finished')
    elif bad in ('cancelled','retry'):
        stats=package.read(job/'result.json')['stats']
        stats['n_retries' if bad=='retry' else 'n_cancelled_trials']=1
        update(job/'result.json',stats=stats)
    elif bad=='more':update(job/'result.json',n_total_trials=2)
    elif bad=='agent':update(doc,agent_info={'name':'solver'})
    elif bad=='start':update(doc,started_at='')
    elif bad=='exception':update(doc,exception_info={'why':'failed'})
    elif bad=='invalid':(child/'verifier/invalid.json').touch()
    elif bad=='trial':meta['trial']=child.name
    elif bad=='checksum':meta['task_checksum']='0'*64
    elif bad=='log':(child/'trial.log').write_text('interrupted')
    elif bad=='job_log':(job/'job.log').write_text('different')
    elif bad=='workspace':(child/'artifacts/workspace/a').write_text('changed')
    elif bad=='case':meta['test_results'][0]['name']='other'
    elif bad=='reward':(child/'verifier/reward.txt').write_text('0')
    elif bad=='link':(stage/'linked').symlink_to(child)
    elif bad=='failed':(child/'exception.txt').touch()
    elif bad=='score':meta['reward']=0
    elif bad=='extra_trial':
        (job/'second').mkdir()
        (job/'second/result.json').write_text('{}')
    elif bad=='hardlink':(stage/'extra').hardlink_to(doc)
    elif bad=='artifact':(child/'artifacts/manifest.json').write_text('[]')
    elif bad=='identity':update(doc,task_name='other')
    with pytest.raises(ValueError):
        recovery.halted(stage,meta)


def stopped(line):
    (line/'work/out').mkdir(parents=True)
    (line/'work/source/v3').mkdir(parents=True)
    (line/'p19-source/v3').mkdir(parents=True)
    (line/'STATE').write_text('IDONE i5 audited=BLOCKED rc=0 time\n')
    (line/'IROUND').write_text('5\n')
    (line/'PUBLISH-HOLD').touch()
    (line/'work/out/VERSION').write_text('v3\n')
    (line/'COORD-RULING').write_text(line.name+' i5 BLOCKED 作者侧必修 0 条\n')


@pytest.mark.parametrize('new',['READY','DELIVERED','PAUSE','STOP','PUBLISHED','in/i6.txt','snap/i6',
                                'review/i5-READY','gates/accepted.json','work/source/v4','p19-source/v4'])
def test_reject_advanced_line(tmp_path,new):
    stopped(tmp_path)
    op.paused(tmp_path,'v3',5)
    (tmp_path/new).parent.mkdir(exist_ok=True,parents=True)
    (tmp_path/new).touch()
    with pytest.raises(ValueError):
        op.paused(tmp_path,'v3',5)


def test_refuse_live_role_and_author_issue(tmp_path):
    stopped(tmp_path)
    (tmp_path/'.running').write_text(str(op.os.getpid()))
    with pytest.raises(ValueError):op.paused(tmp_path,'v3',5)
    (tmp_path/'.running').unlink()
    (tmp_path/'COORD-RULING').write_text(tmp_path.name+' i5 BLOCKED 作者侧必修 1 条\n')
    with pytest.raises(ValueError):op.paused(tmp_path,'v3',5)


def test_inspection_is_read_only_and_apply_is_pinned(tmp_path,monkeypatch):
    (tmp_path/'gates').mkdir()
    (tmp_path/'gates/workspace.lock').touch()
    note=dict(key='approved')
    monkeypatch.setattr(op,'inspect',lambda *a:(note,None,None,None,{'trial':'old'},None,None))
    args=tmp_path,{},'v3','0'*64,5,7
    before=runner.native.tree_hash(tmp_path)
    assert op.complete(*args)==package.digest(note)
    with pytest.raises(ValueError,match='exact inspection'):
        op.complete(*args,apply='f'*64)
    assert runner.native.tree_hash(tmp_path)==before


@pytest.mark.parametrize('reason',[recovery.REASON,recovery.PRESTART,recovery.BUILD,recovery.RUNTIME])
@pytest.mark.parametrize('drift',['none','receipt','retired','solver','changed','missing'])
def test_public_evidence_checks_regrade_authorization(tmp_path,monkeypatch,reason,drift):
    from workspace import evidence
    line=tmp_path/'lines/p19-03-demo'
    archive='7'*64
    home=line/'public-trials'/archive
    local=home/'recovery'
    receipt=tmp_path/'acceptance/recovery'/line.name/(archive+'.json')
    receipt.parent.mkdir(parents=True)
    (local/'interrupted-eval').mkdir(parents=True)
    (local/'ruling.md').write_text('unchanged ruling')
    if reason!=recovery.REASON and drift!='missing':
        package.save(local/'interruption.json',dict(phase='solver-or-regrade'))
    if reason==recovery.REASON and drift=='missing':
        (local/'ruling.md').unlink()
    note=dict(reason=reason,round=4,author=5,trial='first',retired={'trial':'unused'})
    package.save(receipt,note)
    package.save(local/'intent.json',dict(note,round=6) if drift=='receipt' else note)
    package.save(home/'finished.json',{'recovery_sha256':package.sha(receipt)})
    replay={'retired':'unused','solver':'first'}.get(drift,'independent')
    package.save(home/'feedback.json',dict(trial='first',replay=replay))
    monkeypatch.setattr(op.p19_emit,'root_for',lambda path:tmp_path)
    def rebuild(*args):
        assert args==(line,'v3',archive,4,5,local/'interrupted-eval',local/'ruling.md')
        return dict(note,author=7) if drift=='changed' else note
    monkeypatch.setattr(recovery,'record',rebuild)
    if drift=='none':
        assert evidence.recovery_proof(line,'v3',archive)=={'recovery':package.sha(receipt)}
    else:
        with pytest.raises(ValueError):
            evidence.recovery_proof(line,'v3',archive)
