"""Closed local author/reviewer transports cannot decide a task or authorize a retry."""
from pathlib import Path
import hashlib
import json
import runpy

import pytest

HERE=Path(__file__).resolve().parents[1]/'core'/'tools'
history=runpy.run_path(str(HERE/'p19_history.py'))
check=history['check_continuations']
model='gpt-6.3-astra'


def put(path,data):
    if not isinstance(data,str):data=json.dumps(data)
    path.write_text(data+'\n')
    return digest(path)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make(tmp_path,role='author',stage='d1',stops=('api','empty'),first=1):
    line=tmp_path/'p19-01-local'
    for name in ('in','rounds','work','review/ws'):
        (line/name).mkdir(parents=True,exist_ok=True)
    (line/'PUBLISH-HOLD').touch()
    for name in ('author','reviewer'):put(line/('session.'+name),name+'-session')
    sid=role+'-session'
    original=(('review-' if stage.startswith('d') else 'audit-') if role=='reviewer' else '')+stage+'.txt'
    original_sha=put(line/'in'/original,'original')
    rows=[]
    for n,stop in enumerate((*stops,None),first):
        key=role+'-r'+str(n)
        prompt=line/'in'/('with-inbox-'+key+'.txt')
        text=f'# P19 工作区合成 | {line.name} | 01-local | {stage} | {role}\nNotes {n}'
        source=prompt.with_suffix('.source')
        put(source,'original')
        put(prompt,text)
        put(prompt.with_suffix('.binding.json'),dict(role=role,round=n,source=source.name,original=original,
                                                 original_sha256=original_sha,prompt_sha256=digest(prompt)))
        cwd=line/('work' if role=='author' else 'review/ws')
        events=[dict(type='system',subtype='init',cwd=str(cwd),model=model)]
        turns=1
        if not stop or stop=='api-work':
            token='toolu_g'+str(n).zfill(24)+'_00000'
            events.extend([
                dict(type='assistant',message=dict(role='assistant',model=model,content=[
                    dict(type='tool_use',id=token,name='Bash',input=dict(command='pwd'))])),
                dict(type='tool_progress',tool_name='Bash',parent_tool_use_id=token,
                     tool_use_id=token+'-heartbeat-0',elapsed_time_seconds=30),
                dict(type='user',message=dict(role='user',content=[
                    dict(type='tool_result',tool_use_id=token,content='ok')]),
                     tool_use_result=dict(stdout='ok',stderr='',interrupted=False))
            ])
            turns+=1
        if stop in ('compact','empty'):
            result=history['_LOCAL_COMPACT']+(history['_LOCAL_REJECT'] if stop=='compact'
                                            else 'summarization produced empty response')
            reason='blocking_limit'
            for value in ('compacting',None):
                events.append(dict(type='system',subtype='status',status=value))
        elif stop:
            result=history['_LOCAL_REJECT'];reason='api_error'
        else:
            result='Finished';reason='completed'
        events.append(dict(type='assistant',error=('invalid_request' if reason=='blocking_limit' else
                           'unknown') if stop else None,message=dict(role='assistant',
                           model='<synthetic>' if stop else model,content=[dict(type='text',text=result)])))
        blank=stop=='api'
        events.append(dict(type='result',subtype='success',result=result,is_error=bool(stop),
                       stop_reason='stop_sequence' if stop else 'end_turn',terminal_reason=reason,
                       api_error_status=400 if reason=='api_error' else None,num_turns=turns,
                       modelUsage={} if blank else {model:{}},total_cost_usd=0,
                       usage=dict(input_tokens=0,output_tokens=0,cache_creation_input_tokens=0,cache_read_input_tokens=0)))
        log=line/'rounds'/(key+'.jsonl')
        log.write_text(''.join(json.dumps(dict(e,session_id=sid))+'\n' for e in events))
        resume='no' if n==1 else sid
        meta=line/'rounds'/(key+'.meta')
        put(meta,f'role={role} round={n} rc={int(bool(stop))} start=2026-01-01 02:00:{n:02d} end=2026-01-01 02:00:{n:02d} '
                 f'session={sid} resumed={resume} result=success turns={turns} secs=0 effort=low prompt={prompt}')
        rows.append(dict(role=role,n=n,rc=int(bool(stop)),stage=stage,prompt=digest(prompt),
                         session=digest(line/('session.'+role)),stream=digest(log),meta=digest(meta)))
    return line,rows


@pytest.mark.parametrize('role',['author','reviewer'])
@pytest.mark.parametrize('stage',['d1','i1'])
@pytest.mark.parametrize('failure',['api','empty','compact'])
def test_local_role_continuation(tmp_path,role,stage,failure):
    line,rows=make(tmp_path,role,stage,(failure,'api'))
    before={p:digest(p) for p in line.rglob('*') if p.is_file()}
    check(line,rows)
    routine=history['retired_review' if role=='reviewer' else 'resumed_author']
    record=routine(line,1)
    assert record['records']==rows and record['approves'] is False
    assert record['streams'][0][0]==0 and record['streams'][-1][0]==1
    assert before=={p:digest(p) for p in line.rglob('*') if p.is_file()}
    eligible=runpy.run_path(str(HERE/'transport_check.py'))['eligible']
    assert not eligible(line/'rounds'/f'{role}-r1.jsonl',role+'-session')


@pytest.mark.parametrize('role',['author','reviewer'])
def test_completed_candidate_tool_return(tmp_path,role):
    line,rows=make(tmp_path,role,'d1',('api-work','api'))
    check(line,rows)
    entry=history['retired_review' if role=='reviewer' else 'resumed_author'](line,1)
    assert entry['records']==rows and entry['streams'][0][0]==1 and not entry['approves']


@pytest.mark.parametrize('change',['orphan','incomplete','role','different-user','cwd','unknown','no-proof',
                                  'prompt','frozen','mutated-row','transport-marker','published','cross-job',
                                  'progress','pending','result','background','different-provider','shared',
                                  'status','turns','blank-usage','overlap','without-tools'])
def test_reject_ambiguous_local_history(tmp_path,change):
    line,rows=make(tmp_path,'reviewer','d1',('api-work','api','empty'))
    index={'status':2,'blank-usage':1,'different-provider':3,'incomplete':3,'without-tools':3,
           'cross-job':3,'result':3}.get(change,0)
    key='reviewer-r'+str(index+1)
    path=line/'rounds'/(key+'.jsonl')
    events=[json.loads(l)for l in path.read_text().splitlines()]
    if change=='orphan':events.pop(1)
    if change=='incomplete':events.pop()
    if change=='role':events[1]['message']['role']='user'
    if change=='different-user':events[-1]['session_id']='another'
    if change=='cwd':events[0]['cwd']=str(line/'work')
    if change=='unknown':events[-1]['result']=events[-2]['message']['content'][0]['text']='other'
    if change=='no-proof':(line/'rounds/reviewer-r4.meta').unlink()
    if change=='prompt':put(line/'in/with-inbox-reviewer-r2.txt','changed')
    if change=='frozen':put(line/'in/with-inbox-reviewer-r1.source','changed')
    if change=='mutated-row':rows[-1]['session']='unbound'
    if change=='transport-marker':put(line/'rounds/transport.log','TRANSPORT group=reviewer-r2 retry=1')
    if change=='published':(line/'PUBLISHED').touch()
    if change=='cross-job':
        events=json.loads(json.dumps(events).replace('g'+'4'.zfill(24),'g'+'1'.zfill(24)))
    if change=='progress':events[2]['parent_tool_use_id']='other'
    if change=='pending':events.pop(3)
    if change=='result':events[-1]['is_error']=True
    if change=='background':events[3]['tool_use_result']['backgroundTaskId']='busy'
    if change=='different-provider':events[-1]['modelUsage']={'different':{}}
    if change=='shared':put(line/'session.author','reviewer-session')
    if change=='status':events[1]['status']='other'
    if change=='turns':events[-1]['num_turns']=100
    if change=='blank-usage':events[-1]['usage']['input_tokens']=1
    if change=='overlap':
        meta=line/'rounds/reviewer-r1.meta'
        meta.write_text(meta.read_text().replace('end=2026-01-01 02:00:01','end=2026-01-01 03:00:03'))
        rows[0]['meta']=digest(meta)
    if change=='without-tools':
        events=events[:1]+events[-2:];events[-1]['num_turns']=1
    path.write_text(''.join(json.dumps(e)+'\n' for e in events))
    rows[index]['stream']=digest(path)
    with pytest.raises((ValueError,KeyError,OSError)):check(line,rows)


def frozen_return(tmp_path, *, role='author', stage='i1', stops=None):
    if stops is None:
        stops=('empty', 'api-work') + ('api',)*16
    line, rows = make(tmp_path, role, stage, stops, first=2)
    for name in ('snap/i1', 'gates', 'p19-source/v1/build', 'p19-source/v1/payload'):
        (line/name).mkdir(parents=True, exist_ok=True)
    put(line/'snap/i1/VERSION', 'v1')
    report = put(line/'snap/i1/i1-report.md', 'original initial implementation report')
    sealed = line/'p19-source/v1'
    receipt = put(sealed/'build/build.json', {'ok': True})
    archive = put(sealed/'payload/task.tar', 'original archive')
    put(sealed/'sealed.json', dict(task=line.name, archive=archive, receipt=receipt))
    data = dict(version='v1', phase='initial', status='PASS', report=report,
                author=dict(rows[-1], tools=1), binding=dict(archive_sha256=archive))
    gate = put(line/'gates/i1-workspace.json', data)
    put(line/'gates/i1-audit.json', dict(gate=gate, reviewer_prior=1))
    return line, rows


@pytest.mark.parametrize('stops', [('api-work',), ('empty', 'api-work') + ('api',)*16,
                                   ('api',)*19])
def test_local_initial_successor_bound_to_frozen_author(tmp_path, stops):
    line, rows = frozen_return(tmp_path, stops=stops)
    before = {p:digest(p) for p in line.rglob('*') if p.is_file()}
    check(line, rows)
    for n in range(2, 2+len(stops)):
        note = history['resumed_author'](line, n)
        assert not note['approves'] and note['records']==rows[n-2:]
    assert before=={p:digest(p) for p in line.rglob('*') if p.is_file()}
    assert not list((line/'gates').glob('*permit*'))


@pytest.mark.parametrize('change', [
    'reviewer', 'candidate', 'later', 'double-work', 'open-tool', 'interrupt', 'trial',
    'wrong-author', 'tools', 'report', 'archive', 'missing-audit', 'wrong-audit',
    'prior', 'not-pass', 'final-gate', 'length', 'no-success',
])
def test_local_extended_return_requires_complete_initial_proof(tmp_path, change):
    role='reviewer' if change=='reviewer' else 'author'
    stage={'candidate':'d1','later':'i2'}.get(change, 'i1')
    stops={'double-work':('api-work','api-work'), 'length':('api',)*32}.get(change)
    line,rows=frozen_return(tmp_path, role=role, stage=stage, stops=stops)
    marker=line/'gates/i1-workspace.json'
    audit=line/'gates/i1-audit.json'
    data=json.loads(marker.read_text())
    if change in ('open-tool','interrupt','trial'):
        p=line/'rounds/author-r3.jsonl'
        events=[json.loads(t) for t in p.read_text().splitlines()]
        if change=='trial':events[1]['message']['content'][0]['input']['command']='p19 run v1'
        if change=='interrupt':events[3]['tool_use_result']['interrupted']=True
        if change=='open-tool':events.pop(3)
        p.write_text(''.join(json.dumps(e)+'\\n' for e in events))
        rows[1]['stream']=digest(p)
    if change=='wrong-author':data['author']['n']-=1
    if change=='tools':data['author']['tools']=2
    if change=='report':put(line/'snap/i1/i1-report.md','changed')
    if change=='archive':put(line/'p19-source/v1/payload/task.tar','changed')
    if change=='not-pass':data['status']='FAIL'
    if change=='final-gate':data['phase']='final'
    if change=='no-success':(line/'rounds'/('author-r%d.meta'%rows[-1]['n'])).unlink()
    current=put(marker,data)
    put(audit,dict(gate='x' if change=='wrong-audit' else current,
                   reviewer_prior=0 if change=='prior' else 1))
    if change=='missing-audit':audit.unlink()
    with pytest.raises((ValueError, KeyError, OSError)):
        check(line,rows)


@pytest.mark.parametrize('bad',[None,'event','notice','extra','allow','command','id','result',
                                'success','missing','exit','session','order','only','wrong-reason'])
def test_local_policy_refusal_is_non_execution(tmp_path,bad):
    line,rows=make(tmp_path,stops=('empty',))
    path=line/'rounds/author-r2.jsonl'
    events=[json.loads(l)for l in path.read_text().splitlines()]
    sid=events[0]['session_id']
    token=events[1]['message']['content'][0]['id'][:-1]+'1'
    cmd={'command':'echo blocked'}
    text='Approval required'
    action=dict(type='assistant',session_id=sid,message=dict(role='assistant',model=model,content=[
        dict(type='tool_use',id=token,name='Bash',input=cmd)]))
    notice=dict(type='system',session_id=sid,subtype='permission_denied',tool_name='Bash',tool_use_id=token,
                decision_reason_type='safetyCheck',decision_reason='requires approval',message=text)
    reply=dict(type='tool_result',tool_use_id=token,content=text,is_error=True)
    metadata=dict(id=token,non_execution_kind='user-rejected',
                  permission_decision=dict(decision='reject',source='config'))
    receipt=dict(type='user',session_id=sid,parent_tool_use_id=None,tool_use_result='Error: '+text,
                 tool_result_meta=[metadata],message=dict(role='user',content=[reply]))
    item=dict(tool_name='Bash',tool_input=cmd,tool_use_id=token)
    events[-1]['permission_denials']=[item]
    events[-2:-2]=[action,notice,receipt]
    turns=3
    if bad=='event':events.remove(notice)
    if bad=='notice':notice['message']='other'
    if bad=='extra':events.insert(-3,notice)
    if bad=='allow':metadata['permission_decision']['decision']='allow'
    if bad=='command':item['tool_input']={'command':'different'}
    if bad=='id':reply['tool_use_id']='other'
    if bad=='result':receipt['tool_use_result']='ok'
    if bad=='success':reply['is_error']=False
    if bad=='missing':events[-1].pop('permission_denials')
    if bad=='exit':
        notice['message']=reply['content']='Exit code 1'
        receipt['tool_use_result']='Error: Exit code 1'
    if bad=='session':notice['session_id']='another'
    if bad=='order':events[-4],events[-3]=events[-3],events[-4]
    if bad=='only':
        del events[1:4]
        turns=2
        key=token[:-1]+'0'
        action['message']['content'][0]['id']=metadata['id']=reply['tool_use_id']=key
        item['tool_use_id']=notice['tool_use_id']=key
    if bad=='wrong-reason':notice['decision_reason_type']='unknown'
    meta=path.with_suffix('.meta')
    meta.write_text(meta.read_text().replace('turns=2','turns='+str(turns)))
    events[-1]['num_turns']=turns
    path.write_text(''.join(json.dumps(e)+'\n' for e in events))
    rows[-1].update(stream=digest(path),meta=digest(meta))
    if bad:
        with pytest.raises((ValueError,KeyError)):check(line,rows)
    else:
        check(line,rows)
        record=history['resumed_author'](line,1)
        assert not record['approves'] and record['records']==rows
