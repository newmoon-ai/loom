from pathlib import Path
import json
import os
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_activity as act
from workspace import selftest_time as checks


def timer(step, seconds=0.1, rc=0):
    return json.dumps(dict(step=step,elapsed=seconds,exit_code=rc)).encode()+b'\n'


START=timer('run')
CLOSE=timer('stop')
TEST=timer('/tests/test.sh',2.4)
PASS=START+timer('cp')+TEST+CLOSE
H='9'*64
AUTHOR='work/p19-probes'
AUDITOR='review/ws/p19-probes'


def path(line,r=AUTHOR,n=1,arm='check',suffix=''):
    name='direct-v'+str(n)+'-'+H if arm!='check' else 'example-v'+str(n)+'-'+H+'-'+'e'*64
    p=line/r/(name+suffix)/arm/'docker.steps.jsonl'
    p.parent.mkdir(parents=True,exist_ok=True)
    return p


def test_opt_in_and_separate_from_activity(tmp_path):
    p=tmp_path/'local/lines/p19-01-a__b'
    p.mkdir(parents=True)
    (p/'STATE').write_text('IDONE i2')
    records=[dict(task=p.name,path=str(p.relative_to(tmp_path)))]
    f=path(p)
    f.write_bytes(PASS)
    no=act.report(tmp_path,records,'pin')
    assert 'private_checks' not in no['items'][0]
    a=act.report(tmp_path,records,'pin',no,check_times=True)
    assert a['items'][0]['private_checks']['author']['change']=='first_sample'
    path(p,AUDITOR).write_bytes(PASS)
    path(p,arm='oracle').write_bytes(START+timer('/solution/solve.sh')+TEST+CLOSE)
    b=act.report(tmp_path,records,'pin',a,check_times=True)
    arm=b['items'][0]['private_checks']
    assert arm['author']['counts']==dict(complete=2,example=1,direct=1)
    assert arm['author']['seconds']==dict(start=.2,stop=.2,copy=.1,judge=4.8,solution=.1)
    assert arm['reviewer']['counts']==dict(complete=1,example=1)
    assert all(r['net_complete']==1 and r['change']=='added' for r in arm.values())
    assert b['observations']==a['observations']==no['observations']=={'outside_role':1}
    rendered=json.dumps(arm)
    assert H not in rendered and 'p19-probes' not in rendered and 'docker' not in rendered
    assert f.read_bytes()==PASS


def test_separate_interrupted_nonjudge_and_failures(tmp_path):
    path(tmp_path,n=1,suffix='-owner').write_bytes(PASS)
    path(tmp_path,n=2,arm='nop',suffix='-storage').write_bytes(START+CLOSE)
    path(tmp_path,n=3).write_bytes(START+TEST)
    path(tmp_path,n=4,suffix='-readback').write_bytes(START+timer('cp',1,None)+CLOSE)
    path(tmp_path,n=5).write_bytes(START+timer('exec',1,72)+CLOSE)
    f=path(tmp_path,n=6)
    f.write_bytes(PASS[:-1])
    r=checks.observe(tmp_path)
    assert r['author']['counts']==dict(complete=1,example=1,no_judge=1,unfinished=2,failed=2)
    assert r['author']['seconds']['judge']==2.4
    f.write_bytes(START+TEST)
    assert checks.observe(tmp_path,r)['author']['change']=='changed'
    f.write_bytes(PASS)
    n=checks.observe(tmp_path,r)
    assert n['author']['net_complete']==1 and n['reviewer']['change']=='unchanged'
    f.unlink()
    assert checks.observe(tmp_path,n)['author']['change']=='read_again'


@pytest.mark.parametrize('bad', [
    PASS+PASS, START+TEST+TEST+CLOSE, TEST+CLOSE,
    START+b'{bad\n',START+b'{"step":"exec","step":"cp","exit_code":0,"elapsed":1}\n',
    timer('credential-like-private-text'), timer('cp',True), timer('cp',-2),
    timer('exec',float('inf')),timer('cp',rc=False),timer('run')*257,
    b'a'*(checks._LIMIT+1)+b'\n',
])
def test_bad_timers_do_not_leak_or_count(tmp_path,bad):
    path(tmp_path).write_bytes(bad)
    info=checks.observe(tmp_path)
    assert info['author']['counts']=={'unknown':1}
    assert info['author']['change']=='incomplete'
    assert 'credential-like-private-text' not in json.dumps(info)


@pytest.mark.parametrize('kind',['fifo','symlink','hardlink','probe_link','parent_link'])
def test_nonregular_timers(tmp_path,kind):
    line=tmp_path/'line';p=path(line)
    x=tmp_path/'other'
    x.write_bytes(PASS)
    if kind=='symlink':p.symlink_to(x)
    elif kind=='hardlink':p.hardlink_to(x)
    elif kind=='fifo':os.mkfifo(p)
    else:
        p.write_bytes(PASS)
        parent=p.parent.parent if kind=='probe_link' else line/'work'
        target=tmp_path/'private'
        parent.rename(target)
        parent.symlink_to(target)
    result=checks.observe(line)
    assert result['author']['change']=='incomplete'
    assert result['author']['seconds']=={}


def test_bounded_folder_and_unrelated_paths(tmp_path,monkeypatch):
    x=tmp_path/AUTHOR/'not-an-engine-probe/check/docker.steps.jsonl'
    x.parent.mkdir(parents=True);x.write_bytes(PASS)
    assert checks.observe(tmp_path)['author']['counts']=={}
    path(tmp_path).write_bytes(PASS)
    monkeypatch.setattr(checks,'_MAX_ENTRIES',1)
    rec=checks.observe(tmp_path)['author']
    assert rec['change']=='incomplete' and rec['counts']=={'limited':1}


def test_no_faked_progress_when_unreadable(tmp_path):
    f=path(tmp_path)
    f.write_bytes(b'{}\n')
    x=checks.observe(tmp_path)
    f.write_bytes(PASS)
    assert checks.observe(tmp_path,x)['author']['change']=='read_again'
