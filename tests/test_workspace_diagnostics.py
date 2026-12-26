from pathlib import Path
import json
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace import diagnostics as diag


@pytest.mark.parametrize('role,where,root',[('author','work','work'),('auditor','review','review/ws')])
def test_diagnostics_scoped_and_before_permit_only(tmp_path,monkeypatch,role,where,root):
    line=tmp_path/'line'
    for k in ('work','review','author-trials'):
        (line/k).mkdir(parents=True)
    (line/'STATE').write_text('RUNNING i1 '+role+' now\n')
    ident='c'*64
    with pytest.raises(ValueError):diag.destination(line,'v1',ident)
    monkeypatch.chdir(line/where)
    expect=line/root/'p19-probes'/('v1-'+ident)
    assert diag.destination(line,'v1',ident)==expect
    assert not expect.exists()
    (line/'author-trials'/(ident+'.permit.json')).touch()
    with pytest.raises(ValueError,match='formal evidence'):diag.destination(line,'v1',ident)


@pytest.mark.parametrize('mismatch',[True,False])
def test_diag_preserves_case_differences_and_never_calls_model(tmp_path,monkeypatch,mismatch,capsys):
    archive=tmp_path/'sample'
    archive.write_text('unit test')
    binding=dict(archive_sha256=diag.sha(archive),task_name='test/sample')
    root=tmp_path/'operator-log'
    calls=[]
    def control(src,dest,agent):
        assert src==archive and dest==root/'jobs'/agent
        calls.append(agent)
        (dest/'agent').mkdir(parents=True)
        if agent=='oracle':(dest/'agent/oracle.txt').write_text('unit test output')
        (dest/'verifier').mkdir()
        (dest/'verifier/verifier.log').write_text("run ['app', '/tmp/invalid-job.json'] exit 2 stdout '' stderr ''\n")
    def results(dest,b,agent,version):
        assert version=='0.23.0' and binding==b
        is_ref=agent=='oracle'
        return dest,dict(reward=int(is_ref),tests=1,passed=int(is_ref),task_checksum='abc',trial=agent,
                         test_results=[dict(name='other' if (not is_ref and mismatch) else 'same')])
    monkeypatch.setattr(diag.harbor,'version',lambda:'0.23.0')
    monkeypatch.setattr(diag.harbor,'control',control)
    monkeypatch.setattr(diag.runner,'measurement',results)
    monkeypatch.setattr(diag.runner,'single',lambda *args:pytest.fail('unexpected solver'))
    if mismatch:
        with pytest.raises(ValueError,match='different oracle'):diag.controls(archive,root,binding)
        assert json.loads((root/'different-cases.json').read_text())=={'only_oracle':['same'],'only_nop':['other']}
        assert not (root/'report.json').exists()
    else:
        report=diag.controls(archive,root,binding)
        assert report['signable'] is False
        assert report['oracle']==1 and report['nop']==0
    with pytest.raises(ValueError,match='diagnostic exists'):diag.controls(archive,root,binding)
    assert calls==['oracle','nop'] and not (root/'session').exists() and not (root/'rollout').exists()
    assert capsys.readouterr().err.count('次路径带有可能暗示预期的词')==1


def test_original_failures_are_distinct_even_if_the_last_phase_overwrites_the_context(tmp_path):
    for arm in ('oracle','nop'):
        folder=tmp_path/'jobs'/arm/'job/pkg__abc'
        (folder/'verifier').mkdir(parents=True)
        (folder/'result.json').write_text(json.dumps(dict(exception_info=dict(
            exception_type='RewardFileNotFoundError',exception_message='do not expose'))))
        (folder/'verifier/invalid.json').write_text(json.dumps(dict(invalid_reason='RuntimeError',detail='do not expose')))
    r=diag.incident(tmp_path,'nop',ValueError('do not expose'),'now')
    assert r['first_failure']=='oracle' and r['phase']=='nop' and r['exception']=='ValueError'
    assert list(r['failures'])==['oracle','nop']
    for outcome in r['failures'].values():
        assert outcome['exception']=='RewardFileNotFoundError' and outcome['invalid']=='RuntimeError'
        assert len(outcome['invalid_sha256'])==len(outcome['exception_sha256'])==64
    assert 'do not expose' not in json.dumps(r)


def test_solver_timeout_with_reward_gets_a_diagnostic_without_retry(tmp_path):
    folder=tmp_path/'session/solve/job/pkg__a'
    (folder/'verifier').mkdir(parents=True)
    (folder/'verifier/reward.txt').write_text('0')
    (folder/'result.json').write_text(json.dumps(dict(exception_info=dict(exception_type='AgentTimeoutError'))))
    event=diag.incident(tmp_path,'solver-or-regrade',ValueError(),'now')
    assert event['first_failure']=='solve'
    assert event['failures']['solve']['exception']=='AgentTimeoutError'
    assert not (tmp_path/'session/eval').exists()


def test_broken_diagnostics_cannot_replace_or_disclose_the_original_error(tmp_path,monkeypatch):
    folder=tmp_path/'session/eval/job/pkg__a'
    (folder/'verifier').mkdir(parents=True)
    (folder/'result.json').write_text('not json')
    (folder/'verifier/invalid.json').write_text(json.dumps({'invalid_reason':'unsafe error text'}))
    first=diag.incident(tmp_path,'solver-or-regrade',ValueError('unsafe error text'),'now')
    assert first['failures']['eval']['exception']=='unreadable'
    assert first['failures']['eval']['invalid']=='other'
    assert 'unsafe' not in json.dumps(first)
    def unavailable(job):
        raise OSError('unsafe')
    monkeypatch.setattr(diag,'stage_failure',unavailable)
    r=diag.incident(tmp_path,'nop',ValueError('unsafe'),'now')
    assert (r['exception'],r['phase'])==('ValueError','nop')
    assert 'unsafe' not in json.dumps(r)
