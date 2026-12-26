"""A retry changes the role turn, not the candidate's original review input."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / 'tools'))
from workspace import prompt, evidence


def make_dispatch(tmp_path, monkeypatch, n=1, stage=1):
    inbox = tmp_path / 'in'
    inbox.mkdir(exist_ok=True)
    src = inbox / f'review-d{stage}.txt'
    if n == 1:
        src.write_text('fixed first-turn input\n')
    monkeypatch.setattr(prompt,'compose',lambda *args: 'independent prompt ' + str(n))
    monkeypatch.setattr(sys,'argv',['prompt.py',str(tmp_path),'reviewer',str(src),str(n)])
    prompt.main()
    log = tmp_path/'rounds'
    log.mkdir(exist_ok=True)
    (tmp_path/'session.reviewer').write_text('sid')
    key=f'reviewer-r{n}'
    fp=inbox/f'with-inbox-{key}.txt'
    (log/(key+'.meta')).write_text(
        f'role=reviewer round={n} rc=0 start=s end=e session=sid resumed={"no" if n==1 else "sid"} result=success turns=2 prompt={fp}')
    (log/(key+'.jsonl')).write_text('{}\n')
    return src,fp


def test_repeated_candidate_preserves_both_turns(tmp_path,monkeypatch):
    (tmp_path/'in').mkdir()
    assert prompt.review_source(tmp_path,'1')=='render'
    source,first=make_dispatch(tmp_path,monkeypatch)
    assert prompt.review_source(tmp_path,'1')=='reuse'
    _,next_turn=make_dispatch(tmp_path,monkeypatch,n=2)
    assert first.read_text()!=next_turn.read_text()
    assert first.with_suffix('.source').read_bytes()==next_turn.with_suffix('.source').read_bytes()==source.read_bytes()
    assert prompt.review_source(tmp_path,'1')=='reuse'
    assert prompt.review_source(tmp_path,'2')=='render'
    for n in (1,2):
        assert evidence.stage(tmp_path,'reviewer',n,'d1')['stage']=='d1'


@pytest.mark.parametrize('which',['original','frozen','prompt','missing','symlink','link','role','turn'])
def test_change_bound_input_fails_closed(tmp_path,monkeypatch,which):
    src,fp=make_dispatch(tmp_path,monkeypatch)
    f=fp.with_suffix('.source')
    if which=='original':
        src.write_text('changed')
    elif which=='frozen':
        f.write_text('changed')
    elif which=='prompt':
        fp.write_text('changed')
    elif which=='missing':
        src.unlink()
    elif which=='symlink':
        f.unlink()
        f.symlink_to(src)
    elif which=='link':
        f.unlink()
        os.link(src,f)
    else:
        p=fp.with_suffix('.binding.json')
        data=json.loads(p.read_bytes())
        data['role' if which=='role' else 'round']='other'
        p.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        prompt.review_source(tmp_path,'1')
    with pytest.raises((ValueError,RuntimeError,FileNotFoundError)):
        evidence.stage(tmp_path,'reviewer',1,'d1')


def test_review_prior_schema(tmp_path,monkeypatch):
    src,fp=make_dispatch(tmp_path,monkeypatch)
    p=fp.with_suffix('.binding.json')
    data=json.loads(p.read_bytes())
    del data['source']
    p.write_text(json.dumps(data))
    fp.with_suffix('.source').unlink()
    assert prompt.review_source(tmp_path,'1')=='reuse'
    assert evidence.stage(tmp_path,'reviewer',1,'d1')['stage']=='d1'
    src.write_bytes(b'changed')
    with pytest.raises(ValueError):
        prompt.review_source(tmp_path,'1')


@pytest.mark.parametrize('number',['0','1/../../2','d1','01','-1','1\n'])
def test_bad_candidate_numbers(tmp_path,number):
    with pytest.raises(ValueError):
        prompt.review_source(tmp_path,number)


@pytest.mark.parametrize('p19',[True,False])
def test_shell_retries_without_header_drift(tmp_path,monkeypatch,p19):
    tools=tmp_path/'core/tools'
    tools.mkdir(parents=True)
    script=tools/'review_round.sh'
    shutil.copyfile(ROOT/'core/tools/review_round.sh',script)
    (tmp_path/'tools/workspace').mkdir(parents=True)
    shutil.copyfile(ROOT/'tools/workspace/prompt.py',tmp_path/'tools/workspace/prompt.py')
    (tools/'env.sh').write_text('loom_event() { :; }\n')
    (tools/'line_header.py').write_text('print("immutable first header")\n')
    (tools/'prompt_delta.sh').write_text('echo current\n')
    (tools/'run_agent.sh').write_text('exit 0\n')
    (tools/'settle_verdict.sh').write_text('exit 0\n')
    root=tmp_path/'lines/test'
    (root/'in').mkdir(parents=True)
    (root/'BRIEF.md').write_text('First brief')
    (root/'gates').mkdir()
    env=dict(os.environ,LOOM_PY=sys.executable,P=str(tmp_path),CODE=str(tools.parent),
             ADAPTER=str(tmp_path),DOCS=str(tmp_path),LOOM_BATCH='P19-checkpoint' if p19 else 'legacy')
    def start():
        return subprocess.run(['bash',str(script),'test','1'],env=env,capture_output=True,text=True)
    assert start().returncode==0
    src=root/'in/review-d1.txt'
    initial=src.read_bytes()
    assert b'immutable first header' in initial
    monkeypatch.setattr(prompt,'compose',lambda *args:'round one')
    monkeypatch.setattr(sys,'argv',['prompt.py',str(root),'reviewer',str(src),'1'])
    prompt.main()
    (root/'session.reviewer').write_text('sid')
    assert start().returncode==0
    assert (initial==src.read_bytes())==p19
    if p19:
        src.write_text('changed')
        assert start().returncode==75
        assert src.read_text()=='changed'


def make_legacy(tmp_path,monkeypatch):
    from workspace import review_retry as rr
    line=tmp_path/'lines'/'example'
    line.mkdir(parents=True)
    src,first=make_dispatch(line,monkeypatch)
    first_hash=rr.sha(src)
    src.write_bytes(b'short resume\n')
    _,second=make_dispatch(line,monkeypatch,n=2)
    (line/'PUBLISH-HOLD').touch()
    (line/'intake.json').write_text('{}')
    event='2026-01-03 00:01:00 example VERDICT d1 NOVERDICT rc=0'
    (tmp_path/'EVENTS.log').write_text(event+'\n')
    doc=dict(schema='p19-legacy-review/v1',task=line.name,reason='NOVERDICT',stage='d1',
             turn=1,original_sha256=first_hash,intake=rr.sha(line/'intake.json'),
             replacement_sha256=rr.sha(src),event=event,dispatches={})
    first.with_suffix('.recovered').write_bytes(first.with_suffix('.source').read_bytes())
    for i,message in enumerate((first,second)):
        f=message.with_suffix('.binding.json')
        record=json.loads(f.read_bytes())
        del record['source']
        message.with_suffix('.source').unlink()
        f.write_text(json.dumps(record))
        tag=f'reviewer-r{i+1}'
        meta=line/'rounds'/(tag+'.meta')
        body=meta.read_text().replace('start=s end=e',f'start=2026-01-03 00:0{i}:00 end=2026-01-03 00:0{i+1}:00')
        meta.write_text(body)
        doc['dispatches'][tag]=dict(binding=rr.sha(f),prompt=rr.sha(message),
                                    meta=rr.sha(meta),stream=rr.sha(meta.with_suffix('.jsonl')))
    proof=first.with_suffix('.recovery.json')
    proof.write_text(json.dumps(doc))
    return line,doc,first,proof


def test_restore_byte_exact_legacy_retry(tmp_path,monkeypatch):
    from workspace import review_retry as rr
    line,doc,first,proof=make_legacy(tmp_path,monkeypatch)
    assert evidence.stage(line,'reviewer',1,'d1')['review_input_recovery']==rr.sha(proof)
    assert 'review_input_recovery' not in evidence.stage(line,'reviewer',2,'d1')
    with pytest.raises(ValueError):
        rr.check(line,'author',1,'review-d1.txt',doc['original_sha256'])
    with pytest.raises(ValueError):
        rr.check(line,'reviewer',1,'audit-i1.txt',doc['original_sha256'])


@pytest.mark.parametrize('bad',['prompt','binding','prior','next','event','proof','stream','intake','hold','status','session','alias'])
def test_legacy_recovery_is_exact(tmp_path,monkeypatch,bad):
    line,doc,first,proof=make_legacy(tmp_path,monkeypatch)
    if bad=='prior':first.with_suffix('.recovered').write_bytes(b'wrong')
    elif bad=='next':(line/'in/review-d1.txt').write_bytes(b'wrong')
    elif bad=='prompt':first.write_bytes(b'wrong')
    elif bad=='binding':first.with_name('with-inbox-reviewer-r2.binding.json').write_bytes(b'{}')
    elif bad=='event':(tmp_path/'EVENTS.log').write_text('REVISE\n')
    elif bad=='proof':proof.unlink()
    elif bad=='stream':(line/'rounds/reviewer-r1.jsonl').write_text('{"x":1}')
    elif bad=='intake':(line/'intake.json').write_text('other')
    elif bad=='hold':(line/'PUBLISH-HOLD').unlink()
    elif bad=='status':(line/'rounds/reviewer-r1.meta').write_text('rc=1')
    elif bad=='session':(line/'session.reviewer').write_text('other')
    elif bad=='alias':os.link(first.with_suffix('.recovered'),tmp_path/'duplicate')
    with pytest.raises((ValueError,RuntimeError,FileNotFoundError)):
        evidence.stage(line,'reviewer',1,'d1')


@pytest.mark.parametrize('bad',[None,'two_results','without_marker','two_markers','different_event','no_retry',
                                'no_verdict_twice','reordered','implementation','link','metadata','stale','published'])
def test_completed_candidate_after_unrecorded_decision(tmp_path,monkeypatch,bad):
    from workspace import review_retry as rr
    line,doc,first,proof=make_legacy(tmp_path,monkeypatch)
    folder=line/'review';folder.mkdir()
    marker=folder/'d1-REVISE'
    marker.touch()
    events=[doc['event'],'2026-01-03 00:02:00 example VERDICT d1 REVISE rc=0']
    if bad=='two_results':events[0]=events[0].replace('NOVERDICT','REVISE')
    elif bad=='without_marker':marker.unlink()
    elif bad=='two_markers':(folder/'d1-CONVERGED').touch()
    elif bad=='different_event':events[1]=events[1].replace('REVISE','CONVERGED')
    elif bad=='no_retry':proof.unlink()
    elif bad=='no_verdict_twice':events[1]=events[1].replace('REVISE','NOVERDICT')
    elif bad=='reordered':events=events[::-1]
    elif bad=='link':marker.unlink();marker.symlink_to(proof)
    elif bad=='metadata':(line/'rounds/reviewer-r2.meta').write_text('invalid')
    elif bad=='stale':events[1]=events[1].replace('00:02:00','00:03:00')
    elif bad=='published':(line/'PUBLISHED').touch()
    (tmp_path/'EVENTS.log').write_text('\n'.join(events)+'\n')
    if not bad:assert rr.resolved_candidate(line,'d1',1)==rr.sha(proof)
    else:
        with pytest.raises((ValueError,OSError)):
            rr.resolved_candidate(line,'i1' if bad=='implementation' else 'd1',1)



@pytest.mark.parametrize('bad',[None,'corrupt','insert','duplicate','order','partial','link','alias','embedded'])
def test_scoped_byte_events(tmp_path,monkeypatch,bad):
    from workspace import review_retry as rr
    line,doc,first,proof=make_legacy(tmp_path,monkeypatch)
    (line/'review').mkdir()
    (line/'review/d1-REVISE').touch()
    event=doc['event'].encode()
    second=b'2026-01-03 00:02:00 example VERDICT d1 REVISE rc=0'
    clipped=b'2026-01-03 00:03:00 MSG other reviewer preview\xe6'
    messages=[event,clipped,second]
    if bad=='corrupt':messages[2]+=b'\xe6'
    if bad=='insert':messages.append(event.replace(b'rc=0',b'rc=1'))
    if bad=='duplicate':messages.append(event)
    if bad=='order':messages.reverse()
    if bad=='embedded':messages[0]=b'unrelated\x0b'+event
    data=b'\n'.join(messages)+(b'' if bad=='partial' else b'\n')
    path=tmp_path/'EVENTS.log';path.write_bytes(data)
    if bad in ('link','alias'):
        src=tmp_path/'other.log';path.rename(src)
        if bad=='link':path.symlink_to(src)
        else:os.link(src,path)
    if not bad:assert rr.resolved_candidate(line,'d1',1)==rr.sha(proof)
    else:
        with pytest.raises((ValueError,OSError)):rr.resolved_candidate(line,'d1',1)
    assert path.read_bytes()==data


@pytest.mark.parametrize('script,limit',[('msg_line.sh',80),('reopen.sh',60)])
@pytest.mark.parametrize('remaining',[0,1,2,3,4])
def test_multibyte_event_excerpt(tmp_path,script,limit,remaining):
    import subprocess
    import sys
    body=(Path(__file__).resolve().parents[1]/'core/tools'/script).read_text()
    action=next(s for s in body.splitlines() if s.startswith('loom_event ') and 'getincrementaldecoder' in s)
    target=tmp_path/'note'
    prefix=b'X'*(limit-remaining)
    payload=prefix+'汉字'.encode()+b'\nnext'
    target.write_bytes(payload)
    env=dict(os.environ,LOOM_PY=sys.executable,WHO='demo',ID='demo',ROLE='author',M='4',
             MSG=str(target),REASON=str(target))
    cmd='set -eu\nloom_event() { echo "$*"; }\n'+action
    result=subprocess.check_output(['bash','-c',cmd],env=env)
    expected=prefix+('汉'.encode() if remaining>=3 else b'')
    assert result.split()[-1]==expected and result.decode('utf-8')
    assert target.read_bytes()==payload
