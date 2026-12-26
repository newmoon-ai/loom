"""Already completed native author histories. No retry, approval or solver recovery."""
from pathlib import Path
import runpy
import json

import pytest

support=runpy.run_path(str(Path(__file__).with_name('test_workspace_role_continuation.py')))
core=support['ROOT']/'core/tools'
hist=runpy.run_path(str(core/'p19_history.py'))
evidence=support['evidence']
digest=support['digest']


def dump(file,body):
    file.write_text(json.dumps(body))


def pair(root,monkeypatch,notice=False):
    p=support['sample_internal'](root,monkeypatch)
    f=p/'rounds/author-r1.jsonl'
    events=[json.loads(line) for line in f.read_text().splitlines()]
    result=hist['OUTPUT_REJECTION']
    events[-2]['message']['content'][0]['text']=result
    events[-2]['parent_tool_use_id']=None
    events[-1]['result']=result
    support['write'](f,events)
    second=p/'in/with-inbox-author-r2.txt'
    prefix=(hist['HOST_NOTICE']+'\n') if notice else ''
    second.write_text(prefix+(p/'in/with-inbox-author-r1.txt').read_text())
    link=second.with_suffix('.binding.json')
    dump(link,dict(json.loads(link.read_text()),prompt_sha256=digest(second)))
    (p/'IROUND').write_text('3')
    (p/'gates').mkdir()
    gate=p/'gates/i2-workspace.json'
    dump(gate,dict(phase='final',status='PASS',author=dict(evidence.stage(p,'author',2),tools=1)))
    dump(p/'gates/i2-audit.json',dict(gate=digest(gate)))
    (p/'gates/i2-rejected.txt').write_text(
        'READY rejected\nValueError station history check FAIL trace-continuity author-r1 unresolved-author-interruption\n')
    return p


@pytest.mark.parametrize('notice',[True,False])
def test_existing_history_bound_to_rejected_gate(tmp_path,monkeypatch,notice):
    p=pair(tmp_path,monkeypatch,notice)
    before={f:digest(f) for f in p.rglob('*') if f.is_file()}
    proof=hist['resumed_author'](p,1)
    assert proof['stage']=='i2' and proof['approves'] is False
    assert proof['kind']=='closed_output_interruption'
    assert len(evidence.history(p))==64
    assert not runpy.run_path(str(core/'transport_check.py'))['eligible'](p/'rounds/author-r1.jsonl','author-session')
    assert before=={f:digest(f) for f in p.rglob('*') if f.is_file()}
    with pytest.raises(ValueError):
        evidence.stage(p,'author',1,'i2')


@pytest.mark.parametrize('bad',['changed-request','synthetic','no-pair','request-id','end','event','not-error',
    'extra','untyped','unclosed','changed-role','changed-session','not-final','current','no-rejection',
    'changed-after','different-call','late-evidence','different-follow','unrecognized','no-compaction',
    'suppressed','wrong-code','new-retry','audit','authorization','mixed','no-compact-source'])
def test_fails_closed(tmp_path,monkeypatch,bad):
    p=pair(tmp_path,monkeypatch)
    f=p/'rounds/author-r1.jsonl'
    events=[json.loads(l)for l in f.read_text().splitlines()]
    m,term=events[-2:]
    gate=p/'gates/i2-workspace.json'
    body=json.loads(gate.read_text())
    if bad=='changed-request':m['message']['content'][0]['text']+='?'
    if bad=='synthetic':m['message']['model']='other'
    if bad=='no-pair':events.pop(-2)
    if bad=='request-id':m['request_id']='unknown'
    if bad=='end':term['terminal_reason']='completed'
    if bad=='event':m['is_api_error_message']=False
    if bad=='not-error':term['is_error']=False
    if bad=='extra':events.insert(-2,m)
    if bad=='untyped':events[-3]['message']['content'][0]['is_error']=True
    if bad=='unclosed':events.pop(-3)
    if bad=='changed-role':m['message']['role']='user'
    if bad=='changed-session':m['session_id']='another'
    if bad=='not-final':body['phase']='initial'
    if bad=='current':(p/'IROUND').write_text('2')
    if bad=='no-rejection':(p/'gates/i2-rejected.txt').unlink()
    if bad=='changed-after':body['author']['n']=1
    if bad=='different-call':body['author']['tools']=25
    if bad=='late-evidence':events.append(m)
    if bad=='different-follow':
        prompt=p/'in/with-inbox-author-r2.txt'
        prompt.write_text('other instructions')
        link=prompt.with_suffix('.binding.json')
        dump(link,dict(json.loads(link.read_text()),prompt_sha256=digest(prompt)))
        body['author']['prompt']=digest(prompt)
    if bad=='unrecognized':
        term['result']='other API error'
        m['message']['content'][0]['text']=term['result']
    if bad=='no-compaction':events.pop(1)
    if bad=='suppressed':term.pop('api_error_status')
    if bad=='wrong-code':m['api_error_status']=429
    if bad=='new-retry':(p/'rounds/transport.log').write_text('TRANSPORT group=author-r1 retry=1\n')
    if bad=='authorization':(p/'gates/i2-rejected.txt').write_text('READY\n')
    if bad=='mixed':m['parent_tool_use_id']='previous'
    if bad=='no-compact-source':(p/'in/with-inbox-author-r2.source').unlink()
    dump(gate,body)
    dump(p/'gates/i2-audit.json',dict(gate='different' if bad=='audit' else digest(gate)))
    support['write'](f,events)
    with pytest.raises((ValueError,FileNotFoundError)):
        evidence.history(p)
