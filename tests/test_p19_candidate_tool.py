"""Candidate shell defaults must not shorten trial or explicit budgets."""
import importlib.util
import os
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('candidate_relay', ROOT/'core/tools/p19_role_relay.py')
relay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(relay)
sys.path.insert(0, str(ROOT/'tools'))
from workspace.prompt import scope


def round_input(root, role='author', state=None):
    line = root/'lines'/'p19-06-test__item'
    line.mkdir(parents=True)
    (line/'PUBLISH-HOLD').touch()
    (line/'STATE').write_text(state or f'RUNNING d1 {role} timestamp\n')
    env = dict(LOOM_BATCH='P19-checkpoint', LOOM_ROOT=str(root), LOOM_P19_ROLE=role,
               BASH_DEFAULT_TIMEOUT_MS='7200000', BASH_MAX_TIMEOUT_MS='86400000')
    return line, env


@pytest.mark.parametrize('role', ['author', 'reviewer'])
@pytest.mark.parametrize('stage', ['d1','d23'])
def test_private_command_default(tmp_path, role, stage):
    root = tmp_path.resolve()
    line, env = round_input(root, role, f'RUNNING {stage} {role} 2026-03-19 prompt=候选')
    assert relay.candidate_command_timeout(line, role, env) == 900000
    assert env['BASH_DEFAULT_TIMEOUT_MS'] == '7200000'
    env['BASH_MAX_TIMEOUT_MS'] = '300000'
    assert relay.candidate_command_timeout(line, role, env) == 300000
    assert '按需取值' in scope(stage, role)
    assert '按需取值' not in scope('i1', role)


@pytest.mark.parametrize('state', [
    'RUNNING i1 author', 'RUNNING i31 author', 'RUNNING d1 reviewer',
    'RUNNING d0 author', 'RUNNING d1x author', 'RUNNING d1 authorx',
    'IDONE d1 author', 'RUNNING', 'RUNNING d1 author ' + 'x'*8200,
])
def test_mismatched_round(tmp_path, state):
    line, env = round_input(tmp_path.resolve(), state=state)
    assert relay.candidate_command_timeout(line, 'author', env) is None


@pytest.mark.parametrize('field,value', [
    ('LOOM_BATCH', 'GO-production'), ('LOOM_P19_ROLE', 'solver'), ('LOOM_ROOT', ''),
    ('LOOM_BASH_DEFAULT_MS','7200000'), ('LOOM_BASH_DEFAULT_MS','60000'),
    ('BASH_DEFAULT_TIMEOUT_MS','60000'), ('BASH_DEFAULT_TIMEOUT_MS','86400000'),
    ('BASH_MAX_TIMEOUT_MS','0'), ('BASH_MAX_TIMEOUT_MS','invalid'),
])
def test_other_role_or_operator_budget(tmp_path, field, value):
    line, env = round_input(tmp_path.resolve())
    env[field] = value
    assert relay.candidate_command_timeout(line, 'author', env) is None


@pytest.mark.parametrize('case', ['permit','trials','nohold','symlink','fifo','malformed','missing','hardlink'])
def test_ambiguous_evidence_is_never_shortened(tmp_path, case):
    line, env = round_input(tmp_path.resolve())
    state = line/'STATE'
    if case == 'permit':
        (line/'author-trials').mkdir()
        (line/'author-trials/permit.json').touch()
    if case == 'trials':
        (line/'public-trials').mkdir()
    if case == 'nohold':
        (line/'PUBLISH-HOLD').unlink()
    if case == 'symlink':
        state.rename(line/'old')
        state.symlink_to('old')
    if case == 'fifo':
        state.unlink()
        os.mkfifo(state)
    if case == 'malformed':
        state.write_bytes(b'RUNNING d1 author \xff')
    if case == 'missing':
        state.unlink()
    if case == 'hardlink':
        os.link(state, line/'old')
    assert relay.candidate_command_timeout(line, 'author', env) is None


@pytest.mark.parametrize('stage', ['d1','i1'])
def test_exec_gets_only_the_candidate_default(tmp_path, monkeypatch, stage):
    line, env = round_input(tmp_path.resolve(), 'reviewer', f'RUNNING {stage} reviewer')
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv('LOOM_BASH_DEFAULT_MS', raising=False)
    monkeypatch.setattr(relay, 'bound_host_data', lambda *_: None)
    monkeypatch.setattr(sys, 'argv', ['relay', str(line), 'reviewer', 'wrapper', 'arg'])
    seen = []
    monkeypatch.setattr(os, 'execvp', lambda binary, argv: seen.append((binary, argv, dict(os.environ))))
    relay.main()
    binary, argv, child = seen[0]
    assert binary == 'wrapper' and argv == ['wrapper', 'arg']
    assert child['BASH_DEFAULT_TIMEOUT_MS'] == ('900000' if stage == 'd1' else '7200000')
    assert child['BASH_MAX_TIMEOUT_MS'] == env['BASH_MAX_TIMEOUT_MS']
