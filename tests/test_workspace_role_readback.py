import importlib.util
import os
from pathlib import Path
import stat
import tempfile
import sys
from types import SimpleNamespace
import pytest

W=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(W/'tools'))
from workspace import package

spec=importlib.util.spec_from_file_location('scratch_rules',W/'core/tools/p19_scratch.py')
scratch=importlib.util.module_from_spec(spec)
spec.loader.exec_module(scratch)


def paths(tmp_path):
    a=tmp_path/'lines'/'a'
    b=tmp_path/'lines'/'b'
    root=tmp_path/'scratch'
    for p in (a,b,root):
        p.mkdir(mode=0o700,parents=True)
    return a,b,root


def test_separated_transient_locations_preserve_other_environments(tmp_path,monkeypatch):
    a,b,root=paths(tmp_path)
    leaves=[scratch.readback_leaf(line,role,root) for line in (a,b) for role in ('author','reviewer')]
    assert len(set(leaves))==4
    before=dict(os.environ)
    monkeypatch.setattr(package.shutil,'disk_usage',lambda _:SimpleNamespace(free=64*1024**3))
    for leaf in leaves:
        monkeypatch.setenv('LOOM_P19_READBACK',str(leaf))
        assert stat.S_IMODE(leaf.stat().st_mode)==0o700
        with package.readback_directory() as path:
            d=Path(path)
            assert d.parent==leaf and stat.S_IMODE(d.stat().st_mode)==0o700
            (d/'transient').write_text('test')
            assert {k:v for k,v in os.environ.items() if k!='LOOM_P19_READBACK'}=={
                k:v for k,v in before.items() if k!='LOOM_P19_READBACK'}
        assert not d.exists() and not list(leaf.iterdir())
    assert scratch.readback_leaf(a,'author',root)==leaves[0]


@pytest.mark.parametrize('bad',['unsafe','symlink','indirect','owner','leaf','role'])
def test_untrusted_root_is_never_used(tmp_path,bad):
    a,_,root=paths(tmp_path)
    leaf=scratch.readback_leaf(a,'reviewer',root)
    if bad=='unsafe':
        root.chmod(0o777)
    if bad=='symlink':
        (tmp_path/'link').symlink_to(root)
        root=tmp_path/'link'
    if bad=='indirect':
        (tmp_path/'link').symlink_to(tmp_path)
        root=tmp_path/'link'/root.name
    if bad=='owner':
        leaf.parent.chmod(0o755)
    if bad=='leaf':
        leaf.rmdir()
        leaf.symlink_to(tmp_path)
    with pytest.raises(ValueError):
        scratch.readback_leaf(a,'test' if bad=='role' else 'reviewer',root)


@pytest.mark.parametrize('bad',['group','alias','relative'])
def test_verify_rechecks_leaf(tmp_path,monkeypatch,bad):
    a,_,root=paths(tmp_path)
    leaf=scratch.readback_leaf(a,'author',root)
    if bad=='group':
        leaf.chmod(0o750)
    if bad=='alias':
        (tmp_path/'alias').symlink_to(leaf)
        leaf=tmp_path/'alias'
    if bad=='relative':
        monkeypatch.chdir(leaf.parent)
        leaf=Path(leaf.name)
    monkeypatch.setenv('LOOM_P19_READBACK',str(leaf))
    with pytest.raises(ValueError,match='unsafe readback'):
        package.readback_directory()


def test_reserve_and_no_configuration_use_existing_path(tmp_path,monkeypatch):
    a,_,root=paths(tmp_path)
    leaf=scratch.readback_leaf(a,'reviewer',root)
    monkeypatch.setattr(tempfile,'tempdir',str(tmp_path))
    monkeypatch.setattr(package.shutil,'disk_usage',lambda _:SimpleNamespace(free=1))
    monkeypatch.setenv('LOOM_P19_READBACK',str(leaf))
    with package.readback_directory() as folder:
        assert Path(folder).parent==tmp_path
    monkeypatch.delenv('LOOM_P19_READBACK')
    with package.readback_directory() as folder:
        assert Path(folder).parent==tmp_path
