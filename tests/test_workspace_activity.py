from pathlib import Path
import hashlib
import json
import os
import sys
import time

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_activity as act


def log(path,*rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('ab') as out:
        for record in rows:out.write(json.dumps(record).encode()+b'\n')


def call(i,input_text='sensitive-command-123',sid='session'):
    return dict(type='assistant',session_id=sid,timestamp='2025-03-01T10:01:05Z',
                message=dict(content=[dict(type='tool_use',name='Bash',id=str(i),input={'command':input_text})]))


def reply(i,error=False,sid='session'):
    return dict(type='user',session_id=sid,timestamp='2025-03-01T10:01:09Z',
                message=dict(content=[dict(type='tool_result',is_error=error,tool_use_id=str(i),content='sensitive-return')]))


def line(root):
    t='p19-06-test__demo'
    p=root/'local'/'lane'/'lines'/t;p.mkdir(parents=True)
    (p/'STATE').write_text('RUNNING i2 auditor extra-private')
    return p,p/'rounds'/'reviewer-r3.jsonl',[dict(task=t,path=p.relative_to(root).as_posix())]


def test_trace_correlates_without_text(tmp_path):
    p=tmp_path/'a'
    log(p,call(1),reply(1,True,'different'),reply(1),reply(1),call(2))
    t=act.events(p,time.time())
    assert t['counts']=={'messages':3,'calls':2,'returns':1}
    assert t['open_in_tail']==1 and t['unmatched_returns']==2
    assert t['last_at']==1740823265
    assert 'sensitive' not in json.dumps(t) and 'session' not in json.dumps(t)
    with p.open('ab') as f:f.write(b'{"type":"assistant"')
    assert act.events(p,time.time())['incomplete']==1


def test_identical_errors_are_diagnostic_only(tmp_path):
    p,f,roster=line(tmp_path)
    log(f,call('zero'),reply('zero'))
    start=act.report(tmp_path,roster,'cohort')
    for i in range(3):log(f,call(i),reply(i,True))
    retry=act.report(tmp_path,roster,'cohort',start)
    assert retry['observations']=={'repeated_errors':1}
    log(f,call('new','different'),reply('new',True))
    new=act.report(tmp_path,roster,'cohort',retry)
    assert new['observations']=={'role_event':1}
    stored=new['items'][0]['role_log']
    assert stored['identical_error_run']==3 and stored['latest_identical_errors']==1
    assert 'sensitive' not in json.dumps(new) and 'extra-private' not in json.dumps(new)
    with pytest.raises(Exception):act.report(tmp_path,roster,'wrong',start)


def test_progress_does_not_count_as_completed_call(tmp_path,monkeypatch):
    monkeypatch.setattr(act,'process',lambda _:dict(pid=3,start=1,cpu_ticks=1))
    p,f,roster=line(tmp_path)
    log(f,call(1))
    a=act.report(tmp_path,roster,'cohort')
    log(f,dict(type='tool_progress',elapsed_time_seconds=600),dict(type='system'))
    b=act.report(tmp_path,roster,'cohort',a)
    assert b['observations']=={'log_only':1}
    assert b['items'][0]['role_log']['heartbeats']==1
    assert act.report(tmp_path,roster,'cohort',b)['observations']=={'unchanged':1}
    log(f,reply(1))
    assert act.report(tmp_path,roster,'cohort',b)['observations']=={'role_event':1}
    (p/'STATE').write_text('RUNNING i3 author')
    assert act.report(tmp_path,roster,'cohort',b)['observations']=={'phase_changed':1}
    (p/'STATE').write_text('IDONE i3 audited=READY')
    assert act.report(tmp_path,roster,'cohort',b)['observations']=={'outside_role':1}


def test_trial_and_nested_role_are_distinct(tmp_path):
    p,f,roster=line(tmp_path)
    log(f,call(1))
    q=p/'public-trials'/('a'*64)
    log(q/'started.json',{})
    root=q/'session/solve/job/pkg__id'
    g=root/'agent/claude-code.txt'
    log(g,call('solver'))
    a=act.report(tmp_path,roster,'cohort')
    log(f,dict(type='tool_progress'))
    log(g,reply('solver'))
    b=act.report(tmp_path,roster,'cohort',a)
    assert b['observations']=={'solver_event':1}
    log(root/'result.json',{})
    c=act.report(tmp_path,roster,'cohort',b)
    assert c['observations']=={'trial_changed':1}
    log(q/'interruption.json',dict(exception='sensitive'))
    d=act.report(tmp_path,roster,'cohort',c)
    assert d['items'][0]['trial']==[] and d['observations']=={'trial_changed':1}


@pytest.mark.parametrize('bad',['symlink','hardlink','fifo','missing'])
def test_unsafe_input_is_inconclusive(tmp_path,bad):
    p,f,roster=line(tmp_path)
    f.parent.mkdir()
    target=tmp_path/'secret';target.write_text('sensitive')
    if bad=='symlink':f.symlink_to(target)
    if bad=='hardlink':os.link(target,f)
    if bad=='fifo':os.mkfifo(f)
    if bad=='missing':(p/'STATE').unlink()
    row=act.report(tmp_path,roster,'cohort')['items'][0]
    assert row['observation']=='read_again'
    assert 'sensitive' not in json.dumps(row)


def test_bounded_tail_and_partial_cut(tmp_path,monkeypatch):
    monkeypatch.setattr(act,'LIMIT',1024)
    f=tmp_path/'t'
    log(f,call(1))
    a=act.events(f,time.time())
    log(f,dict(type='system',note='x'*5000))
    b=act.events(f,time.time())
    assert b['clipped'] and act.stream_changes(a,b)=='incomplete'
    log(f,call(3),reply(3))
    c=act.events(f,time.time())
    assert act.stream_changes(b,c)=='event'
    assert c['counts']['returns']==1 and c['last_end']==f.stat().st_size


def test_state_change_while_reading(tmp_path,monkeypatch):
    p,f,roster=line(tmp_path)
    log(f,call(1))
    def change(_):
        (p/'STATE').write_text('RUNNING i3 author')
    monkeypatch.setattr(act,'process',change)
    assert act.report(tmp_path,roster,'cohort')['observations']=={'read_again':1}


def test_cli_pins_prior_does_not_rewrite_or_inspect_output_as_work(tmp_path,monkeypatch):
    p,f,r=line(tmp_path)
    log(f,call(1))
    monkeypatch.setattr(act,'ENGINE',tmp_path/'engine')
    c=tmp_path/'cohort.json';c.write_text(json.dumps(r))
    digest=lambda x:hashlib.sha256(x.read_bytes()).hexdigest()
    a=tmp_path/'a.json';b=tmp_path/'b.json'
    def run(out,*args):
        monkeypatch.setattr(sys,'argv',['p19_activity',str(c),'--sha256',digest(c),'--out',str(out),*map(str,args)])
        act.main()
    before=digest(f);mask=os.umask(0o022)
    try:
        run(a)
        assert not a.stat().st_mode & 0o077
        with pytest.raises(Exception):run(a)
        with pytest.raises(Exception):run(p/'bad.json')
        with pytest.raises(Exception):run(b,'--previous',a,'--previous-sha256','bad')
        run(b,'--previous',a,'--previous-sha256',digest(a))
        assert json.loads(b.read_text())['previous_sha256']==digest(a)
        assert digest(f)==before
    finally:os.umask(mask)


def test_cli_outcome_is_not_a_harbor_result(tmp_path):
    p,f,roster=line(tmp_path)
    log(f,call(1))
    q=p/'public-trials'/('b'*64)
    log(q/'started.json',{})
    root=q/'session/solve/job/pkg__id'
    g=root/'agent/claude-code.txt'
    log(g,call('solver'),reply('solver'),
        dict(type='result',is_error=False,subtype='success',result='sensitive-output'))
    v=root/'verifier/verifier.log'
    a=act.report(tmp_path,roster,'cohort')
    def arm(r):return r['items'][0]['trial'][0]['arms'][0]
    assert arm(a)['events']['cli_result']=='success'
    assert not arm(a)['result'] and arm(a)['verifier_log'] is None
    log(v,dict(test='sensitive-check'))
    b=act.report(tmp_path,roster,'cohort',a)
    assert arm(b)['verifier_log']['bytes']==v.stat().st_size
    assert arm(b)['events']['cli_result']=='success' and not arm(b)['result']
    assert 'sensitive' not in json.dumps(b) and 'trial_changed' not in b['observations']
    log(g,call('resumed'))
    c=act.report(tmp_path,roster,'cohort',b)
    assert arm(c)['events']['cli_result'] is None
    log(root/'result.json',{})
    assert arm(act.report(tmp_path,roster,'cohort',c))['result']


@pytest.mark.parametrize('bad,kind,want',[(True,'success','error'),(False,'other','unknown'),
                                         (None,'success','unknown'),('no','success','unknown')])
def test_terminal_marker_requires_explicit_status(tmp_path,bad,kind,want):
    g=tmp_path/'out'
    log(g,dict(type='result',is_error=bad,subtype=kind))
    assert act.events(g,time.time())['cli_result']==want
    log(g,dict(type='tool_progress'))
    assert act.events(g,time.time())['cli_result'] is None
    log(g,dict(type='result',is_error=False,subtype='success'))
    with g.open('ab') as out:out.write(b'{"type": "user"')
    assert act.events(g,time.time())['cli_result'] is None


def test_verifier_log_never_follows_a_link(tmp_path):
    tmp_path=tmp_path.resolve()
    target=tmp_path/'regular'
    target.touch()
    v=tmp_path/'verifier/verifier.log'
    v.parent.mkdir()
    v.symlink_to(target)
    with pytest.raises(ValueError):act.verifier_activity(tmp_path,time.time())
    v.unlink()
    v.touch()
    assert act.verifier_activity(tmp_path,0)==dict(bytes=0,modified_ago_sec=None)
