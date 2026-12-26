"""Atomic, additive rollout publication for signed tasks.

A delivery has either one run or the entire set of five. Promotion may edit
three index files. Signed inputs, the image and the original run are immutable.
"""
from collections import Counter
import hashlib
import json
import re


META = frozenset({'task.json', 'SHA256SUMS', 'README.md'})
FIXED = frozenset({'task.tar', 'image.tar.gz'})
TRIO = ('session.jsonl', 'submission.tar.gz', 'verify.json')
DIRS = tuple('rollout/run-%03d' % i for i in range(1, 6))
EIGHT = FIXED | META | {DIRS[0] + '/' + n for n in TRIO}
TWENTY = FIXED | META | {d + '/' + n for d in DIRS for n in TRIO}
HEX = re.compile('[a-f0-9]{64}')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def row_map(row, sessions):
    """Check all manifest paths and run identities without reading any task code."""
    name, lane = row['task'], row['lane']
    require(re.fullmatch(r'p19-(?:0[1-9]|10)-[a-z0-9._-]+', name)
            and re.fullmatch(name[4:6] + r'-[^/\\\x00]+', lane)
            and HEX.fullmatch(row['archive']), 'invalid identity')
    files = {}
    for entry in row['files']:
        task, sep, key = entry['file'].partition('/')
        require(task == name and sep and key not in files and key in TWENTY
                and entry['path'] == lane + '/' + entry['file']
                and type(entry['size']) is int and entry['size'] > 0
                and HEX.fullmatch(entry['sha256']), 'invalid file')
        files[key] = entry
    many = 'rollouts' in row
    require(files.keys() == (TWENTY if many else EIGHT), 'partial delivery')
    directories = DIRS if many else DIRS[:1]
    for folder in directories:
        session = files[folder + '/' + TRIO[0]]['sha256']
        require(session not in sessions, 'reused session bytes')
        sessions.add(session)
    if many:
        runs = row['rollouts']
        require(type(runs) is list and len(runs) == 5, 'incomplete index')
        for folder, run in zip(DIRS, runs):
            require(run['directory'] == folder and run['model'] == row['model']
                    and run['valid'] is True and run['tests'] == row['tests']
                    and type(run['passed']) is int and 0 <= run['passed'] <= run['tests']
                    and type(run['tool_calls']) is int and run['tool_calls'] > 0
                    and run['session_sha256'] == files[folder + '/session.jsonl']['sha256']
                    and run['submission_sha256'] == files[folder + '/submission.tar.gz']['sha256']
                    and run['verify_sha256'] == files[folder + '/verify.json']['sha256'],
                    'index mismatch')
        require(runs[0]['passed'] == row['passed'], 'original result changed')
    return files


def inventory(batch):
    result, sessions, names, counts = {}, set(), set(), Counter()
    for row in batch['tasks']:
        require(row['task'] not in names, 'duplicate task')
        names.add(row['task'])
        counts[row['lane']] += 1
        for item in row_map(row, sessions).values():
            require(item['path'] not in result, 'duplicate path')
            result[item['path']] = item
    require(names and len(names) == batch['count'] and len(result) == batch['n']
            and dict(counts) == batch['counts']
            and sum(x['size'] for x in result.values()) == batch['total'], 'invalid totals')
    return result


def delta(before, after):
    """One commit adds new eight-file tasks OR promotes existing tasks in place."""
    old, new = inventory(before), inventory(after)
    left = {x['task']: x for x in before['tasks']}
    right = {x['task']: x for x in after['tasks']}
    require(left.keys() <= right.keys() and old.keys() <= new.keys(), 'removal')
    fresh = right.keys() - left.keys()
    promote = {key for key, row in left.items() if right[key] != row}
    require(bool(fresh) != bool(promote), 'mixed or empty transition')
    require(all('rollouts' not in right[t] for t in fresh), 'unverified new base')
    for t in promote:
        a, b = left[t], right[t]
        require('rollouts' not in a and 'rollouts' in b
                and {k: v for k, v in b.items() if k != 'rollouts' and k != 'files'}
                == {k: v for k, v in a.items() if k != 'files'}, 'not an upgrade')
        for key in EIGHT - META:
            path = a['lane'] + '/' + t + '/' + key
            require(old[path] == new[path], 'immutable input or first run changed')
    put = {k: v['sha256'] for k, v in new.items() if old.get(k) != v}
    require(all(old[k]['sha256'] != put[k] for k in old.keys() & put.keys())
            and 0 < len(put) == 8 * len(fresh) + 15 * len(promote) <= 255,
            'unexpected update set')
    return sorted(fresh), sorted(promote), put


def describe(card, records, hashes):
    """Construct a backwards-compatible task card, including non-perfect attempts."""
    require(card['schema'] == 'loom-harbor/v2' and 'rollouts' not in card
            and len(records) == 5 and hashes.keys() == TWENTY - META,
            'invalid upgrade inputs')
    require(hashes['task.tar'] == card['task_sha256']
            and hashes['image.tar.gz'] == card['image_sha256'], 'wrong release inputs')
    runs, tests, sessions = [], None, set()
    input_digest = json.loads(records[0])['input_sha256']
    for folder, raw in zip(DIRS, records):
        verify = json.loads(raw)
        replay = verify['eval']
        require(digest(raw) == hashes[folder + '/verify.json']
                and verify['valid'] is True and replay['valid'] is True
                and verify['task_name'] == card['name']
                and verify['task_checksum'] == card['signed_task_checksum']
                and verify['archive_sha256'] == card['signed_task_sha256']
                and verify['model'] == card['rollout']['model']
                and verify['input_sha256'] == input_digest
                and HEX.fullmatch(verify['input_sha256']), 'mismatched solve')
        for key in ('task_name', 'task_checksum', 'archive_sha256', 'tests', 'passed',
                    'test_results', 'submission_sha256', 'reward'):
            require(verify[key] == replay[key], 'disagreement on replay')
        require(verify['session_sha256'] == hashes[folder + '/session.jsonl']
                and verify['submission_sha256'] == hashes[folder + '/submission.tar.gz']
                and verify['session_sha256'] not in sessions, 'duplicated or unbound run')
        sessions.add(verify['session_sha256'])
        require(type(verify['tests']) is int and type(verify['passed']) is int
                and type(verify['tool_calls']) is int and verify['tool_calls'] > 0
                and verify['tests'] > 0 and 0 <= verify['passed'] <= verify['tests']
                and len(verify['test_results']) == verify['tests'], 'invalid score')
        keys = sorted(r['name'] for r in verify['test_results'])
        if tests is None:
            tests = keys
        require(keys == tests and len(set(keys)) == len(keys), 'judge set changed')
        runs.append(dict(directory=folder,
                         verify_sha256=hashes[folder + '/verify.json'],
                         **{k: verify[k] for k in ('valid', 'model', 'passed', 'tests',
                            'reward', 'tool_calls', 'session_sha256', 'submission_sha256')}))
    first = card['rollout']
    require(first['directory'] == DIRS[0] and first['valid'] is True
            and first['tool_calls'] == runs[0]['tool_calls']
            and first['solve'] == first['replay'] ==
            {k: runs[0][k] for k in ('passed', 'tests', 'reward')}, 'first run mismatch')
    return dict(card, rollouts=runs)


def sums(hashes):
    require(hashes.keys() == TWENTY - META and
            all(HEX.fullmatch(v) for v in hashes.values()), 'incomplete checksum set')
    order = ['task.tar', 'image.tar.gz'] + [d + '/' + n for d in DIRS for n in TRIO]
    return ''.join(hashes[n] + '  ' + n + '\n' for n in order).encode()
