from pathlib import Path
import sys
import threading
import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from p19_repo_pages import list_blobs


def page(n, total=9):
    return {'TotalCount': total, 'Files': [
        {'Path': str(i), 'Type': 'tree' if i == 0 else 'blob', 'Size': 10+i,
         'IsLFS': i % 2 == 0, 'Revision': 'source', 'CommitId': 'c', 'Sha256': str(i),
         'unused': 'ignore'}
        for i in range((n-1)*2, min(total, n*2))
    ]}


@pytest.mark.parametrize('total', [0, 1, 2, 3, 5, 6, 9, 21, 512])
@pytest.mark.parametrize('workers', [1, 2, 4, 8])
def test_exact_order_fields_and_no_overshoot(total, workers):
    seen = []
    def fetch(n):
        seen.append(n)
        return page(n, total)
    actual = list_blobs(fetch, page_size=2, workers=workers)
    assert sorted(seen) == list(range(1, max(1, (total + 1)//2)+1))
    assert list(actual) == list(map(str, range(1, total)))
    for i, record in actual.items():
        assert record == dict(Path=i, Size=10+int(i), IsLFS=int(i)%2 == 0,
                              Revision='source', CommitId='c', Sha256=i)


def test_late_page_does_not_change_results():
    event = threading.Event()
    def fetch(n):
        if n == 2:
            assert event.wait(3)
        if n == 3:
            event.set()
        return page(n)
    assert list(list_blobs(fetch, page_size=2, workers=2)) == list(map(str, range(1, 9)))


@pytest.mark.parametrize('issue', [
    'short', 'long', 'missing', 'changed', 'folder-dupe', 'file-dupe', 'unknown',
    'null', 'wrong-type', 'missing-path', 'extra-tail', 'timeout'
])
def test_incomplete_or_inconsistent_listing_raises(issue):
    def fetch(n):
        data = page(n)
        rows = data['Files']
        if n == 2:
            if issue == 'timeout':
                raise TimeoutError('no response')
            if issue == 'short':
                rows.pop()
            if issue == 'long':
                rows.append(dict(Type='blob', Path='other'))
            if issue == 'missing':
                data.pop('Files')
            if issue == 'changed':
                data['TotalCount'] += 2
            if issue == 'folder-dupe':
                rows[0]['Path'] = '0'
            if issue == 'file-dupe':
                rows[0]['Path'] = '1'
            if issue == 'unknown':
                rows[0]['Type'] = 'special'
            if issue == 'null':
                rows[1] = None
            if issue == 'wrong-type':
                data['TotalCount'] = '9'
            if issue == 'missing-path':
                del rows[0]['Path']
        if n == 5 and issue == 'extra-tail':
            rows.append(dict(Type='blob', Path='more'))
        return data
    with pytest.raises(TimeoutError if issue == 'timeout' else ValueError):
        list_blobs(fetch, page_size=2, workers=2)


@pytest.mark.parametrize('total', [None, -1, 257, 1.0, False, '0', [], {}])
def test_invalid_total(total):
    with pytest.raises(ValueError):
        list_blobs(lambda n: dict(TotalCount=total, Files=[]), page_size=1)


@pytest.mark.parametrize('settings', [dict(workers=n) for n in (False, 0, 9, 2.5)] +
                         [dict(page_size=n) for n in (True, 0, 501, 3.5)])
def test_bad_limit_rejected_before_fetch(settings):
    with pytest.raises(ValueError):
        list_blobs(lambda n: pytest.fail('unexpected directory request'), **settings)


def test_empty_nullable_list_and_missing_metadata():
    assert list_blobs(lambda n: dict(TotalCount=0, Files=None)) == {}
    for value in (None, [], {}, dict(TotalCount=0), dict(TotalCount=1, Files=None)):
        with pytest.raises(ValueError):
            list_blobs(lambda n: value)
