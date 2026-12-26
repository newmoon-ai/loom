from collections import Counter
import copy
import hashlib
import json
from pathlib import Path
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import p19_rollout_set as sets
import p19_delivery_queue as queue


def encode(obj):
    return json.dumps(obj, sort_keys=True).encode()


def h(s):
    return hashlib.sha256(s.encode()).hexdigest()


def example(k=1, mutate=None):
    task = f'p19-06-project__example-{k}'
    model = 'deepseek-v4.1-flash'
    hashes = {x: h(x + task) for x in sets.TWENTY - sets.META}
    receipt = dict(passed=1, tests=1, reward=1)
    first = dict(directory=sets.DIRS[0], valid=True, model=model, solve=receipt,
                 replay=receipt, tool_calls=7)
    card = dict(schema='loom-harbor/v2', name=task, rollout=first, signed_task_checksum=h('check'),
                signed_task_sha256=h(task), task_sha256=hashes['task.tar'],
                image_sha256=hashes['image.tar.gz'])
    raw = []
    for i, d in enumerate(sets.DIRS):
        good = i != 2
        solve = dict(task_name=task, task_checksum=h('check'), archive_sha256=h(task), valid=True,
                     tests=1, passed=int(good), reward=float(good),
                     submission_sha256=hashes[d + '/submission.tar.gz'],
                     test_results=[dict(name='core', status='passed' if good else 'failed')])
        doc = dict(solve, model=model, eval=copy.deepcopy(solve), tool_calls=7,
                   session_sha256=hashes[d + '/session.jsonl'], input_sha256=h('input'))
        if i == 3 and mutate:
            mutate(doc, hashes, d)
        raw.append(encode(doc))
        hashes[d + '/verify.json'] = sets.digest(raw[-1])
    return card, hashes, raw


def entry(k=1, multi=False):
    card, sums, raw = example(k)
    task = card['name']
    def one(name):
        key = sums.get(name, h(name + str(multi)))
        return dict(path='06-refactor/' + task + '/' + name, file=task + '/' + name,
                    size=1, sha256=key)
    row = dict(lane='06-refactor', task=task, archive=h(task), tests=1, passed=1,
               model=card['rollout']['model'],
               files=list(map(one, sorted(sets.TWENTY if multi else sets.EIGHT))))
    if multi:
        row['rollouts'] = sets.describe(card, raw, sums)['rollouts']
    return row


def batch(*entries):
    n = sum(len(e['files']) for e in entries)
    return dict(n=n, total=n, tasks=list(entries), count=len(entries),
                counts=dict(Counter(e['lane'] for e in entries)))


def test_card_retains_partial_attempts_and_old_lookup():
    c, hashes, raw = example()
    old = copy.deepcopy(c)
    new = sets.describe(c, raw, hashes)
    assert c == old and new['rollout'] == c['rollout']
    assert [r['passed'] for r in new['rollouts']] == [1, 1, 0, 1, 1]
    check = sets.sums(hashes).decode().splitlines()
    assert len(check) == 17 and set(check) == {s + '  ' + k for k, s in hashes.items()}


@pytest.mark.parametrize('bad', [
    'replay', 'order', 'missing', 'calls', 'session', 'fixture', 'partial', 'swap',
    'solve', 'identity', 'different_tests', 'metadata', 'duplicate', 'image', 'hash'])
def test_unbound_answer_rejected(bad):
    def edit(d, hashes, folder):
        if bad == 'replay':
            d['eval']['valid'] = False
        if bad == 'solve':
            d['valid'] = False
        if bad == 'calls':
            d['tool_calls'] = 0
        if bad == 'session':
            d['session_sha256'] = h('broken')
        if bad == 'fixture':
            d['input_sha256'] = h('changed')
        if bad == 'partial':
            d['eval']['passed'] = 0
        if bad == 'identity':
            d['task_checksum'] = h('changed')
        if bad == 'different_tests':
            for v in (d, d['eval']):
                v['test_results'][0]['name'] = 'another'
        if bad == 'duplicate':
            d['session_sha256'] = hashes[folder + '/session.jsonl'] = hashes[sets.DIRS[0] + '/session.jsonl']
    c, sums, raw = example(mutate=edit)
    if bad == 'metadata':
        c['rollout']['tool_calls'] = 0
    if bad == 'missing':
        raw.pop()
    if bad == 'order':
        raw.reverse()
    if bad == 'swap':
        sums[sets.DIRS[2] + '/submission.tar.gz'] = h('wrong')
    if bad == 'image':
        sums['image.tar.gz'] = h('wrong')
    if bad == 'hash':
        raw[-1] += b' '
    with pytest.raises(ValueError):
        sets.describe(c, raw, sums)


def test_updates_preserve_fixed_files_and_compose_with_new_eight_file_tasks():
    before, after = batch(entry()), batch(entry(multi=True))
    add, upgrade, put = sets.delta(before, after)
    assert not add and upgrade == [entry()['task']] and len(put) == 15
    a, b, put = sets.delta(after, batch(entry(multi=True), entry(2)))
    assert not b and a == [entry(2)['task']] and len(put) == 8
    manifest = encode(after)
    cert = dict(repo='org/tasks', commit='c'*40, visibility='private', guest=403,
                tree_sha256=h('tree'), read_sha256=h('all'), removed=0,
                files=20, server_count=22, server_bytes=500, size=20, tasks=1,
                counts=after['counts'], fetched=17, reused=5, changed=15,
                manifest=sets.digest(manifest))
    assert queue.released(manifest, encode(cert), cert['repo'], cert['commit']) == {entry()['task']: entry()['archive']}
    cert['files'] = 8
    with pytest.raises(ValueError):
        queue.released(manifest, encode(cert), cert['repo'], cert['commit'])


@pytest.mark.parametrize('bad', ['replace', 'omit', 'jump', 'mixed', 'remove', 'downgrade',
    'partial', 'extra', 'folder', 'rewrite', 'index', 'duplicate', 'unchanged', 'over'])
def test_forbid_nonadditive_transition(bad):
    prev, row = entry(), entry(multi=True)
    old, new = [prev], [row]
    if bad == 'replace':
        next(f for f in row['files'] if f['file'].endswith('/task.tar'))['sha256'] = h('bad')
    if bad == 'omit':
        next(f for f in row['files'] if f['file'].endswith('/task.json'))['sha256'] = h('task.jsonFalse')
    if bad == 'jump':
        old, new = [entry(2)], [entry(2), row]
    if bad == 'mixed':
        new.append(entry(2))
    if bad == 'remove':
        old.append(entry(2))
    if bad == 'downgrade':
        old, new = new, old
    if bad == 'partial':
        row['files'].pop()
    if bad == 'extra':
        row['files'].append(dict(row['files'][0]))
    if bad == 'folder':
        row['rollouts'][1]['directory'] = sets.DIRS[0]
    if bad == 'rewrite':
        row['archive'] = h('changed')
    if bad == 'index':
        row['rollouts'][1]['verify_sha256'] = h('changed')
    if bad == 'duplicate':
        new.append(copy.deepcopy(row))
    if bad == 'unchanged':
        new = [prev]
    if bad == 'over':
        old, new = [entry(i) for i in range(18)], [entry(i, True) for i in range(18)]
    with pytest.raises(ValueError):
        sets.delta(batch(*old), batch(*new))
