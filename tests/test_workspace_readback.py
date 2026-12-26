"""A signed tree is an input. Transient extraction belongs in private scratch."""
import json
from pathlib import Path
import stat
import sys
import tempfile

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import package,release,runner


@pytest.fixture
def observed_tmp(tmp_path,monkeypatch):
    scratch=tmp_path/'scratch'
    scratch.mkdir(mode=0o700)
    monkeypatch.setattr(tempfile,'tempdir',str(scratch))
    seen=[]

    def witness(folder):
        assert folder.parent==scratch and not folder.is_symlink()
        assert stat.S_IMODE(folder.stat().st_mode)==0o700
        (folder/'transient').write_bytes(b'scratch')
        seen.append(folder)
    yield witness
    assert len(seen)==1 and not seen[0].exists() and not list(scratch.iterdir())


@pytest.mark.parametrize('bad',[False,True])
def test_read_back_sealed_source_without_writing_to_it(tmp_path,monkeypatch,observed_tmp,bad):
    pkg=tmp_path/'original'
    dest=tmp_path/'source'/'v1'
    proof=dest/'build'
    proof.mkdir(parents=True)
    (dest/'payload').mkdir()
    archive=dest/'payload/task.tar'
    archive.write_bytes(b'fixture')
    (proof/'build.log').write_bytes(b'build')
    (proof/'id').write_text('iid\n')
    inventory={'file':'a'}
    digest=package.sha(archive)
    valid=dict(archive_sha256=digest,inventory_sha256=package.digest(inventory),base='base',
               public_index='pin',build_log_sha256=package.sha(proof/'build.log'),image='iid',git='tree')
    (proof/'build.json').write_text(json.dumps(valid))
    data=dict(archive=digest,receipt=package.sha(proof/'build.json'),task='task')
    (dest/'sealed.json').write_text(json.dumps(data))
    before={f:package.sha(f) for f in dest.rglob('*') if f.is_file()}
    monkeypatch.setattr(package.toolchains,'selected',lambda f:'python')
    monkeypatch.setattr(package.toolchains,'settings',lambda k:dict(config='base',pin='pin'))
    monkeypatch.setattr(package,'git_proof',lambda ws:'tree')
    monkeypatch.setattr(package,'check',lambda f,*a:inventory if f==pkg or not bad else {})

    def unpack(src,target):
        assert src==archive
        observed_tmp(target)
        return target/'pkg'
    monkeypatch.setattr(package,'unpack',unpack)
    if bad:
        with pytest.raises(ValueError,match='frozen archive differs'):
            package.verify(pkg,dest,{},'task')
    else:
        assert package.verify(pkg,dest,{},'task')==valid
    assert before=={f:package.sha(f) for f in dest.rglob('*') if f.is_file()}


@pytest.mark.parametrize('bad',[False,True])
def test_trial_readback_leaves_original_tree_alone(tmp_path,monkeypatch,observed_tmp,bad):
    trial=tmp_path/'trials'/'run'/'trial'
    trial.mkdir(parents=True)
    source=tmp_path/'answer'
    source.mkdir()
    (source/'session.jsonl').write_bytes(b'raw')
    meta=dict(task_name='terminal-bench/p19-03-example',archive_sha256='archive',workspace_sha256='hash',
              trial='one',task_checksum='checksum',tool_calls=3)
    monkeypatch.setattr(runner,'check_input',lambda *a:None)

    def restore(path,submitted,*a):
        assert path==source/'submission.tar.gz'
        observed_tmp(submitted.parent)
        (submitted/'files/0').mkdir(parents=True)
        return dict(trial='one',task_checksum='checksum'),{'/workspace':'hash'}

    def trace(src,captured,out,metadata):
        out.write_bytes(b'changed' if bad else b'raw')
        return dict(tool_calls=3)
    monkeypatch.setattr(runner,'unpack_workspace',restore)
    monkeypatch.setattr(runner.native,'export_stream',trace)
    if bad:
        with pytest.raises(ValueError,match='not the captured trial'):
            runner.observed(source,trial,meta)
    else:
        runner.observed(source,trial,meta)
    assert not list(trial.parents[1].rglob('*.*'))


@pytest.mark.parametrize('bad',[False,True])
def test_release_exercise_keeps_proof_but_discards_work(tmp_path,monkeypatch,observed_tmp,bad):
    folder=tmp_path/'bundle'
    folder.mkdir()
    proof=tmp_path/'proof'

    def validate(folder,tmp,*,scan):
        observed_tmp(tmp)
        return dict(card={},source={},files={}),tmp/'pkg'

    def assess(f,pkg,out,*a,**kw):
        assert out==proof and f==folder and (pkg.parent/'transient').exists()
        (proof/'evidence').write_bytes(b'saved')
        if bad:raise ValueError('injected replay failure')
        return dict(mode='docker-load')
    monkeypatch.setattr(release,'validate',validate)
    monkeypatch.setattr(release,'assess',assess)
    monkeypatch.setattr(release.arc,'layout',lambda f:{})
    if bad:
        with pytest.raises(ValueError,match='injected replay failure'):
            release.exercise(folder,proof)
    else:
        assert release.exercise(folder,proof)['mode']=='docker-load'
    assert (proof/'evidence').read_bytes()==b'saved'
    assert (proof/'delivery.json').exists()==(not bad)
