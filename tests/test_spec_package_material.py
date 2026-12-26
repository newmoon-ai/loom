"""A tracked Ruby package definition can seed a new implementation and tests."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import types
import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('spec_check', ROOT / 'core/tools/check_material.py')
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)
sys.path.insert(0, str(ROOT / 'tools'))
import route_material


@pytest.fixture
def record(tmp_path, monkeypatch):
    image = 'sha256:' + 'a' * 64
    repo = 'sample'
    inv = tmp_path / 'inventory.json'
    inv.write_text(json.dumps([dict(repo=repo, image_uri=image)]))
    monkeypatch.setenv('LOOM_INVENTORY', str(inv))
    return dict(image=image, repo=repo, ext={}, probe_empty=False,
                probe_rc=0, workspace='/workspace', fully_vendored=False)


@pytest.mark.parametrize('cat', ['05-spec-to-repo', '09-test-eng'])
def test_positive_probe_keeps_raw_facts_and_checks_every_other_rule(record, monkeypatch, cat):
    def run(argv, **kwargs):
        assert argv[:3] == ['docker', 'run', '--rm']
        assert {'--network=none', '--pull=never', '--read-only', '--cap-drop=ALL'} <= set(argv)
        assert argv[-3] == record['image']
        assert 'ls-files' in argv[-1] and 'ruby --disable-gems -c --' in argv[-1]
        assert kwargs['timeout'] <= 60
        return types.SimpleNamespace(returncode=0, stdout=b'ruby-gemspec\n')
    monkeypatch.setattr(check.subprocess, 'run', run)
    out = check.spec_source(cat, 'sample', record)
    assert record['ext'] == {} and out['ext'] == {'gemspec': 1}
    assert route_material.route_one(cat, {}, record)[0] == 'REJECT'
    assert route_material.route_one(cat, {}, out)[0] != 'REJECT'
    assert route_material.route_one(cat, {}, dict(out, fully_vendored=True))[0] == 'REJECT'
    assert route_material.route_one('04-program-rebuild', {}, out)[0] == 'REJECT'


@pytest.mark.parametrize('change', [
    {'repo': 'elsewhere'}, {'workspace': '/tmp'}, {'probe_empty': True},
    {'probe_rc': 124}, {'ext': None}, {'ext': {'rb': 1}},
    {'image': 'latest'}, {'image': 'sha256:' + '2' * 64}
])
def test_unrelated_or_unverified_material_never_probed(record, monkeypatch, change):
    monkeypatch.setattr(check.subprocess, 'run', lambda *a, **k: pytest.fail('must not start Docker'))
    for other in ['01-bugfix', '02-feature', '04-program-rebuild', '08-ci-gates', '10-env-build']:
        assert check.spec_source(other, 'sample', record) is record
    record.update(change)
    for cat in ['05-spec-to-repo', '09-test-eng']:
        assert check.spec_source(cat, 'sample', record) is record


@pytest.mark.parametrize('status', ['error', 'timeout', 'empty', 'extra', 'failed'])
def test_bad_probes_keep_original_rejection(record, monkeypatch, status):
    def run(argv, **kwargs):
        if status == 'error':
            raise FileNotFoundError()
        if status == 'timeout':
            raise subprocess.TimeoutExpired(argv, 60)
        return types.SimpleNamespace(returncode=int(status == 'failed'),
                                     stdout=b'' if status == 'empty' else
                                     b'ruby-gemspec\n' + (b'more' if status == 'extra' else b''))
    monkeypatch.setattr(check.subprocess, 'run', run)
    for cat in ['05-spec-to-repo', '09-test-eng']:
        assert check.spec_source(cat, 'sample', record) is record
