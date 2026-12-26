from pathlib import Path
import subprocess
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import package


@pytest.fixture()
def tree(tmp_path):
    p=tmp_path/'workspace'
    p.mkdir()
    f=p/'Cargo.toml'
    f.write_text('[workspace]\n')
    f.chmod(0o644)
    return p


def test_read_only_distribution_before_workspace(tree):
    current=package.recipe(tree,'b'*64,'rust')
    earlier=package.recipe(tree,'b'*64,'rust',_legacy_rust=True)
    protect=package._RUST_DISTRIBUTION
    probe=package._RUST_PROBE
    assert current.replace(protect,'').replace(probe,'')==earlier
    assert current.count(protect)==current.count(probe)==1
    assert current.index(' AS solver\n')<current.index(protect)<current.index('COPY workspace/')
    assert current.index('USER 2000:2000')<current.index(probe)<current.index('USER root')
    assert '/usr/local/cargo /usr/local/rustup' in protect
    assert 'chmod go-w' in protect and 'chown -h root:root' in protect
    assert '/home/agent' not in protect
    assert 'CARGO_HOME=/home/agent/.cargo' in current and 'CARGO_NET_OFFLINE=true' in current
    for value in (protect,probe):
        assert value.startswith('RUN --network=none ')
        subprocess.run(['/bin/sh','-n'],input=value.removeprefix('RUN --network=none '),text=True,check=True)
    assert 'rustc --version' in probe and 'cargo --version' in probe


@pytest.mark.parametrize('tool',['python','ruby','go'])
def test_non_rust_recipes_unchanged(tree,tool):
    current=package.recipe(tree,'b'*64,tool)
    assert current==package.recipe(tree,'b'*64,tool,_legacy_rust=True)
    assert package._RUST_DISTRIBUTION not in current and package._RUST_PROBE not in current


@pytest.mark.parametrize('legacy',[True,False])
def test_both_recipes_bind_all_starter_bytes(tree,legacy):
    def generate():
        return package.recipe(tree,'c'*64,'rust',_legacy_rust=legacy)
    first=generate()
    (tree/'Cargo.toml').write_text('[package]\n')
    assert first!=generate()
    assert generate()!=package.recipe(tree,'d'*64,'rust',_legacy_rust=legacy)
