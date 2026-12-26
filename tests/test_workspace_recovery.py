from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import evidence,package,runner,harbor


def test_recovery_is_bound_to_solve_and_both_receipts(tmp_path):
    line=tmp_path/'local/lanes/01/lines/case'
    home=line/'public-trials'/'hash'
    work=home/'session'
    work.mkdir(parents=True)
    package.save(home/'started.json',dict(permit=True))
    package.save(home/'finished.json',{})
    assert evidence.recovery_proof(line,'v1','hash')=={}
    local=home/'recovery'
    local.mkdir()
    package.save(local/'interruption.json',dict(phase='solver-or-regrade',exception='ValueError'))
    package.save(work/'solve.json',dict(trial='solver',session_sha256='session',submission_sha256='answer'))
    receipt=tmp_path/'acceptance/recovery/case/hash.json'
    note=dict(task='case',archive='hash',version='v1',interruption=package.sha(local/'interruption.json'),
              trial='solver',session='session',submission='answer',reason='harbor-canary',
              permit=package.sha(home/'started.json'))
    receipt.parent.mkdir(parents=True)
    package.save(receipt,note)
    package.save(local/'intent.json',note)
    digest=package.sha(receipt)
    (home/'finished.json').unlink()
    package.save(home/'finished.json',dict(recovery_sha256=digest))
    assert evidence.recovery_proof(line,'v1','hash')=={'recovery':digest}
    for path in (work/'solve.json',receipt,local/'intent.json',local/'interruption.json'):
        raw=path.read_bytes()
        path.write_bytes(raw.replace(b'answer',b'different').replace(b'ValueError',b'TimeoutError'))
        with pytest.raises(ValueError):
            evidence.recovery_proof(line,'v1','hash')
        path.write_bytes(raw)


def test_regrade_is_submission_only_and_refuses_duplicate(tmp_path,monkeypatch):
    stage=tmp_path/'captured'
    stage.mkdir()
    for path in (tmp_path/'task.tar',stage/'session.jsonl',stage/'submission.tar.gz'):
        path.write_bytes(b'unit test fixture')
    meta=dict(session_sha256=package.sha(stage/'session.jsonl'),submission_sha256=package.sha(stage/'submission.tar.gz'))
    binding=dict(archive_sha256=package.sha(tmp_path/'task.tar'))
    def check(*args,submission=None,**kwargs):
        assert submission==stage/'submission.tar.gz'
        raise RuntimeError('submission-only')
    monkeypatch.setattr(runner,'execute',check)
    with pytest.raises(ValueError,match='captured answer changed'):
        runner.regrade(tmp_path,tmp_path,binding,'0.23.0',dict(meta,submission_sha256='wrong'))
    with pytest.raises(RuntimeError,match='submission-only'):
        runner.regrade(tmp_path,tmp_path,binding,'0.23.0',meta)
    assert (tmp_path/'solve.json').exists()
    (tmp_path/'eval').mkdir()
    with pytest.raises(ValueError,match='existing evaluation'):
        runner.regrade(tmp_path,tmp_path,binding,'0.23.0',meta)


def test_control_uses_local_cost_table_without_credentials(monkeypatch):
    monkeypatch.setenv('ANTHROPIC_API_KEY','not-a-credential')
    env=harbor.host_env()
    assert env['LITELLM_LOCAL_MODEL_COST_MAP']=='True'
    assert 'ANTHROPIC_API_KEY' not in env
