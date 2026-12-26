import os
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import workspace_coordinator as coord


def snapshot():
    return tempfile.tempdir,tuple(os.environ.get(k) for k in ('TMPDIR','TEMP','TMP'))


@pytest.mark.parametrize('bad',[False,True])
def test_private_leaf_restores_process_state_even_on_failure(tmp_path,monkeypatch,bad):
    root=tmp_path/'private'
    root.mkdir(mode=0o700)
    monkeypatch.setenv('LOOM_P19_GATE_TMP_ROOT',str(root))
    monkeypatch.delenv('TMP',raising=False)
    monkeypatch.setattr(coord.shutil,'disk_usage',lambda _:SimpleNamespace(free=64*1024**3))
    before=snapshot()
    seen=[]
    def check():
        with coord.private_scratch():
            leaf=Path(tempfile.gettempdir())
            assert leaf.parent==root and stat.S_IMODE(leaf.stat().st_mode)==0o700
            assert snapshot()==(str(leaf),(str(leaf),)*3)
            seen.append(leaf)
            with tempfile.NamedTemporaryFile(delete=False) as f:
                assert Path(f.name).parent==leaf
                f.write(b'example')
            coord.replace(tmp_path/'status','kept')
            if bad:
                raise RuntimeError('interrupted')
    if bad:
        with pytest.raises(RuntimeError,match='interrupted'):
            check()
    else:
        check()
    assert len(seen)==1 and not seen[0].exists() and snapshot()==before
    assert (tmp_path/'status').read_text().strip()=='kept'


@pytest.mark.parametrize('which',['symlink','indirect','relative','unsafe','file','owner'])
def test_scratch_does_not_follow_or_create_untrusted_parents(tmp_path,monkeypatch,which):
    root=tmp_path/'scratch'
    parent=tmp_path/'base'
    parent.mkdir(mode=0o700)
    if which=='symlink':
        root.symlink_to(parent)
    elif which=='indirect':
        root.symlink_to(parent)
        (parent/'subdir').mkdir(mode=0o700)
        root=root/'subdir'
    elif which=='relative':
        monkeypatch.chdir(tmp_path)
        root=Path('base')
    elif which=='unsafe':
        root.mkdir()
        root.chmod(0o777)
    elif which=='file':
        root.write_text('file')
    else:
        root=parent
        monkeypatch.setattr(coord.os,'getuid',lambda:root.stat().st_uid+1)
    monkeypatch.setenv('LOOM_P19_GATE_TMP_ROOT',str(root))
    with pytest.raises(ValueError,match='unsafe gate scratch parent'):
        with coord.private_scratch():
            pytest.fail('must not start')


@pytest.mark.parametrize('enabled',[False,True])
def test_low_space_or_unconfigured_preserves_original(tmp_path,monkeypatch,enabled):
    root=tmp_path/'private'
    root.mkdir(mode=0o700)
    if enabled:
        monkeypatch.setenv('LOOM_P19_GATE_TMP_ROOT',str(root))
    else:
        monkeypatch.delenv('LOOM_P19_GATE_TMP_ROOT',raising=False)
    monkeypatch.setattr(coord.shutil,'disk_usage',lambda _:SimpleNamespace(free=1))
    before=snapshot()
    with coord.private_scratch():
        assert snapshot()==before
    assert not list(root.iterdir())


@pytest.mark.parametrize('action',['begin','finish','settle'])
def test_scratch_only_inside_station_critical_path(tmp_path,monkeypatch,action):
    line=tmp_path/'line'
    (line/'gates').mkdir(parents=True)
    root=tmp_path/'root'
    root.mkdir(mode=0o700)
    monkeypatch.setenv('LOOM_P19_GATE_TMP_ROOT',str(root))
    monkeypatch.setattr(coord.shutil,'disk_usage',lambda _:SimpleNamespace(free=64*1024**3))
    monkeypatch.setattr(coord.p19_author,'context',lambda _: (line,{}))
    monkeypatch.setattr(sys,'argv',['workspace_coordinator.py',action,str(line),'2','0'])
    touched=[]
    def observe(*args):
        path=Path(tempfile.gettempdir())
        assert path.parent==root and (line/'gates/workspace.lock').is_file()
        touched.append(path)
    monkeypatch.setattr(coord,action,observe)
    monkeypatch.setenv('LOOM_P19_ROLE','author')
    with pytest.raises(ValueError,match='coordinator only'):
        coord.main()
    assert not list(root.iterdir()) and not list((line/'gates').iterdir())
    monkeypatch.delenv('LOOM_P19_ROLE')
    coord.main()
    assert len(touched)==1 and not touched[0].exists()
