from pathlib import Path
import os
import subprocess as sp
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import fixture_seal as seal, fixture_tree


def source(tmp_path):
    pkg=tmp_path/'v1/pkg'
    d=pkg/'tests'
    (d/'frozen').mkdir(parents=True)
    (d/'test.sh').write_text(seal.stock())
    (d/'test.sh').chmod(0o755)
    (d/'checks.py').write_text('pass\n')
    (d/'judge.py').write_text('pass\n')
    (d/'frozen/input with space').write_bytes(b'test data')
    return pkg,tmp_path/'v1/seal',d


def test_binding_survives_copy_and_refuses_mutable_inputs(tmp_path):
    pkg,dest,d=source(tmp_path)
    assert seal.seal_inputs(pkg,dest)
    body=(d/'test.sh').read_text()
    assert not seal.seal_inputs(pkg,dest)
    assert os.access(d/'test.sh',os.X_OK)
    sp.run(['bash','-n',d/'test.sh'],check=True)
    assert fixture_tree.fingerprint(d) in body
    original=(d/'checks.py').read_bytes()
    (d/'checks.py').write_bytes(original+b'pass\n')
    assert fixture_tree.fingerprint(d) not in body
    assert seal.seal_inputs(pkg,dest)
    assert (d/'checks.py').read_bytes()==original+b'pass\n'
    dest.mkdir()
    with pytest.raises(ValueError):
        seal.seal_inputs(pkg,dest)


def test_custom_entry_and_tampered_copy_are_never_rewritten(tmp_path):
    pkg,dest,d=source(tmp_path)
    script=d/'test.sh'
    for b in (b'#!/bin/sh\nexit 1\n',seal.guarded('0'*64)+b'# extra\n'):
        script.write_bytes(b)
        assert not seal.seal_inputs(pkg,dest)
        assert script.read_bytes()==b


@pytest.mark.parametrize('defect',['missing','changed','renamed','group_exec','added','link','fifo','hardlink'])
def test_private_input_drift(tmp_path,defect):
    pkg,dest,d=source(tmp_path)
    expected=fixture_tree.fingerprint(d)
    f=d/'frozen/input with space'
    if defect=='missing':f.unlink()
    if defect=='changed':f.write_bytes(b'test Date')
    if defect=='renamed':f.rename(f.with_name('different'))
    if defect=='group_exec':f.chmod(0o654)
    if defect=='added':(d/'new').write_text('extra')
    if defect=='link':(d/'link').symlink_to(f)
    if defect=='fifo':os.mkfifo(d/'pipe')
    if defect=='hardlink':os.link(f,d/'hardlink')
    if defect in ('link','hardlink','fifo'):
        with pytest.raises(ValueError):
            fixture_tree.fingerprint(d)
    else:
        assert fixture_tree.fingerprint(d)!=expected


def test_refresh_draft_requires_author_and_does_not_seal(tmp_path,monkeypatch):
    import p19_author
    pkg,dest,d=source(tmp_path)
    line=tmp_path/'lines'/'case'
    draft=line/'work/source/v1'
    draft.mkdir(parents=True)
    pkg.rename(draft/'pkg')
    def require(line_arg=None,write=False):
        assert write
        return line, {}
    monkeypatch.setattr(p19_author,'context',require)
    monkeypatch.setattr(sys,'argv',['p19_author.py','sync-tests','v1'])
    p19_author.main()
    path=draft/'pkg/tests'
    assert fixture_tree.fingerprint(path) in (path/'test.sh').read_text()
    assert not (line/'work/out/VERSION').exists()
    frozen=line/'p19-source/v1'
    assert not frozen.exists()
    frozen.mkdir(parents=True)
    with pytest.raises(ValueError):
        p19_author.main()
