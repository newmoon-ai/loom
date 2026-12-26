from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tomllib

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import observer,fixture_seal,package,scaffold


@pytest.fixture(scope='module')
def native(tmp_path_factory):
    if not shutil.which('cc'):pytest.skip('requires a C compiler')
    root=tmp_path_factory.mktemp('observer')
    path=root/'program'
    subprocess.run(['cc','-O1','-s','-o',str(path),'-x','c','-'],check=True,input=b'int main(void){return 0;}\n')
    data=path.read_bytes()
    if data[:6]!=b'\x7fELF\x02\x01' or struct.unpack_from('<H',data,18)[0]!=62:
        pytest.skip('requires Linux x86_64')
    return data


@pytest.fixture
def pkg(tmp_path,native):
    line=tmp_path/'p19-04-dummy__program'
    info=dict(pipeline=observer.CATEGORY,repo='dummy__program',dockerfile_sha256='1'*64)
    pkg=tmp_path/'pkg'
    scaffold.init(pkg,line,info,'v1')
    work=pkg/'environment/workspace'
    for f in pkg.rglob('*'):
        if f.is_file():f.write_bytes(f.read_bytes().replace(b'P19_REPLACE_ME',b'Observer'))
    (work/'README.md').write_text('How to use it\n')
    (work/'executable').write_bytes(native)
    (work/'executable').chmod(0o755)
    fixture_seal.seal_inputs(pkg,tmp_path/'sealed')
    (work.parent/'Dockerfile').write_text(package.recipe(work,'1'*64))
    return pkg


def test_same_scoring_method_does_not_allow_changing_the_lane(pkg):
    cfg=pkg/'task.toml'
    cfg.write_text(cfg.read_text().replace('p19-04-dummy__program','p19-05-dummy__program'))
    with pytest.raises(ValueError,match='identifier and lane'):
        package.check(pkg)


def test_exactly_one_observer_not_in_git_or_submission(pkg,tmp_path):
    inv=package.check(pkg)
    archive=tmp_path/'task.tar'
    package.pack(pkg,archive,inv)
    view=package.unpack(archive,tmp_path/'unpacked')
    ws=view/'environment/workspace'
    proof=package.git_proof(ws)
    assert proof['files']==1 and proof['observation_sha256']==package.sha(ws/'executable')
    public=tmp_path/'public'
    public.mkdir()
    shutil.copy2(ws/'README.md',public/'README.md')
    assert all(proof[k]==v for k,v in package.git_proof(public).items())
    assert tomllib.loads((view/'task.toml').read_text())['artifacts']==observer.ARTIFACTS
    text=(ws.parent/'Dockerfile').read_text()
    assert 'COPY workspace/ /workspace/' not in text
    assert text.index('git add -f')<text.index('COPY --chown=0:0 --chmod=0111')
    assert '0:0:111:1' in text and proof['observation_sha256'] in text
    assert observer.REMOVE in (view/'tests/test.sh').read_text()
    assert fixture_seal.seal_inputs(pkg,tmp_path/'sealed') is False
    observer.check_submission(public,proof['observation_sha256'])
    shutil.copy2(ws/'executable',public/'renamed')
    with pytest.raises(ValueError):observer.check_submission(public,proof['observation_sha256'])
    (public/'renamed').unlink()
    (public/'executable').write_bytes(b'changed')
    with pytest.raises(ValueError):observer.check_submission(public,proof['observation_sha256'])


@pytest.mark.parametrize('bad',['mode','extra','mutation','leak','raw','launcher','missing','other','collector'])
def test_observation_is_narrowly_scoped(pkg,bad):
    work=pkg/'environment/workspace'
    f=work/'executable'
    doc=pkg/'task.toml'
    if bad=='mode':f.chmod(0o644)
    if bad=='extra':shutil.copy2(f,work/'reference')
    if bad=='mutation':f.write_bytes(f.read_bytes()[:33])
    if bad=='leak':(work/'main.c').write_text('int main(void){return 0;}')
    if bad=='raw':f.write_text('#!/bin/sh\nexit 0\n')
    if bad=='launcher':(pkg/'tests/test.sh').write_text('#!/bin/sh\nexit 0\n')
    if bad=='missing':f.unlink()
    if bad=='other':doc.write_text(doc.read_text().replace(observer.CATEGORY,'05-spec-to-repo'))
    if bad=='collector':doc.write_text(doc.read_text().replace(',"./executable"',''))
    with pytest.raises(ValueError):package.check(pkg)


@pytest.mark.parametrize('position,byte',[(0,1),(4,1),(5,2),(18,1),(56,0),(58,0),(60,0)])
def test_wrong_program_identity_rejected(native,position,byte):
    data=bytearray(native)
    data[position]=byte
    with pytest.raises(ValueError):observer.native(bytes(data))
