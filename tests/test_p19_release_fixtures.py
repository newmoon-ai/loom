"""Cross-archive accounting and public fixture identity checks."""
from pathlib import Path
import bz2
import gzip
import hashlib
import io
import sys
import tarfile
import zipfile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from workspace import fixtures


def make_tar(path, *entries):
    with tarfile.open(path, 'w') as archive:
        for name, body in entries:
            member = tarfile.TarInfo(name)
            member.size = len(body)
            archive.addfile(member, io.BytesIO(body))
    return path


SRC = 'pkg/environment/workspace/cache/data.gz'
OUT = 'files/0/cache/data.gz'


def test_reuse_only_identical_starting_inputs(tmp_path):
    payload = gzip.compress(b'x' * 480)
    q = fixtures.Inspection()
    q.left = 480
    q.archive(make_tar(tmp_path / 'task.tar', (SRC, payload)))
    q.archive(make_tar(tmp_path / 'answer.tar', (OUT, payload)))
    assert q.members == 1 and q.left == 0
    with pytest.raises(ValueError, match='inspection limit'):
        q.archive(make_tar(tmp_path / 'another.tar', (OUT, payload)))


@pytest.mark.parametrize('path,changed', [
    ('files/0/cache/new.gz', False), ('files/1/cache/data.gz', False),
    ('pkg/tests/cache/data.gz', False), (OUT, True)])
def test_no_cross_path_or_changed_content_reuse(tmp_path, path, changed):
    payload = gzip.compress(b'x' * 480)
    q = fixtures.Inspection()
    q.left = 480
    q.archive(make_tar(tmp_path / 'task.tar', (SRC, payload)))
    other = gzip.compress(b'y' * 480) if changed else payload
    with pytest.raises(ValueError, match='inspection limit'):
        q.archive(make_tar(tmp_path / 'answer.tar', (path, other)))


def test_partial_or_failed_inspections_do_not_populate_cache(tmp_path):
    payload = gzip.compress(b'x' * 120)
    q = fixtures.Inspection()
    with pytest.raises(ValueError, match='unreadable nested fixture'):
        q.archive(make_tar(tmp_path / 'task.tar', (SRC, payload), ('bad', b'BZhxxx')))
    q.left = 0
    with pytest.raises(ValueError, match='inspection limit'):
        q.archive(make_tar(tmp_path / 'answer.tar', (OUT, payload)))


def test_repeated_inputs_in_the_same_archive_are_counted(tmp_path):
    payload = gzip.compress(b'x' * 480)
    q = fixtures.Inspection()
    q.left = 480
    with pytest.raises(ValueError, match='inspection limit'):
        q.archive(make_tar(tmp_path / 'task.tar', (SRC, payload), (SRC, payload)))
    q = fixtures.Inspection()
    q.left = 480
    q.archive(make_tar(tmp_path / 'start.tar', (SRC, payload)))
    with pytest.raises(ValueError, match='inspection limit'):
        q.archive(make_tar(tmp_path / 'answer.tar', (OUT, payload), (OUT, payload)))


def test_changed_answer_is_rescanned_for_private_material(tmp_path):
    q = fixtures.Inspection()
    q.archive(make_tar(tmp_path / 'task.tar', (SRC, gzip.compress(b'plain'))))
    sample = b'sk-' + b'X' * 40
    with pytest.raises(ValueError, match='private data'):
        q.archive(make_tar(tmp_path / 'answer.tar', (OUT, gzip.compress(sample))))


def test_reviewed_member_requires_both_digests_and_marker_layout(monkeypatch):
    name = next(n for n in fixtures._PUBLIC_INPUTS if n.endswith('jws_test.go'))
    digest = lambda b: hashlib.sha256(b).hexdigest()
    example = b'-----BEGIN ' + b'PRIVATE' + b' KEY-----'
    assert not fixtures.reviewed_public_input(example, (b'parent', name))
    monkeypatch.setitem(fixtures._PUBLIC_INPUTS, name, (digest(b'parent'), digest(example), 1))
    monkeypatch.setattr(fixtures, '_GO_ZIPS', {'demo': digest(b'parent')})
    assert fixtures.reviewed_public_input(example, (b'parent', name))
    assert not fixtures.reviewed_public_input(example + b'!', (b'parent', name))
    assert not fixtures.reviewed_public_input(example, (b'other', name))
    assert not fixtures.reviewed_public_input(example, (b'parent', 'elsewhere'))
    assert not fixtures.reviewed_public_input(example, None)
    monkeypatch.setitem(fixtures._PUBLIC_INPUTS, name, (digest(b'parent'), digest(example), 2))
    assert not fixtures.reviewed_public_input(example, (b'parent', name))


def test_unrecognized_workbook_is_still_bounded(monkeypatch):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr('xl/worksheets/sheet1.xml', b'c' * 8192)
    monkeypatch.setattr(fixtures, 'MEMBER_LIMIT', 1024)
    with pytest.raises(ValueError, match='inspection limit'):
        fixtures.Inspection().member('files/0/test/TestZip64.xlsx', stream.getvalue())


def test_large_entry_is_never_read_without_complete_parent_pin():
    entry = zipfile.ZipInfo('xl/worksheets/sheet1.xml')
    entry.file_size = fixtures._ZIP64_BYTES
    entry.compress_size = 8545231
    assert not fixtures.verified_zip64_sheet(bytes(8551019), None, entry)



@pytest.mark.parametrize('bad', ['', 'encrypted', 'name', 'compressed', 'parent', 'member', 'short', 'long'])
def test_generated_sheet_requires_both_digests_and_exact_bounds(monkeypatch, bad):
    workbook = b'archive'
    sheet = b'numbers'
    entry = zipfile.ZipInfo('xl/worksheets/sheet1.xml')
    entry.file_size = len(sheet)
    entry.compress_size = 3
    key = (len(workbook), entry.compress_size, entry.file_size)
    monkeypatch.setitem(fixtures._VERIFIED_SHEETS, key,
                        (hashlib.sha256(workbook).hexdigest(), hashlib.sha256(sheet).hexdigest()))
    if bad == 'encrypted':
        entry.flag_bits |= 1
    if bad == 'name':
        entry.filename = 'xl/worksheets/sheet2.xml'
    if bad == 'compressed':
        entry.compress_size += 1
    if bad == 'parent':
        workbook = b'changed'
    if bad in ('encrypted', 'name', 'compressed', 'parent'):
        assert not fixtures.verified_zip64_sheet(workbook, None, entry)
        return

    class Member:
        def open(self, item):
            assert item is entry
            return io.BytesIO({'member': b'changed', 'short': sheet[:-1],
                               'long': sheet + b'x'}.get(bad, sheet))

    if bad:
        with pytest.raises(ValueError):
            fixtures.verified_zip64_sheet(workbook, Member(), entry)
    else:
        assert fixtures.verified_zip64_sheet(workbook, Member(), entry)


@pytest.mark.parametrize('chunks', [(b'<x/>',), (b'<x', b'/>'), (b'', b'<x/>', b'')])
def test_bzip2_non_tar_fixture_across_approved_and_answer_copies(tmp_path, chunks):
    path = 'test/assets/sample.xml.bz2'
    stream = b''.join(map(bz2.compress, chunks))
    assert fixtures.bzip2_payload(stream, 4) == b'<x/>'
    q = fixtures.Inspection()
    q.left = 4
    q.archive(make_tar(tmp_path / 'task.tar', ('pkg/environment/workspace/' + path, stream)))
    q.archive(make_tar(tmp_path / 'answer.tar', ('files/0/' + path, stream)))
    assert q.members == 1 and q.left == 0


@pytest.mark.parametrize('tail', [b'!', b'BZh', b'BZh1', bz2.compress(b'two')[:-1]])
def test_bzip2_rejects_trailing_or_truncated_data(tail):
    stream = bz2.compress(b'one') + tail
    with pytest.raises(ValueError, match='incomplete nested bzip2'):
        fixtures.bzip2_payload(stream, 100)
    with pytest.raises(ValueError, match='unreadable nested fixture'):
        fixtures.Inspection().member('sample.xml.bz2', stream)


def test_combined_streams_and_their_expansion_are_bounded(monkeypatch):
    x = bz2.compress(b'text') + bz2.compress(b'body')
    with pytest.raises(ValueError, match='inspection limit'):
        fixtures.bzip2_payload(x, 7)
    monkeypatch.setattr(fixtures, 'COUNT_LIMIT', 2)
    with pytest.raises(ValueError, match='inspection limit'):
        fixtures.bzip2_payload(x + bz2.compress(b''), 8)


def test_bzip2_checks_nested_data_and_cross_stream_private_markers(monkeypatch):
    monkeypatch.setattr(fixtures.package, 'private_material', lambda b: b'private-example' in b)
    body = bz2.compress(b'private-') + bz2.compress(b'example')
    for data in (body, gzip.compress(body), bz2.compress(body)):
        with pytest.raises(ValueError, match='private data'):
            fixtures.Inspection().member('sample.xml.bz2', data)


def test_bzip2_stream_boundary_crossing_chunk_end():
    payload = b''.join(hashlib.sha256(str(i).encode()).digest() for i in range(3000))
    stream = bz2.compress(payload)
    assert len(stream) > 65536
    assert fixtures.bzip2_payload(stream + bz2.compress(b''), len(payload)) == payload
    with pytest.raises(ValueError, match='inspection limit'):
        fixtures.bzip2_payload(stream, len(payload) - 1)
