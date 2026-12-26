from pathlib import Path
import hashlib
import json
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace import evidence,package

def digest(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def write(f,records):
    f.write_text(''.join(json.dumps(r)+'\n' for r in records))


def segment(p,role,n,rc,code=502,label=None):
    sid=role+'-session'
    key=role+'-r'+str(n)
    f=p/'rounds'/(key+'.jsonl')
    ident=key+'-call'
    end=dict(type='result',session_id=sid,num_turns=3,subtype='success',is_error=bool(rc),
             terminal_reason='api_error' if rc else 'completed',api_error_status=code if rc else None,
             result=f'API Error: {code} upstream connection error.' if rc else 'done')
    write(f,[dict(type='system',subtype='init',session_id=sid),
             dict(type='assistant',message=dict(content=[dict(type='tool_use',id=ident,name='Bash',input={})])),
             dict(type='user',message=dict(content=[dict(type='tool_result',tool_use_id=ident,content='observed')])),end])
    original=p/'in'/(label or ('audit-i2.txt' if role=='reviewer' else 'i2.txt'))
    original.write_text('approved inputs')
    prompt=p/'in'/('with-inbox-'+key+'.txt')
    prompt.write_text('input for this dispatch '+str(n))
    prompt.with_suffix('.binding.json').write_text(json.dumps(dict(role=role,round=n,original=original.name,
                  prompt_sha256=digest(prompt),original_sha256=digest(original))))
    resume='no' if n==1 else sid
    f.with_suffix('.meta').write_text(
        f'role={role} round={n} rc={rc} start=2026-03-16 12:{n:02d}:00 end=2026-03-16 12:{n:02d}:59 '
        f'session={sid} resumed={resume} result=success turns=3 secs=59 prompt={prompt}\n')


def sample(tmp_path,monkeypatch,role='author',codes=(502,)):
    monkeypatch.setenv('LOOM_CORE',str(ROOT/'core'))
    p=tmp_path/'line';(p/'rounds').mkdir(parents=True);(p/'in').mkdir()
    (p/'PUBLISH-HOLD').touch()
    for r in ('author','reviewer'):
        (p/('session.'+r)).write_text(r+'-session')
    for n,code in enumerate(codes,1):segment(p,role,n,1,code)
    segment(p,role,len(codes)+1,0)
    segment(p,'reviewer' if role=='author' else 'author',1,0)
    (p/'rounds/transport.log').write_text(''.join(
        f'TRANSPORT group={role}-r{n} retry={n}\nwaiting for service\n' for n in range(1,len(codes)+1)))
    return p


@pytest.mark.parametrize('codes',[(502,),(503,),(504,),(503,502)])
@pytest.mark.parametrize('role',['author','reviewer'])
def test_closed_transport_uses_same_history_and_cannot_sign_a_failed_part(tmp_path,monkeypatch,role,codes):
    p=sample(tmp_path,monkeypatch,role,codes)
    all_files=lambda:{f:digest(f) for f in p.rglob('*') if f.is_file()}
    before=all_files()
    expected=[evidence.stage(p,r,i) for r in ('author','reviewer')
              for i in range(1,2+(len(codes) if r==role else 0))]
    assert evidence.history(p)==package.digest(expected)
    assert all_files()==before
    with pytest.raises(ValueError):evidence.stage(p,role,1,'i2')


@pytest.mark.parametrize('kind',['rejected','nonzero'])
def test_known_tool_outcomes_do_not_require_replaying_them(tmp_path,monkeypatch,kind):
    p=sample(tmp_path,monkeypatch)
    f=p/'rounds/author-r1.jsonl'
    events=[json.loads(line) for line in f.read_text().splitlines()]
    result=events[2]['message']['content'][0]
    result.update(is_error=True,content='Exit code 2\nusage' if kind=='nonzero' else 'declined')
    if kind=='rejected':
        events[2]['tool_result_meta']=[dict(id=result['tool_use_id'],non_execution_kind='user-rejected',
                                            permission_decision=dict(decision='reject'))]
    write(f,events)
    assert len(evidence.history(p))==64


@pytest.mark.parametrize('kind',['lost-result','no-final','terminal-error','forged-success','unclassified',
    'different-status','boolean-status','missing-init','switched','wrong-role','mixed-input','stale-binding',
    'late-event','reuse','interrupted-next','no-meta','clock','missing-log','wrong-marker','double-marker',
    'retry-limit','bad-index','next-unpaired','non-executed-without-proof','unmatched-rejection',
    'empty-receipt','partial','broken-continuation','missing-role','bad-hold','second-attempt','changed-input',
    'wrong-stage-kind','unexpected-solver-retry'])
def test_unknown_or_mixed_histories_cannot_be_promoted(tmp_path,monkeypatch,kind):
    p=sample(tmp_path,monkeypatch,codes=(502,503,504) if kind=='retry-limit' else (502,))
    d=p/'rounds';f=d/'author-r1.jsonl';g=d/'author-r2.jsonl';log=d/'transport.log'
    a,b=([json.loads(l) for l in path.read_text().splitlines()] for path in (f,g))
    if kind=='lost-result':a.pop(2)
    if kind=='no-final':a.pop()
    if kind=='terminal-error':a[-1]['terminal_reason']='unknown'
    if kind=='forged-success':a[-1]['is_error']=False
    if kind=='unclassified':a[-1]['result']='network?'
    if kind=='different-status':a[-1]['api_error_status']=504
    if kind=='boolean-status':a[-1]['api_error_status']=True
    if kind=='missing-init':a.pop(0)
    if kind=='switched':b[0]['session_id']='another'
    if kind=='wrong-role':log.write_text('TRANSPORT group=reviewer-r1 retry=1\n')
    if kind=='stale-binding':(p/'in/with-inbox-author-r2.txt').write_text('changed')
    if kind=='late-event':a.append(dict(type='system'))
    if kind=='reuse':
        b[1]['message']['content'][0]['id']='author-r1-call'
        b[2]['message']['content'][0]['tool_use_id']='author-r1-call'
    if kind=='interrupted-next':b[-1]['is_error']=True
    if kind=='no-meta':g.with_suffix('.meta').unlink()
    if kind=='clock':
        m=g.with_suffix('.meta');m.write_text(m.read_text().replace('12:02:00','12:00:00'))
    if kind=='missing-log':log.unlink()
    if kind=='wrong-marker':log.write_text('TRANSPORT group=author-r2 retry=1\n')
    if kind=='double-marker':log.write_text(log.read_text()*2)
    if kind=='bad-index':log.write_text('TRANSPORT group=author-r1 retry=2\n')
    if kind=='next-unpaired':b.pop(2)
    if kind in ('non-executed-without-proof','unmatched-rejection'):
        a[2]['message']['content'][0].update(is_error=True,content='unknown')
        if kind=='unmatched-rejection':
            a[2]['tool_result_meta']=[dict(id='other',non_execution_kind='user-rejected',
                                           permission_decision=dict(decision='reject'))]
    if kind=='empty-receipt':a[2]['message']['content'][0].pop('content')
    if kind=='broken-continuation':b[-1]['terminal_reason']='api_error'
    if kind=='missing-role':(p/'session.reviewer').write_text('author-session')
    if kind=='bad-hold':(p/'PUBLISH-HOLD').unlink()
    if kind=='changed-input':(p/'in/i2.txt').write_text('stale')
    if kind=='unexpected-solver-retry':a[1]['message']['content'][0]['input']['command']='author_trial.py --retry'
    write(f,a);write(g,b)
    if kind=='mixed-input':segment(p,'author',2,0,label='i3.txt')
    if kind=='wrong-stage-kind':
        segment(p,'author',1,1,label='audit-i2.txt');segment(p,'author',2,0,label='audit-i2.txt')
    if kind=='partial':f.write_bytes(f.read_bytes().rstrip())
    if kind=='second-attempt':g.with_suffix('.meta').write_text(g.with_suffix('.meta').read_text().replace('rc=0','rc=1'))
    with pytest.raises(ValueError):evidence.history(p)


def sample_internal(tmp_path,monkeypatch):
    p=sample(tmp_path,monkeypatch)
    (p/'rounds/transport.log').unlink()
    for n in (1,2):
        f=p/'in'/f'with-inbox-author-r{n}.txt'
        link=f.with_suffix('.binding.json')
        source=f.with_suffix('.source')
        source.write_bytes((p/'in/i2.txt').read_bytes())
        link.write_text(json.dumps(dict(json.loads(link.read_text()),source=source.name)))
    f=p/'rounds/author-r1.jsonl'
    events=list(map(json.loads,f.read_text().splitlines()))
    ident='c10203c0-3333-1111-2222-330033003300'
    text='API Error: '+json.dumps(dict(code='InternalError',message='',request_id=ident),separators=(',',':'))
    events[-1].update(result=text,api_error_status=None,stop_reason='stop_sequence')
    events.insert(1,dict(type='system',subtype='status',status='compacting',session_id='author-session'))
    events.insert(-1,dict(type='assistant',session_id='author-session',error='unknown',is_api_error_message=True,
                          request_id=ident,message=dict(role='assistant',model='<synthetic>',stop_reason='stop_sequence',
                                                        content=[dict(type='text',text=text)])))
    write(f,events)
    return p


def test_sample_internal_history_is_read_only_and_never_approves(tmp_path,monkeypatch):
    import runpy
    p=sample_internal(tmp_path,monkeypatch)
    before={f:digest(f) for f in p.rglob('*') if f.is_file()}
    expected=[evidence.stage(p,'author',n) for n in [1,2]]+[evidence.stage(p,'reviewer',1)]
    assert evidence.history(p)==package.digest(expected)
    assert before=={f:digest(f) for f in p.rglob('*') if f.is_file()}
    with pytest.raises(ValueError):evidence.stage(p,'author',1,'i2')
    tools=ROOT/'core/tools'
    assert not runpy.run_path(str(tools/'transport_check.py'))['eligible'](p/'rounds/author-r1.jsonl','author-session')
    assert runpy.run_path(str(tools/'p19_history.py'))['resumed_internal'](p,1)['approves'] is False


@pytest.mark.parametrize('bad',['result','missing','model','not_error','request','no_compaction','cut','unclosed',
    'reuse','stage','edit','change','wrong_time','record','last','rc','http','provider','mismatch','mixed'])
def test_sample_internal_rejects_unproven_continuations(tmp_path,monkeypatch,bad):
    p=sample_internal(tmp_path,monkeypatch)
    first=p/'rounds/author-r1.jsonl'
    second=p/'rounds/author-r2.jsonl'
    a=list(map(json.loads,first.read_text().splitlines()))
    b=list(map(json.loads,second.read_text().splitlines()))
    if bad=='result':a[-1]['result']='API Error: InternalError'
    if bad=='missing':del a[-2]
    if bad=='model':a[-2]['message']['model']='ordinary'
    if bad=='not_error':a[-2]['is_api_error_message']=False
    if bad=='request':a[-2]['request_id']=a[-2]['request_id'][:-1]+'1'
    if bad=='no_compaction':del a[1]
    if bad=='cut':del a[3]
    if bad=='unclosed':a[3]['message']['content'][0].update(is_error=True,content='outcome unknown')
    if bad=='reuse':
        b[1]['message']['content'][0]['id']='author-r1-call'
        b[2]['message']['content'][0]['tool_use_id']='author-r1-call'
    if bad=='stage':
        original=p/'in/i3.txt';original.write_bytes((p/'in/i2.txt').read_bytes())
        link=p/'in/with-inbox-author-r2.binding.json'
        link.write_text(json.dumps(dict(json.loads(link.read_text()),original=original.name)))
    if bad=='edit':(p/'in/with-inbox-author-r2.source').write_text('changed')
    if bad=='change':b[0]['session_id']='another'
    if bad=='wrong_time':
        meta=second.with_suffix('.meta')
        meta.write_text(meta.read_text().replace('12:02:00','12:00:00'))
    if bad=='record':(p/'rounds/transport.log').write_text('TRANSPORT group=author-r1 retry=1\n')
    if bad=='last':b[-1]['terminal_reason']='api_error'
    if bad=='rc':b[-1]['is_error']=True
    if bad=='http':a[-1]['api_error_status']=502
    if bad=='provider':a[-1]['result']=a[-2]['message']['content'][0]['text']=a[-1]['result'].replace('InternalError','AuthenticationError')
    if bad=='mismatch':a[-2]['message']['content'][0]['text']='incorrect'
    if bad=='mixed':a.insert(-2,a[-2])
    write(first,a);write(second,b)
    with pytest.raises(ValueError):evidence.history(p)


@pytest.mark.parametrize('bad',[None,'tool','metadata','id','reason','result','body','missing','body_only',
                                'relative','conflict','untyped','ambiguous','refusal','output_only'])
def test_missing_file_in_resumed_reviewer_is_read_only(tmp_path,monkeypatch,bad):
    p=sample(tmp_path,monkeypatch,role='reviewer')
    f=p/'rounds/reviewer-r2.jsonl'
    events=list(map(json.loads,f.read_text().splitlines()))
    call=events[1]['message']['content'][0]
    call.update(name='Read',input={'file_path':str(p/'docs'/'guide.md')})
    ev=events[2]
    block=ev['message']['content'][0]
    text=f'File does not exist. Note: your current working directory is {p}.'
    block.update(is_error=True,content=text)
    meta=dict(id=call['id'],file_refusal={'reason':'file_not_found'},permission_decision={'decision':'accept'})
    ev.update(tool_result_meta=[meta],tool_use_result='Error: '+text)
    if bad=='tool':call['name']='Bash'
    if bad=='metadata':del ev['tool_result_meta']
    if bad=='id':meta['id']='other'
    if bad=='reason':meta['file_refusal']['reason']='timeout'
    if bad=='result':ev['tool_use_result']='error'
    if bad=='body':block['content']='pending'
    if bad=='missing':del ev['tool_use_result']
    if bad=='body_only':del ev['tool_result_meta'];del ev['tool_use_result']
    if bad=='relative':call['input']['file_path']='guide.md'
    if bad=='conflict':meta['non_execution_kind']='unknown'
    if bad=='untyped':del meta['file_refusal']
    if bad=='ambiguous':ev['tool_result_meta'].append(meta)
    if bad=='refusal':meta['permission_decision']['decision']='reject'
    if bad=='output_only':call['input']={'command':'anything'}
    write(f,events)
    before=digest(f)
    if bad is None:assert evidence.history(p)
    else:
        with pytest.raises(ValueError):evidence.history(p)
    assert digest(f)==before and not (p/'docs').exists()


@pytest.mark.parametrize('bad',[None,'tool','metadata','id','reason','result','body','missing','body_only',
                                'edit','write','wrong_path','extra_input','extra_reason','other_error','trailing',
                                'wrong_kind','shell_status','newline','relative','conflict','untyped','ambiguous','refusal','output_only'])
def test_directory_read_refusal_needs_correlated_evidence(tmp_path,monkeypatch,bad):
    p=sample(tmp_path,monkeypatch,role='reviewer')
    f=p/'rounds/reviewer-r2.jsonl'
    events=list(map(json.loads,f.read_text().splitlines()))
    call=events[1]['message']['content'][0]
    call.update(name='Read',input={'file_path':str(p/'docs'/'guide.md')})
    ev=events[2]
    block=ev['message']['content'][0]
    if bad=='newline':call['input']['file_path']+='\ntrailer'
    path=call['input']['file_path']
    text=f"EISDIR: illegal operation on a directory, read '{path}'"
    if bad=='other_error':text=text.replace('EISDIR','ENOENT')
    if bad=='trailing':text+='\n'
    if bad=='shell_status':text='Exit code 1\n'+text
    block.update(is_error=True,content=text)
    meta=dict(id=call['id'],file_refusal={'reason':'is_folder'},permission_decision={'decision':'accept'})
    ev.update(tool_result_meta=[meta],tool_use_result='Error: '+text)
    if bad=='tool':call['name']='Bash'
    if bad=='edit':call['name']='Edit'
    if bad=='write':call['name']='Write'
    if bad=='wrong_kind':meta['file_refusal']['reason']='file_not_found'
    if bad=='extra_reason':meta['file_refusal']['code']='unknown'
    if bad=='wrong_path':call['input']['file_path']+='/child'
    if bad=='extra_input':call['input']['limit']=10
    if bad=='metadata':del ev['tool_result_meta']
    if bad=='id':meta['id']='other'
    if bad=='reason':meta['file_refusal']['reason']='timeout'
    if bad=='result':ev['tool_use_result']='error'
    if bad=='body':block['content']='pending'
    if bad=='missing':del ev['tool_use_result']
    if bad=='body_only':del ev['tool_result_meta'];del ev['tool_use_result']
    if bad=='relative':call['input']['file_path']='guide.md'
    if bad=='conflict':meta['non_execution_kind']='unknown'
    if bad=='untyped':del meta['file_refusal']
    if bad=='ambiguous':ev['tool_result_meta'].append(meta)
    if bad=='refusal':meta['permission_decision']['decision']='reject'
    if bad=='output_only':call['input']={'command':'anything'}
    write(f,events)
    before=digest(f)
    if bad is None:assert evidence.history(p)
    else:
        with pytest.raises(ValueError):evidence.history(p)
    assert digest(f)==before and not (p/'docs').exists()


@pytest.mark.parametrize('bad',[None,'fail','request','other','id','many','kind','permission',
                                'no-output','message','old','new','identical','empty','relative',
                                'outside','parent','invalid','all','error','extra','result','body-only'])
def test_exact_unmatched_edit_is_a_closed_refusal_not_a_retry(tmp_path,monkeypatch,bad):
    p=sample(tmp_path,monkeypatch)
    path=p/'rounds'/('author-r1.jsonl' if bad=='fail' else 'author-r2.jsonl')
    events=[json.loads(line) for line in path.read_text().splitlines()]
    req=events[1]['message']['content'][0]
    req.update(name='Edit',input=dict(file_path=str(p/'work/note.py'),old_string='foo\nbar',
                                      new_string='new',replace_all=False))
    args=req['input']
    text='String to replace not found in file.\nString: '+args['old_string']
    ev=events[2];block=ev['message']['content'][0]
    block.update(is_error=True,content='<tool_use_error>'+text+'</tool_use_error>')
    meta=dict(id=req['id'],file_refusal=dict(reason='text_not_found'))
    ev.update(tool_result_meta=[meta],tool_use_result='Error: '+text)
    if bad=='request':req['name']='Write'
    if bad=='other':req['name']='Bash'
    if bad=='id':meta['id']='other'
    if bad=='many':ev['tool_result_meta'].append(meta)
    if bad=='kind':meta['file_refusal']['reason']='timeout'
    if bad=='permission':meta['permission_decision']=dict(decision='accept')
    if bad=='no-output':del ev['tool_use_result']
    if bad=='message':block['content']='not found'
    if bad=='old':args['old_string']='foo'
    if bad=='new':args['new_string']=None
    if bad=='identical':args['new_string']=args['old_string']
    if bad=='empty':args['old_string']=''
    if bad=='relative':args['file_path']='work/script'
    if bad=='outside':args['file_path']=str(p/'review/ws/script')
    if bad=='parent':args['file_path']=str(p/'work/../script')
    if bad=='invalid':args['file_path']+='\n'
    if bad=='all':args['replace_all']=True
    if bad=='error':block['is_error']=1
    if bad=='extra':args['unrecognized']=1
    if bad=='result':ev['tool_use_result']='Error: text not found'
    if bad=='body-only':del ev['tool_result_meta']
    write(path,events)
    snapshot=lambda:{f:digest(f) for f in p.rglob('*') if f.is_file()}
    before=snapshot()
    if bad:
        with pytest.raises(ValueError):evidence.history(p)
    else:
        assert evidence.history(p)
    assert before==snapshot() and not (p/'work').exists()


def summary_chain(tmp_path,monkeypatch,second=True):
    p=sample(tmp_path,monkeypatch,codes=(502,502) if second else (502,))
    (p/'rounds/transport.log').unlink()
    total=3 if second else 2
    sid='author-session'
    why='summarization produced empty response'
    reason='Prompt is too long · automatic compaction failed: '+why
    start=dict(type='system',subtype='status',status='compacting',session_id=sid)
    for n in range(1,total+1):
        f=p/'in'/f'with-inbox-author-r{n}.txt'
        link=f.with_suffix('.binding.json')
        source=f.with_suffix('.source')
        source.write_bytes((p/'in/i2.txt').read_bytes())
        link.write_text(json.dumps(dict(json.loads(link.read_text()),source=source.name)))
        stream=p/'rounds'/f'author-r{n}.jsonl'
        rows=list(map(json.loads,stream.read_text().splitlines()))
        if n==total:
            rows[1:1]=[start,dict(type='system',subtype='status',session_id=sid,compact_result='success'),
                       dict(type='system',subtype='compact_boundary',session_id=sid,compact_metadata={'trigger':'auto'})]
            rows[-1].update(terminal_reason='completed')
        else:
            if n==2:del rows[1:-1]
            rows[-1].update(result=reason,terminal_reason='blocking_limit',api_error_status=None,
                            num_turns=1 if n==2 else 2)
            rows[-1:-1]=[start,dict(type='system',subtype='status',session_id=sid,compact_result='failed',compact_error=why),
                          dict(type='assistant',session_id=sid,error='invalid_request',is_api_error_message=True,
                               message=dict(role='assistant',model='<synthetic>',content=[dict(type='text',text=reason)]))]
        write(stream,rows)
    return p


@pytest.mark.parametrize('second',[False,True])
def test_finished_author_compaction_is_history_only(tmp_path,monkeypatch,second):
    import runpy
    p=summary_chain(tmp_path,monkeypatch,second)
    m=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
    before={f:digest(f) for f in p.rglob('*') if f.is_file()}
    n=3 if second else 2
    rows=[evidence.stage(p,'author',i) for i in range(1,n+1)]
    assert evidence.history(p)==package.digest(rows+[evidence.stage(p,'reviewer',1)])
    for i in range(1,n):
        c=m['resumed_author'](p,i)
        assert not c['approves'] and c['kind']=='empty_summary' and c['records']==rows
        with pytest.raises(ValueError):evidence.stage(p,'author',i,'i2')
    assert before=={f:digest(f) for f in p.rglob('*') if f.is_file()}


@pytest.mark.parametrize('bad',['changed-input','history-gap','bad-marker','different-error','wrong-role','unfinished',
                               'false-summary','no-prior-call','second-action','quiet-text','late-tool','time','corrupt',
                               'non-synthetic','bad-status','moved-source','no-marker','no-session','wrong-session',
                               'earlier-approval','terminal','no-recovery','duplicate','no-success','empty'])
def test_unproven_author_compactions_are_refused(tmp_path,monkeypatch,bad):
    p=summary_chain(tmp_path,monkeypatch)
    paths=[p/'rounds'/f'author-r{i}.jsonl' for i in [1,2,3]]
    a,b,c=[list(map(json.loads,f.read_text().splitlines())) for f in paths]
    if bad=='changed-input':(p/'in/i2.txt').write_text('changed')
    if bad=='history-gap':paths[1].with_suffix('.meta').unlink()
    if bad=='bad-marker':(p/'rounds/transport.log').write_text('TRANSPORT group=author-r2 retry=1\n')
    if bad=='different-error':b[-1]['result']='other'
    if bad=='wrong-role':b[-2]['type']='user'
    if bad=='unfinished':del a[2]
    if bad=='false-summary':c[3]['compact_metadata']['trigger']='other'
    if bad=='no-prior-call':del a[1:3]
    if bad=='second-action':
        extra=json.loads(json.dumps(a[1:3]).replace('author-r1-call','second-call'))
        b[1:1]=extra
    if bad=='quiet-text':b.insert(1,dict(type='assistant',message=dict(content=[dict(type='text',text='x')])))
    if bad=='late-tool':c[1:6]=c[4:6]+c[1:4]
    if bad=='time':
        meta=paths[1].with_suffix('.meta')
        meta.write_text(meta.read_text().replace('12:02:00','12:00:00'))
    if bad=='corrupt':b[-3]['compact_error']='an unrelated error'
    if bad=='non-synthetic':a[-2]['message']['model']='live'
    if bad=='bad-status':b[-1]['api_error_status']=429
    if bad=='moved-source':(p/'in/with-inbox-author-r2.source').write_text('other')
    if bad=='no-marker':(p/'PUBLISH-HOLD').unlink()
    if bad=='no-session':b[-2].pop('session_id')
    if bad=='wrong-session':b[0]['session_id']='another'
    if bad=='earlier-approval':b[-1]['is_error']=False
    if bad=='terminal':b[-1]['terminal_reason']='completed'
    if bad=='no-recovery':del c[1:4]
    if bad=='duplicate':c[4:6]=a[1:3]
    if bad=='no-success':c[-1]['is_error']=True
    if bad=='empty':b.clear()
    for path,rows in zip(paths,[a,b,c]):write(path,rows)
    with pytest.raises((ValueError,FileNotFoundError)):evidence.history(p)


def closed_candidate_sample(tmp_path, monkeypatch):
    p=sample_internal(tmp_path,monkeypatch)
    text=('API Error: 400 DashScope returned HTTP 400\n\n'
          'If other sessions work and this one keeps failing, start a new session.')
    (p/'in/i2.txt').rename(p/'in/d2.txt')
    for n in (1,2):
        f=p/'in'/f'with-inbox-author-r{n}.txt'
        f.write_text('same prompt and inbox')
        link=f.with_suffix('.binding.json')
        link.write_text(json.dumps(dict(json.loads(link.read_text()),original='d2.txt',prompt_sha256=digest(f))))
        log=p/'rounds'/f'author-r{n}.jsonl'
        events=list(map(json.loads,log.read_text().splitlines()))
        if n==1:
            events.pop(1)
            events[-1].update(result=text,api_error_status=400,api_error_type='api_error')
            events[-2]['message']['content'][0]['text']=text
            events[-2].pop('request_id')
            events[-2].update(api_error_status=400,api_error_type='api_error')
        events[2].update(tool_use_result={'interrupted':False})
        events[2]['message']['content'][0]['is_error']=False
        write(log,events)
    return p


def test_closed_candidate_error_observes_history_without_authorizing(tmp_path,monkeypatch):
    import runpy
    p=closed_candidate_sample(tmp_path,monkeypatch)
    before={f:digest(f) for f in p.rglob('*') if f.is_file()}
    tools=ROOT/'core/tools'
    inspect=runpy.run_path(str(tools/'p19_history.py'))
    rec=inspect['resumed_author'](p,1)
    assert rec['approves'] is False and rec['stage']=='d2' and rec['kind']=='closed_candidate_error'
    assert not runpy.run_path(str(tools/'transport_check.py'))['eligible'](p/'rounds/author-r1.jsonl','author-session')
    assert evidence.history(p)==package.digest(rec['records']+[evidence.stage(p,'reviewer',1)])
    with pytest.raises(ValueError):evidence.stage(p,'author',1,'d2')
    assert before=={f:digest(f) for f in p.rglob('*') if f.is_file()}


@pytest.mark.parametrize('bad',['terminal','duplicate','unclosed','err','model','prompt','resume','role',
                        'source','status','summary','http','other','unmatched','background','interrupted',
                        'result','stage','second','marker','no_return','failed_again','type','blank'])
def test_closed_candidate_rejects_ambiguous_evidence(tmp_path,monkeypatch,bad):
    p=closed_candidate_sample(tmp_path,monkeypatch)
    log=p/'rounds/author-r1.jsonl'
    second=p/'rounds/author-r2.jsonl'
    a=list(map(json.loads,log.read_text().splitlines()))
    b=list(map(json.loads,second.read_text().splitlines()))
    if bad=='terminal':a[-1]['is_error']=False
    if bad=='duplicate':
        b[1]['message']['content'][0]['id']=a[1]['message']['content'][0]['id']
        b[2]['message']['content'][0]['tool_use_id']=a[1]['message']['content'][0]['id']
    if bad=='unclosed':a.pop(2)
    if bad=='err':a[2]['message']['content'][0].update(is_error=True,content='Exit code 2')
    if bad=='model':a[-2]['message']['model']='actual'
    if bad=='prompt':
        f=p/'in/with-inbox-author-r2.txt'
        f.write_text('a different prompt')
        link=f.with_suffix('.binding.json')
        link.write_text(json.dumps(dict(json.loads(link.read_text()),prompt_sha256=digest(f))))
    if bad=='resume':
        f=second.with_suffix('.meta')
        f.write_text(f.read_text().replace('resumed=author-session','resumed=no'))
    if bad=='role':a[-2]['message']['role']='user'
    if bad=='source':(p/'in/with-inbox-author-r1.source').write_text('not the input')
    if bad=='status':a[-1]['api_error_status']=400.0
    if bad=='summary':a.insert(1,dict(type='system',subtype='status',status='compacting',session_id='author-session'))
    if bad=='http':a[-2]['api_error_status']=504
    if bad=='other':
        a[-1]['result']='API Error: 400 unrelated'
        a[-2]['message']['content'][0]['text']=a[-1]['result']
    if bad=='unmatched':a[-1]['result']+='?'
    if bad=='background':a[1]['message']['content'][0]['input']['run_in_background']=True
    if bad=='interrupted':a[2]['tool_use_result']['interrupted']=True
    if bad=='result':a[-1]['terminal_reason']='completed'
    if bad=='stage':
        (p/'in/d2.txt').rename(p/'in/i2.txt')
        for f in (p/'in').glob('with-inbox-author-*.binding.json'):
            f.write_text(json.dumps(dict(json.loads(f.read_text()),original='i2.txt')))
    if bad=='second':b[-1]['is_error']=True
    if bad=='marker':(p/'rounds/transport.log').write_text('TRANSPORT group=author-r1 retry=1\n')
    if bad=='no_return':b.pop(2)
    if bad=='failed_again':b.insert(-1,a[-2])
    if bad=='type':a[-2]['api_error_type']='arbitrary'
    if bad=='blank':a=a[:1]+a[-2:]
    write(log,a);write(second,b)
    with pytest.raises(ValueError):evidence.history(p)



@pytest.mark.parametrize('bad',['','metadata','id','output','text','target','relpath','changed','empty',
                                'all','duplicate','other-tool','unmatched','prior-part','missing'])
def test_typed_no_change_refusal_in_closed_author_summary_only(tmp_path,monkeypatch,bad):
    p=summary_chain(tmp_path,monkeypatch,second=False)
    log=p/'rounds'/('author-r1.jsonl' if bad=='prior-part' else 'author-r2.jsonl')
    rows=list(map(json.loads,log.read_text().splitlines()))
    call,user=next((x,y) for x,y in zip(rows,rows[1:]) if x['type']=='assistant' and y['type']=='user')
    request=call['message']['content'][0]
    target=str(p/'work/src/observed')
    data=dict(file_path=target,replace_all=False,old_string='x',new_string='x')
    request.update(name='Edit',input=data)
    result=user['message']['content'][0]
    why='No changes to make: old_string and new_string are exactly the same.'
    result.update(content='<tool_use_error>'+why+'</tool_use_error>',is_error=True)
    user.update(tool_use_result='Error: '+why,
                tool_result_meta=[dict(id=request['id'],file_refusal=dict(reason='no_change'))])
    if bad=='metadata':user['tool_result_meta'][0]['file_refusal']['reason']='text_not_found'
    if bad=='id':user['tool_result_meta'][0]['id']='unknown'
    if bad=='unmatched':result['tool_use_id']='other'
    if bad=='output':user['tool_use_result']='Error'
    if bad=='text':result['content']=why
    if bad=='target':data['file_path']=str(p/'review/source')
    if bad=='relpath':data['file_path']=str(p/'work/../review/source')
    if bad=='changed':data['new_string']='y'
    if bad=='empty':data.update(old_string='',new_string='')
    if bad=='all':data['replace_all']=True
    if bad=='duplicate':user['tool_result_meta']*=2
    if bad=='other-tool':request['name']='Write'
    if bad=='missing':del user['tool_result_meta']
    write(log,rows)
    if bad:
        with pytest.raises(ValueError):evidence.history(p)
    else:
        import runpy
        m=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
        assert m['resumed_author'](p,1)['approves'] is False
        assert evidence.history(p)
        assert not Path(target).exists()


def summary_review(tmp_path,monkeypatch):
    import os,datetime
    root=tmp_path/'lane';p=root/'lines/example'
    monkeypatch.setenv('LOOM_CORE',str(ROOT/'core'))
    for name in ['in','rounds','gates','review','snap/i2','p19-source/v1/payload']:
        (p/name).mkdir(parents=True)
    (p/'PUBLISH-HOLD').touch()
    for r in ('author','reviewer'):
        (p/('session.'+r)).write_text(r+'-session')
    segment(p,'author',1,0)
    def moment(minutes,seconds):
        return datetime.datetime(2026,3,16,12,minutes,seconds).timestamp()
    archive=p/'p19-source/v1/payload/task.tar'
    archive.write_text('frozen')
    (p/'snap/i2/VERSION').write_text('v1\n')
    gate=p/'gates/i2-workspace.json'
    gate.write_text(json.dumps(dict(binding=dict(archive_sha256=digest(archive)),status='PASS',
                                    phase='initial',version='v1')))
    (p/'gates/i2-audit.json').write_text(json.dumps(dict(gate=digest(gate),reviewer_prior=0)))
    rejected=p/'gates/i2-rejected.txt'
    rejected.write_text('TRIAL rejected\nValueError station history check FAIL trace-continuity reviewer-r2 multiple-review-results\n')
    os.utime(rejected,(moment(3,0),)*2)
    (root/'EVENTS.log').write_text('2026-03-16 12:01:59 example AUDIT-END i2 NOVERDICT rc=0\n'
                                   '2026-03-16 12:03:01 example AUDIT-END i2 REVISE rc=0\n')
    for n in [1,2]:
        segment(p,'reviewer',n,0)
        f=p/'in'/f'with-inbox-reviewer-r{n}.txt'
        link=f.with_suffix('.binding.json')
        source=f.with_suffix('.source')
        source.write_bytes((p/'in/audit-i2.txt').read_bytes())
        link.write_text(json.dumps(dict(json.loads(link.read_text()),source=source.name)))
        stream=p/'rounds'/f'reviewer-r{n}.jsonl'
        rows=list(map(json.loads,stream.read_text().splitlines()))
        if n==1:
            rows[-1:-1]=[dict(type='system',subtype='status',status='compacting'),
                          dict(type='system',subtype='status',compact_result='success'),
                          dict(type='system',subtype='compact_boundary',compact_metadata={'trigger':'auto'})]
        else:
            for name in ['findings.md','request.md','TRIAL']:
                path=p/'review'/('i2-'+name)
                content='current '+name
                path.write_text(content)
                os.utime(path,(moment(2,30),)*2)
                req=dict(type='tool_use',name='Write',id='write-'+name,
                         input=dict(file_path=str(path),content=content))
                reply=dict(type='tool_result',tool_use_id=req['id'],
                           content='File created successfully at: '+str(path)+' (current)')
                obj=dict(type='create',filePath=str(path),content=content,originalFile=None,
                         structuredPatch=[],userModified=False)
                rows[-1:-1]=[dict(type='assistant',message=dict(content=[req])),
                             dict(type='user',message=dict(content=[reply]),tool_use_result=obj)]
        write(stream,rows)
    return p


@pytest.mark.parametrize('bad',['','first-write','missing','action','partial','event','order','changed','different',
                                'conflict','reused','started','without-compact','not-created','unmatched','stale',
                                'wrong-gate','session','third','future-approval'])
def test_superseded_summary_is_never_an_approval(tmp_path,monkeypatch,bad):
    import runpy,os
    p=summary_review(tmp_path,monkeypatch)
    first,second=[p/'rounds'/f'reviewer-r{n}.jsonl' for n in (1,2)]
    a,b=[list(map(json.loads,f.read_text().splitlines())) for f in (first,second)]
    events=p.parents[1]/'EVENTS.log'
    h=digest(p/'p19-source/v1/payload/task.tar')
    if bad=='first-write':a[1:1]=b[3:5]
    if bad=='missing':(p/'gates/i2-rejected.txt').unlink()
    if bad=='action':b[3]['message']['content'][0]['name']='Edit'
    if bad=='partial':events.write_text(events.read_text().strip())
    if bad=='event':events.write_text(events.read_text().replace('NOVERDICT','TRIAL'))
    if bad=='order':events.write_text(events.read_text().replace('12:03:01','12:02:50'))
    if bad=='changed':(p/'review/i2-TRIAL').write_text('other')
    if bad=='different':(p/'in/with-inbox-reviewer-r2.source').write_text('changed')
    if bad=='conflict':(p/'review/i2-READY').touch()
    if bad=='reused':(p/'gates/i2-permit.json').touch()
    if bad=='started':(p/'public-trials'/h).mkdir(parents=True)
    if bad=='without-compact':del a[-2]
    if bad=='not-created':b[4]['tool_use_result']['type']='update'
    if bad=='unmatched':b[4]['message']['content'][0]['tool_use_id']='other'
    if bad=='stale':os.utime(p/'review/i2-TRIAL',(1,1))
    if bad=='wrong-gate':(p/'gates/i2-workspace.json').write_text('{}')
    if bad=='session':(p/'session.reviewer').write_text('author-session')
    if bad=='third':segment(p,'reviewer',3,0)
    if bad=='future-approval':
        (p/'author-trials').mkdir()
        (p/'author-trials'/(h+'.permit.json')).write_text('{"round":2}')
    write(first,a);write(second,b)
    if bad:
        with pytest.raises(ValueError):evidence.history(p)
    else:
        before={f:digest(f) for f in p.rglob('*') if f.is_file()}
        m=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
        note=m['rejected_summary'](p,1)
        assert note['approves'] is False and note['verdict']=='REJECTED_TRIAL'
        assert evidence.history(p)
        assert before=={f:digest(f) for f in p.rglob('*') if f.is_file()}


def disconnected_role(tmp_path,monkeypatch,role='author',part='i2',cuts=1):
    p=sample(tmp_path,monkeypatch,role)
    (p/'rounds/transport.log').unlink()
    for i in range(1,cuts+2):
        original=part+'.txt' if role=='author' else ('review-' if part.startswith('d') else 'audit-')+part+'.txt'
        segment(p,role,i,int(i<=cuts),label=original)
        f=p/'in'/f'with-inbox-{role}-r{i}.txt'
        src=f.with_suffix('.source');link=f.with_suffix('.binding.json')
        src.write_bytes((p/'in'/original).read_bytes())
        link.write_text(json.dumps(dict(json.loads(link.read_text()),source=src.name)))
        stream=p/f'rounds/{role}-r{i}.jsonl'
        rows=list(map(json.loads,stream.read_text().splitlines()))
        rows[2]['tool_use_result']=dict(interrupted=False,stdout='observed',stderr='')
        if i<=cuts:
            why='API Error: Connection lost mid-response. The response above may be incomplete.'
            rows[-1].update(api_error_status=None,api_error='connection_failed',result=why,stop_reason='stop_sequence')
            usage=dict(input_tokens=0,output_tokens=0,cache_creation_input_tokens=0,cache_read_input_tokens=0)
            rows.insert(-1,dict(type='assistant',error='server_error',is_api_error_message=True,
                        api_error='connection_failed',parent_tool_use_id=None,
                        message=dict(role='assistant',model='<synthetic>',usage=usage,stop_reason='stop_sequence',
                                     content=[dict(type='text',text=why)])))
        else:
            rows[-1].update(stop_reason='end_turn')
        for v in rows:v['session_id']=role+'-session'
        write(stream,rows)
    return p


@pytest.mark.parametrize('role,part',[('author','d1'),('author','i2'),('reviewer','d1')])
def test_closed_role_disconnect_does_not_authorize_another_call(tmp_path,monkeypatch,role,part):
    import runpy
    p=disconnected_role(tmp_path,monkeypatch,role,part)
    table=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
    before={f:digest(f) for f in p.rglob('*') if f.is_file()}
    proof=table['retired_review' if role=='reviewer' else 'resumed_author'](p,1)
    assert proof['stage']==part and proof['approves'] is False
    assert proof['streams']==[(1,digest(p/f'rounds/{role}-r{i}.jsonl'))for i in [1,2]]
    assert proof['records']==[evidence.stage(p,role,i)for i in [1,2]]
    assert len(evidence.history(p))==64
    with pytest.raises(ValueError):evidence.stage(p,role,1,part)
    transport=runpy.run_path(str(ROOT/'core/tools/transport_check.py'))
    assert not transport['eligible'](p/f'rounds/{role}-r1.jsonl',role+'-session')
    assert before=={f:digest(f) for f in p.rglob('*') if f.is_file()}


@pytest.mark.parametrize('bad',[
    'model','wrong-text','request','http','reason','usage','bool','missing-usage','marker','approval',
    'wrong-result','extra-error','wrong-stop','unverified','failed-resume','unfinished','unknown-tool',
    'interrupted','background','missing-receipt','switched','alias','source','different-input','timing',
    'wrong-session','in-flight','wrong-id','reused-id','mixed-error','active-review','fake-success',
])
def test_disconnect_rejects_unproven_continuation(tmp_path,monkeypatch,bad):
    import runpy
    if bad=='active-review':
        p=disconnected_role(tmp_path,monkeypatch,'reviewer','i2')
        with pytest.raises(ValueError):evidence.history(p)
        return
    p=disconnected_role(tmp_path,monkeypatch)
    first,second=[p/f'rounds/author-r{i}.jsonl' for i in [1,2]]
    a,b=([json.loads(z)for z in f.read_bytes().splitlines()]for f in (first,second))
    msg=a[-2]['message']
    if bad=='model':msg['model']='provider'
    elif bad=='wrong-text':msg['content'][0]['text']='disconnect'
    elif bad=='request':a[-2]['request_id']='bogus'
    elif bad=='http':a[-1]['api_error_status']=500
    elif bad=='reason':a[-2]['error']='unknown'
    elif bad=='usage':msg['usage']['input_tokens']=19
    elif bad=='bool':msg['usage']['output_tokens']=False
    elif bad=='missing-usage':del msg['usage']['cache_creation_input_tokens']
    elif bad=='marker':(p/'rounds/transport.log').write_text('TRANSPORT group=author-r1 retry=1\n')
    elif bad=='approval':(p/'PUBLISHED').touch()
    elif bad=='wrong-result':a[-1]['result']='finished'
    elif bad=='extra-error':a[1]['is_api_error_message']=True
    elif bad=='wrong-stop':a[-1]['stop_reason']='tool_use'
    elif bad=='unverified':del a[-2]['is_api_error_message']
    elif bad=='failed-resume':b[-1]['is_error']=True
    elif bad=='unfinished':del a[2]
    elif bad=='unknown-tool':a[2]['message']['content'][0].update(is_error=True,content='tool status unknown')
    elif bad=='interrupted':b[2]['tool_use_result']['interrupted']=True
    elif bad=='background':a[1]['message']['content'][0]['input']['run_in_background']=True
    elif bad=='missing-receipt':del b[2]['tool_use_result']
    elif bad=='switched':(p/'session.reviewer').write_text('author-session')
    elif bad=='alias':(p/'in/with-inbox-author-r1.source').unlink()
    elif bad=='source':(p/'in/with-inbox-author-r2.source').write_text('changed')
    elif bad=='different-input':
        link=p/'in/with-inbox-author-r2.binding.json'
        (p/'in/i3.txt').write_bytes((p/'in/i2.txt').read_bytes())
        link.write_text(json.dumps(dict(json.loads(link.read_bytes()),original='i3.txt')))
    elif bad=='timing':
        meta=second.with_suffix('.meta')
        meta.write_text(meta.read_text().replace('12:02:00','12:00:00'))
    elif bad=='wrong-session':b[2]['session_id']='another'
    elif bad=='in-flight':b=b[:-1]
    elif bad=='wrong-id':b[2]['message']['content'][0]['tool_use_id']='other'
    elif bad=='reused-id':
        ident=a[1]['message']['content'][0]['id']
        b[1]['message']['content'][0]['id']=ident
        b[2]['message']['content'][0]['tool_use_id']=ident
    elif bad=='mixed-error':b[1]['is_api_error_message']=True
    elif bad=='fake-success':b[-1]['terminal_reason']='api_error'
    else:raise AssertionError(bad)
    write(first,a)
    write(second,b)
    with pytest.raises(ValueError):evidence.history(p)


@pytest.mark.parametrize('bad',['','false-command-result','status','mixed-payload','out-of-range','empty-peer'])
def test_local_role_disconnect_binds_recorded_api_status(tmp_path,monkeypatch,bad):
    p=disconnected_role(tmp_path,monkeypatch)
    stream=p/'rounds/author-r1.jsonl'
    a=list(map(json.loads,stream.read_text().splitlines()))
    a[2]['message']['content'][0].update(is_error=True,content='Exit code 1\nresult')
    a[2]['tool_use_result']='Error: Exit code 1\nresult'
    notice=dict(type='system',subtype='api_retry',error='unknown',error_status=None,
                session_id='author-session',attempt=1,max_retries=10)
    if bad=='false-command-result':a[2]['tool_use_result']='unconfirmed'
    if bad=='status':notice['error_status']=500
    if bad=='mixed-payload':notice['message']=dict(content=[])
    if bad=='out-of-range':notice['attempt']=0
    if bad=='empty-peer':(p/'session.reviewer').write_text('')
    a.insert(-2,notice)
    write(stream,a)
    if bad:
        with pytest.raises(ValueError):evidence.history(p)
    else:
        assert len(evidence.history(p))==64


@pytest.mark.parametrize('role,part',[('author','i1'),('author','d2'),('reviewer','d1')])
def test_two_completed_disconnects_cover_all_three_rounds(tmp_path,monkeypatch,role,part):
    import runpy
    p=disconnected_role(tmp_path,monkeypatch,role,part,cuts=2)
    before={f:digest(f) for f in p.rglob('*') if f.is_file()}
    table=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
    chain=table['resumed_author' if role=='author' else 'retired_review'](p,1)
    assert chain['approves'] is False
    assert chain['records']==[evidence.stage(p,role,i) for i in [1,2,3]]
    assert len(evidence.history(p))==64
    for i in [1,2]:
        with pytest.raises(ValueError):evidence.stage(p,role,i,part)
    assert before=={f:digest(f) for f in p.rglob('*') if f.is_file()}


@pytest.mark.parametrize('bad',['third','no-final','wrong-role','mixed-error','foreign','overlap','duplicate-id',
                                'background','marker','missing-meta','different-input','middle-rc'])
def test_double_disconnect_must_be_contiguous_and_closed(tmp_path,monkeypatch,bad):
    p=disconnected_role(tmp_path,monkeypatch,cuts=3 if bad=='third' else 2)
    root=p/'rounds'
    mid=root/'author-r2.jsonl'
    meta=mid.with_suffix('.meta')
    rows=list(map(json.loads,mid.read_bytes().splitlines()))
    if bad=='no-final':
        for f in root.glob('author-r3.*'):f.unlink()
    if bad=='wrong-role':meta.write_text(meta.read_text().replace('role=author','role=reviewer'))
    if bad=='mixed-error':rows[-1]['api_error']='other'
    if bad=='foreign':rows[-1]['session_id']='another'
    if bad=='overlap':meta.write_text(meta.read_text().replace('12:02:00','12:01:01'))
    if bad=='duplicate-id':
        rows[1]['message']['content'][0]['id']='author-r1-call'
        rows[2]['message']['content'][0]['tool_use_id']='author-r1-call'
    if bad=='background':rows[1]['message']['content'][0]['input']['run_in_background']=True
    if bad=='marker':(root/'transport.log').write_text('TRANSPORT group=author-r2 retry=1\n')
    if bad=='missing-meta':meta.unlink()
    if bad=='middle-rc':meta.write_text(meta.read_text().replace(' rc=1 ',' rc=0 '))
    if bad=='different-input':
        link=p/'in/with-inbox-author-r2.binding.json'
        (p/'in/i3.txt').write_bytes((p/'in/i2.txt').read_bytes())
        link.write_text(json.dumps(dict(json.loads(link.read_bytes()),original='i3.txt')))
    write(mid,rows)
    with pytest.raises(ValueError):evidence.history(p)


@pytest.mark.parametrize('bad',[None,'tool','input','changed-size','short','id','reason','text','decision','unescaped',
                                'missing-meta','extra-meta','error','valid','interrupted','wrong-call','bool'])
def test_disconnect_rejected_write_without_file_arguments(tmp_path,monkeypatch,bad):
    p=disconnected_role(tmp_path,monkeypatch,cuts=2)
    f=p/'rounds/author-r1.jsonl'
    rows=list(map(json.loads,f.read_bytes().splitlines()))
    req=rows[1]['message']['content'][0]
    event=rows[2]
    reply=event['message']['content'][0]
    raw='{"content": "<string>'+'x'*2027
    assert len(raw)==2048
    if bad=='valid':raw=raw[:-2]+'"}'
    size=3426
    excerpt=raw[:200].replace('<','‹').replace('>','›')
    msg=(f'<tool_use_error>InputValidationError: Write was called with input that could not be parsed as JSON.\n'
         f'You sent (first 200 of {size} bytes): {excerpt}\n'
         'Common causes: unescaped backslashes in file paths (use / or \\\\), unescaped control characters, '
         'or truncated output. Retry with valid JSON.</tool_use_error>')
    item=dict(raw=raw,len=size)
    req.update(name='Write',input=dict(__unparsedToolInput=item))
    reply.update(is_error=True,content=msg)
    meta=dict(id=req['id'],input_invalid=True,remedy={'kind':'advice_to_claude'})
    event.update(tool_result_meta=[meta],tool_use_result=f'InputValidationError: JSON parse failed ({size} bytes)')
    if bad=='tool':req['name']='Bash'
    if bad=='input':req['input']['file_path']='/tmp/test'
    if bad=='changed-size':item['len']+=1
    if bad=='short':item['raw']=raw[:-1]
    if bad=='id':meta['id']='other'
    if bad=='reason':meta['remedy']['kind']='other'
    if bad=='text':reply['content']=msg.replace(excerpt,'different')
    if bad=='unescaped':reply['content']=msg.replace(excerpt,raw[:200])
    if bad=='decision':meta['permission_decision']=dict(decision='accept')
    if bad=='missing-meta':del event['tool_result_meta']
    if bad=='extra-meta':event['tool_result_meta'].append(meta)
    if bad=='error':event['tool_use_result']='error'
    if bad=='interrupted':event['tool_use_result']=dict(interrupted=True)
    if bad=='wrong-call':reply['tool_use_id']='other'
    if bad=='bool':meta['input_invalid']=1
    write(f,rows)
    if bad is None:assert len(evidence.history(p))==64
    else:
        with pytest.raises(ValueError):evidence.history(p)


def author_summary_lost(tmp_path,monkeypatch,second=False,local_retry=False):
    p=summary_chain(tmp_path,monkeypatch,second)
    notice='API Error: Connection lost mid-response. The response above may be incomplete.'
    text='Prompt is too long · automatic compaction failed: '+notice
    total=3 if second else 2
    for i in range(1,total+1):
        f=p/f'rounds/author-r{i}.jsonl'
        rows=list(map(json.loads,f.read_bytes().splitlines()))
        if i<total:
            rows[-3]['compact_error']=notice
            rows[-2]['message'].update(stop_reason='stop_sequence',usage=dict(
                output_tokens=0,input_tokens=0,cache_creation_input_tokens=0,cache_read_input_tokens=0),
                content=[dict(type='text',text=text)])
            rows[-1].update(result=text,stop_reason='stop_sequence')
            if i==1:
                # The CLI compacted once, then retried the same summary before
                # finally recording a terminal failure. Nothing here is an approval.
                start=rows[-4]
                rows[1:1]=[start,dict(type='system',subtype='status',compact_result='success'),
                            dict(type='system',subtype='compact_boundary',compact_metadata={'trigger':'auto'}),
                            start,dict(rows[-3])]
                if local_retry:
                    rows.insert(4,dict(type='system',subtype='api_retry',attempt=1,max_retries=10,
                                      retry_delay_ms=521,error_status=None,error='unknown'))
        for ev in rows:
            ev['session_id']='author-session'
            if ev['type']=='user':
                ev['tool_use_result']=dict(interrupted=False,stdout='observed',stderr='')
        write(f,rows)
    return p


@pytest.mark.parametrize('second',[False,True])
@pytest.mark.parametrize('local_retry',[True,False])
def test_completed_author_disconnect_during_compaction_is_history_only(tmp_path,monkeypatch,second,local_retry):
    import runpy
    p=author_summary_lost(tmp_path,monkeypatch,second,local_retry)
    before={f:digest(f) for f in p.rglob('*') if f.is_file()}
    table=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
    n=3 if second else 2
    rows=[evidence.stage(p,'author',i) for i in range(1,n+1)]
    for i in range(1,n):
        c=table['resumed_author'](p,i)
        assert not c['approves'] and c['kind']=='summary_disconnect' and c['records']==rows
        with pytest.raises(ValueError):evidence.stage(p,'author',i,'i2')
    assert evidence.history(p)==package.digest(rows+[evidence.stage(p,'reviewer',1)])
    assert before=={f:digest(f) for f in p.rglob('*') if f.is_file()}


@pytest.mark.parametrize('bad',['different','other-session','early-error','api','missing','before-boundary',
    'truncated','not-automatic','command','unknown','mixed','interrupted','partial','usage','bool',
    'missing-usage','request','stop','shifted','initial-explicit-http','duplicate','foreign-tool','pending',
    'missing-boundary','foreign-boundary','reused-boundary'])
def test_reject_ambiguous_author_summary_disconnect(tmp_path,monkeypatch,bad):
    p=author_summary_lost(tmp_path,monkeypatch)
    paths=[p/'rounds'/f'author-r{i}.jsonl' for i in [1,2]]
    a,b=[list(map(json.loads,f.read_bytes().splitlines()))for f in paths]
    if bad=='different':a[-3]['compact_error']='some other error'
    elif bad=='other-session':a[4]['session_id']='other'
    elif bad=='early-error':a[5]['compact_error']='another type'
    elif bad=='api':a[-2]['api_error']='invalid_request'
    elif bad=='missing':a.pop(4)
    elif bad=='before-boundary':b[1:6]=b[4:6]+b[1:4]
    elif bad=='truncated':b.pop()
    elif bad=='not-automatic':b[3]['compact_metadata']['trigger']='manual'
    elif bad=='command':b[4]['message']['content'][0]['input']['run_in_background']=True
    elif bad=='unknown':a[7]['message']['content'][0].update(is_error=True,content='unknown')
    elif bad=='mixed':b[2].update(compact_result='failed',compact_error=a[-3]['compact_error'])
    elif bad=='interrupted':a[7]['tool_use_result']['interrupted']=True
    elif bad=='partial':a[-1]['result']+='?'
    elif bad=='usage':a[-2]['message']['usage']['output_tokens']=100
    elif bad=='bool':a[-2]['message']['usage']['input_tokens']=False
    elif bad=='missing-usage':del a[-2]['message']['usage']
    elif bad=='request':a[-1]['request_id']='something'
    elif bad=='stop':a[-2]['message']['stop_reason']='tool_use'
    elif bad=='shifted':b[2]['compact_result']='other'
    elif bad=='missing-boundary':a.pop(3)
    elif bad=='foreign-boundary':a[3]['compact_metadata']['trigger']='manual'
    elif bad=='reused-boundary':a.insert(3,a[3])
    elif bad=='initial-explicit-http':a[-1]['api_error_status']=429
    elif bad=='duplicate':
        b[4]['message']['content'][0]['id']='author-r1-call'
        b[5]['message']['content'][0]['tool_use_id']='author-r1-call'
    elif bad=='foreign-tool':a[7]['message']['content'][0]['tool_use_id']='other'
    elif bad=='pending':a.pop(7)
    else:raise AssertionError(bad)
    write(paths[0],a)
    write(paths[1],b)
    with pytest.raises(ValueError):evidence.history(p)


@pytest.mark.parametrize('change',[{'error_status':429},{'message':{}},{'error':'permission_error'},
    {'attempt':True},{'attempt':2},{'retry_delay_ms':-1},{'max_retries':0},{'session_id':'another'},
    {'request_id':'sensitive'},{'api_error_status':500},{'type':'assistant'}])
def test_local_status_never_masks_retry_or_unknown_action(tmp_path,monkeypatch,change):
    p=author_summary_lost(tmp_path,monkeypatch,local_retry=True)
    f=p/'rounds/author-r1.jsonl'
    a=list(map(json.loads,f.read_bytes().splitlines()))
    assert a[4]['subtype']=='api_retry'
    a[4].update(change)
    write(f,a)
    with pytest.raises(ValueError):evidence.history(p)


def last_compaction(tmp_path,monkeypatch,cuts,*,idle=False):
    """After one or two torn connections the CLI loses the summary stream."""
    p=disconnected_role(tmp_path,monkeypatch,cuts=cuts+1+int(idle))
    sid='author-session'
    a=p/f'rounds/author-r{cuts+1}.jsonl'
    b=p/f'rounds/author-r{cuts+2+int(idle)}.jsonl'
    first,last=[list(map(json.loads,f.read_bytes().splitlines())) for f in (a,b)]
    reason=first[-1]['result']
    text='Prompt is too long · automatic compaction failed: '+reason
    start=dict(type='system',subtype='status',status='compacting',session_id=sid)
    del first[-1]['api_error'],first[-2]['api_error']
    first[-2]['message']['content'][0]['text']=text
    first[-2]['error']='invalid_request'
    first[-1].update(terminal_reason='blocking_limit',result=text,num_turns=2)
    first[-2:-2]=[start,dict(type='system',session_id=sid,subtype='status',compact_result='failed',
                            compact_error=reason)]
    last[1:1]=[start,dict(type='system',session_id=sid,subtype='status',compact_result='success'),
               dict(type='system',session_id=sid,subtype='compact_boundary',compact_metadata={'trigger':'auto'})]
    last[-1].update(terminal_reason='completed',num_turns=2)
    write(a,first)
    if idle:
        quiet=[first[0],start,*first[-4:-1],dict(first[-1],num_turns=1)]
        for offset in range(int(idle)):
            write(p/f'rounds/author-r{cuts+2+offset}.jsonl',quiet)
    write(b,last)
    return p


@pytest.mark.parametrize('cuts',[1,2])
def test_completed_disconnect_then_automatic_summary(tmp_path,monkeypatch,cuts):
    import runpy
    p=last_compaction(tmp_path,monkeypatch,cuts)
    table=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
    before={f:digest(f) for f in p.rglob('*') if f.is_file()}
    rows=[evidence.stage(p,'author',i) for i in range(1,cuts+3)]
    for k in range(cuts+1):
        info=table['resumed_author'](p,k+1)
        assert info['approves'] is False and info['records']==rows[k:]
    assert len(evidence.history(p))==64
    assert before=={f:digest(f) for f in p.rglob('*') if f.is_file()}


@pytest.mark.parametrize('bad',['too-many','wrong-cause','not-done','no-boundary','unsure','same-id',
                                'no-tools','lost-source','unbound','wrong-order','different-session'])
def test_local_disconnect_chain_never_allows_ambiguous_summary(tmp_path,monkeypatch,bad):
    p=last_compaction(tmp_path,monkeypatch,3 if bad=='too-many' else 2)
    a,b=[p/f'rounds/author-r{i}.jsonl' for i in (3,4)]
    x,y=[list(map(json.loads,f.read_bytes().splitlines()))for f in (a,b)]
    if bad=='wrong-cause':x[-3]['compact_error']='some other error'
    elif bad=='not-done':y[-1]['terminal_reason']='blocking_limit'
    elif bad=='no-boundary':y.pop(3)
    elif bad=='unsure':x[2]['tool_use_result']['interrupted']=True
    elif bad=='same-id':
        y[4]['message']['content'][0]['id']='author-r1-call'
        y[5]['message']['content'][0]['tool_use_id']='author-r1-call'
    elif bad=='no-tools':del x[1:3]
    elif bad=='lost-source':(p/'in/with-inbox-author-r3.source').write_text('different')
    elif bad=='unbound':x[-2]['api_error_status']=400
    elif bad=='wrong-order':y[1:6]=y[4:6]+y[1:4]
    elif bad=='different-session':x[2]['session_id']='another'
    write(a,x)
    write(b,y)
    with pytest.raises(ValueError):evidence.history(p)


@pytest.mark.parametrize('cuts',[1,2])
def test_local_disconnect_and_quiet_compaction_require_complete_history(tmp_path,monkeypatch,cuts):
    import runpy
    p=last_compaction(tmp_path,monkeypatch,cuts,idle=True)
    table=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
    before={f:digest(f) for f in p.rglob('*') if f.is_file()}
    rows=[evidence.stage(p,'author',i) for i in range(1,cuts+4)]
    for k in range(cuts+2):
        history=table['resumed_author'](p,k+1)
        assert not history['approves'] and history['records']==rows[min(k,cuts):]
        if k<cuts:assert [count for count,_ in history['streams']]==[1]*(cuts+1-k)+[0,1]
    assert len(evidence.history(p))==64
    assert before=={f:digest(f) for f in p.rglob('*') if f.is_file()}


@pytest.mark.parametrize('bad',['tool','reused-id','foreign','missing-boundary','missing-success',
                                'no-compaction','silent-work','replayed','bad-binding','retry','different-error'])
def test_unproven_quiet_compaction_is_not_a_continuation(tmp_path,monkeypatch,bad):
    p=last_compaction(tmp_path,monkeypatch,2,idle=True)
    a,b,c=[p/f'rounds/author-r{i}.jsonl' for i in [3,4,5]]
    x,y,z=[list(map(json.loads,f.read_bytes().splitlines()))for f in (a,b,c)]
    if bad=='tool':y[1:1]=json.loads(json.dumps(x[1:3]).replace('author-r3-call','new-call'))
    elif bad=='reused-id':y[1:1]=x[1:3]
    elif bad=='foreign':y[1]['session_id']='another'
    elif bad=='missing-boundary':del z[3]
    elif bad=='missing-success':z.pop()
    elif bad=='no-compaction':del x[1:3]
    elif bad=='silent-work':y[1]['message']=dict(content=[])
    elif bad=='replayed':y[-1]['num_turns']=2
    elif bad=='bad-binding':(p/'in/with-inbox-author-r4.source').write_text('other')
    elif bad=='retry':y[-1]['api_error_status']=429
    elif bad=='different-error':y[-3]['compact_error']='some other error'
    write(a,x)
    write(b,y)
    write(c,z)
    with pytest.raises(ValueError):evidence.history(p)


@pytest.mark.parametrize('cuts,quiet',[(0,2),(1,3),(2,2),(2,8)])
def test_consecutive_quiet_author_records_require_one_proven_return(tmp_path,monkeypatch,cuts,quiet):
    import runpy
    p=last_compaction(tmp_path,monkeypatch,cuts,idle=quiet)
    table=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
    before={f:digest(f) for f in p.rglob('*') if f.is_file()}
    rows=[evidence.stage(p,'author',i) for i in range(1,cuts+quiet+3)]
    for k in range(cuts+quiet+1):
        info=table['resumed_author'](p,k+1)
        assert info['approves'] is False
        assert info['records']==rows[min(k,cuts):]
        if k<cuts:
            assert [n for n,_ in info['streams']]==[1]*(cuts+1-k)+[0]*quiet+[1]
        else:
            assert info['kind']=='summary_disconnect'
        with pytest.raises(ValueError):
            evidence.stage(p,'author',k+1,'i2')
    assert evidence.history(p)==package.digest(rows+[evidence.stage(p,'reviewer',1)])
    assert before=={f:digest(f) for f in p.rglob('*') if f.is_file()}


@pytest.mark.parametrize('cuts',[0,2])
@pytest.mark.parametrize('bad',['reuse','other-session','unexpected-event','bad-receipt','missing-record',
                                'order','changed-source','wrong-cause','http','no-return','too-long','nonempty',
                                'replayed','unmatched-summary','boundary-before-success','unbound'])
def test_invalid_consecutive_quiet_author_records_are_never_consumed(tmp_path,monkeypatch,cuts,bad):
    quiet=9 if bad=='too-long' else 3
    p=last_compaction(tmp_path,monkeypatch,cuts,idle=quiet)
    a,b,c=[p/f'rounds/author-r{i}.jsonl' for i in [cuts+1,cuts+3,cuts+quiet+2]]
    x,y,z=[list(map(json.loads,f.read_bytes().splitlines())) for f in (a,b,c)]
    if bad=='reuse':y[1:1]=x[1:3]
    elif bad=='other-session':y[1]['session_id']='another'
    elif bad=='unexpected-event':y[1]['message']=dict(content=[])
    elif bad=='bad-receipt':x[2]['tool_use_result']['interrupted']=True
    elif bad=='missing-record':b.with_suffix('.meta').unlink()
    elif bad=='order':
        f=b.with_suffix('.meta')
        f.write_text(f.read_text().replace('start=2026-03-16','start=2026-03-15'))
    elif bad=='changed-source':(p/f'in/with-inbox-author-r{cuts+3}.source').write_text('drift')
    elif bad=='wrong-cause':y[-3]['compact_error']='some other error'
    elif bad=='http':y[-1]['api_error_status']=429
    elif bad=='no-return':z.pop()
    elif bad=='nonempty':y[1:1]=json.loads(json.dumps(x[1:3]).replace('call','different'))
    elif bad=='replayed':y[-1]['num_turns']=2
    elif bad=='unmatched-summary':z.pop(3)
    elif bad=='boundary-before-success':z[2],z[3]=z[3],z[2]
    elif bad=='unbound':
        f=p/f'in/with-inbox-author-r{cuts+3}.binding.json'
        f.write_text(json.dumps(dict(json.loads(f.read_text()),round=1)))
    write(a,x)
    write(b,y)
    write(c,z)
    with pytest.raises(ValueError):
        evidence.history(p)


def _continued_author_example(tmp_path, monkeypatch, *, denial=True, recovered=True):
    """A completed author stream with one refused tool and successful later summaries."""
    p=author_summary_lost(tmp_path,monkeypatch)
    f=p/'rounds/author-r2.jsonl'
    rows=list(map(json.loads,f.read_bytes().splitlines()))
    sid='author-session'
    if denial:
        ident='author-config-refusal'
        args=dict(command='printf example',description='example')
        message='Shell action was not allowed by the local safety check.'
        request=dict(type='assistant',session_id=sid,message=dict(role='assistant',content=[
            dict(type='tool_use',id=ident,name='Bash',input=args)]))
        denied=dict(type='system',subtype='permission_denied',session_id=sid,tool_name='Bash',
                    tool_use_id=ident,decision_reason_type='safetyCheck',
                    decision_reason='Local check declined the action',message=message)
        answer=dict(type='user',session_id=sid,parent_tool_use_id=None,
                    message=dict(role='user',content=[dict(type='tool_result',tool_use_id=ident,
                                 is_error=True,content=message)]),tool_use_result='Error: '+message,
                    tool_result_meta=[dict(id=ident,non_execution_kind='user-rejected',
                                          permission_decision=dict(decision='reject',source='config'))])
        rows[-1:-1]=[request,denied,answer]
        rows[-1]['permission_denials']=[dict(tool_name='Bash',tool_use_id=ident,tool_input=args)]
    if recovered:
        notice='API Error: Connection lost mid-response. The response above may be incomplete.'
        failed=dict(type='system',subtype='status',status=None,session_id=sid,
                    compact_result='failed',compact_error=notice)
        rows[-1:-1]=[rows[1],failed,rows[1],failed,*rows[1:4]]
    write(f,rows)
    return p,f


@pytest.mark.parametrize('denial,recovered',[(True,False),(False,True),(True,True)])
def test_resolved_author_summary_is_read_only(tmp_path,monkeypatch,denial,recovered):
    import runpy
    p,_=_continued_author_example(tmp_path,monkeypatch,denial=denial,recovered=recovered)
    before={f:digest(f) for f in p.rglob('*') if f.is_file()}
    mod=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
    record=mod['resumed_author'](p,1)
    assert record['kind']=='summary_disconnect' and record['approves'] is False
    assert evidence.history(p)==package.digest(record['records']+[evidence.stage(p,'reviewer',1)])
    with pytest.raises(ValueError):evidence.stage(p,'author',1,'i2')
    assert before=={f:digest(f) for f in p.rglob('*') if f.is_file()}


@pytest.mark.parametrize('bad',[
    'no-success','late-failure','first-failure','wrong-failure','http-failure','wrong-trigger',
    'foreign-session','missing-start','pending','missing-event','missing-id','wrong-tool',
    'not-safety','missing-reason','mismatched-message','not-error','non-text','result','result-object',
    'missing-meta','multiple-meta','wrong-block','wrong-kind','accepted','wrong-source','mixed',
    'missing-terminal','wrong-input','wrong-terminal-id','extra-denial','background','empty-shell',
    'user-tool','duplicate-id','ambiguous-last','denial-only',
])
def test_unresolved_author_history_is_still_held(tmp_path,monkeypatch,bad):
    import runpy
    p,f=_continued_author_example(tmp_path,monkeypatch)
    rows=list(map(json.loads,f.read_bytes().splitlines()))
    command,notice,reply=rows[6:9]
    req=command['message']['content'][0];block=reply['message']['content'][0]
    meta=reply['tool_result_meta'][0];end=rows[-1];receipt=end['permission_denials'][0]
    if bad=='no-success':del rows[-4:-1]
    elif bad=='late-failure':rows[-1:-1]=rows[9:11]
    elif bad=='first-failure':rows[1:1]=rows[9:11]
    elif bad=='wrong-failure':rows[10]['compact_error']='some other error'
    elif bad=='http-failure':rows[10]['api_error_status']=429
    elif bad=='wrong-trigger':rows[-2]['compact_metadata']['trigger']='manual'
    elif bad=='foreign-session':rows[12]['session_id']='another'
    elif bad=='missing-start':rows.pop(9)
    elif bad=='pending':rows.insert(7,rows.pop(9));rows.insert(8,rows.pop(10))
    elif bad=='missing-event':rows.pop(7)
    elif bad=='missing-id':del notice['tool_use_id']
    elif bad=='wrong-tool':notice['tool_name']='Write'
    elif bad=='not-safety':notice['decision_reason_type']='unknown'
    elif bad=='missing-reason':del notice['decision_reason']
    elif bad=='mismatched-message':notice['message']+=' extra'
    elif bad=='not-error':block.pop('is_error');reply['tool_use_result']=dict(interrupted=False)
    elif bad=='non-text':block['content']=[]
    elif bad=='result':reply['tool_use_result']='interrupted'
    elif bad=='result-object':reply['tool_use_result']=dict(interrupted=True)
    elif bad=='missing-meta':del reply['tool_result_meta']
    elif bad=='multiple-meta':reply['tool_result_meta'].append(meta)
    elif bad=='wrong-block':meta['id']='other'
    elif bad=='wrong-kind':meta['non_execution_kind']='unknown'
    elif bad=='accepted':meta['permission_decision']['decision']='accept'
    elif bad=='wrong-source':meta['permission_decision']['source']='unknown'
    elif bad=='mixed':meta['ran']=True
    elif bad=='missing-terminal':del end['permission_denials']
    elif bad=='wrong-input':receipt['tool_input']['description']='another'
    elif bad=='wrong-terminal-id':receipt['tool_use_id']='other'
    elif bad=='extra-denial':end['permission_denials'].append(receipt)
    elif bad=='background':
        req['input']['run_in_background']=True;receipt['tool_input']=req['input']
    elif bad=='empty-shell':
        req['input']['command']='';receipt['tool_input']=req['input']
    elif bad=='user-tool':command['type']='user'
    elif bad=='duplicate-id':req['id']=rows[4]['message']['content'][0]['id']
    elif bad=='ambiguous-last':end['is_error']=True
    elif bad=='denial-only':del rows[6:9]
    else:raise AssertionError(bad)
    write(f,rows)
    mod=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
    with pytest.raises(ValueError):mod['resumed_author'](p,1)


def exhausted_gateway_pair(tmp_path,monkeypatch,role='author',part='i2',cuts=1):
    p=disconnected_role(tmp_path,monkeypatch,role,part,cuts=cuts)
    f=p/f'rounds/{role}-r1.jsonl'
    rows=list(map(json.loads,f.read_text().splitlines()))
    end=rows[-1]
    msg=rows[-2]
    text=('API Error: 502 TokenPlan transport unavailable. This is a server-side issue, '
          'usually temporary — try again in a moment. If it persists, check your inference gateway '
          '(127.0.0.1:9).')
    for item in (msg,end):
        item.pop('api_error')
        item.update(api_error_type='api_error',api_error_status=502)
    msg['message']['content'][0]['text']=text
    end['result']=text
    rows[-2:-2]=[dict(type='system',subtype='api_retry',session_id=role+'-session',
                      error='server_error',error_status=502,attempt=i,max_retries=10) for i in range(1,11)]
    write(f,rows)
    return p


@pytest.mark.parametrize('role,part',[('author','i2'),('author','d1'),('reviewer','d1'),('reviewer','i2')])
def test_exhausted_gateway_is_archival_only(tmp_path,monkeypatch,role,part):
    import runpy
    p=exhausted_gateway_pair(tmp_path,monkeypatch,role,part)
    paths=lambda:{f:digest(f) for f in p.rglob('*') if f.is_file()}
    before=paths()
    m=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
    note=m['resumed_author' if role=='author' else 'retired_review'](p,1)
    assert note['kind']=='closed_gateway' and note['approves'] is False
    assert [r['rc'] for r in note['records']]==[1,0] and note['stage']==part
    assert [r[0] for r in note['streams']]==[1,1]
    assert evidence.history(p)
    check=runpy.run_path(str(ROOT/'core/tools/transport_check.py'))
    src=p/f'rounds/{role}-r1.jsonl'
    assert not check['eligible'](src,role+'-session')
    assert check['inspect_stream'](src,role+'-session',solver=True)['http'] is None
    with pytest.raises(ValueError):
        evidence.stage(p,role,1,part)
    assert before==paths()


@pytest.mark.parametrize('bad',[
    'status','error','text','request','provider','debit','short','reordered','wrong-code','wrong-type',
    'foreign','partial','pending','same-id','stopped','async','wrong-file','changed','candidate','session',
    'overlap','second-terminal','missing-success','false-terminal','bad-end','wrong-role','retry',
    'success-after-success','wrong-model','extra-error','tool-free','failed-followup','foreign-binding',
])
def test_gateway_evidence_fails_closed(tmp_path,monkeypatch,bad):
    p=exhausted_gateway_pair(tmp_path,monkeypatch)
    first,second=[p/f'rounds/author-r{n}.jsonl' for n in (1,2)]
    a,b=[list(map(json.loads,f.read_text().splitlines())) for f in (first,second)]
    end=a[-1];msg=a[-2];cmd=a[1]['message']['content'][0]
    if bad=='status':end['api_error_status']=503
    if bad=='error':msg['error']='unknown'
    if bad=='text':end['result']='API Error: 502'
    if bad=='request':msg['request_id']='unknown'
    if bad=='provider':msg['message']['content'][0]['text']='a different failure'
    if bad=='debit':msg['message']['usage']['output_tokens']=1
    if bad=='short':del a[4]
    if bad=='reordered':a[5],a[6]=a[6],a[5]
    if bad=='wrong-code':a[-3]['error_status']=429
    if bad=='wrong-type':a[3]['attempt']=True
    if bad=='foreign':a[5]['session_id']='another'
    if bad=='partial':a.pop()
    if bad=='pending':del a[2]
    if bad=='same-id':
        b[1]['message']['content'][0]['id']=cmd['id']
        b[2]['message']['content'][0]['tool_use_id']=cmd['id']
    if bad=='stopped':a[2]['tool_use_result']['interrupted']=True
    if bad=='async':cmd['input']['run_in_background']=True
    if bad=='wrong-file':(p/'in/with-inbox-author-r1.source').write_text('drift')
    if bad=='changed':(p/'in/with-inbox-author-r2.txt').write_text('drift')
    if bad in ('candidate','foreign-binding'):
        link=p/'in/with-inbox-author-r2.binding.json'
        data=json.loads(link.read_text())
        if bad=='candidate':
            data['original']='d1.txt'
            (p/'in/d1.txt').write_text('approved inputs')
        else:data['role']='reviewer'
        link.write_text(json.dumps(data))
    if bad=='session':(p/'session.reviewer').write_bytes((p/'session.author').read_bytes())
    if bad=='overlap':
        f=second.with_suffix('.meta')
        f.write_text(f.read_text().replace('12:02:00','12:01:01'))
    if bad=='second-terminal':a.append(end)
    if bad=='missing-success':b.pop()
    if bad=='false-terminal':b[-1]['is_error']=True
    if bad=='bad-end':b[-1]['stop_reason']='tool_use'
    if bad=='wrong-role':msg['message']['role']='user'
    if bad=='retry':cmd['input']['command']='author_trial --retry'
    if bad=='success-after-success':end['is_error']=False
    if bad=='wrong-model':msg['message']['model']='assistant'
    if bad=='extra-error':a.insert(3,msg)
    if bad=='tool-free':del b[1:3]
    if bad=='failed-followup':b[2]['tool_use_result']['backgroundTaskId']='active'
    write(first,a);write(second,b)
    with pytest.raises((ValueError,FileNotFoundError)):evidence.history(p)


@pytest.mark.parametrize('bad',['','result','source','id','action','background','not-error','metadata','duplicate'])
def test_closed_role_command_declined_before_dispatch(tmp_path,monkeypatch,bad):
    p=disconnected_role(tmp_path,monkeypatch)
    f=p/'rounds/author-r1.jsonl'
    a=list(map(json.loads,f.read_text().splitlines()))
    cmd=a[1]['message']['content'][0]
    cmd['input']=dict(command='placeholder')
    reply=a[2]['message']['content'][0]
    reply.update(is_error=True,content='Dangerous rm operation detected: [redacted]')
    meta=dict(id=cmd['id'],non_execution_kind='user-rejected',
              permission_decision=dict(decision='reject',source='config'))
    a[2].update(tool_result_meta=[meta],tool_use_result='Error: '+reply['content'])
    if bad=='result':a[2]['tool_use_result']='another error'
    if bad=='source':meta['permission_decision']['source']='rule'
    if bad=='id':meta['id']='other'
    if bad=='action':meta['permission_decision']['decision']='accept'
    if bad=='background':cmd['input']['run_in_background']=True
    if bad=='not-error':reply['is_error']=False
    if bad=='metadata':del a[2]['tool_result_meta']
    if bad=='duplicate':a[2]['tool_result_meta'].append(meta)
    write(f,a)
    if bad:
        with pytest.raises(ValueError):evidence.history(p)
    else:
        assert evidence.history(p)


@pytest.mark.parametrize('stamp,valid',[('12:01:58',False),('12:02:00',True),('12:02:01',False)])
def test_compaction_event_must_follow_close_without_overlapping_resumption(tmp_path,monkeypatch,stamp,valid):
    p=summary_review(tmp_path,monkeypatch)
    events=p.parents[1]/'EVENTS.log'
    events.write_text(events.read_text().replace('12:01:59',stamp))
    if valid:
        assert evidence.history(p)
    else:
        with pytest.raises(ValueError):evidence.history(p)


@pytest.mark.parametrize('bad',['','untyped','removed','wrong-file','verdict','approval','other','after','drift'])
def test_scratch_file_in_superseded_review_has_no_authority(tmp_path,monkeypatch,bad):
    import os,datetime,runpy
    p=summary_review(tmp_path,monkeypatch)
    f=p/'rounds/reviewer-r1.jsonl'
    a=list(map(json.loads,f.read_text().splitlines()))
    path=p/'review/ws/i2/check.sh'
    if bad=='wrong-file':path=p/'review/ws/i3/check.sh'
    if bad=='verdict':path=p/'review/i2-TRIAL'
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text('review only')
    t=datetime.datetime(2026,3,16,12,1,30).timestamp()
    os.utime(path,(t,t))
    data=dict(file_path=str(path),content='review only')
    request=dict(type='tool_use',name='Write',input=data,id='probe')
    reply=dict(type='tool_result',tool_use_id='probe',content='File created successfully at: '+str(path)+' (review)')
    receipt=dict(filePath=str(path),type='create',content=data['content'],originalFile=None,
                 structuredPatch=[],userModified=False)
    a[1:1]=[dict(type='assistant',message=dict(content=[request])),
            dict(type='user',message=dict(content=[reply]),tool_use_result=receipt)]
    cmd=dict(type='tool_use',name='Bash',id='post',input={})
    result=dict(type='tool_result',tool_use_id='post',content='done')
    summary=dict(type='user',isSynthetic=True,message=dict(content=[dict(type='text',
        text='This session is being continued from a previous conversation that ran out of context.')]))
    a[-1:-1]=[summary,dict(type='assistant',message=dict(content=[cmd])),
              dict(type='user',message=dict(content=[result]),tool_use_result=dict(interrupted=False))]
    if bad=='untyped':del a[2]['tool_use_result']
    if bad=='removed':path.unlink()
    if bad=='approval':(p/'gates/i2-permit.json').touch()
    if bad=='other':summary['isSynthetic']=False
    if bad=='after':cmd['name']='Write'
    if bad=='drift':path.write_text('changed')
    write(f,a)
    if bad:
        with pytest.raises((ValueError,FileNotFoundError)):evidence.history(p)
    else:
        verify=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))['rejected_summary']
        assert verify(p,1)['approves'] is False
        assert evidence.history(p)


@pytest.mark.parametrize('bad',['','not-resumed','not-synthetic','mixed','charged','different'])
def test_stream_cut_with_closed_tools_preceding_an_exhausted_gateway(tmp_path,monkeypatch,bad):
    p=exhausted_gateway_pair(tmp_path,monkeypatch)
    f=p/'rounds/author-r1.jsonl'
    rows=list(map(json.loads,f.read_text().splitlines()))
    text='API Error: Connection lost mid-response. The response above may be incomplete.'
    usage=dict(input_tokens=0,output_tokens=0,cache_creation_input_tokens=0,cache_read_input_tokens=0)
    cut=dict(type='assistant',error='server_error',is_api_error_message=True,
             api_error='connection_failed',parent_tool_use_id=None,session_id='author-session',
             api_error_params=dict(stream_cut_line=text),
             message=dict(role='assistant',model='<synthetic>',usage=usage,stop_reason='tool_use',
                          content=[dict(type='text',text=text)]))
    rows.insert(3 if bad=='not-resumed' else 2,cut)
    if bad=='not-synthetic':cut['message']['model']='actual'
    if bad=='mixed':cut['api_error_status']=502
    if bad=='charged':usage['output_tokens']=1
    if bad=='different':cut['api_error_params']['stream_cut_line']='another'
    write(f,rows)
    if bad:
        with pytest.raises(ValueError):evidence.history(p)
    else:
        assert evidence.history(p)


@pytest.mark.parametrize('bad',['','unwritten','different-report','different-statement','missing-version',
                                'no-snapshot','changed-prompt','no-archive','other-session'])
def test_text_handoff_must_reference_the_frozen_report_and_archive(tmp_path,monkeypatch,bad):
    p=exhausted_gateway_pair(tmp_path,monkeypatch)
    first,second=[p/f'rounds/author-r{n}.jsonl' for n in (1,2)]
    a,b=[list(map(json.loads,f.read_text().splitlines())) for f in (first,second)]
    prompt=p/'in/with-inbox-author-r2.txt'
    prompt.write_bytes((p/'in/with-inbox-author-r1.txt').read_bytes())
    if bad=='changed-prompt':prompt.write_text('a changed request')
    link=prompt.with_suffix('.binding.json')
    link.write_text(json.dumps(dict(json.loads(link.read_text()),prompt_sha256=digest(prompt))))
    snap=p/'snap/i2'
    snap.mkdir(parents=True)
    archive=p/'p19-source/v1/payload/task.tar'
    archive.parent.mkdir(parents=True)
    archive.write_text('frozen')
    (snap/'VERSION').write_text('v1')
    report='Recorded work '+digest(archive)
    out=p/'work/out/i2-report.md'
    (snap/out.name).write_text(report)
    request=a[1]['message']['content'][0]
    request.update(name='Write',input=dict(file_path=str(out),content=report))
    reply=a[2]['message']['content'][0]
    reply['content']='File created successfully at: '+str(out)+' (report)'
    a[2]['tool_use_result']=dict(type='create',content=report,filePath=str(out),originalFile=None,
                                structuredPatch=[],userModified=False)
    text='**IMPLEMENT REPORT** '+digest(archive)
    if bad=='no-archive':text='**IMPLEMENT REPORT** done'
    b[-1].update(num_turns=1,result=text)
    b[1:3]=[dict(type='assistant',session_id='author-session',
                 message=dict(content=[dict(type='text',text=text)]))]
    if bad=='unwritten':del a[2]['tool_use_result']
    if bad=='different-report':(snap/out.name).write_text('wrong')
    if bad=='different-statement':b[-1]['result']=text+' altered'
    if bad=='missing-version':(snap/'VERSION').unlink()
    if bad=='no-snapshot':(snap/out.name).unlink()
    if bad=='other-session':b[1]['session_id']='another'
    write(first,a);write(second,b)
    if bad:
        with pytest.raises((ValueError,FileNotFoundError)):evidence.history(p)
    else:
        assert evidence.history(p)
    assert not out.exists()


def test_candidate_gateway_and_local_cut_are_evidence_only(tmp_path,monkeypatch):
    import runpy
    p=exhausted_gateway_pair(tmp_path,monkeypatch,part='d2',cuts=2)
    snap=lambda:{f:digest(f) for f in p.rglob('*') if f.is_file()}
    before=snap()
    m=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
    record=m['resumed_author'](p,1)
    assert record['kind']=='closed_gateway' and record['approves'] is False
    assert record['records']==[evidence.stage(p,'author',i) for i in [1,2,3]]
    assert record['stage']=='d2' and [r[0] for r in record['streams']]==[1,1,1]
    assert len(evidence.history(p))==64
    for n in (1,2):
        with pytest.raises(ValueError):evidence.stage(p,'author',n,'d2')
    assert before==snap()


@pytest.mark.parametrize('bad',['third','review','implementation','partial','pending','foreign','overlap',
                                'id','changed','input','async','interrupted','wrong-rc','retry','no-final',
                                'early','final-tools','first-tools','marker','no-source','unknown'])
def test_mixed_candidate_history_needs_every_receipt(tmp_path,monkeypatch,bad):
    role='reviewer' if bad=='review' else 'author'
    p=exhausted_gateway_pair(tmp_path,monkeypatch,role=role,part='i1' if bad=='implementation' else 'd2',
                             cuts=3 if bad=='third' else 2)
    root=p/'rounds'
    first,mid,last=[root/f'{role}-r{n}.jsonl' for n in (1,2,3)]
    meta=mid.with_suffix('.meta')
    link=p/'in'/f'with-inbox-{role}-r2.binding.json'
    a,b,c=[list(map(json.loads,f.read_bytes().splitlines())) for f in (first,mid,last)]
    if bad=='pending':del b[2]
    if bad=='partial':b.pop()
    if bad=='foreign':b[-1]['session_id']='another'
    if bad=='overlap':meta.write_text(meta.read_text().replace('12:02:00','12:01:01'))
    if bad=='id':
        c[1]['message']['content'][0]['id']=a[1]['message']['content'][0]['id']
        c[2]['message']['content'][0]['tool_use_id']=a[1]['message']['content'][0]['id']
    if bad=='async':b[1]['message']['content'][0]['input']['run_in_background']=True
    if bad=='interrupted':b[2]['tool_use_result']['interrupted']=True
    if bad=='wrong-rc':meta.write_text(meta.read_text().replace(' rc=1 ',' rc=0 '))
    if bad=='marker':(root/'transport.log').write_text('TRANSPORT group=author-r2 retry=1\n')
    if bad=='input':
        (p/'in/d3.txt').write_bytes((p/'in/d2.txt').read_bytes())
        link.write_text(json.dumps(dict(json.loads(link.read_bytes()),original='d3.txt')))
    if bad=='changed':(p/'in/with-inbox-author-r3.source').write_text('other')
    if bad=='no-source':(p/'in/with-inbox-author-r2.source').unlink()
    if bad=='retry':del a[4]
    if bad=='early':c[-1]['stop_reason']='max_tokens'
    if bad=='first-tools':del a[1:3]
    if bad=='final-tools':del c[1:3]
    if bad=='unknown':b[-1]['api_error']='other'
    for f,rows in zip((first,mid,last),(a,b,c)):write(f,rows)
    if bad=='no-final':
        for f in root.glob('author-r3.*'):f.unlink()
    with pytest.raises(ValueError):evidence.history(p)


def held_audit(tmp_path,monkeypatch,final,*,quiet=0,rendered=False):
    import datetime
    import os
    label='i2' if final else 'i1'
    if final:p=exhausted_gateway_pair(tmp_path,monkeypatch,'reviewer',label,cuts=2+quiet)
    else:p=disconnected_role(tmp_path,monkeypatch,'reviewer',label,cuts=1+quiet)
    count=(3 if final else 2)+quiet
    when=datetime.datetime.fromisoformat('2026-03-16 12:00:15').timestamp()

    def put(rel,text,minute=0):
        dest=p/rel
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_text(text if isinstance(text,str) else json.dumps(text))
        t=when+60*minute
        os.utime(dest,(t,t))
        return dest

    def created(key,dest,text):
        request=dict(type='tool_use',name='Write',id=key,input=dict(file_path=str(dest),content=text))
        answer=dict(type='tool_result',tool_use_id=key,content=f'File created successfully at: {dest} (ok)')
        receipt=dict(filePath=str(dest),type='create',originalFile=None,content=text,
                     structuredPatch=[],userModified=False)
        return [dict(type='assistant',message=dict(role='assistant',model='deepseek-v4.1-flash-1214-official',
                                                  content=[request])),
                dict(type='user',message=dict(content=[answer]),tool_use_result=receipt)]

    root='p19-source/v1/'
    archive=digest(put(root+'payload/task.tar','immutable'))
    build=put(root+'build/build.json',{})
    put(root+'sealed.json',dict(task=p.name,archive=archive,receipt=digest(build)))
    trial='public-trials/'+archive+'/'
    gate=dict(status='PASS',version='v1',binding=dict(archive_sha256=archive),phase='initial')
    sig='PUBLIC_TRIAL '+archive
    failure='trace-continuity reviewer-r1 unresolved-review-interruption'
    for k in ('i1','i2'):
        put(f'snap/{k}/VERSION','v1')
        record=dict(gate,report=digest(put(f'snap/{k}/{k}-report.md','report')))
        minute=0 if final or k=='i1' else count+2
        if final and k=='i2':
            result=dict(archive_sha256=archive,task=p.name,valid=True,version='v1',trial='trial',replay='replay',
                        controls_sha256=digest(put(trial+'controls.json','controls')),verify_sha256='a'*64,tests=1)
            put(trial+'finished.json',dict(feedback_sha256=digest(put(trial+'feedback.json',result))))
            put('snap/i2/i2-alignment.md','PUBLIC_AUTHOR_ALIGNED '+archive+' '+'a'*64)
            record.update(phase='final',feedback=result)
        g=put(f'gates/{k}-workspace.json',record,minute)
        a=put(f'gates/{k}-audit.json',dict(gate=digest(g),reviewer_prior=count if minute else 0),minute)
        if k=='i1' and final:
            permit=dict(task=p.name,version='v1',round=1,archive_sha256=archive,gate_sha256=digest(g),
                        audit_sha256=digest(a),intake_sha256=digest(put('intake.json',{})),
                        session=digest(p/'session.reviewer'),review_sha256=digest(put('review/i1-findings.md',sig)),
                        marker_sha256=digest(put('review/i1-TRIAL','TRIAL')))
            put('author-trials/'+archive+'.permit.json',permit)
            put('gates/i1-permit.json',dict(permit=permit))
            put(trial+'started.json',dict(permit=permit))
    if final:
        sig='PUBLIC_REVIEWER_ALIGNED '+archive+' '+'a'*64
        text='BLOCKED '+p.name+' '+archive
        if rendered:text='BLOCKED\nreviewer='+p.name+'-07-migration-i2\nreason=operator hold\n'
        marker=put('review/i2-BLOCKED',text,count)
    else:
        put('review/i1-TRIAL','i1-TRIAL',count)
        put('gates/i1-rejected.txt','TRIAL rejected\nValueError station history check FAIL '+failure+'\n',count+1)
        put('review/i2-findings.md',sig,count+3)
        put('review/i2-request.md','operator hold',count+3)
        put('review/i2-BLOCKED','i2-BLOCKED\n'+failure,count+3)
    doc=put(f'review/{label}-findings.md',sig,count)
    ask=put(f'review/{label}-request.md','operator hold',count)
    probe=put('review/ws/i2_check.py' if final else 'review/ws/i1/probes/sample.py','finished',1)
    events=created('probe',probe,'draft')
    patch=dict(file_path=str(probe),old_string='draft',new_string='finished',replace_all=False)
    receipt=dict(filePath=str(probe),oldString='draft',newString='finished',originalFile='draft',
                 replaceAll=False,structuredPatch=[{}],userModified=False)
    changed=dict(type='tool_result',tool_use_id='fix',content=f'The file {probe} has been updated successfully.')
    events+=[dict(type='assistant',message=dict(content=[dict(type='tool_use',id='fix',name='Edit',input=patch)])),
             dict(type='user',message=dict(content=[changed]),tool_use_result=receipt)]
    notice='API Error: Connection lost mid-response. The response above may be incomplete.'
    why='Prompt is too long · automatic compaction failed: '+notice
    start=dict(type='system',subtype='status',status='compacting')
    success=[start,dict(type='system',subtype='status',compact_result='success'),
             dict(type='system',subtype='compact_boundary',compact_metadata=dict(trigger='auto'))]
    failed=[start,dict(type='system',subtype='status',compact_result='failed',compact_error=notice)]
    for n in range(1,count+1):
        stream=p/f'rounds/reviewer-r{n}.jsonl'
        rows=list(map(json.loads,stream.read_bytes().splitlines()))
        if n==1:rows[3:3]=events
        if count-1-quiet<=n<count:
            if n>count-1-quiet:
                del rows[1:3]
                rows[-1]['num_turns']=1
            for e in rows[-2:]:e.pop('api_error')
            rows[-2]['error']='invalid_request'
            rows[-2]['message']['content'][0]['text']=why
            rows[-1].update(result=why,terminal_reason='blocking_limit')
            rows[-2:-2]=failed
        if n==count:
            rows[1:1]=success+(failed+success if final else [])
            rows[-1:-1]=[dict(type='system',subtype='api_retry',attempt=1,max_retries=10,retry_delay_ms=512,
                              error='unknown' if final else 'rate_limit',error_status=None if final else 429),
                         dict(type='system',subtype='thinking_tokens')]
            if rendered:
                helper=put('review/ws/i2-probe/make_i2_findings.py','local renderer',count)
                rows[-1:-1]=created('render',helper,helper.read_text())+created('ask',ask,ask.read_text())
                cmd='"/env/bin/python" -IB "/tools/p19_author.py" check-review v1; echo "RC=$?"'
                tool=dict(type='tool_use',name='Bash',id='check',input=dict(command=cmd))
                target=dict(draft=doc.name,sha256=digest(doc),tests=1,coverage='complete',approval=False)
                output='gate\n'+json.dumps(target,indent=2)+'\nRC=0'
                reply=dict(type='tool_result',tool_use_id='check',content=output)
                result=dict(interrupted=False,stdout=output,stderr='')
                rows[-1:-1]=[dict(type='assistant',message=dict(content=[tool])),
                             dict(type='user',message=dict(content=[reply]),tool_use_result=result)]
                rows[-1:-1]=created('blocked',marker,marker.read_text())
            else:rows[-1:-1]=created('find',doc,sig)+created('ask',ask,'operator hold')
        for row in rows:row['session_id']='reviewer-session'
        write(stream,rows)
    return p


@pytest.mark.parametrize('final',[False,True])
def test_held_review_cannot_issue_or_restore_a_permit(tmp_path,monkeypatch,final):
    import runpy
    p=held_audit(tmp_path,monkeypatch,final)
    verify=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))['retired_review']
    before={f:digest(f) for f in p.rglob('*') if f.is_file()}
    rows=[evidence.stage(p,'reviewer',i)for i in range(1,4 if final else 3)]
    for k in range(1,len(rows)):
        proof=verify(p,k)
        assert proof['approves'] is False
        assert proof['verdict']==('BLOCKED' if final else 'REJECTED_TRIAL')
        assert proof['segments']==rows and proof['streams'][0][1]==rows[k-1]['stream']
        with pytest.raises(ValueError):evidence.stage(p,'reviewer',k,proof['stage'])
    assert len(evidence.history(p))==64
    assert before=={f:digest(f) for f in p.rglob('*') if f.is_file()}


@pytest.mark.parametrize('final',[False,True])
@pytest.mark.parametrize('bad',[
    'live','conflict','hold','wrong-marker','permit','previous','input','probe','contents','receipt','path',
    'links','edit','after','background','pending','reuse','summary','retry','timing','approval','seal','state',
])
def test_held_audit_stays_unresolved_on_disagreement(tmp_path,monkeypatch,final,bad):
    import runpy
    p=held_audit(tmp_path,monkeypatch,final)
    label='i2' if final else 'i1'
    last=3 if final else 2
    first=p/'rounds/reviewer-r1.jsonl'
    done=p/f'rounds/reviewer-r{last}.jsonl'
    a=list(map(json.loads,first.read_bytes().splitlines()))
    b=list(map(json.loads,done.read_bytes().splitlines()))
    probe=Path(a[3]['message']['content'][0]['input']['file_path'])
    ask=p/f'review/{label}-request.md'
    if bad=='live':(p/'PUBLISH-HOLD').unlink()
    if bad=='conflict':(p/'review/i2-READY').touch()
    if bad=='hold':(p/'review/i2-BLOCKED').unlink()
    if bad=='wrong-marker':(p/'review/i2-BLOCKED').write_text('READY')
    if bad=='permit':(p/'gates/i2-permit.json').touch()
    if bad=='previous':
        if final:next((p/'author-trials').glob('*.permit.json')).write_text('{}')
        else:(p/'gates/i1-rejected.txt').write_text('READY rejected')
    if bad=='input':(p/f'in/audit-{label}.txt').write_text('switched')
    if bad=='probe':probe.write_text('replacement')
    if bad=='contents':ask.write_text('other')
    if bad=='receipt':a[4]['tool_use_result']['content']='substituted'
    if bad=='path':a[3]['message']['content'][0]['input']['file_path']=str(p/'STATE')
    if bad=='links':(p/'second').hardlink_to(probe)
    if bad=='edit':a[6]['tool_use_result']['originalFile']='changed'
    if bad=='after':a[5]['message']['content'][0]['input']['replace_all']=True
    if bad=='background':a[1]['message']['content'][0]['input']['run_in_background']=True
    if bad=='pending':a.pop(6)
    if bad=='reuse':b[-3]['message']['content'][0]['id']='probe'
    if bad=='summary':b[2]['compact_result']='failed'
    if bad=='retry':next(r for r in b if r.get('subtype')=='api_retry')['error_status']=503
    if bad=='timing':
        meta=done.with_suffix('.meta')
        meta.write_text(meta.read_text().replace(f'start=2026-03-16 12:0{last}','start=2026-03-16 12:00'))
    if bad=='approval':(p/'gates/i1-permit.json').write_text('{}')
    if bad=='seal':(p/'p19-source/v1/payload/task.tar').write_text('changed')
    if bad=='state':(p/'PUBLISHED').touch()
    write(first,a);write(done,b)
    verify=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))['retired_review']
    with pytest.raises((ValueError,KeyError,FileNotFoundError)):verify(p,1)


def test_separate_later_hold_does_not_change_gateway_pair(tmp_path,monkeypatch):
    import runpy
    p=exhausted_gateway_pair(tmp_path,monkeypatch,'reviewer','i1')
    verify=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))['retired_review']
    before=verify(p,1)
    (p/'review').mkdir()
    (p/'review/i1-TRIAL').write_text('TRIAL')
    (p/'review/i2-BLOCKED').write_text('BLOCKED')
    assert before==verify(p,1)
    assert before['kind']=='closed_gateway' and before['approves'] is False


@pytest.mark.parametrize('final,quiet,rendered',[(True,1,True),(True,0,True),(True,3,False),(False,2,False)])
def test_held_chain_binds_every_summary_only_segment(tmp_path,monkeypatch,final,quiet,rendered):
    import runpy
    p=held_audit(tmp_path,monkeypatch,final,quiet=quiet,rendered=rendered)
    verify=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))['retired_review']
    count=(3 if final else 2)+quiet
    segments=[evidence.stage(p,'reviewer',i) for i in range(1,count+1)]
    for k in range(1,count):
        proof=verify(p,k)
        assert not proof['approves'] and proof['segments']==segments
        assert proof['streams'][0][1]==segments[k-1]['stream']
        if k>=count-quiet:assert proof['streams'][0][0]==0
    assert len(evidence.history(p))==64


@pytest.mark.parametrize('bad',[
    'unmatched','different','changed','permitted','terminal','link','marker','count','role','stderr',
    'before-marker','extra-quiet-action','quiet-retry','quiet-error','quiet-session','excess','pending',
])
def test_held_check_never_restores_a_decision(tmp_path,monkeypatch,bad):
    import runpy
    p=held_audit(tmp_path,monkeypatch,True,quiet=9 if bad=='excess' else 1,rendered=True)
    idle=p/'rounds/reviewer-r3.jsonl'
    done=p/'rounds/reviewer-r4.jsonl'
    a=list(map(json.loads,idle.read_bytes().splitlines()))
    b=list(map(json.loads,done.read_bytes().splitlines()))
    if bad!='excess':
        reply=b[-4];answer=reply['message']['content'][0];receipt=reply['tool_use_result']
        request=b[-5]['message']['content'][0]
        if bad=='unmatched':request['input']['command']+=' extra'
        if bad=='different':receipt['stdout']+='edit'
        if bad=='changed':(p/'review/i2-findings.md').write_text('altered')
        if bad=='marker':(p/'review/i2-BLOCKED').write_text('READY')
        if bad=='permitted':receipt['stdout']=answer['content']=answer['content'].replace('false','true')
        if bad=='terminal':b[-1]['terminal_reason']='unknown'
        if bad=='link':(p/'anon').hardlink_to(p/'review/ws/i2-probe/make_i2_findings.py')
        if bad=='count':receipt['stdout']=answer['content']=answer['content'].replace('"tests": 1','"tests": 2')
        if bad=='role':request['input']['command']=request['input']['command'].replace('check-review','run')
        if bad=='stderr':receipt['stderr']='warning'
        if bad=='before-marker':b[-5:-1]=b[-3:-1]+b[-5:-3]
        if bad=='extra-quiet-action':a[1:1]=b[-5:-3]
        if bad=='quiet-retry':a.insert(1,dict(type='system',subtype='api_retry',session_id='reviewer-session'))
        if bad=='quiet-error':a[-3]['compact_error']='different'
        if bad=='quiet-session':a[-1]['session_id']='author-session'
        if bad=='pending':b.pop(-4)
        write(idle,a);write(done,b)
    verify=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))['retired_review']
    with pytest.raises((ValueError,KeyError,FileNotFoundError)):verify(p,1)


def rejected_long_return(tmp_path,monkeypatch,*,gateway=False,cuts=3):
    import datetime
    import os
    factory=exhausted_gateway_pair if gateway else disconnected_role
    p=factory(tmp_path,monkeypatch,'author','i1',cuts=cuts)
    t=datetime.datetime.fromisoformat('2026-03-16 12:05:00').timestamp()
    def put(rel,value,offset=0):
        dest=p/rel
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_text(json.dumps(value) if type(value) is dict else value)
        os.utime(dest,(t+offset,t+offset))
        return dest
    archive=digest(put('p19-source/v1/payload/task.tar','same task'))
    build=put('p19-source/v1/build/build.json',{})
    put('p19-source/v1/sealed.json',dict(task=p.name,archive=archive,receipt=digest(build)))
    for i,decision in [(1,'TRIAL'),(2,'BLOCKED')]:
        label='i'+str(i)
        put('snap/'+label+'/VERSION','v1')
        report=put('snap/'+label+'/'+label+'-report.md','report')
        prior=dict(evidence.stage(p,'author',cuts+1),tools=1)
        data=dict(author=prior,report=digest(report),status='PASS',version='v1',phase='initial',
                  binding=dict(archive_sha256=archive))
        gate=put('gates/'+label+'-workspace.json',data)
        put('gates/'+label+'-audit.json',dict(gate=digest(gate),reviewer_prior=i-1),10*i)
        put('review/'+label+'-findings.md','PUBLIC_TRIAL '+archive,10*i+1)
        put('review/'+label+'-request.md','operator hold',10*i+1)
        put('review/'+label+'-'+decision,decision,10*i+2)
    put('gates/i1-rejected.txt','TRIAL rejected\nValueError station history check FAIL trace-continuity '
                                 'author-r1 unresolved-author-interruption\n',15)
    return p


@pytest.mark.parametrize('bad',[
    'none','sealed','different','trial','held','prior','overlap','changed','receipt','tools','input','target',
    'version','altered','conflicting','grant','withdrawn','release','report',
])
@pytest.mark.parametrize('gateway,cuts',[(False,3),(True,2),(True,3)])
def test_extended_cuts_need_a_frozen_failed_handoff(tmp_path,monkeypatch,bad,gateway,cuts):
    import runpy
    p=rejected_long_return(tmp_path,monkeypatch,gateway=gateway,cuts=cuts)
    if bad=='sealed':(p/'p19-source/v1/payload/task.tar').write_text('other')
    if bad=='different':(p/'review/i2-findings.md').write_text('PUBLIC_TRIAL '+64*'c')
    if bad=='trial':(p/'gates/i1-permit.json').touch()
    if bad=='held':(p/'review/i2-BLOCKED').unlink()
    if bad=='prior':(p/'gates/i1-rejected.txt').write_text('rejected')
    if bad=='overlap':
        f=p/f'rounds/author-r{cuts+1}.meta'
        f.write_text(f.read_text().replace(f'12:0{cuts+1}:00','12:01:00'))
    if bad=='changed':(p/'gates/i1-audit.json').write_text('{}')
    if bad=='receipt':
        f=p/'rounds/author-r2.jsonl'
        rows=list(map(json.loads,f.read_bytes().splitlines()))
        rows.pop(2)
        write(f,rows)
    if bad in ('tools','target'):
        gate=p/'gates/i1-workspace.json'
        g=json.loads(gate.read_text())
        g['author']['n' if bad=='target' else 'tools']=7
        gate.write_text(json.dumps(g))
        (p/'gates/i1-audit.json').write_text(json.dumps(dict(gate=digest(gate),reviewer_prior=0)))
    if bad=='input':(p/'in/i1.txt').write_text('changed')
    if bad=='version':(p/'snap/i2/VERSION').write_text('v2')
    if bad=='altered':(p/'review/i2-BLOCKED').write_text('READY')
    if bad=='conflicting':(p/'review/i1-READY').touch()
    if bad=='grant':(p/'gates/i2-permit.json').touch()
    if bad=='withdrawn':(p/'review/i1-request.md').write_text('')
    if bad=='release':(p/'PUBLISHED').touch()
    if bad=='report':(p/'snap/i1/i1-report.md').write_text('other')
    check=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))['resumed_author']
    if bad=='none':
        proof=check(p,1)
        assert not proof['approves'] and [r['rc'] for r in proof['records']]==[1]*cuts+[0]
        assert [r[0] for r in proof['streams']]==[1]*(cuts+1)
        if gateway:assert proof['kind']=='closed_gateway'
        assert len(evidence.history(p))==64
    else:
        with pytest.raises((ValueError,KeyError,FileNotFoundError)):check(p,1)


@pytest.mark.parametrize('fault',['none','role','outside','different','metadata','receipt','unknown'])
def test_typed_no_match_in_returned_audit_probe_only(tmp_path,monkeypatch,fault):
    import runpy
    part='d1' if fault=='role' else 'i2'
    p=exhausted_gateway_pair(tmp_path,monkeypatch,'reviewer',part)
    f=p/'rounds/reviewer-r2.jsonl'
    rows=list(map(json.loads,f.read_bytes().splitlines()))
    path=p/'review/ws'/part/'probe.py'
    if fault=='outside':path=p/'review/i2-findings.md'
    if fault=='different':path=p/'review/ws/i1/probe.py'
    req=rows[1]['message']['content'][0]
    req.update(name='Edit',input=dict(file_path=str(path),old_string='old',new_string='new',replace_all=False))
    text='String to replace not found in file.\nString: old'
    rows[2]['message']['content'][0].update(is_error=True,content='<tool_use_error>'+text+'</tool_use_error>')
    rows[2].update(tool_use_result='Error: '+text,
                   tool_result_meta=[dict(id=req['id'],file_refusal=dict(reason='text_not_found'))])
    if fault=='metadata':rows[2].pop('tool_result_meta')
    if fault=='receipt':rows[2]['tool_use_result']='other'
    if fault=='unknown':rows[2]['tool_result_meta'][0]['file_refusal']['reason']='unknown'
    write(f,rows)
    check=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))['retired_review']
    if fault=='none':
        assert not check(p,1)['approves']
        assert len(evidence.history(p))==64
    else:
        with pytest.raises(ValueError):check(p,1)

@pytest.mark.parametrize('bad', [
    None, 'injected', 'overlap', 'missing', 'status', 'stderr', 'background',
    'extra', 'mismatch', 'fake-marker', 'findings', 'case-count', 'owner',
    'trial', 'time', 'other-draft', 'duplicate', 'tool-error', 'reorder',
    'changed-stream', 'unrelated', 'later', 'script', 'mtime', 'signature',
])
def test_printed_rejected_marker_only_records_history(tmp_path,bad):
    import datetime
    import runpy
    funcs=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
    line=tmp_path.resolve()
    review=line/'review';review.mkdir()
    gate=line/'gates/i2-audit.json';gate.parent.mkdir();gate.write_text('{}')
    trial=review/'i1-TRIAL';trial.write_text('TRIAL\n')
    ready='READY v2 '+'a'*64+' '+'b'*64+'\n'
    docs={}
    for name,value in [('findings.md','review'),('request.md','next'),('READY',ready)]:
        path=review/('i2-'+name);path.write_text(value);docs[name]=digest(path)
    target=dict(draft='i2-findings.md',sha256=docs['findings.md'],tests=2,
                coverage='complete',approval=False)
    footer='{}\n'+json.dumps(target,indent=2)+'\ncheck-review rc=0'
    check=(f'LINE={line}; cd "$LINE/work" && "$LOOM_PY" -IB '
           '"$LOOM_CORE/../tools/p19_author.py" check-review v2; echo "check-review rc=$?"')
    marker=funcs['_sealed_marker_command'](line,'i2','i1',ready)
    paths=[review/('i2-'+key) for key in docs]
    def recorded(p):
        ns=p.stat().st_mtime_ns
        tm=datetime.datetime.fromtimestamp(ns//10**9,datetime.timezone.utc)
        return f'{tm:%Y-%m-%d %H:%M:%S}.{ns%10**9:09d} +0000 {p.stat().st_size} {p}\n'
    stats=''.join(recorded(p) for p in [gate]+paths)
    hashes=''.join(digest(p)+'  '+str(p)+'\n' for p in paths)
    listing='total 1\ndrwx------  1 user user 100 Jan 12 12:00 .\n'
    out=('=== i1-TRIAL ===\nTRIAL\n=== create i2-READY ===\n=== review dir ===\n'+listing+
         '=== mtimes ===\n'+stats+'=== sha ===\n'+hashes+'=== markers ===\n'+
         'i2-READY\ni2-findings.md\ni2-request.md\n=== signature/case lines check ===\n1\n2')
    records=[]
    def pair(tool,args,stdout='',stderr=''):
        uid='use_'+str(len(records))
        request=dict(type='tool_use',id=uid,name=tool,input=args)
        receipt=dict(type='tool_result',tool_use_id=uid,content=stdout+stderr)
        records.extend([dict(type='assistant',message=dict(content=[request])),
                        dict(type='user',message=dict(content=[receipt]),
                             tool_use_result=dict(stdout=stdout,stderr=stderr,interrupted=False))])
    for p in paths[:2]:pair('Write',dict(file_path=str(p),content=p.read_text()))
    if bad=='injected':marker+='; true'
    if bad=='status':footer=footer.replace('rc=0','rc=1')
    if bad=='time':out=out.replace(stats,stats.replace('+0000','+0100'))
    if bad=='trial':out=out.replace('\nTRIAL\n','\nTRIAL2\n')
    if bad=='case-count':out=out[:-1]+'1'
    if bad=='signature':out=out[:-3]+'0\n2'
    if bad=='fake-marker':out=out.replace(docs['READY'],'0'*64)
    if bad=='other-draft':footer=footer.replace('i2-findings','i1-findings')
    if bad=='findings':out=out.replace(docs['findings.md'],'1'*64)
    if bad=='script':check='echo override'
    if bad=='unrelated':pair('Bash',dict(command='true',description='extra'))
    pair('Bash',dict(command=check,description='review'),footer,
         '\nShell cwd was reset to '+str(review/'ws'))
    pair('Bash',dict(command=marker,description='mark'),out,'notice' if bad=='stderr' else '')
    if bad=='overlap':records[5],records[6]=records[6],records[5]
    if bad=='missing':records.pop()
    if bad=='extra':records+=records[-2:]
    if bad=='duplicate':records[6]['message']['content'][0]['id']='use_4'
    if bad=='owner':records[6]['type']='user'
    if bad=='background':records[5]['tool_use_result']['backgroundTaskId']='1'
    if bad=='mismatch':records[7]['message']['content'][0]['content']='other'
    if bad=='tool-error':records[5]['message']['content'][0]['is_error']=True
    if bad=='reorder':records[:4]=records[2:4]+records[:2]
    if bad=='later':records[6]['message']['content'][0]['input']['timeout']=10
    if bad=='mtime':gate.write_text('changed')
    stream=line/'trace.jsonl';write(stream,records)
    receipt=digest(stream)
    if bad=='changed-stream':stream.write_text(stream.read_text()+'{}\n')
    def assess():
        return funcs['_sealed_checker_receipt'](line,'i2',stream,receipt,docs,'v2',target,ready,2)
    if bad is None:
        assert assess()==receipt
        assert target['approval'] is False
    else:
        with pytest.raises(ValueError):assess()

@pytest.mark.parametrize('bad',[None,'spoof','status','session','progress','unanswered','extra','counter',
                                'overlap','other-model','other-cue','tool'])
def test_observed_author_throttle_is_never_permission_to_retry(tmp_path,monkeypatch,bad):
    import runpy
    p=author_summary_lost(tmp_path,monkeypatch)
    f=p/'rounds/author-r1.jsonl'
    table=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
    rows=list(map(json.loads,f.read_bytes().splitlines()))
    sid='author-session'
    thinking=dict(type='assistant',session_id=sid,message=dict(role='assistant',
        model='deepseek-v4.1-flash-1214-official',stop_reason=None,content=[dict(type='thinking',thinking='...')]))
    cue=dict(type='user',session_id=sid,isSynthetic=True,parent_tool_use_id=None,
             message=dict(role='user',content=[dict(type='text',text=table['_PARTIAL_ANSWER_CUE'])]))
    retry=dict(type='system',session_id=sid,subtype='api_retry',attempt=1,max_retries=10,
               retry_delay_ms=583,error_status=429,error='rate_limit')
    progress=dict(type='system',subtype='thinking_tokens',session_id=sid,uuid='id',
                  estimated_tokens=4,estimated_tokens_delta=2)
    reply=dict(type='assistant',session_id=sid,message=dict(role='assistant',
               model='deepseek-v4.1-flash-1214-official',content=[dict(type='text',text='continued')]))
    extra=[thinking,cue,retry,progress,reply]
    if bad=='spoof':cue['isSynthetic']=False
    if bad=='status':retry['error_status']=True
    if bad=='session':progress['session_id']='another'
    if bad=='progress':progress['payload']='untrusted'
    if bad=='unanswered':extra.pop()
    if bad=='extra':extra*=2
    if bad=='counter':progress['estimated_tokens_delta']=True
    if bad=='overlap':extra.insert(3,retry)
    if bad=='other-model':reply['message']['model']='another'
    if bad=='other-cue':cue['message']['content'][0]['text']='different'
    if bad=='tool':thinking['message']['content']=[dict(type='tool_use',id='unknown',name='Write',input={})]
    rows[-4:-4]=extra
    write(f,rows)
    before=digest(f)
    if bad:
        with pytest.raises(ValueError):table['resumed_author'](p,1)
    else:
        status=table['resumed_author'](p,1)
        assert not status['approves'] and status['kind']=='summary_disconnect'
    assert before==digest(f)


@pytest.mark.parametrize('structured',[False,True])
@pytest.mark.parametrize('bad',[None,'generator','source','background','checker','unbound','order','marker','cases',
                                'interrupted','wrong-digest','different-score','changed-stream','late'])
def test_generated_refusal_requires_readback_of_exact_documents(tmp_path,structured,bad):
    import datetime
    import runpy
    table=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))
    p=tmp_path/'task';rounds=p/'rounds';q=p/'review'
    rounds.mkdir(parents=True);(q/'ws').mkdir(parents=True)
    (rounds/'reviewer-r3.jsonl').write_text('')
    label='i2';version='v3';a='0'*64;v='1'*64
    result=dict(archive_sha256=a,verify_sha256=v,tests=1,passed=1,test_results=[dict(name='foo',status='passed')])
    controls=p/'public-trials'/a/'controls.json';controls.parent.mkdir(parents=True)
    data={name:dict(agent=name,archive_sha256=a,tests=1,passed=score,failed=1-score)
          for name,score in [('empty',0),('reference',1)]}
    if bad=='unbound-control':data['empty']['archive_sha256']='d'*64
    if bad=='mislabelled':data['reference']['agent']='empty'
    if bad=='ambiguous':data['empty'].update(passed=1,failed=0)
    controls.write_text(json.dumps(data))
    ready=f'READY {p.name} {version} {a} {v}\n'
    if structured:
        ready=(f'READY i2 reviewer {p.name}\nversion: v3\narchive: {a}\nverify: {v}\n'
               'verdict: READY (final review passed; reference 1/1, empty 0/1, solve 1/1, replay 1/1; '
               'independent per-case alignment complete)\n'
               f'evidence: review/i2-findings.md, review/i2-request.md, public-trials/{a}/, snap/i2/i2-alignment.md\n')
    if bad=='marker':ready=ready.replace(a,'2'*64)
    findings=q/'i2-findings.md';request=q/'i2-request.md';marker=q/'i2-READY'
    findings.write_text('CASE_REVIEW {"tests":["foo"],"status":"passed"}\n')
    request.write_text('response');marker.write_text(ready)
    name='i2-build-findings.py' if structured else 'make_i2_findings.py'
    script=q/'ws'/name;script.write_text('raise RuntimeError("never execute")\n')
    docs={k:digest(q/('i2-'+k)) for k in ('findings.md','request.md','READY')}
    expected=dict(draft='i2-findings.md',sha256=digest(findings),tests=1,coverage='complete',approval=bad=='checker')
    expected_out='archive '+a+'\n'+json.dumps(expected,indent=2)
    stream=rounds/'reviewer-r4.jsonl';events=[]
    def pair(tool,args,out,reply):
        k=str(len(events))
        events.extend([dict(type='assistant',message=dict(content=[dict(type='tool_use',id=k,name=tool,input=args)])),
                       dict(type='user',message=dict(content=[dict(type='tool_result',tool_use_id=k,content=out)]),
                            tool_use_result=reply)])
    def store(f):
        pair('Write',dict(file_path=str(f),content=f.read_text()),'File created successfully at: '+str(f)+' (new)',
             dict(filePath=str(f),content=f.read_text(),originalFile=None,type='create',
                  structuredPatch=[],userModified=False))
    def cmd(c,out):
        err='\nShell cwd was reset to '+str(q/'ws') if structured else ''
        pair('Bash',dict(command=c),out+err,dict(interrupted=False,stdout=out,stderr=err))
    store(script)
    check='"$LOOM_PY" -IB "$LOOM_CORE/../tools/p19_author.py" check-review v3'
    if structured:
        cmd(f'cd {p} && python3 -I -B review/ws/{name}',
            f'rows: 1 ids: 1\nfindings sha256: {digest(findings)} bytes: {findings.stat().st_size}\n'
            f'request sha256: {digest(request)} bytes: {request.stat().st_size}\nvalidation: OK')
        check=f'cd {q} && '+check
    else:
        cmd('"$LOOM_PY" -IB make_i2_findings.py',f'WROTE {findings} bytes {findings.stat().st_size} '
            f'sha256 {digest(findings)}\nCOVERAGE 1 INDEPENDENT_FROM_AUTHOR True')
        store(request)
    cmd(check,expected_out)
    store(marker)
    if structured:
        hashes=' '.join('review/i2-'+k for k in docs)
        cmd(f"cd {p} && ls -la --time-style=full-iso review/i2-* && echo '---' && sha256sum {hashes}"
            " && echo '---' && cat STATE && echo '---' && grep -c '^PUBLIC_REVIEWER_ALIGNED ' review/i2-findings.md"
            " && grep -c '^CASE_REVIEW ' review/i2-findings.md",
            'files\n---\n'+'\n'.join(v+'  review/i2-'+k for k,v in docs.items())+'\n---\nstate\n---\n1\n1')
    if bad=='generator':events[2]['message']['content'][0]['input']['command']+=' changed'
    if bad=='source':script.write_text('different')
    if bad=='interrupted':events[3]['tool_use_result']['interrupted']=True
    if bad=='wrong-digest':docs['request.md']='f'*64
    if bad=='background':events[3]['tool_use_result']['backgroundTaskId']='unfinished'
    if bad=='unbound':events[3]['message']['content'][0]['content']='other'
    if bad=='order':events[:4]=events[2:4]+events[:2]
    if bad=='cases':result['test_results'][0]['name']='other'
    if bad=='different-score':result['test_results'][0]['status']='failed'
    write(stream,events)
    obs=[('first',digest(rounds/'reviewer-r3.jsonl')),('last',digest(stream))]
    if bad=='changed-stream':stream.write_text(stream.read_text()+'{}\n')
    t=datetime.datetime.fromtimestamp(script.stat().st_mtime)
    times=[None,None,t-datetime.timedelta(seconds=10),t+datetime.timedelta(seconds=-5 if bad=='late' else 10)]
    invoke=table['_rejected_final_receipt']
    if bad:
        with pytest.raises(ValueError):invoke(p,label,3,times,obs,docs,version,result)
    else:
        assert invoke(p,label,3,times,obs,docs,version,result)==hashlib.sha256(expected_out.encode()).hexdigest()
    assert not list(p.rglob('*permit*'))


@pytest.mark.parametrize('bad',['unbound-control','mislabelled','ambiguous'])
def test_generated_marker_must_agree_with_the_recorded_controls(tmp_path,bad):
    test_generated_refusal_requires_readback_of_exact_documents(tmp_path,True,bad)

@pytest.mark.parametrize('bad',[
    'none','wrong-hash','short','long','different-round','missing-error','mixed-error',
    'request','positive','conflicting-count','signed','missing-rejection','local-only'])
def test_gateway_only_unsigned_hold_stays_blocked(tmp_path,monkeypatch,bad):
    import runpy
    gateway=bad!='local-only'
    p=rejected_long_return(tmp_path,monkeypatch,gateway=gateway,cuts=2 if gateway else 3)
    archive=digest(p/'p19-source/v1/payload/task.tar')
    err='author-r1 unresolved-author-interruption'
    note='BLOCKED\nMUSTFIX_COUNT = 0\n'+archive+'\n'+err
    request=opinion=note
    if bad=='wrong-hash':opinion=note.replace(archive,'b'*64)
    if bad=='short':opinion=note.replace(archive,archive[:-1])
    if bad=='long':opinion=note.replace(archive,archive+'a')
    if bad=='different-round':opinion=note.replace('author-r1','author-r2')
    if bad=='missing-error':request=note.replace(err,'')
    if bad=='mixed-error':opinion+='\n'+err.replace('r1','r2')
    if bad=='request':request='operator hold'
    if bad=='positive':opinion=note.replace('COUNT = 0','COUNT = 1')
    if bad=='conflicting-count':request+='\nMUSTFIX_COUNT = 1'
    if bad=='signed':opinion+='\nPUBLIC_TRIAL '+'c'*64
    if bad=='missing-rejection':(p/'review/i1-findings.md').write_text(note)
    (p/'review/i2-findings.md').write_text(opinion)
    (p/'review/i2-request.md').write_text(request)
    check=runpy.run_path(str(ROOT/'core/tools/p19_history.py'))['resumed_author']
    if bad!='none':
        with pytest.raises(ValueError):check(p,1)
        return
    before={f:digest(f) for f in p.rglob('*') if f.is_file()}
    assert check(p,1)['approves'] is False
    assert len(evidence.history(p))==64
    assert before=={f:digest(f) for f in p.rglob('*') if f.is_file()}
