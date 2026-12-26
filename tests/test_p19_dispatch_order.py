from pathlib import Path
import os
import runpy

import pytest


@pytest.fixture
def key(tmp_path, monkeypatch):
    monkeypatch.setenv('P',str(tmp_path))
    return runpy.run_path(str(Path(__file__).resolve().parents[1]/'core/tools/loomd.py'))['p19_dispatch_order']


def line(base,name,state,age=0,n=0):
    p=base/name
    p.mkdir()
    (p/'STATE').write_text(state)
    (p/'IROUND').write_text(str(n))
    os.utime(p/'STATE',(200000-age,)*2)
    return str(p)


def test_same_class_uses_wait_time_and_stable_tie_break(tmp_path,key):
    z=line(tmp_path,'z','IDONE i15 check=PASS workspace=PASS rc=0',700,15)
    a=line(tmp_path,'a','IDONE i1 check=PASS',15,1)
    b=line(tmp_path,'b','IDONE i5 check=PASS',15,5)
    assert key(z,200000)<key(a,200000)<key(b,200000)


def test_older_permit_and_released_draft_move_ahead(tmp_path,key):
    final=line(tmp_path,'a','IDONE i15 check=PASS',10,15)
    permit=line(tmp_path,'x','IDONE i14 audited=TRIAL rc=0',5400,14)
    released=line(tmp_path,'y','DONE d2 reviewed=CONVERGED station-released=i7',6200,6)
    revision=line(tmp_path,'b','IDONE i3 audited=REVISE rc=0',30,3)
    new=line(tmp_path,'c','NEW',20000)
    assert key(permit,200000)<key(final,200000)<key(released,200000)<key(new,200000)<key(revision,200000)


def test_only_order_is_computed(tmp_path,key):
    z=line(tmp_path,'z','IDONE i1 audited=TRIAL rc=0',1,1)
    a=line(tmp_path,'a','IDONE i1 check=PASS',1,1)
    new=str(tmp_path/'missing')
    before={f:f.read_bytes() for f in tmp_path.rglob('*') if f.is_file()}
    assert key(a,200000)<key(z,200000)<key(new,200000)
    assert before=={f:f.read_bytes() for f in tmp_path.rglob('*') if f.is_file()}


def test_interrupted_implementation_review_keeps_verdict_priority(tmp_path, key):
    retry = line(tmp_path, 'retry', 'IDONE i5 audited=NOVERDICT rc=1', 42, 5)
    new = line(tmp_path, 'new', 'NEW', 8000)
    permit = line(tmp_path, 'permitted', 'IDONE i2 audited=TRIAL rc=0', 620, 2)
    assert key(retry, 200000) < key(permit, 200000) < key(new, 200000)
    assert not list((tmp_path / 'retry').glob('.attempts-*'))


def test_interrupted_candidate_review_is_still_outstanding(tmp_path, key):
    retry = line(tmp_path, 'retry', 'DONE d3 reviewed=NOVERDICT rc=1', 10)
    author = line(tmp_path, 'author', 'DONE d2 check=PASS', 10)
    revision = line(tmp_path, 'revision', 'DONE d2 reviewed=REVISE rc=0', 20)
    assert key(retry, 200000)[0] == key(author, 200000)[0]
    assert key(retry, 200000) < key(revision, 200000)


@pytest.mark.parametrize('round_id', ['i1', 'd1', 'i12'])
def test_first_confirmed_failed_author_can_resume_behind_final_review(tmp_path, key, round_id):
    final = line(tmp_path, 'a', 'IDONE i1 check=PASS', 1, 1)
    retry = line(tmp_path, 'b', f'FAILED {round_id} rc=1 no-report 2026-03-01 02:00:00', 12)
    work = line(tmp_path, 'c', 'DONE d1 reviewed=CONVERGED rc=0', 3800)
    new = line(tmp_path, 'd', 'NEW', 19800)
    assert key(final, 200000) < key(retry, 200000) < key(new, 200000) < key(work, 200000)
    assert not (Path(retry) / '.retries').exists()
    (Path(retry) / '.retries').write_text('1')
    assert key(new, 200000) < key(retry, 200000)
    assert (Path(retry) / '.retries').read_text() == '1'


@pytest.mark.parametrize('state', ['FAILED i1 rc=1', 'FAILED d1 rc=0 no-report',
                                   'FAILED i1 rc=137 no-report', 'FAILED x1 rc=1 no-report',
                                   'FAILED i0 rc=1 no-report', 'RUNNING i1 author'])
def test_unknown_or_unconfirmed_exit_cannot_take_retry_priority(tmp_path, key, state):
    uncertain = line(tmp_path, 'a', state, 17)
    new = line(tmp_path, 'b', 'NEW', 8000)
    assert key(new, 200000) < key(uncertain, 200000)


def test_two_hour_wait_joins_ordinary_backlog_but_preserves_permits(tmp_path, key):
    ready = line(tmp_path, 'a', 'IDONE i2 audited=TRIAL rc=0', 8, 2)
    old = line(tmp_path, 'b', 'NEW', 7200)
    other = line(tmp_path, 'c', 'IDONE i1 audited=REVISE rc=0', 3600, 1)
    younger = line(tmp_path, 'd', 'NEW', 7199)
    older = line(tmp_path, 'e', 'DONE d2 reviewed=CONVERGED rc=0', 7400)
    assert key(ready, 200000) < key(older, 200000) < key(old, 200000)
    assert key(old, 200000) < key(other, 200000) < key(younger, 200000)
    assert key(younger, 200001) < key(other, 200001)
