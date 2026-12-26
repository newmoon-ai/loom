from pathlib import Path
import json
import os
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_activity
from workspace import candidate_activity as obs


def output(p,case='sample-secret',role='author',direct=False):
    base=p/('work/probe' if role=='author' else 'review/ws')
    if not direct:base=base/'private-harness'
    f=base/'evidence/d4'/case/'run.txt'
    f.parent.mkdir(parents=True,exist_ok=True)
    return f


OK=b'command=not-to-display\ntest_sh_rc=0 secs=819 reward=0\n'


def test_two_snapshots_preserve_privacy_and_failures(tmp_path):
    p=output(tmp_path)
    p.write_bytes(OK)
    first=obs.observe(tmp_path,'d4','author')
    assert first['counts']==dict(closed=1,nonzero_exit=0,reported_seconds=819)
    assert first['last_close_mtime']==p.stat().st_mtime
    q=output(tmp_path,'another')
    q.write_bytes(b'test_sh_rc=124 secs=27 reward=0')
    mid=obs.observe(tmp_path,'d4','author',first)
    assert mid['counts']['unfinished']==1 and mid['change']=='unchanged'
    with q.open('ab') as f:f.write(b'\n')
    nxt=obs.observe(tmp_path,'d4','author',mid)
    assert nxt['change']=='added' and nxt['net_closed']==1
    assert nxt['counts']==dict(closed=2,nonzero_exit=1,reported_seconds=846)
    assert not any(t in json.dumps(nxt) for t in ['sample-secret','private-harness','not-to-display','reward'])
    assert p.read_bytes()==OK
    p.write_bytes(OK.replace(b'819',b'801'))
    new=obs.observe(tmp_path,'d4','author',nxt)
    assert new['change']=='changed' and 'net_closed' not in new
    p.unlink()
    assert obs.observe(tmp_path,'d4','author',new)['change']=='read_again'
    assert obs.observe(tmp_path,'d5','author',new)['change']=='first_sample'
    assert obs.observe(tmp_path,'d4','reviewer',new)['counts']=={}


def test_per_role_and_direct_directory(tmp_path):
    output(tmp_path,role='reviewer',direct=True).write_bytes(OK)
    assert obs.observe(tmp_path,'d4','reviewer')['counts']['closed']==1
    assert obs.observe(tmp_path,'d4','author')['counts']=={}
    for s in ('i4','d../x','d2/..','d0',None):
        assert obs.observe(tmp_path,s,'reviewer') is None
    assert obs.observe(tmp_path,'d4','other') is None


@pytest.mark.parametrize('bad',['fifo','link','hard','long','repeat','range','directory'])
def test_private_probe_file_boundaries(tmp_path,bad):
    f=output(tmp_path)
    outside=tmp_path/'outer'
    outside.write_bytes(OK)
    if bad=='fifo':os.mkfifo(f)
    elif bad=='link':f.symlink_to(outside)
    elif bad=='hard':os.link(outside,f)
    elif bad=='long':f.write_bytes(b'x'*8193+OK)
    elif bad=='repeat':f.write_bytes(OK+OK)
    elif bad=='range':f.write_bytes(b'test_sh_rc=0 secs=90000\n')
    else:f.mkdir()
    r=obs.observe(tmp_path,'d4','author')
    assert r['change']=='read_again' and r['counts']=={'unknown':1}
    assert outside.read_bytes()==OK


def test_directory_limits_and_symlinks(tmp_path,monkeypatch):
    f=output(tmp_path)
    f.write_bytes(OK)
    f.parent.rename(tmp_path/'outer')
    f.parent.symlink_to(tmp_path/'outer',target_is_directory=True)
    assert not obs.observe(tmp_path,'d4','author')['counts']
    output(tmp_path,'next').write_bytes(OK)
    monkeypatch.setattr(obs,'_MAX_RECORDS',1)
    assert obs.observe(tmp_path,'d4','author')['counts']==dict(limited=1)


def test_progress_is_distinct_from_role_and_grade(tmp_path):
    p=tmp_path/'lines'/'test'
    p.mkdir(parents=True)
    (p/'STATE').write_text('RUNNING d4 author')
    rows=[dict(task='test',path='lines/test')]
    r=p19_activity.report(tmp_path,rows,'abc')
    assert 'candidate_runs' not in r['items'][0]
    a=p19_activity.report(tmp_path,rows,'abc',candidate_runs=True)
    output(p).write_bytes(OK)
    r=p19_activity.report(tmp_path,rows,'abc',a,candidate_runs=True)
    assert r['items'][0]['candidate_runs']['net_closed']==1
    assert r['items'][0]['observation']=='read_again'
    assert not r['items'][0]['trial']
