"""An intentional invalid package is inert. Other archive errors must remain fatal."""
from pathlib import Path
import gzip
import io
import sys
import tarfile
import zipfile
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import fixtures,package


HEADER=bytes.fromhex('1f8b08000000000000ff')
PATH='tests/fixtures/malformed.tar.gz'
SOURCE='pkg/environment/workspace/'+PATH
ANSWER='files/0/'+PATH


@pytest.mark.parametrize('name',[SOURCE,ANSWER])
def test_reviewed_eof_fixture_is_checked_at_the_outer_boundary_only(tmp_path,name):
    f=tmp_path/'candidate.tar'
    with tarfile.open(f,'w') as archive:
        m=tarfile.TarInfo(name)
        m.size=len(HEADER)
        archive.addfile(m,io.BytesIO(HEADER))
    review=fixtures.Inspection()
    review.archive(f)
    assert review.members==0 and review.left==fixtures.EXPANDED_LIMIT
    with pytest.raises(EOFError):
        review.visit(HEADER)


@pytest.mark.parametrize('name,data',[
    (SOURCE,HEADER+b'\0'),(ANSWER,HEADER[:-1]),(SOURCE,HEADER[:-1]+b'\x03'),
    (SOURCE,b'PK\x03\x04invalid'),(SOURCE,gzip.compress(b'private')[:-1]),
    ('other/'+PATH,HEADER),('pkg/tests/fixtures/malformed.tar.gz',HEADER),
    (ANSWER+'/../malformed.tar.gz',HEADER),('files/0/test/fixtures/malformed.tar.gz',HEADER),
    ('files/0/fixtures/malformed.tar.gz',HEADER)])
def test_wrong_shape_or_location_stays_blocked(name,data):
    with pytest.raises(ValueError,match='unreadable nested fixture') as error:
        fixtures.Inspection().member(name,data)
    assert name in str(error.value)


def test_marker_check_still_applies_and_errors_do_not_print_data(monkeypatch):
    monkeypatch.setattr(package,'private_material',lambda b:b==HEADER or b==b'opaque-message')
    for data in (HEADER,gzip.compress(b'opaque-message')):
        with pytest.raises(ValueError,match='private data') as error:
            fixtures.Inspection().member(SOURCE,data)
        assert 'opaque-message' not in str(error.value)


def test_nested_header_never_inherits_outer_approval():
    f=io.BytesIO()
    with zipfile.ZipFile(f,'w') as z:
        z.writestr(SOURCE,HEADER)
    with pytest.raises(ValueError,match='unreadable nested fixture'):
        fixtures.Inspection().member(SOURCE,f.getvalue())


def test_complete_gzip_uses_regular_inspection_even_at_reviewed_path():
    check=fixtures.Inspection()
    check.member(ANSWER,gzip.compress(b'hello'))
    assert check.members==1 and check.left==fixtures.EXPANDED_LIMIT-5


def test_bad_entry_reports_location_without_decoder_text(monkeypatch):
    def fail(*args):
        raise ValueError('sensitive decoder message')
    audit=fixtures.Inspection()
    monkeypatch.setattr(audit,'visit',fail)
    with pytest.raises(ValueError,match='unreadable nested fixture') as error:
        audit.member('pkg/environment/workspace/brand/logo.sketch',b'PK\x03\x04')
    assert 'logo.sketch' in str(error.value)
    assert 'sensitive decoder' not in str(error.value)


def test_prepare_rejects_bad_fixture_before_creating_a_version(tmp_path,monkeypatch):
    from workspace import fixture_seal
    root=tmp_path/'pkg'
    data=root/'environment/workspace/brand/logo.sketch'
    data.parent.mkdir(parents=True)
    data.write_bytes(b'PK\x03\x04invalid')
    target=tmp_path/'frozen'
    monkeypatch.setattr(package.docker_admission,'before_prepare',lambda:None)
    monkeypatch.setattr(fixture_seal,'seal_inputs',lambda *a:None)
    monkeypatch.setattr(package.toolchains,'selected',lambda *a:'go')
    monkeypatch.setattr(package,'recipe',lambda *a:'FROM fake')
    assert 'environment/workspace/brand/logo.sketch' in package.inventory(root)
    with pytest.raises(ValueError,match='unreadable nested fixture.*logo.sketch'):
        package.prepare(root,target,{'dockerfile_sha256':'test'},'example')
    assert not target.exists()


def test_source_and_release_inventory_agree_on_fixture_content(tmp_path):
    root=tmp_path/'pkg'
    data=root/'environment/workspace'/PATH
    data.parent.mkdir(parents=True)
    data.write_bytes(HEADER)
    assert package.inventory(root)==package._inventory(root,templates=(),inspection=fixtures.Inspection())
    data.write_bytes(HEADER+b'bad')
    with pytest.raises(ValueError,match='unreadable nested fixture'):
        package._inventory(root,templates=(),inspection=fixtures.Inspection())


WHEEL_PATH='release-drop/batch-c/delta_ship-1.0-py3-none-any.whl'
TRUNCATED=bytes.fromhex('504b030414000000080000002158d87b761f0c0000000a0000001600000064656c74615f73686970')


@pytest.mark.parametrize('root',['files/0/','pkg/environment/workspace/'])
def test_damaged_wheel_header_no_data(root):
    assert len(TRUNCATED)==40 and TRUNCATED[26:30]==bytes((22,0,0,0))
    assert TRUNCATED[30:]==b'delta_ship'
    review=fixtures.Inspection()
    review.member(root+WHEEL_PATH,TRUNCATED)
    assert review.members==0 and review.left==fixtures.EXPANDED_LIMIT
    with pytest.raises(zipfile.BadZipFile):
        review.visit(TRUNCATED)


@pytest.mark.parametrize('path,blob',[
    ('files/0/'+WHEEL_PATH,TRUNCATED+b'x'),
    ('files/0/'+WHEEL_PATH,TRUNCATED[:-1]+b'!'),
    ('files/0/'+WHEEL_PATH,TRUNCATED[:-1]),
    ('pkg/environment/workspace/'+WHEEL_PATH,TRUNCATED[:-2]+b'..'),
    ('pkg/tests/'+WHEEL_PATH,TRUNCATED),
    ('files/0/wheel.whl',TRUNCATED),
    ('files/0/'+WHEEL_PATH,HEADER),
    (SOURCE,TRUNCATED)])
def test_wrong_wheel_location_or_bytes_still_blocked(path,blob):
    with pytest.raises(ValueError):
        fixtures.Inspection().member(path,blob)


def test_damaged_header_still_inspected(monkeypatch):
    monkeypatch.setattr(package,'private_material',lambda b:b==TRUNCATED)
    with pytest.raises(ValueError,match='private data'):
        fixtures.Inspection().member('files/0/'+WHEEL_PATH,TRUNCATED)
