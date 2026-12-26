from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
import threading

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from p19_live_roster import LiveRoster


class Station:
    def __init__(self, path):
        self.home = path
        self.pointer = path / 'head.json'
        self.payload = {'joins': []}
        self.group = [dict(task='base', path='base', intake='x')]
        self.history = {'a'*64: 1}
        self.loaded = []
        self.after_load = None
        self.add()
        self.reader = LiveRoster(self.pointer, self.load)

    def publish(self, payload):
        staged = self.home / 'work'
        staged.write_text(json.dumps(payload))
        staged.replace(self.pointer)

    def add(self, name=None):
        job = 'join545' + chr(ord('a') + len(self.payload['joins']))
        self.group.append(dict(task=name or job, path=job, intake='v1'))
        path = self.home / job
        path.write_text(json.dumps(self.group))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.history[digest] = len(self.group)
        self.payload['joins'].append([job, digest])
        self.payload['last'] = job
        self.publish(self.payload)

    def load(self, job):
        self.loaded.append(job)
        assert job == self.payload['last']
        path = self.home / job
        result = (path, self.payload['joins'][-1][1], json.loads(path.read_bytes()), self.history.copy())
        if self.after_load:
            self.after_load()
        return result


@pytest.fixture
def s(tmp_path):
    return Station(tmp_path)


def test_pinned_work_can_finish_after_append(s):
    first = s.reader.current()
    assert first.count == 2 and first is s.reader.current()
    s.add()
    s.add()
    latest = s.reader.current()
    assert latest.count == 4 and latest.key == 'join545c'
    assert first.key == 'join545a' and latest.group[:2] == first.group
    assert latest.history[first.digest] == first.count
    assert 'join545b' not in first.members
    assert latest.group[latest.members['join545b']]['path'] == 'join545b'
    assert s.loaded == ['join545a', 'join545c']
    with pytest.raises(TypeError):
        latest.members['base'] = 1
    with pytest.raises(TypeError):
        latest.group[0]['task'] = 'renamed'
    with pytest.raises(TypeError):
        latest.history[first.digest] = 9


def test_new_workers_share_a_validated_revision(s):
    pinned = s.reader.current()
    started = threading.Event()
    release = threading.Event()

    def active():
        started.set()
        assert release.wait(10)
        return pinned

    with ThreadPoolExecutor(12) as pool:
        running = pool.submit(active)
        assert started.wait(10)
        s.add()
        try:
            fresh = list(pool.map(lambda _: s.reader.current(), range(120)))
            assert len({id(view) for view in fresh}) == 1
            assert fresh[0].count == 3 and not running.done()
        finally:
            release.set()
        assert running.result().count == 2
    assert s.loaded == ['join545a', 'join545b']


@pytest.mark.parametrize('bad', [
    {}, [], {'last': 'join545a', 'joins': []},
    {'last': 'join545a', 'joins': [['join545a', 'b']]},
    {'last': 'join545a', 'joins': [['../bad', 'b'*64]]},
    {'last': 'join545b', 'joins': [['join545a', 'b'*64]]},
    {'last': 'join545a', 'joins': [['join545a', 'b'*64], ['join545a', 'a'*64]]},
    {'last': 'join545b', 'joins': [['join545a', 'b'*64], ['join545b', 'b'*64]]},
])
def test_bad_pointer_keeps_old_view(s, bad):
    head = s.reader.current()
    s.publish(bad)
    with pytest.raises(ValueError):
        s.reader.current()
    s.publish(s.payload)
    assert s.reader.current() is head


def test_lineage_and_task_mutations_rejected(s):
    s.reader.current()
    old = s.pointer.read_bytes()
    s.add()
    current = s.reader.current()
    s.pointer.write_bytes(old)
    with pytest.raises(ValueError, match='rollback'):
        s.reader.current()
    s.publish(s.payload)
    assert s.reader.current() is current
    s.group[0]['intake'] = 'v2'
    s.add()
    with pytest.raises(ValueError, match='existing task'):
        s.reader.current()
    assert current.group[0]['intake'] == 'x'


def test_digest_chain_cannot_be_substituted(s):
    s.reader.current()
    s.add()
    s.payload['joins'][0][1] = 'f' * 64
    s.publish(s.payload)
    with pytest.raises(ValueError, match='fork'):
        s.reader.current()


def test_consumed_manifest_must_match_loader(s):
    s.reader.current()
    s.add()
    (s.home / 'join545b').write_text('[]')
    with pytest.raises(ValueError, match='pinned payload'):
        s.reader.current()


@pytest.mark.parametrize('mode', ['task', 'path', 'nested', 'history', 'size', 'short', 'anchor'])
def test_reject_inconsistent_manifests(s, mode):
    first = s.reader.current()
    if mode == 'path':
        s.group[0]['path'] = 'join545b'
    if mode == 'nested':
        s.group[0]['intake'] = ['mutable']
    s.add('base' if mode == 'task' else None)
    if mode == 'history':
        s.history[first.digest] = 1
    if mode == 'size':
        s.history[s.payload['joins'][-1][1]] = 5
    if mode == 'short':
        del s.history[first.digest]
    if mode == 'anchor':
        s.history = {'e'*64: 1, **dict(list(s.history.items())[1:])}
    with pytest.raises(ValueError):
        s.reader.current()


@pytest.mark.parametrize('fail', [False, True])
def test_rereads_when_publisher_appends_during_load(s, fail):
    def concurrent():
        s.after_load = None
        s.add()
        if fail:
            raise AssertionError('loader saw a newer pin')
    s.after_load = concurrent
    assert s.reader.current().key == 'join545b'
    assert s.loaded == ['join545a', 'join545b']


def test_unstable_registration_does_not_publish_partial_work(s):
    s.after_load = s.add
    with pytest.raises(RuntimeError, match='repeatedly'):
        s.reader.current()
    s.after_load = None
    assert s.reader.current().key == 'join545e'


def test_validation_error_is_not_concealed(s):
    s.reader.current()
    s.add()

    def broken():
        raise AssertionError('missing completion evidence')
    s.after_load = broken
    with pytest.raises(AssertionError, match='missing completion'):
        s.reader.current()
    s.after_load = None
    assert s.reader.current().count == 3


def test_disallow_linked_input(s):
    real = s.home / 'backup'
    s.pointer.rename(real)
    s.pointer.symlink_to(real)
    with pytest.raises(ValueError, match='indirect'):
        s.reader.current()
    s.pointer.unlink()
    s.pointer.hardlink_to(real)
    with pytest.raises(ValueError, match='unsafe'):
        s.reader.current()
