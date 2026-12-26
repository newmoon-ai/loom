"""Identify the unsubmitted suffix of a draining P19 rollout batch.

The original dispatcher consumes a fixed, ordered list. After submitting the
initial window it records every outcome durably before considering a single
replacement. Paused and capacity-limited work never opens a slot. Once the
failure limit is reached, even a later success cannot open another slot.

This module only plans handoff. The receiving worker must still use the same
per-task lock, bind the original plan, and check all run and publication
receipts. An unfinished run is never a reason to run a solver again.
"""

from collections import Counter


def drained_tail(tasks, workers, read_outcome):
    """Return IDs the original dispatcher cannot have submitted.

    The caller must bind the dispatcher version and its immutable assignment
    before calling. read_outcome(i) reads the original batch's append-only
    terminal status for i, or returns None. Never use a filesystem listing
    cached before this call.
    """
    tasks = tuple(tasks)
    if (type(workers) is not int or not 1 <= workers <= 60 or
            not 1 <= len(tasks) <= 300 or
            any(type(i) is not int or i < 0 for i in tasks) or
            len(set(tasks)) != len(tasks)):
        raise ValueError('invalid rollout assignment')

    def snapshot():
        result = {}
        for task in tasks:
            status = read_outcome(task)
            if status is None:
                continue
            if status not in ('ticket', 'held', 'capacity', 'paused', 'started outside batch'):
                raise ValueError('unexpected rollout outcome')
            result[task] = status
        return result

    threshold = max(3, workers // 3)
    first = snapshot()
    if sum(s != 'ticket' for s in first.values()) < threshold:
        return ()

    # A ticket could appear behind the first scan and fund a replacement
    # before the threshold was recorded. Read the full assignment again,
    # after observing the irreversible stop. Extra late results can only
    # make our upper bound more conservative.
    final = snapshot()
    if any(final.get(t) != s for t, s in first.items()):
        raise ValueError('rollout outcome changed')
    counts = Counter(final.values())
    replacements = counts['ticket'] + min(
        threshold - 1, counts['held'] + counts['started outside batch'])
    tail = tasks[workers + replacements:]
    if any(t in final for t in tail):
        raise ValueError('inconsistent rollout submission order')
    return tail
