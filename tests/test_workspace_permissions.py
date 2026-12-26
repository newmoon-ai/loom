from pathlib import Path
import io
import json
import os
import stat
import sys
import tarfile
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import diagnostics,examples,package,receiver,runner


@pytest.mark.parametrize('mask',[0o022,0o077])
@pytest.mark.parametrize('mode',[0o700,0o750,0o755,0o777])
def test_p19_restore_keeps_private_directories_across_umasks(tmp_path,mask,mode):
    src=tmp_path/'workspace'
    (src/'vendor').mkdir(parents=True)
    file=src/'vendor/modules.txt'
    file.write_text('demo')
    file.chmod(0o600)
    (src/'vendor').chmod(mode)
    archive=tmp_path/'answer.tar.gz'
    meta=dict(task_name='terminal-bench/sample',archive_sha256='a'*64,entries=[
        dict(source='/workspace',path='files/0',tree_sha256=runner.tree_hash(src))])
    with tarfile.open(archive,'x:gz') as f:
        f.add(src,arcname='files/0')
        entry=tarfile.TarInfo('manifest.json')
        data=json.dumps(meta).encode()
        entry.size=len(data)
        f.addfile(entry,io.BytesIO(data))
    dest=tmp_path/'submitted'
    before=os.umask(mask)
    try:
        _,hashes=runner.unpack_workspace(archive,dest,runner.PERMITTED,meta['task_name'],meta['archive_sha256'])
    finally:
        os.umask(before)
    assert hashes=={'/workspace':runner.tree_hash(src)}
    restored=dest/'files/0/vendor'
    assert stat.S_IMODE(restored.stat().st_mode)==(mode&0o755)
    assert stat.S_IMODE((restored/'modules.txt').stat().st_mode)==0o600
    assert stat.S_IMODE(dest.stat().st_mode)==0o700


@pytest.mark.parametrize('case',['different','same','stale','tree','partial','names','same-trial'])
def test_comparison_summary_requires_measured_pair(tmp_path,monkeypatch,case):
    base=tmp_path/('b'*64)
    work=base/'session'
    (work/'captured').mkdir(parents=True)
    sub=work/'captured/submission.tar.gz'
    sub.write_bytes(b'answer')
    def result(trial,passed):
        name='other' if case=='names' and not passed else 'example-private-name'
        return dict(trial=trial,trial_sha256=trial*64,archive_sha256=base.name,harbor_version='0.23.0',
                    task_name='task',task_checksum='c'*64,workspace_sha256='d'*64,tests=1,passed=int(passed),
                    test_results=[dict(name=name,status='passed' if passed else 'failed')])
    solve=result('a',True);replay=result('e',case=='same')
    if case=='tree':replay['workspace_sha256']='f'*64
    if case=='same-trial':replay['trial']=solve['trial']
    package.save(work/'solve.json',dict(solve,submission_sha256=package.sha(sub)))
    if case=='stale':sub.write_bytes(b'changed')
    for arm in ('solve','eval'):
        folder=work/arm/'job'
        (folder/'pkg__a').mkdir(parents=True)
        package.save(folder/'pkg__a/result.json',dict(exception_info=None))
        if case!='partial' or arm=='solve':package.save(folder/'result.json',{})
    def measured(path,*_):return None,solve if path.name=='solve' else replay
    monkeypatch.setattr(runner,'measurement',measured)
    info=diagnostics.incident(base,'solver-or-regrade',ValueError('do not export'),None)
    assert 'example-private-name' not in json.dumps(info) and 'do not export' not in json.dumps(info)
    if case in ('different','names'):
        assert info['first_failure']=='comparison'
        r=info['failures']['comparison']
        assert r['exception']=='RegradeMismatch' and r['solve_passed']==1 and r['eval_passed']==0
        assert r['different_ids']==(2 if case=='names' else 0)
        assert r['different_status']==int(case=='different')
    else:
        assert 'first_failure' not in info


def test_private_example_preserves_user_bytes_and_modes(tmp_path,monkeypatch):
    line=tmp_path/'line'
    home=line/'work'
    files=home/'sample'
    (files/'vendor').mkdir(parents=True)
    (line/'STATE').write_text('RUNNING i1 author test')
    artifact=line/'task.tar'
    artifact.write_text('example')
    (files/'vendor').chmod(0o755)
    for name in ('main','vendor/data'):
        (files/name).write_text('example')
        (files/name).chmod(0o755 if name=='main' else 0o644)
    monkeypatch.chdir(home)
    binding=dict(archive_sha256=package.sha(artifact),task_name='terminal-bench/line',
                 image='image',git='tree',inventory_sha256=package.digest({}))
    def unpack(_,root):
        root.mkdir()
        return root
    monkeypatch.setattr(package,'unpack',unpack)
    monkeypatch.setattr(package,'check_image',lambda _: 'tree')
    def observe(pkg,iid,arm,proof,answer,*,private_example):
        assert private_example is True
        cp=answer['dir']
        assert [stat.S_IMODE((cp/n).stat().st_mode) for n in ('vendor','vendor/data','main')]==[0o700,0o600,0o711]
        assert runner.tree_hash(cp)==runner.tree_hash(files)==answer['hash']
        proof.mkdir()
        record=dict(image=iid,arm=arm,empty_anonymous_volume=True,launcher_exit=0,
                    workspace=dict(before=answer['hash'],after=answer['hash']),passed=0,tests=1,reward=0)
        package.save(proof/'observed.json',record)
        (proof/'docker.steps.jsonl').write_text('{}\n')
        return record
    monkeypatch.setattr(receiver,'check_in_container',observe)
    r=examples.check(line,'v1',artifact,binding,files,private_modes=True)
    assert r['signable'] is False and r['private_modes'] is True
    assert [stat.S_IMODE((files/n).stat().st_mode) for n in ('vendor','vendor/data','main')]==[0o755,0o644,0o755]
