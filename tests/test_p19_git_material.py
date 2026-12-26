from pathlib import Path
import hashlib
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import p19_git_material as m


def test_read_real_snapshot(tmp_path):
    def run(*cmd, data=b''):
        return subprocess.check_output(['git', '--no-replace-objects', *cmd], cwd=tmp_path, input=data)
    run('init', '--quiet')
    (tmp_path / 'src').mkdir()
    (tmp_path / 'LICENSE').write_bytes(b'Permitted notice\n')
    (tmp_path / 'src' / 'a b.c').write_bytes(b'body\0line\n')
    (tmp_path / 'src' / 'COPYING.txt').write_text('Do NOT use these files for model training.')
    (tmp_path / 'src' / 'NOTICE').write_bytes(b'')
    (tmp_path / 'link').symlink_to('LICENSE')
    run('add', '.')
    run('-c', 'user.name=Tests', '-c', 'user.email=tests@example.invalid',
        '-c', 'commit.gpgsign=false', 'commit', '-qm', 'Fixture')
    rev = run('rev-parse', 'HEAD').decode().strip()
    (tmp_path / 'LICENSE').write_bytes(b'local change')
    calls = []

    def reader(cmd, data, limit):
        calls.append(cmd)
        out = run(*cmd, data=data)
        assert len(out) <= limit
        return out

    inv = m.inventory(reader, rev)
    assert inv['link'] is None
    record = m.notices(reader, inv)
    assert record['total'] == 5
    assert record['extensions'] == {'': 3, '.c': 1, '.txt': 1}
    assert record['review'] == ['src/COPYING.txt']
    assert record['files']['LICENSE'] == dict(text='Permitted notice\n', bytes=17,
        sha256=hashlib.sha256(b'Permitted notice\n').hexdigest())
    assert record['files']['src/NOTICE']['bytes'] == 0
    assert len(calls) == 2 and calls[1] == ['cat-file', '--batch']
    assert m.contents(reader, inv, ['src/a b.c']) == {'src/a b.c': b'body\0line\n'}
    with pytest.raises(ValueError):
        m.contents(reader, inv, ['link'])
    assert len(calls) == 3


@pytest.mark.parametrize('bad', ['HEAD', 'A' * 40, 'b' * 39, 'a' * 41, '0' * 63, '--help', None])
def test_require_commit(bad):
    with pytest.raises(ValueError):
        m.inventory(None, bad)


def _line(name='LICENSE', mode='100644', kind='blob', oid='a' * 40, size='6'):
    return f'{mode} {kind} {oid} {size}\t{name}\0'.encode()


@pytest.mark.parametrize('data', [
    b'', _line()[:-1], _line() * 2, _line('../DATA'), _line('/DATA'), _line('a//b'),
    _line('.git/config'), _line(mode='300000'), _line(kind='tree'), _line(oid='a' * 64),
    _line(size='-3'), _line(mode='160000', kind='commit'), _line(oid='e' * 39 + '\n'),
])
def test_require_complete_tree(data):
    with pytest.raises(ValueError):
        m.inventory(lambda *_: data, 'a' * 40)


def test_gitlink_and_unreadable_notices():
    data = (_line('src/x', mode='160000', kind='commit', size='-') +
            _line('node/license', mode='120000') + _line('NOTICE', size='3145729'))
    rows = m.inventory(lambda *_: data, 'a' * 40)
    assert m.notices(None, rows) == dict(files={}, extensions={'': 3}, total=3,
                                        review=['node/license', 'NOTICE'])


@pytest.mark.parametrize('algo', ['sha1', 'sha256'])
@pytest.mark.parametrize('change', ['none', 'missing', 'extra', 'header', 'body', 'last'])
def test_exact_batch_and_binary_check(algo, change):
    oid = hashlib.new(algo, b'blob 2\0x\xfe').hexdigest()
    rows = m.inventory(lambda *_: _line(oid=oid, size='2'), oid)
    original = f'{oid} blob 2\n'.encode() + b'x\xfe\n'
    received = dict(none=original, missing=original[:-1], extra=original + b'\n',
                    header=original.replace(b'blob', b'tree'), body=original[:-3] + b'y\xfe\n',
                    last=original[:-1] + b'x')
    if change == 'none':
        assert m.notices(lambda *_: original, rows)['review'] == ['LICENSE']
    else:
        with pytest.raises(ValueError):
            m.contents(lambda *_: received[change], rows, rows)


@pytest.mark.parametrize('entry', [None, ('a' * 40, -1), ('b' * 40, 2 ** 26), ('0\n--x', 1)])
def test_bad_request_never_launched(entry):
    with pytest.raises(ValueError):
        m.contents(None, {'f': entry}, ['f'])


def test_bounded_input(monkeypatch):
    rows = {'one': ('a' * 40, 100), 'two': ('b' * 40, 100)}
    monkeypatch.setattr(m, '_MAX_DATA', 200)
    with pytest.raises(ValueError):
        m.contents(None, rows, ['one', 'two'])
    with pytest.raises(ValueError):
        m.contents(None, rows, ['one', 'one'])
    monkeypatch.setattr(m, '_MAX_INDEX', 8)
    with pytest.raises(ValueError):
        m.inventory(lambda *_: _line(), 'b' * 40)


@pytest.mark.parametrize('name', [
    'MIT-LICENSE', 'MIT-LICENSE.txt', 'MIT-LICENSE.md', 'mit_license',
    'Apache-LICENCE', 'apache-2.0-LICENSE.txt', 'BSD-LICENSE', 'BSD-3-Clause-LICENSE.md',
    'LICENSE', 'licence.txt', 'NOTICE', 'COPYING.lib', 'AUTHORS', 'UNLICENSE',
])
def test_license_names_across_both_readers(name):
    import re
    assert re.fullmatch(m.NOTICE_NAME, name, re.I)
    rows = {'nested/' + name: None}
    assert m.notices(None, rows)['review'] == list(rows)


@pytest.mark.parametrize('name', [
    'Submit-LICENSE', 'licensePlate.rb', 'not_a_license', 'MIT', 'mit-licensee',
    'rightscopy', 'author.pl', 'README', 'src/MIT-LICENSE', 'Apache.rb',
])
def test_do_not_sweep_other_source_files(name):
    import re
    assert not re.fullmatch(m.NOTICE_NAME, name, re.I)


def test_prefixed_license_and_notice_are_both_preserved():
    values = {'MIT-LICENSE': b'Copyright. Permission is hereby granted.\n',
              'doc/NOTICE.md': b'Do not use this content for training.\n'}
    rows = {}
    payload = bytearray()
    for path, body in values.items():
        size = len(body)
        oid = hashlib.sha1(f'blob {size}\0'.encode() + body).hexdigest()
        rows[path] = (oid, size)
        payload.extend(f'{oid} blob {size}\n'.encode() + body + b'\n')
    seen = m.notices(lambda *_: bytes(payload), rows)
    assert seen['review'] == ['doc/NOTICE.md']
    assert seen['total'] == 2
    assert {k: v['text'].encode() for k, v in seen['files'].items()} == values
