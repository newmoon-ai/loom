"""Publication must use precisely the same model identity rules as verification."""
from pathlib import Path
import json
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from p19_delivery_models import published_model, runner


def release(tmp_path, model=None, *, extra=None, edit=None, **changes):
    requested = runner.MODEL
    model = model or runner.DISCOVERY_REVISION
    events = [
        dict(type='stdin', model=requested),
        dict(type='system', subtype='init', model=requested),
        dict(type='stream_event', event=dict(type='message_start', message=dict(model=model))),
        dict(type='assistant', message=dict(model=model)),
        dict(type='result', modelUsage={requested: dict(canonicalModel=requested, outputTokens=100)})]
    if extra:
        events.insert(3, extra)
    if edit:
        edit(events)
    log = tmp_path / 'session.jsonl'
    log.write_text(''.join(json.dumps(a) + '\n' for a in events))
    old = log.read_bytes()
    meta = dict(model=requested, tool_calls=4, effort=runner.EFFORT)
    rollout = dict(model=requested, tool_calls=4)
    args = dict(observed=[model], stream=[model], models=[requested,model], calls=4)
    args.update(changes)
    try:
        return published_model(log, meta, rollout, **args)
    finally:
        assert old == log.read_bytes()


@pytest.mark.parametrize('name', [runner.MODEL, runner.DISCOVERY_REVISION])
def test_requested_alias_and_exact_served_revision(tmp_path, name):
    assert release(tmp_path, name) == name


@pytest.mark.parametrize('extra', [
    dict(type='assistant', message=dict(model=runner.MODEL)),
    dict(type='assistant', message=dict(model='<synthetic>')),
    dict(type='stream_event', event=dict(type='message_start', message=dict(model='other'))),
    dict(type='system', model=runner.DISCOVERY_REVISION)])
def test_mixed_or_synthetic_model_rejected(tmp_path, extra):
    with pytest.raises(ValueError):
        release(tmp_path, extra=extra)


@pytest.mark.parametrize('params', [
    dict(calls=0), dict(calls=3), dict(observed=[runner.MODEL]),
    dict(stream=[runner.MODEL]), dict(models=[runner.DISCOVERY_REVISION]),
    dict(model='deepseek-v4.1-flash-1214'), dict(model='other')])
def test_disallowed_downgrade_and_evidence_mismatch(tmp_path, params):
    with pytest.raises(ValueError):
        release(tmp_path, **params)


@pytest.mark.parametrize('edit', [
    lambda e: e[0].update(model=runner.DISCOVERY_REVISION),
    lambda e: e[1].update(model=runner.DISCOVERY_REVISION),
    lambda e: e[4]['modelUsage'].update(other={}),
    lambda e: e[4]['modelUsage'][runner.MODEL].update(canonicalModel='other'),
    lambda e: e[4]['modelUsage'][runner.MODEL].update(outputTokens=0)])
def test_never_relabel_metadata_or_usage(tmp_path, edit):
    with pytest.raises(ValueError):
        release(tmp_path, edit=edit)
