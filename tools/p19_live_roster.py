"""Read append-only P19 cohorts without draining checks or pausing transfers.

The station's existing loader verifies each join against the base inventory,
the completion receipts and the cumulative manifests. This module pins the
result, and only swaps a complete immutable view after an append. Work already
running can finish with its original view and receipt ancestry.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from threading import RLock
from types import MappingProxyType
from typing import Mapping


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _read(path):
    path = Path(path)
    _check(path.absolute() == path.resolve(strict=True), 'indirect roster path')
    with path.open('rb') as f:
        meta = os.fstat(f.fileno())
        _check(stat.S_ISREG(meta.st_mode) and meta.st_nlink <= 1, 'unsafe roster file')
        data = f.read()
        end = os.fstat(f.fileno())
    _check(len(data) == meta.st_size == end.st_size and meta.st_mtime_ns == end.st_mtime_ns,
           'roster file changed in place')
    return data


def _joins(payload):
    value = json.loads(payload)
    _check(isinstance(value, dict) and set(value) == {'joins', 'last'}, 'invalid roster pointer')
    rows = value['joins']
    _check(isinstance(rows, list) and rows, 'empty join sequence')
    for item in rows:
        _check(isinstance(item, list) and len(item) == 2
               and isinstance(item[0], str) and re.fullmatch('join545[a-z]+', item[0])
               and isinstance(item[1], str) and re.fullmatch('[a-f0-9]{64}', item[1]),
               'invalid roster reference')
    _check(all(len({r[i] for r in rows}) == len(rows) for i in (0, 1)), 'duplicate join')
    _check(rows[-1][0] == value['last'], 'wrong current join')
    return tuple(map(tuple, rows))


@dataclass(frozen=True)
class Snapshot:
    key: str
    path: Path
    digest: str
    group: tuple
    members: Mapping[str, int]
    history: Mapping[str, int]
    joins: tuple

    @property
    def count(self):
        return len(self.group)


def _build(joins, loaded, previous):
    path, digest, group, history = loaded
    key, expected = joins[-1]
    _check(digest == expected, 'unpinned roster digest')
    raw = _read(path)
    _check(hashlib.sha256(raw).hexdigest() == expected and json.loads(raw) == group,
           'roster does not match the pinned payload')
    _check(isinstance(group, list) and group, 'empty roster')
    ancestry = tuple(history)
    _check(len(ancestry) == len(joins) + 1 and ancestry[1:] == tuple(h for _, h in joins),
           'wrong receipt history')
    sizes = list(history.values())
    _check(all(type(n) is int and n > 0 for n in sizes)
           and all(a < b for a, b in zip(sizes, sizes[1:]))
           and sizes[-1] == len(group), 'wrong cohort size')
    for row in group:
        _check(isinstance(row, dict) and all(isinstance(v, str) for v in row.values())
               and row.get('task') and row.get('path'), 'invalid roster row')
    members = {v['task']: i for i, v in enumerate(group)}
    _check(len(group) == len(members) == len({v['path'] for v in group}), 'duplicate task or path')
    if previous:
        _check(tuple(history.items())[:len(previous.history)] == tuple(previous.history.items()),
               'rewritten receipt history')
        _check(previous.group == tuple(group[:previous.count]), 'existing task changed')
    return Snapshot(key, Path(path), digest, tuple(MappingProxyType(row.copy()) for row in group),
                    MappingProxyType(members), MappingProxyType(dict(history)), joins)


class LiveRoster:
    """One reader per process. load_groups must validate the full source chain."""

    def __init__(self, pointer, load_groups):
        self._pointer = Path(pointer)
        self._load = load_groups
        self._lock = RLock()
        self._snapshot = None
        self._payload = None

    def current(self):
        with self._lock:
            for _ in range(4):
                payload = _read(self._pointer)
                if self._payload == payload:
                    return self._snapshot
                joins = _joins(payload)
                prev = self._snapshot
                if prev:
                    _check(joins[:len(prev.joins)] == prev.joins, 'fork or rollback')
                    if joins == prev.joins:
                        self._payload = payload
                        return prev
                try:
                    candidate = _build(joins, self._load(joins[-1][0]), prev)
                except (AssertionError, OSError, ValueError):
                    if _read(self._pointer) != payload:
                        continue
                    raise
                if _read(self._pointer) != payload:
                    continue
                self._snapshot = candidate
                self._payload = payload
                return candidate
            raise RuntimeError('roster changed repeatedly while loading')
