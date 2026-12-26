"""Static credential markers and binary fixtures in the opt-in task profile."""
from pathlib import Path
import subprocess as sp
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import package


@pytest.fixture(scope='module')
def ephemeral():
    # Key bytes stay in pipes, with no logging, shell or external service.
    return sp.check_output(['openssl','genpkey','-algorithm','ED25519'],stderr=sp.DEVNULL)


def encoded(key,*args):
    return sp.check_output(['openssl','pkey','-outform','DER',*args],input=key,stderr=sp.DEVNULL)


def test_positive_and_negative_controls(ephemeral):
    assert package.private_material(ephemeral)
    assert package.private_material(encoded(ephemeral))
    assert not package.private_material(encoded(ephemeral,'-pubout'))
    assert not package.private_material(b'0\x09\x02\x01\x00abcdef')


@pytest.mark.parametrize('kind',['RSA ','ENCRYPTED ','OPENSSH ','EC ','DSA ','ED25519 ',''])
def test_private_pem_header(kind):
    marker='-----BEGIN '+kind+'PRIVATE KEY'+'-----'
    assert package.private_material(('text\n'+marker+'\n').encode())


@pytest.mark.parametrize('data',[b'',b'ordinary file',b'0\xff\x02\x01\x00sixsix',b'-----BEGIN CERTIFICATE-----'])
def test_nonkey_material(data):
    assert not package.private_material(data)


@pytest.mark.parametrize('name',['environment/workspace/test/sample.bin','tests/suite/data','solution/starter.txt'])
def test_credential_rejected_without_extension(tmp_path,ephemeral,name):
    f=tmp_path/name
    f.parent.mkdir(parents=True)
    f.write_bytes(encoded(ephemeral))
    with pytest.raises(ValueError,match='private data in '+name):
        package.inventory(tmp_path)
    f.write_bytes(encoded(ephemeral,'-pubout'))
    assert name in package.inventory(tmp_path)


def test_missing_parser_fails_closed(ephemeral,monkeypatch):
    data=encoded(ephemeral)
    def unavailable(*a,**kw):
        assert kw['stdout']==kw['stderr']==sp.DEVNULL
        assert kw['start_new_session'] and kw['timeout']<=8
        raise FileNotFoundError
    monkeypatch.setattr(sp,'run',unavailable)
    with pytest.raises(ValueError,match='binary credential inspection unavailable'):
        package.private_material(data)

import io
import gzip
import bz2
import lzma
import tarfile
import zipfile
from workspace import fixtures


def fixture_blob(kind,data):
    if kind=='gz':return gzip.compress(data)
    if kind=='xz':return lzma.compress(data)
    if kind=='bz2':return bz2.compress(data)
    buf=io.BytesIO()
    if kind=='zip':
        with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr('fixture',data)
    else:
        with tarfile.open(fileobj=buf,mode='w:gz' if kind=='tgz' else 'w:') as tar:
            info=tarfile.TarInfo('fixture')
            info.size=len(data)
            tar.addfile(info,io.BytesIO(data))
    return buf.getvalue()


@pytest.mark.parametrize('kind',['gz','bz2','xz','zip','tar','tgz'])
def test_nested_release_private_key_rejected(ephemeral,kind):
    private=fixture_blob('zip',fixture_blob(kind,encoded(ephemeral)))
    public=fixture_blob('zip',fixture_blob(kind,encoded(ephemeral,'-pubout')))
    with pytest.raises(ValueError,match='private data'):
        fixtures.Inspection().visit(private)
    fixtures.Inspection().visit(public)


def test_nested_limits(monkeypatch):
    x=fixtures.Inspection()
    x.left=19
    x.visit(fixture_blob('gz',b'0'*10))
    with pytest.raises(ValueError,match='limit'):
        x.visit(fixture_blob('zip',b'0'*10))
    blob=b'just a file'
    for _ in range(7):
        blob=fixture_blob('gz',blob)
    with pytest.raises(ValueError,match='limit'):
        fixtures.Inspection().visit(blob)


@pytest.mark.parametrize('name',['task.tar','rollout/run-001/submission.tar.gz','rollout/run-001/session.jsonl'])
def test_release_guard_covers_answer_and_transcript(tmp_path,ephemeral,name):
    from workspace import release_archive as arc
    for part in arc.ALL:
        p=tmp_path/part
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(fixture_blob('tgz',b'fixture') if part.endswith(('.tar.gz','.tar')) else b'{}')
    assert fixtures.check(tmp_path)==0
    f=tmp_path/name
    f.write_bytes(ephemeral if name.endswith('.jsonl') else fixture_blob('tgz',fixture_blob('gz',encoded(ephemeral))))
    with pytest.raises(ValueError,match='private data'):
        fixtures.check(tmp_path)


def display_fixture(monkeypatch,extra=None):
    import hashlib
    buf=io.BytesIO()
    path=fixtures._DISPLAY_RECORD[0]
    content=b'labels-sk-'+b'A'*31
    with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(path,content)
        if extra is not None:
            z.writestr('another',extra)
    outer=buf.getvalue()
    monkeypatch.setattr(fixtures,'_DISPLAY_RECORD',
                        (path,hashlib.sha256(outer).hexdigest(),hashlib.sha256(content).hexdigest(),((7,34),)))
    return outer,path,content


def test_public_display_record_is_bound_to_zip_and_exact_content(monkeypatch):
    outer,path,data=display_fixture(monkeypatch)
    assert package.private_material(data)
    assert fixtures._reviewed_display_table(data,(outer,path))
    audit=fixtures.Inspection()
    audit.visit(outer)
    assert audit.members==1 and audit.left==fixtures.EXPANDED_LIMIT-len(data)
    with pytest.raises(ValueError,match='private data'):
        audit.visit(data)
    assert not fixtures._reviewed_display_table(data+b'!',(outer,path))
    assert not fixtures._reviewed_display_table(data[:-1]+b'B',(outer,path))
    assert not fixtures._reviewed_display_table(data,(outer+b'!',path))
    assert not fixtures._reviewed_display_table(data,(outer,'another'))
    with pytest.raises(ValueError,match='private data'):
        audit.visit(outer+b'!')


def test_public_display_record_does_not_skip_the_next_member(monkeypatch,ephemeral):
    outer,path,data=display_fixture(monkeypatch,extra=ephemeral)
    assert fixtures._reviewed_display_table(data,(outer,path))
    audit=fixtures.Inspection()
    with pytest.raises(ValueError,match='private data'):
        audit.visit(outer)
    assert audit.members==2


def test_new_marker_still_stops_the_zip(monkeypatch):
    import re
    outer,path,data=display_fixture(monkeypatch)
    assert fixtures._reviewed_display_table(data,(outer,path))
    monkeypatch.setattr(package,'BANNED',re.compile(package.BANNED.pattern+b'|labels'))
    with pytest.raises(ValueError,match='private data'):
        fixtures.Inspection().visit(outer)
