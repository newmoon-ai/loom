from pathlib import Path
import json
import os
import runpy
import sys
import datetime
import hashlib

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace import evidence
CORE=ROOT/'core'
verify=runpy.run_path(str(CORE/'tools/p19_history.py'))['retired_review']
transport=runpy.run_path(str(CORE/'tools/transport_check.py'))
MESSAGE="API Error: Claude's response exceeded the 32000 output token maximum. To configure this behavior, set the CLAUDE_CODE_MAX_OUTPUT_TOKENS environment variable."


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write(path,rows):
    path.write_text(''.join(json.dumps(obj)+'\n' for obj in rows))


def transcript(index,ended):
    use='local'+str(index)
    return [dict(type='system',subtype='init',session_id='review'),
            dict(type='assistant',message=dict(content=[dict(type='tool_use',id=use,name='Read',input={})])),
            dict(type='user',message=dict(content=[dict(type='tool_result',tool_use_id=use,content='test')])),
            dict(type='assistant',error=None if ended else 'max_output_tokens',message=dict(content=[])),
            dict(type='result',session_id='review',is_error=not ended,subtype='success',
                 terminal_reason='completed' if ended else 'api_error',num_turns=3,
                 result='done' if ended else MESSAGE)]


@pytest.fixture()
def pair(tmp_path):
    p=tmp_path/'local/lanes/03/lines/p19-03-one__demo'
    for name in ('in','review','rounds'):(p/name).mkdir(parents=True)
    (p/'PUBLISH-HOLD').touch()
    (p/'session.reviewer').write_text('review')
    (p/'session.author').write_text('writer')
    for role,nums in [('author',[1]),('reviewer',[1,2])]:
        sid='writer' if role=='author' else 'review'
        for i in nums:
            end=i==2 or role=='author'
            key=role+'-r'+str(i)
            f=p/'rounds'/(key+'.jsonl')
            if role=='author':f.write_text('{"type":"fixture"}\n')
            else:write(f,transcript(i,end))
            original=p/'in'/('audit-i1.txt' if role=='reviewer' else 'i1.txt')
            original.write_text('review the package')
            prompt=p/'in'/('with-inbox-'+key+'.txt')
            prompt.write_text('start '+str(i))
            prompt.with_suffix('.binding.json').write_text(json.dumps(dict(role=role,round=i,original=original.name,
                      prompt_sha256=sha(prompt),original_sha256=sha(original))))
            resume='no' if i==1 else sid
            f.with_suffix('.meta').write_text(
                f'role={role} round={i} rc={int(not end)} start=2026-03-16 12:0{i}:00 end=2026-03-16 12:0{i}:59 '
                f'session={sid} resumed={resume} result=success turns=3 secs=59 prompt={prompt}\n')
    t=datetime.datetime.fromisoformat('2026-03-16 12:02:30').timestamp()
    for key in ('REVISE','request.md','findings.md'):
        item=p/'review'/('i1-'+key)
        item.write_text('Revision required')
        os.utime(item,(t,t))
    return p


def test_output_limit_is_history_only(pair,monkeypatch):
    snapshot={f:sha(f) for f in pair.rglob('*') if f.is_file()}
    proof=verify(pair,1)
    assert proof['stage']=='i1' and proof['verdict']=='REVISE' and not proof['approves']
    assert [a[0] for a in proof['streams']]==[1,1]
    raw=pair/'rounds/reviewer-r1.jsonl'
    assert not transport['eligible'](raw,'review')
    assert not transport['inspect_stream'](raw,'review',solver=True)['success']
    monkeypatch.setenv('LOOM_CORE',str(CORE))
    assert len(evidence.history(pair))==64
    with pytest.raises(ValueError):evidence.stage(pair,'reviewer',1,'i1')
    assert snapshot=={f:sha(f) for f in pair.rglob('*') if f.is_file()}


@pytest.mark.parametrize('bad',['unpaired','missing_terminal','wrong_reason','unknown_tool','error_lookalike',
                                  'after_result','repeat_request','no_limit_marker','closed_session','different_input',
                                  'prompt_changed','author','no_next','no_hold','approval','missing_revision',
                                  'premature_verdict','next_error','next_incomplete','next_bad_meta','no_init',
                                  'wrong_session','role_change','wrong_round','truncated','swapped_order'])
def test_output_limit_never_turns_a_broken_trace_into_a_success(pair,monkeypatch,bad):
    part=pair/'rounds/reviewer-r1.jsonl'
    second=pair/'rounds/reviewer-r2.jsonl'
    first=transcript(1,False)
    final=transcript(2,True)
    if bad=='unpaired':del first[2]
    if bad=='missing_terminal':first.pop()
    if bad=='wrong_reason':first[-1]['terminal_reason']='unknown'
    if bad=='unknown_tool':first[2]['message']['content'][0]['is_error']=True
    if bad=='error_lookalike':first[-1]['result']+='extra'
    if bad=='after_result':first.append(first[0])
    if bad=='repeat_request':final=transcript(1,True)
    if bad=='no_limit_marker':first[-2].pop('error')
    if bad=='closed_session':(pair/'session.reviewer').write_text('new')
    if bad=='different_input':
        new=pair/'in/audit-i2.txt'
        new.write_text('review the package')
        index=pair/'in/with-inbox-reviewer-r2.binding.json'
        data=json.loads(index.read_text())
        data['original']=new.name
        index.write_text(json.dumps(data))
    if bad=='prompt_changed':(pair/'in/with-inbox-reviewer-r1.txt').write_text('bad')
    if bad=='author':(pair/'session.author').write_text('review')
    if bad=='no_hold':(pair/'PUBLISH-HOLD').unlink()
    if bad=='approval':(pair/'review/i1-TRIAL').touch()
    if bad=='missing_revision':(pair/'review/i1-REVISE').unlink()
    if bad=='premature_verdict':os.utime(pair/'review/i1-findings.md',(1,1))
    if bad=='next_error':final[-1]['is_error']=True
    if bad=='next_incomplete':del final[2]
    if bad=='no_init':del first[0]
    if bad=='wrong_session':first[-1]['session_id']='another'
    if bad in ('next_bad_meta','role_change','wrong_round','swapped_order'):
        old,new={'next_bad_meta':('rc=0','rc=1'),'role_change':('role=reviewer','role=author'),
                 'wrong_round':('round=2','round=4'),'swapped_order':('12:02:00','12:00:00')}[bad]
        meta=second.with_suffix('.meta')
        meta.write_text(meta.read_text().replace(old,new))
    write(part,first)
    write(second,final)
    if bad=='truncated':part.write_bytes(part.read_bytes()[:-1])
    if bad=='no_next':second.unlink()
    monkeypatch.setenv('LOOM_CORE',str(CORE))
    for fn in (lambda:verify(pair,1),lambda:evidence.history(pair)):
        with pytest.raises((ValueError,FileNotFoundError)):fn()


@pytest.fixture
def closed_summary(pair):
    why='summarization produced empty response'
    reason='Prompt is too long · automatic compaction failed: '+why
    for i in (1,2):
        prompt=pair/'in'/f'with-inbox-reviewer-r{i}.txt'
        src=prompt.with_suffix('.source')
        src.write_bytes((pair/'in/audit-i1.txt').read_bytes())
        link=prompt.with_suffix('.binding.json')
        info=json.loads(link.read_bytes())
        info['source']=src.name
        link.write_text(json.dumps(info))
    failed=transcript(1,False)
    failed[1]['message']['content'][0]['name']='Bash'
    failed[2]['message']['content'][0].update(is_error=True,content='operation refused')
    failed[2]['tool_result_meta']=[dict(id='local1',non_execution_kind='user-rejected',
                                         permission_decision=dict(decision='reject'))]
    failed[-2].update(error='invalid_request',is_api_error_message=True,
                      message=dict(content=[dict(type='text',text=reason)]))
    failed[-1].update(terminal_reason='blocking_limit',result=reason)
    failed[-2:-2]=[dict(type='system',subtype='status',status='compacting'),
                   dict(type='system',subtype='status',compact_result='failed',compact_error=why)]
    write(pair/'rounds/reviewer-r1.jsonl',failed)
    resumed=transcript(2,True)
    resumed[1:1]=[dict(type='system',subtype='status',status='compacting'),
                  dict(type='system',subtype='status',compact_result='success'),
                  dict(type='system',subtype='compact_boundary',compact_metadata=dict(trigger='auto'))]
    write(pair/'rounds/reviewer-r2.jsonl',resumed)
    (pair/'review/i1-REVISE').unlink()
    gates=pair/'gates'
    gates.mkdir()
    d=pair/'p19-source/v1/payload'
    d.mkdir(parents=True)
    (d/'task.tar').write_bytes(b'superseded')
    h=sha(d/'task.tar')
    (pair/'snap/i1').mkdir(parents=True)
    (pair/'snap/i1/VERSION').write_text('v1')
    report=dict(phase='initial',status='PASS',version='v1',binding=dict(archive_sha256=h))
    path=gates/'i1-workspace.json'
    path.write_text(json.dumps(report))
    (gates/'i1-audit.json').write_text(json.dumps(dict(gate=sha(path),reviewer_prior=0)))
    (gates/'i1-rejected.txt').write_text(
        'TRIAL rejected\nValueError station history check FAIL trace-continuity reviewer-r1 unresolved-review-interruption\n')
    (gates/'i2-workspace.json').write_text(json.dumps(dict(report,version='v2',binding=dict(archive_sha256='b'*64))))
    (pair/'review/i1-TRIAL').write_text('\n'.join([
        'TRIAL','line='+pair.name,'round=i1','archive='+h,'reviewer=independent',
        'findings=review/i1-findings.md','request=review/i1-request.md','signature=PUBLIC_TRIAL '+h]))
    (pair/'review/i1-findings.md').write_text('Review\nPUBLIC_TRIAL '+h+'\n')
    t=datetime.datetime.fromisoformat('2026-03-16 12:02:30').timestamp()
    for name in ('TRIAL','findings.md'):os.utime(pair/'review'/('i1-'+name),(t,t))
    for ix,key in enumerate(('i1-rejected.txt','i2-workspace.json')):
        os.utime(gates/key,(t+60+ix,t+60+ix))
    return pair


def test_rejected_compaction_proves_history_only(closed_summary,monkeypatch):
    p=closed_summary
    before={f:sha(f) for f in p.rglob('*') if f.is_file()}
    old=verify(p,1)
    assert old['approves'] is False and old['verdict']=='REJECTED_TRIAL' and old['stage']=='i1'
    assert old['rejected']==sha(p/'gates/i1-rejected.txt')
    assert not transport['eligible'](p/'rounds/reviewer-r1.jsonl','review')
    monkeypatch.setenv('LOOM_CORE',str(CORE))
    assert len(evidence.history(p))==64 and not (p/'gates/i1-permit.json').exists()
    assert before=={f:sha(f) for f in p.rglob('*') if f.is_file()}


@pytest.mark.parametrize('bad',['unbound','source','unconfirmed','another_tool','allowed','session','failure',
                               'missing_error','different_limit','terminal','resume','premature','no_rejection',
                               'permit','trial','grant','conflict','archived','different','report','same_file',
                               'untimely','missing_next','gate_changed','missing_result','ongoing','not_held'])
def test_rejected_compaction_never_substitutes_for_review(closed_summary,bad):
    p=closed_summary
    gate=p/'gates'
    paths=[p/'rounds'/f'reviewer-r{i}.jsonl' for i in (1,2)]
    a,b=([json.loads(l) for l in f.read_text().splitlines()] for f in paths)
    h=sha(p/'p19-source/v1/payload/task.tar')
    if bad=='unbound':(p/'in/audit-i1.txt').write_text('different')
    elif bad=='source':(p/'in/with-inbox-reviewer-r2.source').write_text('different')
    elif bad=='unconfirmed':del a[2]['tool_result_meta']
    elif bad=='another_tool':a[2]['tool_result_meta'][0]['id']='different'
    elif bad=='allowed':a[2]['tool_result_meta'][0]['permission_decision']['decision']='accept'
    elif bad=='session':b[0]['session_id']='author'
    elif bad=='failure':a[-3]['compact_result']='success'
    elif bad=='missing_error':a[-2]['is_api_error_message']=False
    elif bad=='different_limit':a[-1]['result']='different'
    elif bad=='terminal':a[-1]['is_error']=False
    elif bad=='resume':b[3]['compact_metadata']['trigger']='other'
    elif bad=='premature':b.insert(1,b.pop(4))
    elif bad=='no_rejection':(gate/'i1-rejected.txt').write_text('other')
    elif bad=='permit':(gate/'i1-permit.json').touch()
    elif bad=='trial':(p/'public-trials'/h).mkdir(parents=True)
    elif bad=='grant':
        (p/'author-trials').mkdir()
        (p/'author-trials'/(h+'.permit.json')).touch()
    elif bad=='conflict':(p/'review/i1-READY').touch()
    elif bad=='archived':(p/'p19-source/v1/payload/task.tar').write_bytes(b'changed')
    elif bad=='different':(p/'review/i1-TRIAL').write_text('different')
    elif bad=='report':(p/'review/i1-findings.md').write_text('different')
    elif bad=='same_file':(gate/'i2-workspace.json').write_bytes((gate/'i1-workspace.json').read_bytes())
    elif bad=='untimely':os.utime(gate/'i1-rejected.txt',(0,0))
    elif bad=='missing_next':(gate/'i2-workspace.json').unlink()
    elif bad=='gate_changed':(gate/'i1-audit.json').write_text(json.dumps(dict(gate=h,reviewer_prior=0)))
    elif bad=='missing_result':a.pop(2)
    elif bad=='ongoing':b.pop()
    elif bad=='not_held':(p/'PUBLISH-HOLD').unlink()
    else:raise AssertionError(bad)
    write(paths[0],a)
    write(paths[1],b)
    with pytest.raises((ValueError,FileNotFoundError)):verify(p,1)


def test_unlabelled_initial_session_is_history_only(tmp_path,monkeypatch):
    # Unit boundary for portable role binding. Station replay is independent.
    p=tmp_path/'legacy'
    (p/'rounds').mkdir(parents=True)
    (p/'in').mkdir()
    monkeypatch.setenv('LOOM_CORE',str(tmp_path/'portable'))
    rows=[]
    for role in ('author','reviewer'):
        sid=f'initial-{role}'
        (p/f'session.{role}').write_text(sid)
        prompt=p/f'in/with-inbox-{role}-r1.txt'
        prompt.write_text('initial unlabelled prompt')
        base=p/f'rounds/{role}-r1'
        base.with_suffix('.jsonl').write_text('{"type":"result"}\n')
        base.with_suffix('.meta').write_text(
            f'role={role} round=1 rc=0 start=s end=e session={sid} resumed=no '
            f'result=success finished prompt={prompt}\n')
        record=evidence.stage(p,role,1)
        assert record['stage'] is None
        rows.append(record)
        for tag in ('d1','i1'):
            with pytest.raises(ValueError):
                evidence.stage(p,role,1,tag)
    assert evidence.history(p)==evidence.digest(rows)
    (p/'in/with-inbox-reviewer-r1.txt').write_text('changed')
    assert evidence.history(p)!=evidence.digest(rows)
    (p/'session.reviewer').write_text('other reviewer')
    with pytest.raises(ValueError):
        evidence.history(p)


def narrative(p,*,long=False,edit=False,bad=''):
    h=sha(p/'p19-source/v1/payload/task.tar')
    marker=p/'review/i1-TRIAL'
    t=marker.stat().st_mtime
    body=(f'i1-TRIAL\n\n{p.name} / example\n\nInitial review of PRE-REVIEW v1 archive\n{h}.\n'
          if long else f'TRIAL — {p.name} i1 initial review of v1 (archive {h}). See i1-findings.md and i1-request.md.')
    if bad=='identity':body=body.replace(p.name,'another')
    if bad=='hash':body=body.replace(h,'f'*64)
    if bad=='stage':body=body.replace('i1','i8')
    if bad=='version':body=body.replace('v1','v3')
    if bad=='signed':body+=' PUBLIC_TRIAL '+h
    marker.write_text(body)
    os.utime(marker,(t,t))
    f=p/'rounds/reviewer-r2.jsonl'
    logs=[json.loads(line) for line in f.read_bytes().splitlines()]
    calls=[]
    def add(dest,method,**kwargs):
        path=str(dest)
        args=dict(file_path=path,**kwargs)
        ident='action-'+str(len(calls))
        use=dict(type='tool_use',id=ident,name=method,input=args)
        if method=='Write':
            reply='File created successfully at: '+path+' (created)'
            record=dict(type='create',filePath=path,content=kwargs['content'],originalFile=None,
                        structuredPatch=[],userModified=False)
            if bad=='source' and dest==marker:args['content']+=' altered'
            if bad=='path' and dest==marker:args['file_path']+='-other'
            if bad=='modified' and dest==marker:record['userModified']=True
        else:
            reply='The file '+path+' has been updated successfully.'
            record=dict(filePath=path,oldString=kwargs['old_string'],newString=kwargs['new_string'],
                        replaceAll=False,originalFile='Draft\nPUBLIC_TRIAL '+h+'\n',
                        structuredPatch=[dict(lines=['-Draft','+Review'])],userModified=False)
            if bad=='wrong_edit':record['originalFile']='unrelated'
            if bad=='repeat_edit':record['replaceAll']=True
        got=dict(type='tool_result',tool_use_id=ident,content=reply)
        calls.extend([dict(type='assistant',message=dict(content=[use])),
                      dict(type='user',message=dict(content=[got]),tool_use_result=record)])
    findings=p/'review/i1-findings.md'
    add(findings,'Write',content='Draft\nPUBLIC_TRIAL '+h+'\n' if edit else findings.read_text())
    if edit:
        add(findings,'Edit',old_string='Draft',new_string='Review',replace_all=False)
    req=p/'review/i1-request.md'
    if bad!='missing':add(req,'Write',content=req.read_text())
    add(marker,'Write',content=body)
    if bad=='duplicate':add(marker,'Write',content=body)
    logs[-2:-2]=calls
    write(f,logs)
    if bad=='changed':
        marker.write_text(body+'\n')
        os.utime(marker,(t,t))


@pytest.mark.parametrize('extended',[False,True])
def test_narrative_is_rejection_only(closed_summary,extended):
    p=closed_summary
    narrative(p,long=extended,edit=extended)
    before={f:sha(f)for f in p.rglob('*')if f.is_file()}
    proof=verify(p,1)
    assert proof['approves'] is False and proof['verdict']=='REJECTED_TRIAL'
    assert proof['records']['TRIAL']==sha(p/'review/i1-TRIAL')
    assert before=={f:sha(f)for f in p.rglob('*')if f.is_file()}


@pytest.mark.parametrize('bad',['identity','stage','version','hash','signed','source','path','modified',
                                 'wrong_edit','repeat_edit','missing','duplicate','changed'])
def test_rejected_narrative_requires_exact_documents(closed_summary,bad):
    narrative(closed_summary,bad=bad,edit=True)
    with pytest.raises(ValueError):
        verify(closed_summary,1)


@pytest.fixture()
def service_review(closed_summary):
    p=closed_summary
    version=p/'p19-source/v1'
    (version/'build').mkdir()
    build=version/'build/build.json'
    build.write_text('{}')
    archive=sha(version/'payload/task.tar')
    (version/'sealed.json').write_text(json.dumps(dict(task=p.name,archive=archive,receipt=sha(build))))
    audit=p/'gates/i1-audit.json'
    start=datetime.datetime.fromisoformat('2026-03-16 12:00:54').timestamp()
    os.utime(audit,(start,start))
    (p/'IROUND').write_text('1')
    (p/'intake.json').write_text('{}')
    marker=p/'review/i1-TRIAL'
    t=marker.stat().st_mtime
    marker.write_text('TRIAL\n');os.utime(marker,(t,t))
    (p/'in/i2.txt').write_text('未通过验签 '+(p/'gates/i1-rejected.txt').read_text().splitlines()[1])
    reason=('API Error: An error occurred in model serving, error message is: '
            '[Inference engine abort. Finish reason: [UNKNOWN].]')
    first=transcript(1,False)
    first[-2].update(error='unknown',is_api_error_message=True,request_id='ac637845-1dc7-4526-a048-2c590939e4bb',
                     message=dict(role='assistant',model='<synthetic>',stop_reason='stop_sequence',
                                  content=[dict(type='text',text=reason)]))
    first[-1].update(result=reason,api_error_status=None)
    second=transcript(2,True)
    for name in ('findings.md','request.md'):
        dest=p/'review'/('i1-'+name)
        text=dest.read_text()
        action=dict(type='tool_use',id=name,name='Write',input=dict(file_path=str(dest),content=text))
        reply=dict(type='tool_result',tool_use_id=name,content='File created successfully at: '+str(dest)+' (saved)')
        receipt=dict(filePath=str(dest),content=text,originalFile=None,type='create',
                     structuredPatch=[],userModified=False)
        second[-2:-2]=[dict(type='assistant',message=dict(content=[action])),
                       dict(type='user',tool_use_result=receipt,message=dict(content=[reply]))]
    for n,rows in enumerate([first,second],1):
        for row in rows:row['session_id']='review'
        write(p/f'rounds/reviewer-r{n}.jsonl',rows)
    return p


def test_reviewer_abort_preserves_earlier_rejection_and_handoff(service_review,monkeypatch):
    p=service_review
    monkeypatch.setenv('LOOM_CORE',str(CORE))
    before={f:sha(f) for f in p.rglob('*') if f.is_file()}
    proof=verify(p,1)
    assert proof['verdict']=='REJECTED_TRIAL' and proof['approves'] is False
    assert proof['handoff']==sha(p/'in/i2.txt') and proof['rejected']==sha(p/'gates/i1-rejected.txt')
    assert [n for n,_ in proof['streams']]==[1,3]
    assert len(evidence.history(p))==64
    assert not transport['eligible'](p/'rounds/reviewer-r1.jsonl','review')
    assert not transport['inspect_stream'](p/'rounds/reviewer-r1.jsonl','review',solver=True)['success']
    assert before=={f:sha(f) for f in p.rglob('*') if f.is_file()}


def _service_permit(p,k):
    opinion=p/f'review/i{k}-findings.md'
    marker=p/f'review/i{k}-TRIAL'
    gate=p/f'gates/i{k}-workspace.json'
    audit=p/f'gates/i{k}-audit.json'
    if k==2:
        gate.write_bytes((p/'gates/i1-workspace.json').read_bytes())
        audit.write_text(json.dumps(dict(gate=sha(gate),reviewer_prior=2)))
        opinion.write_bytes((p/'review/i1-findings.md').read_bytes())
        marker.write_text('TRIAL\n')
    archive=sha(p/'p19-source/v1/payload/task.tar')
    decision=dict(task=p.name,version='v1',round=k,archive_sha256=archive,intake_sha256=sha(p/'intake.json'),
                  review_sha256=sha(opinion),marker_sha256=sha(marker),gate_sha256=sha(gate),
                  audit_sha256=sha(audit),session=sha(p/'session.reviewer'))
    (p/'author-trials').mkdir()
    (p/'author-trials'/(archive+'.permit.json')).write_text(json.dumps(decision))
    reviewer=dict(n=k+1,stream=sha(p/'rounds/reviewer-r2.jsonl'))
    receipt=p/f'gates/i{k}-permit.json'
    receipt.write_text(json.dumps(dict(permit=decision,reviewer=reviewer,review=sha(opinion))))
    trial=p/'public-trials'/archive
    trial.mkdir(parents=True)
    (trial/'started.json').write_text(json.dumps(dict(permit=decision)))
    return receipt


def test_later_review_is_the_only_possible_grant_after_rejection(service_review):
    p=service_review
    (p/'IROUND').write_text('2')
    _service_permit(p,2)
    assert verify(p,1)['verdict']=='REJECTED_TRIAL'
    (p/'review/i2-findings.md').write_text('different')
    with pytest.raises(ValueError):verify(p,1)


def test_service_interruption_never_substitutes_for_the_completed_role(service_review,monkeypatch):
    p=service_review
    (p/'gates/i1-rejected.txt').unlink()
    (p/'in/i2.txt').unlink()
    (p/'gates/i2-workspace.json').unlink()
    monkeypatch.setenv('LOOM_CORE',str(CORE))
    assert len(evidence.history(p))==64
    assert verify(p,1)['approves'] is False and not (p/'author-trials').exists()
    with pytest.raises(ValueError):evidence.stage(p,'reviewer',1,'i1')
    assert evidence.stage(p,'reviewer',2,'i1')['rc']==0
    receipt=_service_permit(p,1)
    (p/'IROUND').write_text('2')
    assert verify(p,1)['verdict']=='CLOSED_REVIEWER_ABORT'
    data=json.loads(receipt.read_bytes())
    data['reviewer']['stream']=sha(p/'rounds/reviewer-r1.jsonl')
    receipt.write_text(json.dumps(data))
    with pytest.raises(ValueError):verify(p,1)


@pytest.mark.parametrize('bad',['wrong_request','extra_error','wrong_model','unknown_message','new_reason','http',
                                  'orphan','unclosed','failed_command','wrong_session','cross_reuse','incomplete',
                                  'unverified_write','late_receipt','banner','marker','handoff','conflict',
                                  'wrong_seal','earlier_audit','later_audit','wrong_gate','rejected_grant',
                                  'unapproved_trial','missing_rejection','wrong_rejection','unsigned_marker'])
def test_resumed_service_failure_stays_closed_on_ambiguity(service_review,bad):
    p=service_review
    f=p/'rounds/reviewer-r1.jsonl';g=p/'rounds/reviewer-r2.jsonl'
    first=list(map(json.loads,f.read_bytes().splitlines()))
    second=list(map(json.loads,g.read_bytes().splitlines()))
    if bad=='wrong_request':first[-2]['request_id']='unknown'
    if bad=='extra_error':first[1]['is_api_error_message']=True
    if bad=='wrong_model':first[-2]['message']['model']='reviewer'
    if bad=='unknown_message':first[-2]['message']['content'][0]['text']+='.'
    if bad=='new_reason':first[-1]['result']+='.'
    if bad=='http':first[-1]['api_error_status']=502
    if bad=='orphan':del first[1]
    if bad=='unclosed':del first[2]
    if bad=='failed_command':first[2]['message']['content'][0]['is_error']=True
    if bad=='wrong_session':first[1]['session_id']='writer'
    if bad=='cross_reuse':
        second[1]['message']['content'][0]['id']='local1'
        second[2]['message']['content'][0]['tool_use_id']='local1'
    if bad=='incomplete':second[-1]['terminal_reason']='limit'
    if bad=='unverified_write':second[4]['tool_use_result']['content']='different'
    if bad=='late_receipt':second[4]['tool_use_result']['userModified']=True
    if bad=='banner':second[-2]['is_api_error_message']=True
    if bad=='marker':(p/'review/i1-TRIAL').write_text('APPROVED\n')
    if bad=='handoff':(p/'in/i2.txt').write_text('unrelated')
    if bad=='conflict':(p/'review/i1-READY').touch()
    if bad=='wrong_seal':(p/'p19-source/v1/build/build.json').write_text('changed')
    if bad=='earlier_audit':
        a=p/'gates/i1-audit.json';data=json.loads(a.read_bytes())
        stamp=a.stat().st_mtime
        a.write_text(json.dumps(dict(data,reviewer_prior=1)));os.utime(a,(stamp,stamp))
    if bad=='later_audit':os.utime(p/'gates/i1-audit.json',(2000000000,2000000000))
    if bad=='wrong_gate':(p/'gates/i1-workspace.json').write_text('{}')
    if bad=='rejected_grant':_service_permit(p,1)
    if bad=='unapproved_trial':(p/'public-trials'/sha(p/'p19-source/v1/payload/task.tar')).mkdir(parents=True)
    if bad=='missing_rejection':(p/'gates/i1-rejected.txt').unlink()
    if bad=='wrong_rejection':(p/'gates/i1-rejected.txt').write_text('different')
    if bad=='unsigned_marker':(p/'review/i1-findings.md').write_text('TRIAL')
    write(f,first);write(g,second)
    with pytest.raises((ValueError,KeyError,OSError)):verify(p,1)


@pytest.fixture
def refused_final(closed_summary):
    """The service lost compaction between findings and request. The final gate said no."""
    p=closed_summary
    now=datetime.datetime.fromisoformat('2026-03-16 12:01:30').timestamp()
    def put(f,text,t=0):
        f.parent.mkdir(parents=True,exist_ok=True)
        f.write_text(text if isinstance(text,str) else json.dumps(text))
        os.utime(f,(now+t,now+t))
        return f
    (p/'review/i1-TRIAL').unlink()
    (p/'gates/i2-workspace.json').unlink()
    seal=p/'p19-source/v1'
    archive=sha(seal/'payload/task.tar')
    build=put(seal/'build/build.json','{}')
    put(seal/'sealed.json',dict(task=p.name,archive=archive,receipt=sha(build)))
    trial=p/'public-trials'/archive
    controls=put(trial/'controls.json','controls')
    feedback=dict(archive_sha256=archive,valid=True,task=p.name,version='v1',trial='trial',replay='replay',
                  controls_sha256=sha(controls),verify_sha256='a'*64)
    put(trial/'finished.json',dict(feedback_sha256=sha(put(trial/'feedback.json',feedback))),-120)
    report=put(p/'snap/i1/i1-report.md','report')
    sig=archive+' '+'a'*64
    put(p/'snap/i1/i1-alignment.md','PUBLIC_AUTHOR_ALIGNED '+sig+'\n')
    gate=put(p/'gates/i1-workspace.json',dict(phase='final',status='PASS',version='v1',report=sha(report),
            binding=dict(archive_sha256=archive),feedback=feedback),-110)
    put(p/'gates/i1-audit.json',dict(gate=sha(gate),reviewer_prior=0),-105)
    why='ValueError station history check FAIL trace-continuity reviewer-r1 unresolved-review-interruption'
    put(p/'gates/i1-rejected.txt','READY rejected\n'+why+'\n',98)
    put(p/'in/i2.txt','未通过验签 '+why+'。按独立评审要求修订。',99)
    findings=put(p/'review/i1-findings.md','PUBLIC_REVIEWER_ALIGNED '+sig+'\n')
    request=put(p/'review/i1-request.md','final review',60)
    put(p/'review/i1-READY','READY\n',62)
    for i,dest in enumerate((findings,request),1):
        f=p/f'rounds/reviewer-r{i}.jsonl'
        rows=[json.loads(line)for line in f.read_bytes().splitlines()]
        k='review-write-'+str(i)
        text=dest.read_text()
        item=dict(type='tool_use',id=k,name='Write',input=dict(file_path=str(dest),content=text))
        reply=dict(type='tool_result',tool_use_id=k,content=f'File created successfully at: {dest} (ok)')
        proof=dict(filePath=str(dest),content=text,originalFile=None,type='create',
                   structuredPatch=[],userModified=False)
        ix=-4 if i==1 else -2
        rows[ix:ix]=[dict(type='assistant',message=dict(content=[item])),
                     dict(type='user',message=dict(content=[reply]),tool_use_result=proof)]
        if i==1:
            error='API Error: Connection lost mid-response. The response above may be incomplete.'
            reason='Prompt is too long · automatic compaction failed: '+error
            rows[-3]['compact_error']=error
            rows[-2]['message'].update(model='<synthetic>',role='assistant',
                                       stop_reason='stop_sequence',content=[dict(type='text',text=reason)])
            rows[-1]['result']=reason
            rows[2]['message']['content'][0]['content']='Exit code 2\nexpected test result'
            del rows[2]['tool_result_meta']
        for row in rows:row['session_id']='review'
        write(f,rows)
    return p


def test_rejected_final_has_no_authority(refused_final,monkeypatch):
    p=refused_final
    before={f:sha(f)for f in p.rglob('*') if f.is_file()}
    proof=verify(p,1)
    assert proof['approves'] is False and proof['verdict']=='REJECTED_FINAL'
    assert proof['rejected']==sha(p/'gates/i1-rejected.txt')
    assert proof['handoff']==sha(p/'in/i2.txt') and proof['stage']=='i1'
    assert not transport['eligible'](p/'rounds/reviewer-r1.jsonl','review')
    monkeypatch.setenv('LOOM_CORE',str(CORE))
    assert len(evidence.history(p))==64 and before=={f:sha(f)for f in p.rglob('*')if f.is_file()}


@pytest.mark.parametrize('bad',[
    'live','no-handoff','wrong-handoff','different-gate','changed-archive','conflict','switched',
    'different-trial','changed-report','unknown-action','different-error','wrong-model','no-boundary',
    'missing-source','no-write','moved-write','fake-write','late-marker','mixed-role','extra-error',
    'altered-findings','wrong-status','fake-signature','wrong-controls','wrong-review','initial','alias',
])
def test_rejected_final_stays_rejected_on_incomplete_proof(refused_final,bad):
    p=refused_final
    failed=p/'rounds/reviewer-r1.jsonl'
    resumed=p/'rounds/reviewer-r2.jsonl'
    gate=p/'gates/i1-workspace.json'
    audit=p/'gates/i1-audit.json'
    trial=next((p/'public-trials').iterdir())
    if bad=='live':(p/'gates/i1-rejected.txt').unlink()
    elif bad=='no-handoff':(p/'in/i2.txt').unlink()
    elif bad=='wrong-handoff':(p/'in/i2.txt').write_text('Unrelated failure')
    elif bad=='different-gate':gate.write_text(gate.read_text()+' ')
    elif bad=='changed-archive':(p/'p19-source/v1/payload/task.tar').write_bytes(b'changed')
    elif bad=='conflict':(p/'review/i1-REVISE').touch()
    elif bad=='switched':(p/'review/i1-READY').write_text('TRIAL\n')
    elif bad=='different-trial':(trial/'feedback.json').write_text('{}')
    elif bad=='changed-report':(p/'snap/i1/i1-report.md').write_text('new')
    elif bad=='missing-source':(p/'in/with-inbox-reviewer-r1.source').unlink()
    elif bad=='late-marker':os.utime(p/'review/i1-READY',(1,1))
    elif bad=='altered-findings':(p/'review/i1-findings.md').write_text('changed')
    elif bad=='fake-signature':(p/'snap/i1/i1-alignment.md').write_text('pass')
    elif bad=='wrong-controls':(trial/'controls.json').write_text('other')
    elif bad=='alias':os.link(trial/'feedback.json',p/'copy')
    elif bad in ('wrong-status','wrong-review','initial'):
        g=json.loads(gate.read_bytes())
        if bad=='wrong-status':g['status']='FAIL'
        if bad=='initial':g['phase']='initial'
        t=audit.stat().st_mtime
        gate.write_text(json.dumps(g))
        audit.write_text(json.dumps(dict(gate=sha(gate),reviewer_prior=int(bad=='wrong-review'))))
        os.utime(audit,(t,t))
    else:
        a,b=([json.loads(z)for z in f.read_bytes().splitlines()]for f in (failed,resumed))
        if bad=='unknown-action':a[2]['message']['content'][0]['content']='No record'
        elif bad=='different-error':a[-3]['compact_error']='request failed'
        elif bad=='wrong-model':a[-2]['message']['model']='live'
        elif bad=='no-boundary':b[3]['compact_metadata']['trigger']='manual'
        elif bad=='no-write':del a[3:5]
        elif bad=='moved-write':
            b[-2:-2]=a[3:5]
            del a[3:5]
        elif bad=='fake-write':a[4]['tool_use_result']['userModified']=True
        elif bad=='mixed-role':b[2]['session_id']='someone-else'
        elif bad=='extra-error':a[1]['is_api_error_message']=True
        else:raise AssertionError(bad)
        write(failed,a)
        write(resumed,b)
    with pytest.raises((OSError,ValueError,KeyError)):
        verify(p,1)


@pytest.fixture()
def refused_interrupted_final(refused_final):
    p=refused_final
    def update(path,obj):
        t=path.stat().st_mtime
        path.write_text(obj if isinstance(obj,str) else json.dumps(obj))
        os.utime(path,(t,t))
    trial=next((p/'public-trials').iterdir())
    feedback=trial/'feedback.json'
    data=json.loads(feedback.read_bytes())
    data.update(tests=1,test_results=[dict(name='core',status='passed')])
    update(feedback,data)
    update(trial/'finished.json',dict(feedback_sha256=sha(feedback)))
    gate=p/'gates/i1-workspace.json'
    update(gate,dict(json.loads(gate.read_bytes()),feedback=data))
    update(p/'gates/i1-audit.json',dict(gate=sha(gate),reviewer_prior=0))
    rev=p/'review'
    ready=rev/'i1-READY'
    update(ready,'READY\n\nReview '+trial.name+' verify '+data['verify_sha256']+'\n')
    findings=rev/'i1-findings.md'
    update(findings,'CASE_REVIEW {"tests":["core"],"status":"passed"}\n'+findings.read_text())
    t=ready.stat().st_mtime
    os.utime(findings,(t,t))
    receipt=dict(draft=findings.name,sha256=sha(findings),tests=1,coverage='complete',approval=False)
    log=rev/'ws/i1-logs/check_review.log'
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps(receipt,indent=2)+'\n')
    os.utime(log,(t,t))
    a,b=[transcript(i,i==2) for i in (1,2)]
    error='API Error: Connection lost mid-response. The response above may be incomplete.'
    usage=dict(input_tokens=0,output_tokens=0,cache_creation_input_tokens=0,cache_read_input_tokens=0)
    a[-2]=dict(type='assistant',error='server_error',is_api_error_message=True,api_error='connection_failed',
               parent_tool_use_id=None,message=dict(role='assistant',model='<synthetic>',usage=usage,
               stop_reason='stop_sequence',content=[dict(type='text',text=error)]))
    a[-1].update(api_error_status=None,api_error='connection_failed',result=error,stop_reason='stop_sequence')
    b[-1]['stop_reason']='end_turn'
    def add(key,tool,args,reply,proof):
        use=dict(type='tool_use',id=key,name=tool,input=args)
        result=dict(type='tool_result',tool_use_id=key,content=reply,is_error=False)
        b[-2:-2]=[dict(type='assistant',message=dict(content=[use])),
                  dict(type='user',message=dict(content=[result]),tool_use_result=proof)]
    for dest in [rev/'i1-request.md',ready]:
        text=dest.read_text()
        add(dest.name,'Write',dict(file_path=str(dest),content=text),
            f'File created successfully at: {dest} (ok)',
            dict(filePath=str(dest),content=text,originalFile=None,type='create',
                 structuredPatch=[],userModified=False))
    command=('cd "$LINE_DIR/work" && "$LOOM_PY" -IB "$LOOM_CORE/../tools/p19_author.py" check-review v1 '
             '> "$LINE_DIR/review/ws/i1-logs/check_review.log" 2>&1; rc=$?; '
             'tail -n 12 "$LINE_DIR/review/ws/i1-logs/check_review.log"; echo "check-review exit=$rc"; exit $rc')
    out=log.read_text()+'check-review exit=0'
    add('checked','Bash',dict(command=command),out,dict(interrupted=False,stdout=out,stderr=''))
    for i,rows in enumerate([a,b],1):
        for row in rows:row['session_id']='review'
        write(p/f'rounds/reviewer-r{i}.jsonl',rows)
    return p


def test_disconnected_final_remains_a_rejection(refused_interrupted_final,monkeypatch):
    p=refused_interrupted_final
    before={f:sha(f)for f in p.rglob('*') if f.is_file()}
    proof=verify(p,1)
    assert proof['verdict']=='REJECTED_FINAL' and proof['approves'] is False
    assert proof['handoff']==sha(p/'in/i2.txt') and proof['rejected']==sha(p/'gates/i1-rejected.txt')
    assert not transport['eligible'](p/'rounds/reviewer-r1.jsonl','review')
    monkeypatch.setenv('LOOM_CORE',str(CORE))
    assert len(evidence.history(p))==64 and before=={f:sha(f)for f in p.rglob('*')if f.is_file()}


@pytest.mark.parametrize('bad',['active','not-handed-off','no-trial','pre-review','permit','conflict',
    'wrong-command','wrong-digest','different-receipt','wrong-log','missing-log','mixed-marker',
    'blocked-tool','failed-tool','missing-request','other-session','early','fake-controls','changed-source',
    'missing-report','different-signature','no-ready','unconfirmed','alias','extra-cut'])
def test_disconnect_never_resurrects_a_final(refused_interrupted_final,bad):
    p=refused_interrupted_final
    log=p/'review/ws/i1-logs/check_review.log'
    gate=p/'gates/i1-workspace.json'
    trial=next((p/'public-trials').iterdir())
    b=p/'rounds/reviewer-r2.jsonl'
    rows=list(map(json.loads,b.read_bytes().splitlines()))
    if bad=='active':(p/'gates/i1-rejected.txt').unlink()
    elif bad=='not-handed-off':(p/'in/i2.txt').write_text('no')
    elif bad=='no-trial':(trial/'finished.json').unlink()
    elif bad=='pre-review':gate.write_text(gate.read_text().replace('final','initial'))
    elif bad=='permit':(p/'gates/i1-permit.json').touch()
    elif bad=='conflict':(p/'review/i1-BLOCKED').touch()
    elif bad=='wrong-command':rows[-4]['message']['content'][0]['input']['command']+=' || true'
    elif bad=='wrong-digest':(p/'review/i1-findings.md').write_text('altered')
    elif bad=='different-receipt':rows[-3]['tool_use_result']['stdout']='not found'
    elif bad=='wrong-log':log.write_text('other')
    elif bad=='missing-log':log.unlink()
    elif bad=='mixed-marker':(p/'review/i1-READY').write_text('READY\nBLOCKED')
    elif bad=='blocked-tool':rows[-3]['tool_use_result']['interrupted']=True
    elif bad=='failed-tool':rows[-3]['message']['content'][0]['is_error']=True
    elif bad=='missing-request':del rows[3:5]
    elif bad=='other-session':rows[2]['session_id']='foreign'
    elif bad=='early':os.utime(log,(1,1))
    elif bad=='fake-controls':(trial/'controls.json').write_text('other')
    elif bad=='changed-source':(p/'in/with-inbox-reviewer-r1.source').write_text('new')
    elif bad=='missing-report':(p/'snap/i1/i1-report.md').unlink()
    elif bad=='different-signature':(p/'snap/i1/i1-alignment.md').write_text('not signed')
    elif bad=='no-ready':(p/'review/i1-READY').unlink()
    elif bad=='unconfirmed':rows[-1]['stop_reason']='tool_use'
    elif bad=='alias':os.link(log,p/'copy')
    elif bad=='extra-cut':
        m=b.with_suffix('.meta')
        m.write_text(m.read_text().replace('rc=0','rc=1'))
    else:raise AssertionError(bad)
    write(b,rows)
    with pytest.raises((ValueError,FileNotFoundError)):verify(p,1)


@pytest.fixture()
def refused_inline(refused_interrupted_final):
    p=refused_interrupted_final
    rev=p/'review'
    ready=rev/'i1-READY'
    t=ready.stat().st_mtime
    ready.write_text('READY\n')
    os.utime(ready,(t,t))
    f=rev/'i1-findings.md'
    log=rev/'ws/i1-logs/check_review.log'
    out='{}\n'+log.read_text()+'rc=0'
    log.unlink()
    b=p/'rounds/reviewer-r2.jsonl'
    rows=list(map(json.loads,b.read_bytes().splitlines()))
    def pair(key,tool,args,text,proof):
        use=dict(type='tool_use',id=key,name=tool,input=args)
        obs=dict(type='tool_result',tool_use_id=key,content=text,is_error=False)
        return [dict(type='assistant',session_id='review',message=dict(content=[use])),
                dict(type='user',session_id='review',message=dict(content=[obs]),tool_use_result=proof)]
    create=pair('findings','Write',dict(file_path=str(f),content=f.read_text()),
                 'File created successfully at: '+str(f)+' (ok)',
                 dict(filePath=str(f),content=f.read_text(),originalFile=None,type='create',
                      structuredPatch=[],userModified=False))
    run=pair('run','Bash',dict(command='p19 check-review v1; echo "rc=$?"'),out,
             dict(interrupted=False,stdout=out,stderr=''))
    marker=f"""L={p}
printf 'READY\\n' > "$L/review/i1-READY"
ls "$L/review/i1-READY"
"""
    written=pair('marker','Bash',dict(command=marker),str(ready),
                 dict(interrupted=False,stdout=str(ready),stderr=''))
    write(b,rows[:3]+create+run+rows[3:5]+written+rows[-2:])
    return p


def test_inline_check_only_retires_a_refusal(refused_inline,monkeypatch):
    p=refused_inline
    before={f:sha(f)for f in p.rglob('*')if f.is_file()}
    proof=verify(p,1)
    assert proof['verdict']=='REJECTED_FINAL' and proof['approves'] is False
    assert proof['checker']==sha(p/'rounds/reviewer-r2.jsonl')
    assert proof['rejected']==sha(p/'gates/i1-rejected.txt') and proof['handoff']==sha(p/'in/i2.txt')
    monkeypatch.setenv('LOOM_CORE',str(CORE))
    assert len(evidence.history(p))==64 and before=={f:sha(f)for f in p.rglob('*')if f.is_file()}


@pytest.mark.parametrize('bad',['different-check','check-failed','interrupted','wrong-report','wrong-result',
    'different-log','reordered','other-task','other-flags','stderr','no-marker','marker-failed',
    'foreign-marker','extra-marker','bad-write','bad-content','missing-findings','stale','approved',
    'changed-trial','changed-author','no-refusal','no-handoff','active','extra'])
def test_inline_check_rejects_mismatches(refused_inline,bad):
    p=refused_inline
    b=p/'rounds/reviewer-r2.jsonl'
    rows=list(map(json.loads,b.read_bytes().splitlines()))
    def block(n):return rows[n]['message']['content'][0]
    def change(n,fn):
        v=fn(block(n)['content'])
        rows[n]['tool_use_result']['stdout']=block(n)['content']=v
    if bad=='different-check':block(5)['input']['command']+=' || true'
    elif bad=='check-failed':change(6,lambda a:a.replace('rc=0','rc=1'))
    elif bad=='interrupted':rows[6]['tool_use_result']['interrupted']=True
    elif bad=='wrong-report':change(6,lambda a:a.replace('findings','proposal'))
    elif bad=='wrong-result':block(6)['is_error']=True
    elif bad=='different-log':rows[6]['tool_use_result']['stdout']='rc=0'
    elif bad=='reordered':rows[3:7]=rows[5:7]+rows[3:5]
    elif bad=='other-task':block(9)['input']['command']=block(9)['input']['command'].replace(str(p),'other')
    elif bad=='other-flags':block(5)['input']['command']='p19 check-review v2; echo "rc=$?"'
    elif bad=='stderr':rows[6]['tool_use_result']['stderr']='failed'
    elif bad=='no-marker':del rows[9:11]
    elif bad=='marker-failed':rows[10]['tool_use_result']['interrupted']=True
    elif bad=='foreign-marker':change(10,lambda _:str(p/'review/i9-READY'))
    elif bad=='extra-marker':(p/'review/i1-BLOCKED').touch()
    elif bad=='bad-write':rows[4]['tool_use_result']['userModified']=True
    elif bad=='bad-content':block(3)['input']['content']+='extra'
    elif bad=='missing-findings':del rows[3:5]
    elif bad=='stale':os.utime(p/'review/i1-READY',(1,1))
    elif bad=='approved':change(6,lambda a:a.replace('false','true'))
    elif bad=='changed-trial':next((p/'public-trials').glob('*/controls.json')).write_text('{}')
    elif bad=='changed-author':(p/'snap/i1/i1-alignment.md').write_text('different')
    elif bad=='no-refusal':(p/'gates/i1-rejected.txt').unlink()
    elif bad=='no-handoff':(p/'in/i2.txt').unlink()
    elif bad=='active':(p/'PUBLISH-HOLD').unlink()
    elif bad=='extra':change(6,lambda a:a+'\nrc=1')
    else:raise AssertionError(bad)
    write(b,rows)
    with pytest.raises((ValueError,FileNotFoundError)):verify(p,1)

def _interrupted_summaries(p,quiet=5):
    """The interrupted reviewer finished reads, then only tried to summarize."""
    folder=p/'rounds'
    first=folder/'reviewer-r1.jsonl'
    final=folder/'reviewer-r2.jsonl'
    a,b=[list(map(json.loads,f.read_bytes().splitlines()))for f in (first,final)]
    meta=first.with_suffix('.meta')
    meta.write_text(meta.read_text().replace('12:01:59','12:01:11'))
    why=a[-1]['result']
    text='Prompt is too long · automatic compaction failed: '+why
    for obj in [a[-2],a[-1]]:obj.pop('api_error')
    a[-2]['error']='invalid_request'
    a[-2]['message']['content'][0]['text']=text
    a[-1].update(result=text,terminal_reason='blocking_limit')
    start=dict(type='system',session_id='review',subtype='status',status='compacting')
    a[-2:-2]=[start,dict(type='system',session_id='review',subtype='status',compact_result='failed',compact_error=why)]
    write(first,a)
    b[1:1]=[start,dict(type='system',session_id='review',subtype='status',compact_result='success'),
             dict(type='system',session_id='review',subtype='compact_boundary',compact_metadata=dict(trigger='auto'))]
    template=final.with_suffix('.meta').read_text()
    for i in range(2,quiet+3):
        prompt=p/f'in/with-inbox-reviewer-r{i}.txt'
        prompt.write_text('review '+str(i))
        source=prompt.with_suffix('.source')
        origin=p/'in/audit-i1.txt'
        source.write_bytes(origin.read_bytes())
        prompt.with_suffix('.binding.json').write_text(json.dumps(dict(role='reviewer',round=i,original=origin.name,
            source=source.name,original_sha256=sha(origin),prompt_sha256=sha(prompt))))
        f=folder/f'reviewer-r{i}.jsonl'
        m=template.replace('round=2 ',f'round={i} ').replace('with-inbox-reviewer-r2.txt',prompt.name)
        if i==quiet+2:
            write(f,b)
        else:
            t=12+(i-2)*4
            m=m.replace('rc=0 ','rc=1 ').replace('12:02:00',f'12:01:{t:02}').replace('12:02:59',f'12:01:{t+3:02}')
            write(f,[a[0],start,*a[-4:-1],dict(a[-1],num_turns=1)])
        f.with_suffix('.meta').write_text(m)
    return p


@pytest.mark.parametrize('quiet',[1,5,8])
def test_review_quiet_compactions_retire_rejection_only(refused_inline,quiet,monkeypatch):
    p=_interrupted_summaries(refused_inline,quiet)
    before={f:sha(f)for f in p.rglob('*')if f.is_file()}
    for n in range(1,quiet+2):
        proof=verify(p,n)
        assert proof['stage']=='i1' and proof['approves'] is False
        assert proof['completed']==quiet+2 and proof['verdict']=='REJECTED_FINAL'
        assert proof['streams'][0][0]==(1 if n==1 else 0)
        assert [x['n'] for x in proof['segments']]==list(range(1,quiet+3))
        assert not transport['eligible'](p/f'rounds/reviewer-r{n}.jsonl','review')
    monkeypatch.setenv('LOOM_CORE',str(CORE))
    assert len(evidence.history(p))==64 and before=={f:sha(f)for f in p.rglob('*')if f.is_file()}


@pytest.mark.parametrize('bad',['too-many','wrong-cli','wrong-id','overlap','changed-prompt','source','unbound',
    'quiet-tool','premature','reused-id','unknown-action','dropped-result','no-session','mixed-cause','extra-turn',
    'missing-end','late-boundary','non-auto','other-actor','http','summary-content','missing-origin','silent-terminal',
    'no-refusal','no-handoff','no-log','no-marker','early-write','wrong-digest','retry-marker'])
def test_review_compaction_chain_keeps_holds(refused_inline,bad,monkeypatch):
    p=_interrupted_summaries(refused_inline,9 if bad=='too-many'else 5)
    first,mid,end=[p/f'rounds/reviewer-r{n}.jsonl' for n in (1,4,7)]
    a,m,b=[list(map(json.loads,f.read_bytes().splitlines()))for f in (first,mid,end)]
    prompt=p/'in/with-inbox-reviewer-r4.txt'
    meta=mid.with_suffix('.meta')
    if bad=='too-many':pass
    elif bad=='wrong-cli':m[-2]['message']['model']='solver'
    elif bad=='wrong-id':meta.write_text(meta.read_text().replace('round=4 ','round=3 '))
    elif bad=='overlap':meta.write_text(meta.read_text().replace('12:01:20','12:01:02'))
    elif bad=='changed-prompt':prompt.write_text('another task')
    elif bad=='source':prompt.with_suffix('.source').write_text('different')
    elif bad=='unbound':meta.write_text(meta.read_text().replace('resumed=review','resumed=no'))
    elif bad=='quiet-tool':m[1:1]=a[1:3]
    elif bad=='premature':m[-1]['is_error']=False
    elif bad=='reused-id':
        b[4]['message']['content'][0]['id']='local1'
        b[5]['message']['content'][0]['tool_use_id']='local1'
    elif bad=='unknown-action':a[1]['message']['content'][0]['name']='Write'
    elif bad=='dropped-result':del a[2]
    elif bad=='no-session':a[2].pop('session_id')
    elif bad=='mixed-cause':m[-3]['compact_error']='an unrelated error'
    elif bad=='extra-turn':m[-1]['num_turns']=2
    elif bad=='missing-end':del b[-1]
    elif bad=='late-boundary':b[1:6]=b[4:6]+b[1:4]
    elif bad=='non-auto':b[3]['compact_metadata']['trigger']='manual'
    elif bad=='other-actor':m[0]['session_id']='writer'
    elif bad=='http':m[-1]['api_error_status']=429
    elif bad=='summary-content':m[1]['message']={'content':[]}
    elif bad=='missing-origin':(p/'in/audit-i1.txt').unlink()
    elif bad=='silent-terminal':m[-2]['message']['usage']['output_tokens']=5
    elif bad=='no-refusal':(p/'gates/i1-rejected.txt').unlink()
    elif bad=='no-handoff':(p/'in/i2.txt').unlink()
    elif bad=='no-log':del b[8:10]
    elif bad=='no-marker':(p/'review/i1-READY').unlink()
    elif bad=='early-write':os.utime(p/'review/i1-request.md',(1,1))
    elif bad=='wrong-digest':next((p/'public-trials').glob('*/controls.json')).write_text('changed')
    elif bad=='retry-marker':(p/'rounds/transport.log').write_text('TRANSPORT group=reviewer-r4 retry=1\n')
    else:raise AssertionError(bad)
    for f,rows in ((first,a),(mid,m),(end,b)):write(f,rows)
    monkeypatch.setenv('LOOM_CORE',str(CORE))
    with pytest.raises((ValueError,FileNotFoundError)):evidence.history(p)


@pytest.fixture()
def recorded_chain(refused_inline):
    p=_interrupted_summaries(refused_inline)
    r=p/'review'
    ready=r/'i1-READY';data=next((p/'public-trials').glob('*/feedback.json'))
    trial=json.loads(data.read_bytes())
    proof='READY i1 v1 '+trial['archive_sha256']+' '+trial['verify_sha256']+'\n'
    t=ready.stat().st_mtime
    ready.write_text(proof);os.utime(ready,(t,t))
    os.utime(r/'i1-findings.md',(t-3,t-3))
    f=p/'rounds/reviewer-r7.jsonl'
    rows=list(map(json.loads,f.read_bytes().splitlines()))
    log=r/'ws/i1-check-review.log'
    cmd=('"$LOOM_PY" -IB "$LOOM_CORE/../tools/p19_author.py" check-review v1 </dev/null > '
         'i1-check-review.log 2>&1; rc=$?; echo "rc=$rc"; cat i1-check-review.log')
    rows[8]['message']['content'][0]['input']['command']=cmd
    answer=rows[9]['message']['content'][0]
    log.write_text(answer['content'].removesuffix('\nrc=0')+'\n');os.utime(log,(t-1,t-1))
    rows[9]['tool_use_result']['stdout']=answer['content']='rc=0\n'+log.read_text().rstrip('\n')
    rows[12]['message']['content'][0].update(name='Write',input=dict(file_path=str(ready),content=proof))
    rows[13]['message']['content'][0]['content']='File created successfully at: '+str(ready)+' (recorded)'
    rows[13]['tool_use_result']=dict(filePath=str(ready),content=proof,originalFile=None,type='create',
                                     structuredPatch=[],userModified=False)
    write(f,rows[:8]+rows[10:12]+rows[8:10]+rows[12:])
    return p


def test_recorded_checker_is_history_only(recorded_chain,monkeypatch):
    p=recorded_chain
    snapshot={f:sha(f)for f in p.rglob('*')if f.is_file()}
    proof=verify(p,4)
    assert proof['checker']==sha(p/'review/ws/i1-check-review.log')
    assert proof['approves'] is False and proof['verdict']=='REJECTED_FINAL' and proof['completed']==7
    monkeypatch.setenv('LOOM_CORE',str(CORE))
    assert len(evidence.history(p))==64 and snapshot=={f:sha(f)for f in p.rglob('*')if f.is_file()}


@pytest.mark.parametrize('bad',['edited','truncated','status','stderr','failed','reordered','other-request',
    'extra','marker','redigested','foreign','missing','late','other-command','unrelated','background'])
def test_recorded_checker_rejects_mismatches(recorded_chain,bad):
    p=recorded_chain;f=p/'rounds/reviewer-r7.jsonl'
    seq=list(map(json.loads,f.read_bytes().splitlines()))
    log=p/'review/ws/i1-check-review.log'
    def block(n):return seq[n]['message']['content'][0]
    def stdout(s):block(11)['content']=seq[11]['tool_use_result']['stdout']=s
    if bad=='edited':block(13)['content']='no creation'
    elif bad=='truncated':stdout(block(11)['content'][:-3])
    elif bad=='status':stdout(block(11)['content'].replace('rc=0','rc=1'))
    elif bad=='stderr':seq[11]['tool_use_result']['stderr']='failed'
    elif bad=='failed':block(11)['is_error']=True
    elif bad=='reordered':seq[10:14]=seq[12:14]+seq[10:12]
    elif bad=='other-request':block(8)['input']['content']+='extra'
    elif bad=='extra':seq[12:12]=seq[10:12]
    elif bad=='marker':(p/'review/i1-READY').write_text('READY i1 v2\n')
    elif bad=='redigested':block(12)['input']['content']='READY i1 v2\n'
    elif bad=='foreign':block(10)['input']['command']=block(10)['input']['command'].replace('v1','v0')
    elif bad=='missing':log.unlink()
    elif bad=='late':os.utime(log,None)
    elif bad=='other-command':block(10)['input']['command']+=' || true'
    elif bad=='unrelated':log.write_text('note\n'+log.read_text())
    elif bad=='background':seq[11]['tool_use_result']['backgroundTaskId']='1234'
    else:raise AssertionError(bad)
    write(f,seq)
    with pytest.raises((ValueError,FileNotFoundError)):verify(p,1)


def _interrupted_initial(p,quiet=2):
    """Probes closed before compression. Only the resumed reviewer writes an opinion."""
    rev=p/'review'
    ws=rev/'ws'
    ws.mkdir()
    probe=ws/'i1-check.py'
    probe.write_text('print(1)\n')
    when=datetime.datetime.fromisoformat('2026-03-16 12:01:07').timestamp()
    os.utime(probe,(when,when))
    def pair(key,name,args,content,proof):
        use=dict(type='tool_use',id=key,name=name,input=args)
        result=dict(type='tool_result',tool_use_id=key,content=content,is_error=False)
        return [dict(type='assistant',session_id='review',message=dict(content=[use])),
                dict(type='user',session_id='review',message=dict(content=[result]),tool_use_result=proof)]
    def writing(key,path):
        args=dict(file_path=str(path),content=path.read_text())
        result=dict(type='create',filePath=str(path),content=args['content'],structuredPatch=[],
                    originalFile=None,userModified=False)
        return pair(key,'Write',args,'File created successfully at: '+str(path)+' (ok)',result)
    a=transcript(1,False);b=transcript(2,True)
    a[1:3]=writing('scratch',probe)
    error='API Error: Connection lost mid-response. The response above may be incomplete.'
    usage=dict(input_tokens=0,output_tokens=0,cache_creation_input_tokens=0,cache_read_input_tokens=0)
    a[-2]=dict(type='assistant',error='server_error',is_api_error_message=True,api_error='connection_failed',
               parent_tool_use_id=None,message=dict(role='assistant',model='<synthetic>',usage=usage,
               stop_reason='stop_sequence',content=[dict(type='text',text=error)]))
    a[-1].update(api_error_status=None,api_error='connection_failed',result=error,stop_reason='stop_sequence')
    b[-1]['stop_reason']='end_turn'
    archive=sha(p/'p19-source/v1/payload/task.tar')
    marker=rev/'i1-TRIAL'
    t=marker.stat().st_mtime
    marker.write_text('i1-TRIAL\n\nTRIAL — v1 initial review passed for archive\n'+archive+'\nReview.\n')
    os.utime(marker,(t,t))
    docs=[rev/f'i1-{k}'for k in ('findings.md','request.md','TRIAL')]
    b[-2:-2]=writing('findings',docs[0])+writing('request',docs[1])
    cmd=f'''LINE_DIR={p}; cat > "$LINE_DIR/review/i1-TRIAL" <<'EOF'
{marker.read_text()}EOF
sha256sum "$LINE_DIR/review/i1-findings.md" "$LINE_DIR/review/i1-request.md" "$LINE_DIR/review/i1-TRIAL"'''
    out='\n'.join(sha(f)+'  '+str(f)for f in docs)
    b[-2:-2]=pair('marker','Bash',dict(command=cmd),out,dict(interrupted=False,stdout=out,stderr=''))
    for i,rows in enumerate([a,b],1):
        for row in rows:row['session_id']='review'
        write(p/f'rounds/reviewer-r{i}.jsonl',rows)
    return _interrupted_summaries(p,quiet)


@pytest.mark.parametrize('quiet',[1,3,8])
def test_superseded_initial_rejection_can_close_probe_receipts(closed_summary,quiet,monkeypatch):
    p=_interrupted_initial(closed_summary,quiet)
    before={f:sha(f)for f in p.rglob('*') if f.is_file()}
    for n in range(1,quiet+2):
        proof=verify(p,n)
        assert proof['verdict']=='REJECTED_TRIAL' and proof['approves'] is False
        assert proof['completed']==quiet+2 and len(proof['segments'])==quiet+2
        assert len(proof['streams'])==quiet+3-n
        assert proof['superseded']==sha(p/'gates/i2-workspace.json')
        assert not transport['eligible'](p/f'rounds/reviewer-r{n}.jsonl','review')
    monkeypatch.setenv('LOOM_CORE',str(CORE))
    assert len(evidence.history(p))==64 and before=={f:sha(f)for f in p.rglob('*')if f.is_file()}


@pytest.mark.parametrize('bad',[
    'foreign','write-elsewhere','early-opinion','symbolic','changed-probe','changed-document',
    'receipt','receipt-hash','receipt-error','receipt-path','receipt-missing','receipt-ambiguous',
    'quiet-operation','different-review','later-review','same-archive','old-permit','old-trial',
    'old-ruling','later-time','late-probe','tampered-result','missing-result','user-modified','edit',
    'altered-marker','different-signature','unbound-update','duplicate-write','background','old-signature'])
def test_compacted_initial_requires_separate_rejection_and_successor(closed_summary,bad):
    p=_interrupted_initial(closed_summary)
    f=p/'rounds/reviewer-r1.jsonl';fin=p/'rounds/reviewer-r4.jsonl'
    a=list(map(json.loads,f.read_bytes().splitlines()))
    b=list(map(json.loads,fin.read_bytes().splitlines()))
    use=a[1]['message']['content'][0];ack=a[2]['tool_use_result']
    probe=p/'review/ws/i1-check.py'
    later=p/'gates/i2-workspace.json'
    r=p/'review/i1-request.md'
    result=b[-3];shell=b[-4]['message']['content'][0]['input']
    def change(d,text):
        t=d.stat().st_mtime
        d.write_text(text);os.utime(d,(t,t))
    if bad=='foreign':a[1]['session_id']='other'
    if bad=='write-elsewhere':use['input']['file_path']=str(p/'work/x.py')
    if bad=='early-opinion':use['input']['file_path']=str(r)
    if bad=='symbolic':
        dst=probe.with_suffix('.orig')
        probe.rename(dst);probe.symlink_to(dst)
    if bad=='changed-probe':change(probe,'another script')
    if bad=='changed-document':change(r,'modified request')
    if bad=='receipt':result['tool_use_result']['interrupted']=True
    if bad=='receipt-hash':
        changed=result['tool_use_result']['stdout'].replace(sha(r),'0'*64)
        result['tool_use_result']['stdout']=result['message']['content'][0]['content']=changed
    if bad=='receipt-error':result['tool_use_result']['stderr']='missing'
    if bad=='receipt-path':shell['command']=shell['command'].replace('i1-TRIAL','i2-TRIAL')
    if bad=='receipt-missing':del b[-4:-2]
    if bad=='receipt-ambiguous':result['tool_use_result']['stdout']+='\\n'
    if bad=='quiet-operation':
        q=f.with_name('reviewer-r2.jsonl')
        seq=list(map(json.loads,q.read_bytes().splitlines()));seq[1:1]=a[1:3];write(q,seq)
    if bad=='different-review':a[1]['message']['content'][0]['id']='different'
    if bad=='later-review':later.unlink()
    if bad=='same-archive':
        old=json.loads((p/'gates/i1-workspace.json').read_text())
        change(later,json.dumps(dict(old,version='v2')))
    if bad=='old-permit':(p/'gates/i1-permit.json').touch()
    if bad=='old-trial':(p/'public-trials'/sha(p/'p19-source/v1/payload/task.tar')).mkdir(parents=True)
    if bad=='old-ruling':(p/'gates/i1-rejected.txt').write_text('REVISE')
    if bad=='later-time':os.utime(later,(5,5))
    if bad=='late-probe':os.utime(probe,(1,1))
    if bad=='tampered-result':ack['content']='not the probe'
    if bad=='missing-result':a[2].pop('tool_use_result')
    if bad=='user-modified':ack['userModified']=True
    if bad=='edit':use['name']='Edit'
    if bad=='altered-marker':shell['command']=shell['command'].replace('Review.','Other.')
    if bad=='different-signature':change(p/'review/i1-findings.md','PUBLIC_TRIAL '+'f'*64+'\n')
    if bad=='unbound-update':ack['type']='update'
    if bad=='duplicate-write':a[3:3]=a[1:3]
    if bad=='background':shell['run_in_background']=True
    if bad=='old-signature':(p/'review/i1-READY').touch()
    write(f,a);write(fin,b)
    with pytest.raises((ValueError,TypeError,KeyError,FileNotFoundError)):verify(p,1)


def _initial_retry_fixture(p):
    p=_interrupted_initial(p)
    f=p/'rounds/reviewer-r1.jsonl'
    a=list(map(json.loads,f.read_bytes().splitlines()))
    retry=dict(type='system',subtype='api_retry',session_id='review',attempt=1,max_retries=10,
               retry_delay_ms=513,error_status=429,error='rate_limit')
    a[1]['message'].update(model='deepseek-v4.1-flash-1214-official',role='assistant')
    rows=[a[0],a[-4],a[-3],retry,*a[1:]]
    return f,rows


def test_rejected_compacted_probe_accepts_typed_throttle_between_actions(closed_summary):
    f,rows=_initial_retry_fixture(closed_summary)
    write(f,rows)
    note=verify(closed_summary,1)
    assert note['verdict']=='REJECTED_TRIAL' and note['approves'] is False
    assert not transport['eligible'](f,'review')


@pytest.mark.parametrize('bad',['other-http','other-cause','unknown','repeated','wrong-session','delayed',
                                'attached','api-error','no-failure','wrong-model','no-response','open-tool'])
def test_typed_throttle_requires_completed_review_activity(closed_summary,bad):
    f,rows=_initial_retry_fixture(closed_summary)
    retry=rows[3]
    if bad=='other-http':retry['error_status']=503
    if bad=='other-cause':retry['error']='unknown'
    if bad=='unknown':retry.update(error='unknown',error_status=None)
    if bad=='repeated':retry['attempt']=2
    if bad=='wrong-session':retry['session_id']='author'
    if bad=='delayed':retry['retry_delay_ms']=0
    if bad=='attached':retry['message']={}
    if bad=='api-error':rows[4]['is_api_error_message']=True
    if bad=='no-failure':del rows[1:3]
    if bad=='wrong-model':rows[4]['message']['model']='<synthetic>'
    if bad=='no-response':rows.insert(4,rows[1])
    if bad=='open-tool':rows[1:5]=[rows[4],*rows[1:4]]
    write(f,rows)
    with pytest.raises((ValueError,TypeError,KeyError)):verify(closed_summary,1)


def test_rejected_compacted_probe_accepts_receipted_update(closed_summary):
    p=_interrupted_initial(closed_summary)
    f=p/'rounds/reviewer-r1.jsonl'
    a=list(map(json.loads,f.read_bytes().splitlines()))
    path=p/'review/ws/i1-check.py'
    a[2]['tool_use_result'].update(type='update',originalFile='print(0)\n',structuredPatch=[{'lines':['-print(0)','+print(1)']}])
    a[2]['message']['content'][0]['content']='The file '+str(path)+' has been updated successfully.'
    write(f,a)
    assert verify(p,1)['approves'] is False
    a[1]['type']='user'
    write(f,a)
    with pytest.raises((ValueError,TypeError,KeyError)):verify(p,1)
