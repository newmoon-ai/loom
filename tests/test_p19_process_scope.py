"""Host policy safeguards independent of the container's verifier policy."""
from pathlib import Path
import importlib.util
import pytest


spec = importlib.util.spec_from_file_location(
    'role_scratch', Path(__file__).resolve().parents[1] / 'core/tools/p19_scratch.py')
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def test_deny_tools_preserves_data_and_sibling_execution(tmp_path):
    parent = tmp_path / 'usr'
    folder = parent / 'bin'
    folder.mkdir(parents=True)
    (parent / 'lib').mkdir()
    for executable in ('pgrep', 'killall', 'ordinary', 'kill'):
        (folder / executable).touch()
    (folder / 'pkill').symlink_to('pgrep')
    (tmp_path / 'bin').symlink_to('usr/bin')
    denied = guard.bulk_signal_paths([folder, tmp_path / 'bin'])
    assert denied == {folder / 'pgrep', folder / 'killall'}
    grants = {}
    guard._grant(parent, 31, grants.__setitem__, denied)
    assert grants == {parent: 30, parent / 'lib': 1, folder / 'kill': 1,
                      folder / 'ordinary': 1}
    for path in denied:
        assert all(not (mask & 1) for p, mask in grants.items()
                   if p == path or p in path.parents)


def test_non_executable_grant_never_adds_rights(tmp_path):
    grants = {}
    guard._grant(tmp_path, 14, grants.__setitem__, {tmp_path / 'bin' / 'killall'})
    assert grants == {tmp_path: 14}
    guard._grant(tmp_path, 0, grants.__setitem__, {})
    assert grants == {tmp_path: 14}


def test_reject_directory_in_place_of_utility(tmp_path):
    (tmp_path / 'pkill').mkdir()
    with pytest.raises(ValueError):
        guard.bulk_signal_paths([tmp_path])


def test_utility_split_does_not_weaken_exclusions(tmp_path, monkeypatch):
    (tmp_path / 'tmp').mkdir()
    (tmp_path / 'bin').mkdir()
    (tmp_path / 'bin' / 'pkill').touch()
    grants = {}
    monkeypatch.setattr(guard, '_host_tools', lambda: {tmp_path / 'bin' / 'pkill'})
    guard.allow_outside(tmp_path, 31, grants.__setitem__, {tmp_path / 'tmp'})
    assert tmp_path not in grants and tmp_path / 'tmp' not in grants
    assert grants == {tmp_path / 'bin': 30}
