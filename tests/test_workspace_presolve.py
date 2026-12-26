"""Conditional first solve using existing controls. No model or Docker needed."""
import json
import sys
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import presolve,trial,package
from workspace.package import read,save,sha


@pytest.fixture
def interrupted(tmp_path,monkeypatch):
    line=tmp_path/'local/wave6/lanes/04/lines/p19-04-demo'
    for name in ('p19-source/v2/payload','work/source/v2/pkg','gates','review','snap/i3','work/out'):
        (line/name).mkdir(parents=True,exist_ok=True)
    (line/'PUBLISH-HOLD').touch()
    (line/'STATE').write_text('RUNNING i4 author restored\n')
    (line/'work/out/VERSION').write_text('v2\n')
    save(line/'intake.json',{})
    archive=line/'p19-source/v2/payload/task.tar'
    archive.write_text('frozen')
    key=sha(archive)
    binding={'archive_sha256':key}
    base=line/'public-trials'/key
    for role in ('oracle','nop'):
        (base/'jobs'/role).mkdir(parents=True)
    grant=dict(task=line.name,version='v2',round=2,archive_sha256=key)
    save(base/'started.json',dict(permit=grant,harbor='0.23.0',at='original'))
    controls=dict(oracle={'tests':3,'passed':3,'reward':1},nop={'tests':3,'passed':0,'reward':0})
    save(base/'controls.json',controls)
    save(line/'gates/i3-workspace.json',dict(status='FAIL',error='ValueError exactly one trial required'))
    for f in ('review/i3-BLOCKED','review/i3-findings.md','snap/i3/i3-report.md'):
        (line/f).write_text('before')
    monkeypatch.setattr(trial,'controls',lambda *a:controls)
    monkeypatch.setattr(trial,'permit',lambda *a,**kw:grant)
    record=presolve.registration(line,'v2',binding,grant)
    parent=presolve.authority(line,key)
    parent.mkdir(parents=True)
    witness=parent/(package.digest(record)+'.json')
    save(witness,record)
    return (line,'v2',binding,grant,'0.23.0'),base,witness


def test_single_atomic_claim_and_recheck(interrupted):
    args,base,witness=interrupted
    def use():
        try:return presolve.claim(*args)
        except (ValueError,OSError):return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        out=list(pool.map(lambda i:use(),range(8)))
    assert [r for r in out if r]==[read(base/'controls.json')]
    assert read(base/presolve.NAME)==read(witness)
    save(base/'finished.json',dict(continued_before_solve=sha(base/presolve.NAME)))
    assert presolve.check(*args[:4],operator=True)==dict(continued_before_solve=sha(base/presolve.NAME))
    witness.write_text('{}')
    with pytest.raises(ValueError):
        presolve.check(*args[:4],operator=True)


@pytest.mark.parametrize('bad',['session','session/solve','interruption.json','feedback.json','finished.json',
                                 'session/captured','session/eval','jobs/extra',presolve.NAME,'trace'])
def test_any_extra_measurements_refuse(interrupted,bad):
    args,base,witness=interrupted
    (base/bad).mkdir(parents=True)
    with pytest.raises((ValueError,OSError)):
        presolve.claim(*args)


@pytest.mark.parametrize('problem',['missing','changed','mismatch','alias','drift','permit','pause','published',
                                    'operator','blocked','controls','model','version','wrong','started'])
def test_strict_lineage(interrupted,problem,monkeypatch):
    args,base,witness=interrupted
    line=args[0]
    if problem=='missing':witness.unlink()
    if problem=='changed':(line/'p19-source/v2/payload/task.tar').write_text('new')
    if problem=='mismatch':(line/'review/i3-findings.md').write_text('bad')
    if problem=='alias':(base/'session').symlink_to(base/'absent')
    if problem=='drift':(line/'p19-source/v2/payload/rollout').mkdir()
    if problem=='permit':monkeypatch.setattr(trial,'permit',lambda *a,**kw:{})
    if problem=='pause':(line/'PAUSE').touch()
    if problem=='published':(line/'PUBLISHED').touch()
    if problem=='operator':witness.chmod(0o666)
    if problem=='blocked':(line/'COORD-RULING').touch()
    if problem=='controls':monkeypatch.setattr(trial,'controls',lambda *a:{})
    if problem=='model':args=(*args[:-1],'different')
    if problem=='version':(line/'work/out/VERSION').write_text('v3')
    if problem=='wrong':(line/'STATE').write_text('RUNNING i5 author wrong')
    if problem=='started':(base/'started.json').write_text('{}')
    with pytest.raises((ValueError,OSError,KeyError)):
        presolve.claim(*args)
    assert not (base/presolve.NAME).exists()


def test_no_second_attempt_on_new_model_crash(interrupted,monkeypatch):
    import socket
    args,base,witness=interrupted
    calls=[]
    with socket.socket(socket.AF_UNIX) as s:
        import tempfile
        with tempfile.TemporaryDirectory(dir='/tmp') as td:
            sock=Path(td)/'s'
            s.bind(str(sock))
            monkeypatch.setenv('LOOM_SOLVE_SOCKET',str(sock))
            monkeypatch.setenv('LOOM_SOLVE_MODEL',trial.runner.MODEL)
            monkeypatch.setenv('LOOM_SOLVE_KEY','synthetic')
            monkeypatch.setenv('LOOM_SOLVE_URL','http://localhost')
            monkeypatch.setattr(trial.harbor,'version',lambda:'0.23.0')
            monkeypatch.setattr(trial.harbor,'control',lambda *a:pytest.fail('must not rerun controls'))
            monkeypatch.setattr(package,'verify',lambda *a:args[2])
            monkeypatch.setattr(package,'cached',lambda *a:None)
            monkeypatch.setattr(package.toolchains,'selected',lambda *a:'test')
            def fail(*a):
                calls.append(1)
                raise ValueError('simulated single failure')
            monkeypatch.setattr(trial.runner,'single',fail)
            with pytest.raises(ValueError,match='attempt exists'):
                trial.run(*args[:3])
            assert not calls
            with pytest.raises(ValueError,match='simulated single failure'):
                trial.run(*args[:3],resume_controls=True)
            assert (base/'interruption.json').is_file()
            with pytest.raises(ValueError,match='unexpected solver'):
                trial.run(*args[:3],resume_controls=True)
            assert len(calls)==1


@pytest.mark.parametrize('bad',[None,'stage','solver','live','unsigned','second','extra','gate',
                                'failure','naive','order','edited','link','report'])
def test_retired_pre_solve_hold_requires_one_fresh_bound_witness(interrupted,bad):
    args,base,witness=interrupted
    line=args[0]
    start=read(base/'started.json')
    start['at']='2026-01-03T00:00:00+08:00'
    (base/'started.json').write_text(json.dumps(start))
    folder=base/presolve.PAUSED
    folder.mkdir()
    gate=line/'gates/i3-workspace.json'
    if bad!='gate':
        gate.write_text(json.dumps(dict(status='FAIL',phase='revision',
                                        error='ValueError held trial requires inspection')))
    event=dict(at='2026-01-03T00:01:00+08:00',phase='pre-solve',exception='ValueError')
    if bad=='stage':event.update(phase='solver-or-regrade')
    if bad=='failure':event.update(first_failure='eval')
    if bad=='naive':event.update(at='2026-01-03T00:01:00')
    if bad=='order':event.update(at='2026-01-02T00:01:00+08:00')
    held=folder/'interruption.json'
    save(held,event)
    if bad=='link':os.link(held,line/'copy')
    if bad=='extra':(folder/'session').mkdir()
    def register():
        if bad!='unsigned':
            record=presolve.registration(*args[:4])
            assert record['paused_before_solve']==sha(held)
            witness.unlink()
            save(witness.parent/(package.digest(record)+'.json'),record)
        if bad=='solver':(base/'session').mkdir()
        if bad=='live':save(base/'interruption.json',event)
        if bad=='second':save(base/presolve.NAME,{})
        if bad=='edited':held.write_text(json.dumps(dict(event,at='2026-01-03T00:03:00+08:00')))
        if bad=='report':(line/'snap/i3/i3-report.md').write_text('changed')
        return presolve.claim(*args)
    if bad:
        with pytest.raises((ValueError,OSError)):
            register()
        assert not (base/presolve.NAME).exists() or bad=='second'
    else:
        assert register()==read(base/'controls.json')
        with pytest.raises(ValueError):
            presolve.claim(*args)
        save(base/'finished.json',dict(continued_before_solve=sha(base/presolve.NAME)))
        assert presolve.check(*args[:4],operator=True)
        held.write_text(json.dumps(dict(event,at='2026-01-03T00:03:00+08:00')))
        with pytest.raises((ValueError,OSError)):
            presolve.check(*args[:4],operator=True)
