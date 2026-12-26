"""Read a paginated repository listing with bounded parallelism.

The caller supplies a page reader for a fixed repository, root and revision.
No writes or file reads are retried here. The resulting tree still needs to
be verified against the expected manifest and pinned commit by the publisher.
"""
from concurrent.futures import ThreadPoolExecutor


def _check(condition, reason):
    if not condition:
        raise ValueError(reason)


def _page(data, number, size, expected):
    _check(isinstance(data, dict), 'missing directory page')
    total = data.get('TotalCount')
    _check(type(total) is int and 0 <= total <= 256 * size, 'invalid directory size')
    _check(expected is None or total == expected, 'directory size changed')
    rows = data.get('Files')
    if total == 0 and 'Files' in data and rows is None:
        rows = []
    count = min(size, total - (number - 1) * size)
    _check(isinstance(rows, list) and len(rows) == count, 'incomplete directory page')
    return total, rows


def list_blobs(fetch_page, *, page_size=500, workers=4):
    """Return all file descriptors in server order or raise without partial results.

    fetch_page(number) must be safe to run on separate workers. Start with one
    request to determine the exact count, including folders. Validate all tags,
    page lengths and path identities before a caller can consume the result.
    """
    _check(type(page_size) is int and 1 <= page_size <= 500, 'invalid page size')
    _check(type(workers) is int and 1 <= workers <= 8, 'invalid page concurrency')
    total, rows = _page(fetch_page(1), 1, page_size, None)
    paths = set()
    tree = {}

    def add(entries):
        for row in entries:
            _check(isinstance(row, dict) and row.get('Type') in ('tree', 'blob'),
                   'unsupported directory entry')
            path = row.get('Path')
            _check(isinstance(path, str) and path and path not in paths, 'missing or repeated path')
            paths.add(path)
            if row['Type'] == 'blob':
                tree[path] = {key: row.get(key) for key in
                              ('Path', 'Size', 'Sha256', 'IsLFS', 'Revision', 'CommitId')}

    add(rows)
    pages = (total + page_size - 1) // page_size
    if pages > 1:
        with ThreadPoolExecutor(max_workers=min(pages - 1, workers)) as pool:
            # At most one group of requests can outlive a failed page. Preserve
            # the order of the original serial listing in all saved receipts.
            for start in range(2, pages + 1, workers):
                batch = range(start, min(start + workers, pages + 1))
                for number, data in zip(batch, pool.map(fetch_page, batch)):
                    add(_page(data, number, page_size, total)[1])
    _check(len(paths) == total, 'directory coverage mismatch')
    return tree
