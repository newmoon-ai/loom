"""The complete capture is regraded once, with both local and operator evidence."""
from pathlib import Path
import json
import sys
import pytest


sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import evidence,package,runner
import p19_resume


def test_rebuild_and_served_model_incidents_are_distinct():
    with pytest.raises(ValueError,match='original complete files'):
        p19_resume.inspected(None,None,None,None,None,rebuild=(),discovery=True)


@pytest.mark.parametrize('bad',[None,'stage','naive','early','original','raw','capture','answer',
                                'trial','extra','note','intent','untrusted','mixed','reply'])
def test_exact_discovery_capture_receipts(tmp_path,bad):
    line=tmp_path/'local/lanes/01/lines/case'
    home=line/'public-trials'/'hash'
    work=home/'session'
    raw=work/'solve/job/pkg__123/agent/claude-code.txt'
    raw.parent.mkdir(parents=True)
    raw.write_text('fixture')
    package.save(home/'started.json',dict(permit=True))
    local=home/'recovery'
    local.mkdir()
    folder=line/'p19-source/v1/payload/rollout/run-001'
    folder.mkdir(parents=True)
    session=folder/'session.jsonl'
    submission=folder/'submission.tar.gz'
    submission.write_text('answer')
    model=runner.MODEL
    response=runner.DISCOVERY_REVISION
    if bad=='untrusted':response+='-preview'
    if bad=='original':response=model
    events=[dict(type='stdin',model=model),dict(type='system',subtype='init',model=model),
            dict(type='assistant',message=dict(model=response)),
            dict(type='result',modelUsage={model:dict(outputTokens=1)})]
    if bad=='mixed':events.insert(-1,dict(type='assistant',message=dict(model=model)))
    session.write_text(''.join(json.dumps(row)+'\n' for row in events))
    event=dict(phase='solver-or-regrade',exception='ValueError',at='2026-01-01T04:02:32+08:00')
    if bad=='stage':event.update(phase='controls')
    if bad=='naive':event.update(at='2026-01-01T04:02:32')
    if bad=='early':event.update(first_failure='eval')
    package.save(local/'interruption.json',event)
    meta=dict(trial='pkg__123',model=model,effort=runner.EFFORT,tool_calls=3,
              session_sha256=package.sha(session),submission_sha256=package.sha(submission),
              raw_cli_sha256=package.sha(raw))
    if bad=='trial':meta['trial']='pkg__123/other'
    package.save(work/'solve.json',meta)
    receipt=tmp_path/'acceptance/recovery/case/hash.json'
    receipt.parent.mkdir(parents=True)
    note=dict(task='case',archive='hash',version='v1',interruption=package.sha(local/'interruption.json'),
              trial=meta['trial'],session=meta['session_sha256'],submission=meta['submission_sha256'],
              reason='discovery-response-revision',permit=package.sha(home/'started.json'),
              raw_cli_sha256=meta['raw_cli_sha256'],response_model=runner.DISCOVERY_REVISION)
    if bad=='reply':note['response_model']=model
    if bad=='note':note['session']='other'
    package.save(receipt,note)
    package.save(local/'intent.json',{} if bad=='intent' else note)
    package.save(home/'finished.json',dict(recovery_sha256=package.sha(receipt)))
    if bad=='extra':(local/'other').touch()
    if bad=='capture':session.write_text('')
    if bad=='answer':submission.write_text('another')
    if bad=='raw':raw.write_text('different')
    if bad:
        with pytest.raises(ValueError):
            evidence.recovery_proof(line,'v1','hash')
    else:
        assert evidence.recovery_proof(line,'v1','hash')=={'recovery':package.sha(receipt)}
