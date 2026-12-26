"""A superseded failed group is evidence only. These streams cannot authorize a solve."""
import json
import os
from pathlib import Path
import runpy

import pytest

support=runpy.run_path(str(Path(__file__).with_name('test_workspace_role_continuation.py')))
segment=support['segment']
digest=support['digest']
write=support['write']
evidence=support['evidence']


def dump(path,obj):
    path.write_text(json.dumps(obj,sort_keys=True))


def bind(line,role,n,original,extra=''):
    p=line/'in'/f'with-inbox-{role}-r{n}.txt'
    p.write_text(f'# P19 工作区合成 | {line.name} | code | i3 | {role}\n'+extra)
    src=p.with_suffix('.source')
    src.write_bytes(original.read_bytes())
    dump(p.with_suffix('.binding.json'),dict(role=role,round=n,source=src.name,
         original=original.name,prompt_sha256=digest(p),original_sha256=digest(src)))


def seal(line,version):
    base=line/'p19-source'/version
    (base/'payload').mkdir(parents=True)
    (base/'build').mkdir()
    f=base/'payload/task.tar'
    f.write_text(version)
    receipt=base/'build/build.json'
    dump(receipt,dict(version=version))
    dump(base/'sealed.json',dict(task=line.name,archive=digest(f),receipt=digest(receipt)))
    return digest(f)


def gate(line,k,prior,version,archive,author):
    path=line/'gates'/f'i{k}-workspace.json'
    dump(path,dict(version=version,status='PASS',phase='initial',author=author,
                   binding=dict(archive_sha256=archive)))
    dump(line/'gates'/f'i{k}-audit.json',dict(gate=digest(path),reviewer_prior=prior))
    snap=line/'snap'/f'i{k}'
    snap.mkdir(parents=True)
    (snap/'VERSION').write_text(version)


def setup_line(root,monkeypatch,exits=(1,1),trial=False):
    monkeypatch.setenv('LOOM_CORE',str(support['ROOT']/'core'))
    p=root/'line'
    for d in ('rounds','in','gates','review','author-trials'):
        (p/d).mkdir(parents=True)
    (p/'PUBLISH-HOLD').touch()
    (p/'IROUND').write_text('3')
    dump(p/'intake.json',dict(pipeline='code'))
    for role in ('author','reviewer'):
        (p/('session.'+role)).write_text(role+'-session')
    segment(p,'author',1,0)
    archive=seal(p,'v1')
    gate(p,2,0,'v1',archive,dict(evidence.stage(p,'author',1),tools=1))
    markers=[]
    request='Please correct this issue. '*230
    if trial:
        reason=('review history: wrong continuation order' if len(exits)==4
                else 'incomplete reviewer tool history')
        follow='ValueError '+reason
    else:
        follow='Prior request\n'+request
    for n,rc in enumerate(exits,1):
        segment(p,'reviewer',n,rc)
        bind(p,'reviewer',n,p/'in/audit-i2.txt')
        f=p/'rounds'/f'reviewer-r{n}.jsonl'
        if rc and n<=2:
            markers.append(f'TRANSPORT group=reviewer-r{n} retry={n}\n')
        if rc==0 and len(exits)<4:
            events=[json.loads(l)for l in f.read_text().splitlines()]
            events[-1]['num_turns']=1
            write(f,[events[0],events[-1]])
        meta=f.with_suffix('.meta')
        body=meta.read_text()
        meta.write_text(body.replace('2026-03-16 12:0'+str(n),'2026-03-16 11:0'+str(n)))
    (p/'rounds/transport.log').write_text(''.join(markers))
    (p/'review/i2-request.md').write_text(request)
    (p/'review/i2-findings.md').write_text('Evidence')
    (p/'review'/('i2-TRIAL' if trial else 'i2-REVISE')).touch()
    if trial:
        (p/'gates/i2-rejected.txt').write_text('TRIAL rejected\nValueError '+reason+'\n')
    segment(p,'author',2,0,label='i3.txt')
    (p/'in/i3.txt').write_text(follow)
    bind(p,'author',2,p/'in/i3.txt','review/i2-findings.md、i2-request.md\n'+request[:4800])
    gate(p,3,len(exits),'v1' if trial else 'v2',archive if trial else seal(p,'v2'),
         dict(evidence.stage(p,'author',2),tools=1))
    from datetime import datetime
    def touch(f,clock):
        when=datetime.fromisoformat('2026-03-16 '+clock).timestamp()
        os.utime(f,(when,when))
    touch(p/'gates/i2-audit.json','11:00:00')
    for f in (p/'review').iterdir():
        touch(f,'11:02:01')
    touch(p/'rounds'/f'reviewer-r{len(exits)}.meta',f'11:0{len(exits)}:59')
    if trial:
        touch(p/'gates/i2-rejected.txt','11:05:00')
    touch(p/'in/i3.txt','11:06:00')
    touch(p/'rounds/author-r2.meta','12:02:59')
    return p


@pytest.mark.parametrize('exits,trial',[((1,1),False),((1,1,0),False),((1,0),True),
                                        ((1,1,1,0),True)])
def test_receipt_only(tmp_path,monkeypatch,exits,trial):
    p=setup_line(tmp_path,monkeypatch,exits,trial)
    original={f.relative_to(p):digest(f) for f in p.rglob('*') if f.is_file()}
    assert len(evidence.history(p))==64
    assert {f.relative_to(p):digest(f) for f in p.rglob('*') if f.is_file()}==original
    assert not list((p/'author-trials').iterdir())
    if exits!=(1,1,1,0):
        with pytest.raises(ValueError):
            evidence.latest(p,'reviewer','i2')


@pytest.mark.parametrize('bad',['current','gap','prompt','source','unreceived','request','out-of-order',
    'session','review-gate','author-gate','archive','test-version','used','ambiguous','changed-source',
    'dangling','marker-order','reused-tool','unresolved','no-later-author','spoof','non-http',
    'summary-error','unrejected','repeat-trial','different-round','missing-sidecar','zero-turn',
    'different-verdict','changed-reviewer','blank-summary','summary-many-turns','same-archive'])
def test_rejects_unproven_history(tmp_path,monkeypatch,bad):
    trial=bad in ('unrejected','different-verdict','repeat-trial','different-round',
                  'summary-error','zero-turn','blank-summary','summary-many-turns')
    p=setup_line(tmp_path,monkeypatch,(1,0) if trial else (1,1),trial)
    gatefile=p/'gates/i3-workspace.json'
    gatebody=json.loads(gatefile.read_text())
    stream=p/'rounds/reviewer-r2.jsonl'
    events=[json.loads(l)for l in stream.read_text().splitlines()]
    if bad=='current':(p/'IROUND').write_text('2')
    if bad=='gap':(p/'rounds/reviewer-r1.meta').unlink()
    if bad=='prompt':(p/'in/with-inbox-author-r2.txt').write_text('edited')
    if bad=='source':(p/'in/with-inbox-author-r2.source').write_text('edited')
    if bad=='unreceived':bind(p,'author',2,p/'in/i3.txt','review/i2-findings.md、i2-request.md\nwrong')
    if bad=='request':(p/'review/i2-request.md').write_text('changed')
    if bad=='out-of-order':os.utime(p/'review/i2-REVISE',(1,1))
    if bad=='session':(p/'session.author').write_text('reviewer-session')
    if bad=='review-gate':(p/'gates/i2-workspace.json').write_text('{}')
    if bad=='author-gate':gatebody['author']['prompt']='forged'
    if bad=='archive':(p/'p19-source/v1/payload/task.tar').write_text('other')
    if bad=='test-version':(p/'snap/i2/VERSION').write_text('v2')
    if bad=='used':(p/'public-trials'/digest(p/'p19-source/v1/payload/task.tar')).mkdir(parents=True)
    if bad=='ambiguous':(p/'review/i2-TRIAL').touch()
    if bad=='changed-source':(p/'in/with-inbox-reviewer-r1.source').write_text('different')
    if bad=='dangling':events.pop(2)
    if bad=='marker-order':(p/'rounds/transport.log').write_text('TRANSPORT group=reviewer-r1 retry=2\n')
    if bad=='reused-tool':
        events[1]['message']['content'][0]['id']='reviewer-r1-call'
        events[2]['message']['content'][0]['tool_use_id']='reviewer-r1-call'
    if bad=='unresolved':events[2]['message']['content'][0]['is_error']=True
    if bad=='no-later-author':gatebody['author']['tools']=0
    if bad=='spoof':gatebody['author']['tools']=2
    if bad=='non-http':events[-1]['api_error_status']=429
    if bad=='summary-error':events[-1]['is_error']=True
    if bad=='unrejected':(p/'gates/i2-rejected.txt').unlink()
    if bad=='different-verdict':(p/'gates/i2-rejected.txt').write_text('TRIAL granted\n')
    if bad=='missing-sidecar':(p/'in/with-inbox-author-r2.source').unlink()
    if bad=='changed-reviewer':(p/'session.reviewer').write_text('new-reviewer')
    if bad=='zero-turn':events[-1]['num_turns']=0
    if bad=='blank-summary':events[-1]['result']=' '
    if bad=='summary-many-turns':events[-1]['num_turns']=2
    if bad=='same-archive':
        gatebody['version']='v1'
        gatebody['binding']['archive_sha256']=digest(p/'p19-source/v1/payload/task.tar')
        (p/'snap/i3/VERSION').write_text('v1')
    if bad in ('repeat-trial','different-round'):
        archive=digest(p/'p19-source/v1/payload/task.tar')
        dump(p/'author-trials'/(archive+'.permit.json'),dict(archive_sha256=archive,version='v1',
             task=p.name,round=2 if bad=='repeat-trial' else 8))
    if bad in ('author-gate','no-later-author','spoof','same-archive'):
        dump(gatefile,gatebody)
        dump(p/'gates/i3-audit.json',dict(gate=digest(gatefile),reviewer_prior=2))
    write(stream,events)
    with pytest.raises((ValueError,FileNotFoundError)):
        evidence.history(p)
