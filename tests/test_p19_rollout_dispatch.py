"""Handoff safety for append-only rollout receipts."""

from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from p19_rollout_dispatch import drained_tail


def test_success_during_scan_cannot_release_work_already_submitted():
    receipts = {1: 'held', 2: 'held', 3: 'held'}

    def outcome(i):
        if i == 2:
            receipts[0] = 'ticket'
        return receipts.get(i)

    assert drained_tail(range(9), 4, outcome) == (7, 8)


def test_partial_success_still_allows_original_dispatch():
    results = {0: 'held', 1: 'ticket', 2: 'capacity'}
    assert drained_tail(range(10), 3, results.get) == ()


def test_late_ticket_is_conservative_and_task_ids_are_not_positions():
    results = {204: 'ticket', 0: 'capacity', 2: 'paused', 5: 'held'}
    ids = [204, 0, 5, 2, 1, 23, 18, 19, 39]
    assert drained_tail(ids, 4, results.get) == (18, 19, 39)


def test_dispatch_window_and_error_limit():
    results = {i: 'held' for i in range(3)}
    assert drained_tail(range(23), 12, results.get) == ()
    results.update({3: 'started outside batch', 4: 'ticket'})
    assert drained_tail(range(23), 12, results.get) == tuple(range(16, 23))
    assert drained_tail(range(5), 12, results.get) == ()


def test_no_guessing_from_partial_or_out_of_order_evidence():
    outcomes = {0: 'paused', 1: 'capacity', 9: 'paused'}
    with pytest.raises(ValueError, match='order'):
        drained_tail(range(10), 3, outcomes.get)
    outcomes[1] = 'unknown'
    with pytest.raises(ValueError, match='unexpected'):
        drained_tail(range(10), 3, outcomes.get)


@pytest.mark.parametrize('replacement', [None, 'ticket', 'held'])
def test_observed_errors_cannot_disappear_or_change(replacement):
    entries = iter(['paused'] * 3 + [None, replacement, 'paused', 'paused', None])
    with pytest.raises(ValueError, match='changed'):
        drained_tail(range(4), 3, lambda _: next(entries))


@pytest.mark.parametrize('tasks,workers', [
    ([], 1), ([0], 0), ([0], 61), ([0], True), ([1], 1.0), ([0, 0], 1),
    (['1'], 2), ([True], 1), ([-1], 1), (range(301), 20),
])
def test_bad_assignments(tasks, workers):
    with pytest.raises(ValueError, match='assignment'):
        drained_tail(tasks, workers, lambda _: None)


def test_exhaustive_small_interleavings_never_release_a_submitted_task():
    ids = range(7)

    def visit(pending, next_index, receipts, errors):
        if not pending or next_index >= len(ids):
            return
        if errors >= 3:
            assert set(drained_tail(ids, 2, receipts.get)) <= set(ids[next_index:])
            return
        for task in pending:
            for status in ('ticket', 'held', 'paused'):
                failed = errors + int(status != 'ticket')
                submit = failed < 3 and status != 'paused'
                running = pending - {task}
                if submit:
                    running.add(next_index)
                visit(running, next_index + int(submit),
                      {**receipts, task: status}, failed)

    visit({0, 1}, 2, {}, 0)
