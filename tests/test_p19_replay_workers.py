"""Bounded replay is limited to the public receiver and the final image check."""
from pathlib import Path
import sys
import threading

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from workspace import receiver


ARMS = ('submission', 'oracle', 'nop')
SETTING = 'LOOM_P19_REPLAY_WORKERS'


@pytest.mark.parametrize('workers', [None, '1', '2', '3'])
def test_proof_isolation_and_limit(monkeypatch, tmp_path, workers):
    if workers is None:
        monkeypatch.delenv(SETTING, raising=False)
    else:
        monkeypatch.setenv(SETTING, workers)
    count = int(workers or 1)
    start = threading.Barrier(count, timeout=10)
    lock = threading.Lock()
    busy = set()
    seen = []
    peak = []
    publication = {}
    original = {'dir': tmp_path / 'answer', 'hash': 'a' * 64}

    def run(pkg, image, arm, proof, answer):
        assert (pkg, image, proof) == ('pkg', 'image', tmp_path / arm)
        assert answer == original and answer is not original
        answer['hash'] = 'private'
        proof.mkdir()
        with lock:
            busy.add(arm)
            seen.append(arm)
            first = len(seen) <= count
            peak.append(len(busy))
        if first:
            start.wait()
        with lock:
            busy.remove(arm)
        return {'arm': arm}

    def report(arm, result):
        with lock:
            assert arm not in publication
            publication[arm] = result

    monkeypatch.setattr(receiver, 'check_in_container', run)
    actual = receiver.replay_controls('pkg', 'image', tmp_path, original, report)
    assert list(publication) == list(actual) == list(ARMS)
    assert publication == actual == {k: {'arm': k} for k in ARMS}
    assert sorted(seen) == sorted(ARMS)
    assert not busy and max(peak) == count and original['hash'] == 'a' * 64
    if count == 1:
        assert seen == list(ARMS)


@pytest.mark.parametrize('invalid', ['', '0', '-1', '4', '01', 'all'])
def test_invalid_limit_fails_before_launch(monkeypatch, tmp_path, invalid):
    monkeypatch.setenv(SETTING, invalid)
    monkeypatch.setattr(receiver, 'check_in_container', lambda *args: pytest.fail('unexpected execution'))
    with pytest.raises(ValueError, match=SETTING):
        receiver.replay_controls('pkg', 'image', tmp_path, {}, None)


@pytest.mark.parametrize('error', ['run', 'report'])
def test_abort_joins_started_work_without_retry(monkeypatch, tmp_path, error):
    monkeypatch.setenv(SETTING, '3')
    joined = threading.Barrier(3, timeout=10)
    failed = threading.Event()
    finished = set()
    lock = threading.Lock()

    def run(pkg, image, arm, proof, answer):
        proof.mkdir()
        try:
            joined.wait()
            if arm == 'submission':
                if error == 'run':
                    failed.set()
                    raise ValueError('check failed')
            else:
                assert failed.wait(10)
            return arm
        finally:
            with lock:
                finished.add(arm)

    def report(arm, result):
        if arm == 'submission':
            failed.set()
            raise ValueError('report failed')

    monkeypatch.setattr(receiver, 'check_in_container', run)
    with pytest.raises(ValueError, match=('check' if error == 'run' else 'report') + ' failed'):
        receiver.replay_controls('pkg', 'image', tmp_path, {}, report)
    assert finished == set(ARMS)
    assert not (tmp_path / 'match.json').exists()
