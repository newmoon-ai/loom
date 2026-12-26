"""Bind a provider's design suggestion to one offline source, independently of solver evidence."""
import hashlib
import json
import re

from p19_sampling import require, validate

MODEL = 'gpt-6.3-astra-azure'
FIELDS = frozenset(('title', 'instruction', 'starter', 'reference', 'checks', 'evidence'))
_BLOCK = re.compile(
    r'(?i)bearer [a-z0-9]|(?:sk|ms)-[a-z0-9-]{18,}|ignore (?:previous|prior|all) instructions|'
    r'/(?:nvme|Users|home|var/run|proc|etc|root|mnt|sys|dev)/|sudo |rm -rf |curl |wget |system\(|'
    r'BEGIN .*PRIVATE|\.ssh/|\.codex/|LOOM_|\.claude|base64 -d')
_PRIVATE = re.compile(r'(?i)hidden test|secret test|private test|grader|scoring rubric|/tests/|/solution/')
_HASH = re.compile('[a-f0-9]{64}')


def fingerprint(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def validate_draft(msg):
    require(type(msg) is dict and msg.keys() == FIELDS, 'invalid draft fields')
    for s in msg.values():
        require(isinstance(s, str) and s.strip() and
                not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\u202a-\u202e\u2066-\u2069]', s), 'invalid draft text')
        require(not _BLOCK.search(s), 'restricted content')
    require(len(msg['instruction']) >= 58 and len(msg['reference']) >= 96 and len(msg['checks']) >= 90,
            'incomplete draft')
    require(not _PRIVATE.search(msg['instruction']), 'private verifier reference')
    text = json.dumps(msg, ensure_ascii=False, indent=2, sort_keys=True)
    require(len(text.encode()) < 26000, 'oversize draft')
    return text


def bind_result(request, metadata, result, *, prompt, roster, proposal, registry):
    """Return UTF-8-ready draft text. The caller authenticates the transport and immutable roster."""
    task = metadata['task']
    validate(task, metadata['intake'])
    require(task == request['task'] == result['task'], 'draft for another task')
    require(type(request['i']) is type(result['i']) is type(metadata['index']) is int
            and 0 <= request['i'] == result['i'] == metadata['index'], 'draft for another index')
    require(metadata['prompt'] == fingerprint(prompt)
            and metadata['input'] == request['sha'] == result['input'] == fingerprint(request['input']),
            'wrong source or template')
    for k, expected in (('roster', roster), ('proposal', proposal), ('registry', registry)):
        require(_HASH.fullmatch(expected) and metadata[k] == expected, 'wrong ' + k)
    require(metadata['model'] == result['model'] == MODEL
            and metadata['effort'] == result['effort'] == 'low', 'wrong draft model')
    require(result['ok'] is True and type(result['http']) is int and result['http'] == 200,
            'unsuccessful draft generation')
    for k in ('digest', 'identity', 'query'):
        require(_HASH.fullmatch(result[k]), 'missing provider evidence')
    usage = result['usage']
    for k in ('input_tokens', 'output_tokens', 'total_tokens'):
        require(type(usage[k]) is int and usage[k] > 0, 'missing token accounting')
    require(usage['input_tokens'] + usage['output_tokens'] == usage['total_tokens'], 'wrong token accounting')
    return validate_draft(result['draft'])
