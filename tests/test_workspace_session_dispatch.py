"""A failed P19 dispatch must not silently replace the reviewer or author."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

import pytest

W = Path(__file__).resolve().parents[1]


def tool(name):
    spec = importlib.util.spec_from_file_location(name, W/'core/tools'/(name+'.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def launch_dir(tmp_path, line, role):
    text = subprocess.check_output(
        [sys.executable,'-IB',str(W/'core/tools/p19_scratch.py'),str(line),role],
        env=dict(os.environ,LOOM_ROOT=str(tmp_path),LOOM_P19_TMP_ROOT=str(tmp_path)),
        text=True)
    return Path(text.strip())


@pytest.mark.parametrize('changed_mode', [0o711, 0o755])
def test_tmpdir_changed_by_prior_probe(tmp_path, changed_mode):
    line = tmp_path/'lines'/'one'
    line.mkdir(parents=True)
    scratch = tool('p19_scratch')
    leaf = launch_dir(tmp_path, line, 'reviewer')
    root = scratch.role_directory(line,'reviewer',tmp_path)
    assert leaf.parent == root and leaf == scratch.runtime_directory(line,'reviewer',tmp_path)
    (leaf/'evidence').write_text('kept')
    leaf.chmod(changed_mode)
    next_leaf = launch_dir(tmp_path,line,'reviewer')
    assert next_leaf.parent == root and next_leaf != leaf
    assert leaf.stat().st_mode & 0o777 == changed_mode
    assert (leaf/'evidence').read_text() == 'kept' and not (next_leaf/'evidence').exists()
    assert root.stat().st_mode & 0o777 == next_leaf.stat().st_mode & 0o777 == 0o700
    assert next_leaf == scratch.runtime_directory(line,'reviewer',tmp_path)
    assert next_leaf.parent != launch_dir(tmp_path,line,'author').parent
    root.chmod(0o755)
    with pytest.raises(ValueError):
        scratch.runtime_directory(line,'reviewer',tmp_path)


def test_wrong_child_and_exhaustion_are_not_repaired(tmp_path):
    line = tmp_path/'lines'/'one'
    line.mkdir(parents=True)
    scratch = tool('p19_scratch')
    work = scratch.runtime_directory(line,'author')
    for mode in [0o777, 0o770, 0o707, 0o771, 0o1711]:
        work.chmod(mode)
        with pytest.raises(ValueError):
            scratch.runtime_directory(line,'author')
    work.rmdir()
    work.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        scratch.runtime_directory(line,'author')
    work.unlink()
    for i in range(64):
        scratch.runtime_directory(line,'author').chmod(0o755)
    with pytest.raises(ValueError):
        scratch.runtime_directory(line,'author')


@pytest.mark.parametrize('phase,task,state',[
    ('d','review-d1','DONE d1 reviewed=NOVERDICT rc=75'),
    ('i','audit-i1','IDONE i1 audited=NOVERDICT rc=75'),
])
@pytest.mark.parametrize('p19',[True,False])
def test_precli_failures_retire_no_p19_pointer(monkeypatch,tmp_path,phase,task,state,p19):
    monkeypatch.setenv('P',str(tmp_path))
    monkeypatch.setenv('CODE',str(W/'core'))
    monkeypatch.setenv('LOOM_BATCH','P19-checkpoint' if p19 else 'other')
    m = tool('loomd')
    root = tmp_path/'lines'/'demo'
    for folder in ('review','in','rounds','gates'):
        (root/folder).mkdir(parents=True)
    (root/'STATE').write_text(state+'\n')
    (root/'ROUND').write_text('1')
    (root/'IROUND').write_text(str(int(phase=='i')))
    pointer = root/'session.reviewer'
    pointer.write_text('reviewer-original')
    author = root/'session.author'
    author.write_text('author-original')
    monkeypatch.setattr(m,'try_salvage',lambda *args:False)
    monkeypatch.setattr(m,'_died_compacting',lambda *args:False)
    assert m._session_rotation_allowed(author) == (not p19)
    for _ in range(4):
        assert m.step(str(root))[0] == task
    assert m.step(str(root)) is None
    assert m.step(str(root)) is None
    assert author.read_text()=='author-original'
    if p19:
        assert pointer.read_text()=='reviewer-original'
        assert not list(root.glob('session.*-*'))
    else:
        assert not pointer.exists()
        assert next(root.glob('session.reviewer-compacted-*')).read_text()=='reviewer-original'
