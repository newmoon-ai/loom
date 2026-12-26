"""Only a private, explicitly selected P19 file controls the running dispatcher."""
import os
from pathlib import Path
import runpy
import sys
import types

import pytest


@pytest.fixture
def dispatcher(tmp_path, monkeypatch):
    monkeypatch.setenv('P', str(tmp_path))
    monkeypatch.setenv('LOOM_BATCH', 'P19-checkpoint')
    monkeypatch.delenv('LOOM_P19_AGENT_LIMIT_FILE', raising=False)
    path = Path(__file__).resolve().parents[1] / 'core/tools/loomd.py'
    module = runpy.run_path(str(path))
    events = []
    module['main'].__globals__['event'] = events.append
    return module, events


def write(path, text):
    stage = path.with_suffix('.next')
    stage.write_text(text)
    stage.chmod(0o600)
    stage.replace(path)


@pytest.fixture
def configured(tmp_path, dispatcher, monkeypatch):
    parent = tmp_path / 'station'
    parent.mkdir(mode=0o700)
    path = parent / 'agents'
    monkeypatch.setenv('LOOM_P19_AGENT_LIMIT_FILE', str(path))
    return path, dispatcher[0]['P19AgentLimit'](10), dispatcher[1]


def test_opt_in_and_batch_scope(dispatcher, monkeypatch):
    module, events = dispatcher
    assert module['P19AgentLimit'](4).poll() == 4
    monkeypatch.setenv('LOOM_BATCH', 'other')
    monkeypatch.setenv('LOOM_P19_AGENT_LIMIT_FILE', 'bad-path')
    assert module['P19AgentLimit'](12).poll() == 12
    assert not events


def test_missing_first_read_then_recover_and_reload(configured):
    path, limit, events = configured
    assert 'LOOM_P19_AGENT_LIMIT_FILE' not in os.environ
    assert limit.poll() == limit.poll() == 0
    assert len(events) == 1
    write(path, '2\n')
    assert limit.poll() == 2
    write(path, '10')
    assert limit.poll() == 10
    write(path, '1')
    assert limit.poll() == 1
    assert len(events) == 4


@pytest.mark.parametrize('bad', ['', '0', '-1', '+3', '4.1', '03', '11', '2\n3', '4\n\n', 'x'*40])
def test_bad_limit_keeps_last_value_and_logs_once(configured, bad):
    path, limit, events = configured
    write(path, '3')
    assert limit.poll() == 3
    write(path, bad)
    assert limit.poll() == limit.poll() == 3
    assert len(events) == 2
    write(path, '3')
    assert limit.poll() == 3 and len(events) == 3


def test_rejects_replaced_or_unprotected_control_file(configured):
    path, limit, _ = configured
    write(path, '4')
    assert limit.poll() == 4
    write(path, '7')
    path.chmod(0o644)
    assert limit.poll() == 4
    path.chmod(0o600)
    path.parent.chmod(0o755)
    assert limit.poll() == 4
    path.parent.chmod(0o700)
    other = path.parent / 'other'
    os.link(path, other)
    assert limit.poll() == 4
    path.unlink()
    path.symlink_to(other)
    assert limit.poll() == 4
    path.unlink()
    os.mkfifo(path, mode=0o600)
    assert limit.poll() == 4
    path.unlink()
    write(path, '8')
    assert limit.poll() == 8


def test_running_loop_expands_drains_and_honors_pause(tmp_path, dispatcher, monkeypatch):
    module, events = dispatcher
    path = tmp_path / 'agents'
    tmp_path.chmod(0o700)
    monkeypatch.setenv('LOOM_P19_AGENT_LIMIT_FILE', str(path))
    monkeypatch.setattr(sys, 'argv', ['loomd.py', '--max-agents', '4', '--poll', '4'])
    lines = tmp_path / 'lines'
    lines.mkdir()
    for i in range(5):
        d = lines / str(i)
        d.mkdir()
        (d / 'STATE').write_text('NEW')
    living = set()
    log = []
    calls = []
    g = module['main'].__globals__

    def step(p):
        calls.append(g['_CAN_LAUNCH'][0])
        return 'retry-existing', []

    def advance(_):
        log.append((len(living), len(calls), sum(calls)))
        calls.clear()
        if len(log) == 1:
            write(path, '4')
        elif len(log) == 2:
            write(path, '1')
        elif len(log) == 3:
            living.clear()
            (tmp_path / 'PAUSE').touch()
        elif len(log) == 4:
            (tmp_path / 'PAUSE').unlink()
        else:
            raise StopIteration

    g.update(alive=living.__contains__, launch=lambda p, *args: living.add(p),
             step=step, clear_counter_residue=lambda: None, model_up=lambda: True,
             dispatch_status=lambda *args: None,
             time=types.SimpleNamespace(time=lambda: 1.0, sleep=advance))
    write(path, '2')
    with pytest.raises(StopIteration):
        module['main']()
    assert log == [(2, 5, 2), (4, 3, 2), (4, 1, 0), (0, 5, 0), (1, 5, 1)]
    assert sum('P19 agent limit' in entry for entry in events) == 3
