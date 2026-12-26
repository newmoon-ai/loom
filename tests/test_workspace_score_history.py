from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import score_history as history
from workspace.package import save,sha


def score(n,passed,delivered=False):
    return dict(task='first',archive=str(n)*64,passed=passed,tests=3,reward=float(passed==3),
                trial=f'A{n}',replay=f'B{n}',delivered=delivered,superseded=not delivered,state='measured')


def gap(n,state):
    return dict(task='first',archive=str(n)*64,state=state,delivered=False,superseded=state=='interrupted')


def test_legitimate_zero_delivered_even_after_perfect_revision():
    a,b,c = gap(1,'interrupted'),score(2,3),score(3,2,True)
    result = history.summarize([a,b,c],4)
    assert a['first_started'] and not a['first_measured'] and 'reward' not in a
    assert b['first_measured'] and not b['first_started']
    assert not c['first_started'] and not c['first_measured']
    assert result['admissions']==4 and result['first_started']['measured']==0
    assert result['first_measured']['full']==result['delivered']['zero']==1
    assert result['all_attempts']==dict(started=3,measured=2,zero=1,full=1,delivered=1)
    assert result['interrupted']==1 and result['superseded']['full']==1


def test_unmeasured_has_no_reward_and_missing_lines_stay_in_denominator():
    metrics = history.summarize([gap(1,'running')],2)
    assert metrics['running']==1 and metrics['first_measured']['started']==0
    assert metrics['all_attempts']['zero']==0
    assert history.summarize([],2)['admissions']==2


@pytest.mark.parametrize('bad', [
    {'passed':True}, {'reward':True}, {'reward':0}, {'passed':-1},
    {'tests':3.0}, {'passed':4}, {'trial':'B1'}, {'state':'interrupted'},
    {'state':'pending'}, {'replay':''}
])
def test_inconsistent_measurement_is_never_counted(bad):
    record=score(1,3)
    record.update(bad)
    with pytest.raises(ValueError):
        history.summarize([record],1)


@pytest.mark.parametrize('bad', [dict(archive='1'*64),dict(trial='B1'),dict(replay='B1'),dict(task='first',delivered=True)])
def test_archives_and_trials_cannot_be_double_counted(bad):
    a,b = score(1,2,True),score(2,1)
    b.update(bad)
    with pytest.raises(ValueError):
        history.summarize([a,b],2)


def disposition_input(root):
    line=root/'local'/'one'
    line.mkdir(parents=True)
    key='3'*64
    g=dict(round=2,archive_sha256=key,version='v3')
    q=root/'acceptance/qa/one'/(key+'.json')
    q.parent.mkdir(parents=True)
    d=root/'acceptance/withdrawn/one'/key/'withdrawal.json'
    d.parent.mkdir(parents=True)
    return line,g,q,d


def test_review_and_withdrawals_only_export_hashes(tmp_path):
    p,g,f,d=disposition_input(tmp_path)
    payload=dict(task='one',version='v3',archive=g['archive_sha256'],issue=8)
    save(f,dict(payload,reason='sensitive details'))
    assert history.disposition(tmp_path,p,g,False,True)['disposition']=='review_hold'
    save(d,dict(payload,finding=sha(f),exported=False))
    result=history.disposition(tmp_path,p,g,False,True)
    assert result==dict(disposition='withdrawn',issue=8,formerly_exported=False,
                        finding_sha256=sha(f),withdrawal_sha256=sha(d))
    with pytest.raises(ValueError):
        history.disposition(tmp_path,p,g,True,False)
    f.write_text(f.read_text()+' ')
    with pytest.raises(ValueError):
        history.disposition(tmp_path,p,g,False,True)


def test_wrong_review_not_attributed_to_new_package(tmp_path):
    p,g,f,d=disposition_input(tmp_path)
    (p/'review').mkdir()
    (p/'review/i3-REVISE').write_text('revision')
    response=p/'review/i3-request.md'
    response.write_text('review of '+('7'*64))
    assert history.disposition(tmp_path,p,g,False,True)['disposition']=='superseded_without_reason'
    response.write_text('request '+g['archive_sha256']+' hidden comments')
    r=history.disposition(tmp_path,p,g,False,True)
    assert r['disposition']=='reviewer_revision' and 'hidden' not in repr(r)
    assert history.disposition(tmp_path,p,g,True,False)=={'disposition':'delivered'}


def test_missing_finding_is_ambiguous(tmp_path):
    p,g,f,d=disposition_input(tmp_path)
    save(d,{})
    with pytest.raises(ValueError):
        history.disposition(tmp_path,p,g,False,True)


def test_invalid_stamp():
    with pytest.raises(ValueError):
        history.stamp('2026-01-02T03:04:05')
    assert history.stamp('2026-01-02T03:04:05+00:00').tzinfo


def test_history_does_not_change_acceptance_or_headers(tmp_path,monkeypatch):
    entries=[dict(adapter='a',accepted=False),dict(adapter='b',accepted=True)]
    monkeypatch.setattr(history,'line_history',lambda r,i: [] if not i['accepted'] else
                        [dict(score(1,0,True),adapter='b')])
    data=history.build(tmp_path,entries)
    assert data['totals']['b']['delivered']['zero']==1
    assert data['totals']['a']['all_attempts']['started']==0
    assert data['totals']['total']['admissions']==2 and entries[1]==dict(adapter='b',accepted=True)
    with pytest.raises(ValueError):
        history.build(tmp_path,entries,True)


def test_old_withdrawal_without_explicit_flag_requires_full_delivery(tmp_path,monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setitem(sys.modules,'p19_emit',SimpleNamespace(file_set=lambda p: {'task.tar':'a'*64}))
    past=dict(prior={'files':{'task.tar':'a'*64}})
    with pytest.raises(ValueError):
        history.previous_export(tmp_path,past,'x','a'*64)
    (tmp_path/'DELIVERED').write_text('i4 prior '+'a'*64)
    save(tmp_path/'receipt.json',dict(task='x',archive='a'*64,files=past['prior']['files']))
    (tmp_path/'delivery').mkdir()
    assert history.previous_export(tmp_path,past,'x','a'*64) is True
    with pytest.raises(ValueError):
        history.previous_export(tmp_path,dict(past,exported=False),'x','a'*64)
    with pytest.raises(ValueError):
        history.previous_export(tmp_path,past,'x','b'*64)


def stopped(root,monkeypatch):
    from workspace import trial
    line,g,f,d=disposition_input(root)
    folder=line/'public-trials'/g['archive_sha256']
    folder.mkdir(parents=True)
    save(f,dict(task=line.name,version='v3',issue=57,archive=g['archive_sha256'],reason='personal note'))
    save(folder/'controls.json',dict(proof=True))
    monkeypatch.setattr(trial,'controls',lambda *args: dict(proof=True))
    start=dict(permit=g,at='2000-01-01T00:00:00+00:00',harbor='test')
    event=dict(phase='pre-solve',exception='PreSolveReviewHold',at='2100-01-01T00:00:00+00:00')
    return line,folder,f,start,event


@pytest.mark.parametrize('bad',['session','feedback','score','solve','no-finding','no-controls','altered','case','failure'])
def test_exact_pre_solve_review_requires_credible_controls(tmp_path,monkeypatch,bad):
    line,folder,f,start,event=stopped(tmp_path,monkeypatch)
    def inspect():
        return history.interruption(tmp_path,line,folder,start,{},event)
    report=inspect()
    assert report['pre_solve_review']=='confirmed' and report['finding_sha256']==sha(f)
    assert 'personal' not in str(report) and 'reward' not in report
    if bad=='session':(folder/'session').mkdir()
    if bad=='feedback':(folder/'feedback.json').touch()
    if bad=='score':(folder/'finished.json').touch()
    if bad=='solve':event['phase']='solver-or-regrade'
    if bad=='no-finding':f.unlink()
    if bad=='no-controls':(folder/'controls.json').unlink()
    if bad=='altered':(folder/'controls.json').write_text('{}')
    if bad=='case':f.write_text(f.read_text().replace('v3','v4'))
    if bad=='failure':event['first_failure']='nop'
    with pytest.raises(ValueError):inspect()


def test_old_value_error_keeps_uncertain_attribution(tmp_path,monkeypatch):
    line,folder,f,start,event=stopped(tmp_path,monkeypatch)
    def inspect(**extra):
        obj=dict(event,exception='ValueError')
        obj.update(extra)
        return history.interruption(tmp_path,line,folder,start,{},obj)
    assert inspect()['pre_solve_review']=='associated'
    for state in [dict(at='2001-01-01T00:00:00+00:00'),dict(phase='oracle'),
                  dict(exception='AgentTimeoutError'),dict(first_failure='solve')]:
        assert 'pre_solve_review' not in inspect(**state)
    (folder/'session').mkdir()
    assert 'pre_solve_review' not in inspect()


def test_operator_hold_has_dedicated_non_scoring_label(tmp_path,monkeypatch):
    from workspace import trial,diagnostics
    line,folder,f,start,event=stopped(tmp_path,monkeypatch)
    monkeypatch.setattr(trial,'review_record',lambda *args: f)
    with pytest.raises(trial.PreSolveReviewHold) as signal:
        trial.check_available(line,folder.name)
    report=diagnostics.incident(folder,'pre-solve',signal.value,'now')
    assert report['exception']=='PreSolveReviewHold'
    assert 'personal' not in str(report)
