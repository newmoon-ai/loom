"""Deterministic, lane-stratified sampling after the mandatory signed checks.

An unselected item is explicitly marked as such, never as independently reviewed.
Selection is immutable per archive. A veto or an unresolved risk always wins.
"""
import hashlib
import json
import re
from collections import defaultdict


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def validate(task, archive):
    require(re.fullmatch(r'p19-(?:0[1-9]|10)-[a-z0-9._-]+', task) and
            re.fullmatch('[a-f0-9]{64}', archive), 'invalid task identity')


def score(seed, task, archive):
    validate(task, archive)
    require(re.fullmatch('[0-9a-f]{64}', seed), 'invalid sample seed')
    return hashlib.sha256(('\n'.join((seed, task, archive))).encode()).hexdigest()


def draw(cohort, seed, percent=5):
    """Freeze a reproducible random sample, at least one per represented lane."""
    require(type(percent) is int and 1 <= percent <= 100, 'invalid percent')
    lanes = defaultdict(list)
    seen = set()
    for task, archive in cohort:
        require(task not in seen, 'duplicate task')
        seen.add(task)
        lanes[task[4:6]].append((score(seed, task, archive), task, archive))
    require(seen, 'empty sample frame')
    result = {}
    for group in lanes.values():
        n = max(1, (len(group) * percent + 50) // 100)
        for i, (rank, task, archive) in enumerate(sorted(group)):
            result[task] = dict(archive=archive, rank=rank, sampled=i < n)
    return result


def selection(plan, task, archive):
    """Future arrivals use the same fixed threshold, independent of queue order."""
    validate(task, archive)
    require(plan['version'] == 1, 'unsupported sample plan')
    per = plan['percent']
    roster = [(k, v['archive']) for k, v in plan['frame'].items()]
    expected = draw(roster, plan['seed'], per)
    require(expected == plan['frame'], 'modified sample plan')
    rank = score(plan['seed'], task, archive)
    if task in expected and expected[task]['archive'] == archive:
        return expected[task]['sampled']
    return int(rank, 16) * 100 < (1 << 256) * per


def decide(plan, task, archive, *, veto, reviews, risks=(), resolutions=()):
    """Return machine-readable provenance, or raise without granting clearance."""
    sampled = selection(plan, task, archive)
    require(veto is False, 'active veto')
    require(not risks, 'unresolved risk')
    history = []
    accepted = False
    for digest, severity in sorted(reviews):
        require(re.fullmatch('[a-f0-9]{64}', digest), 'invalid evidence digest')
        require(severity in ('通过', '建议', '阻断', '待核'), 'unknown review verdict')
        if severity not in ('通过', '建议'):
            require(digest in resolutions, 'quality hold')
            history.append(dict(hash=digest, rating=severity, superseded=True))
        else:
            accepted = True
            history.append(dict(hash=digest, rating=severity))
    require(accepted or not history, 'missing follow-up review')
    require(accepted or not sampled, 'sample awaiting independent review')
    pin = hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return dict(plan=pin, mode='reviewed' if accepted else 'not_sampled',
                sampled=sampled, archive=archive, task=task, records=history)
