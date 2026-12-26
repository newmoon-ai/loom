"""Temporary data stays outside both the source package and the final answer."""
import importlib.util
from pathlib import Path
import pytest


mod = importlib.util.spec_from_file_location('p19_scratch', Path(__file__).resolve().parents[1] / 'core/tools/p19_scratch.py')
scratch = importlib.util.module_from_spec(mod)
mod.loader.exec_module(scratch)


def test_separated_and_reusable(tmp_path):
    a, b = [tmp_path/'lines'/name for name in ('case-a', 'case-b')]
    for d in [a, b]:
        d.mkdir(mode=0o700, parents=True)
    shared = tmp_path/'shared'
    shared.mkdir(mode=0o700)
    for root in (None, shared):
        paths = {scratch.role_directory(line, role, root) for line in (a,b) for role in ('author','reviewer')}
        assert len(paths) == 4 and all(x.stat().st_mode & 0o777 == 0o700 for x in paths)
        assert scratch.role_directory(a, 'reviewer', root) in paths
    with pytest.raises(ValueError):
        scratch.role_directory(a, 'other')
    with pytest.raises(ValueError):
        scratch.role_directory(a/'..'/b.name, 'author')
    shared.chmod(0o777)
    with pytest.raises(ValueError):
        scratch.role_directory(a, 'author', shared)


def test_reject_substituted_leaf(tmp_path):
    a = tmp_path/'lines'/'case'
    a.mkdir(mode=0o700, parents=True)
    p = scratch.role_directory(a, 'author')
    p.chmod(0o750)
    with pytest.raises(ValueError):
        scratch.role_directory(a, 'author')
    p.rmdir()
    p.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        scratch.role_directory(a, 'author')


def test_split_does_not_open_shared_scratch(tmp_path, monkeypatch):
    excluded = {tmp_path/'tmp', tmp_path/'var/tmp'}
    for d in [*excluded, tmp_path/'var/opt',tmp_path/'usr']:
        d.mkdir(parents=True)
    old = Path.iterdir
    def guard(folder):
        assert folder not in excluded
        return old(folder)
    monkeypatch.setattr(Path,'iterdir',guard)
    rules = {}
    scratch.allow_outside(tmp_path, 31, rules.__setitem__, excluded)
    assert rules == {tmp_path/'usr':31,tmp_path/'var/opt':31}
    for path in excluded:
        assert all(path != p and p not in path.parents for p in rules)


def test_role_import_and_explicit_compile_leave_no_cache_in_frozen_tree(tmp_path):
    import os
    import subprocess
    import sys

    line=tmp_path/'lines'/'case'
    scripts=line/'work/source/v1/pkg/tests/hidden'
    scripts.mkdir(parents=True)
    (scripts/'gen_corpus.py').write_text('rows = [1, 2, 3]\n')
    code=(Path(__file__).resolve().parents[1]/'core/tools/run_agent.sh').read_text()
    [setting]=[s for s in code.splitlines() if 'PYTHONPYCACHEPREFIX=' in s]
    directory=scratch.role_directory(line,'author')
    env=dict(os.environ,P19_TMP=str(directory))
    env.pop('PYTHONDONTWRITEBYTECODE',None)
    env.pop('PYTHONPYCACHEPREFIX',None)
    snippet="""import sys, py_compile, gen_corpus
assert sys.dont_write_bytecode and sys.pycache_prefix
assert gen_corpus.rows == [1,2,3]
py_compile.compile('gen_corpus.py', doraise=True)"""
    subprocess.run(['bash','-ec',setting+'\nexec "$@"','role',sys.executable,'-c',snippet],
                   env=env,cwd=scripts,check=True)
    assert list((directory/'pycache').rglob('gen_corpus*.pyc'))
    assert list(scripts.iterdir())==[scripts/'gen_corpus.py']


def test_cache_diagnostic_rejects_artifacts_without_deleting_them(tmp_path):
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
    from workspace import package

    for name in ('__pycache__/gen.cpython-311.pyc','other.pyc','old.pyo'):
        path=tmp_path/name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b'local evidence')
        with pytest.raises(ValueError,match=r'unsafe.*python3 -IB'):
            package.check_path(name)
        assert path.read_bytes()==b'local evidence'
