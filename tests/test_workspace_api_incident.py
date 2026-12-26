from pathlib import Path
import json
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import diagnostics,package


def retry(num=1,limit=1,**edits):
    return dict(dict(type='system',subtype='api_retry',error_status=502,error='server_error',
                     session_id='example',attempt=num,max_retries=limit),**edits)


def end(**edits):
    # A CLI result can say success in its subtype despite a terminal API failure.
    return dict(dict(type='result',subtype='success',is_error=True,terminal_reason='api_error',
                     session_id='example',api_error_status=502,result='do not export'),**edits)


def setup(root,events,error='UnknownApiError'):
    folder=root/'session/solve/job/pkg__aaa'
    (folder/'agent').mkdir(parents=True)
    (folder/'verifier').mkdir()
    (folder/'verifier/reward.txt').write_text('1.0\n')
    (folder/'result.json').write_text(json.dumps(dict(exception_info=(
        dict(exception_type=error,exception_message='do not export') if error else None))))
    out=folder/'agent/claude-code.txt'
    out.write_text(''.join(json.dumps(e)+'\n' for e in events))
    return out


def check(root):
    record=diagnostics.incident(root,'solver-or-regrade',ValueError('do not export'),None)
    assert 'do not export' not in json.dumps(record) and str(root) not in json.dumps(record)
    return record.get('failures',{}).get('solve',{})


def test_api_terminal_error_with_numeric_score_and_previous_retries(tmp_path):
    terminal=[retry(i,10) for i in range(1,11)]
    f=setup(tmp_path,[retry(),dict(type='user')]+terminal+[
        dict(type='assistant',session_id='example',error='server_error'),end()])
    expected=package.sha(f)
    row=check(tmp_path)
    assert row['exception']=='UnknownApiError'
    assert row['api']==dict(status=502,retries=10,limit=10,exhausted=True,trace_sha256=expected)
    assert row['exception_sha256']==package.sha(f.parent.parent/'result.json')
    assert package.sha(f)==expected and not (tmp_path/'session/eval').exists()


@pytest.mark.parametrize('bad',[False,True])
def test_failure_reason_from_stream_even_if_harbor_omits_exception(tmp_path,bad):
    f=setup(tmp_path,[end(api_error_status=503)],error=None)
    if bad:(f.parent.parent/'result.json').unlink()
    row=check(tmp_path)
    assert row['exception']=='AgentApiError'
    assert row['api']==dict(status=503,trace_sha256=package.sha(f))


@pytest.mark.parametrize('mode',[dict(is_error=False),dict(is_error=1),dict(terminal_reason='other'),
     dict(type='user'),dict(api_error_status=False),dict(api_error_status=502.0),
     dict(api_error_status=200),dict(api_error_status=600),dict(api_error_status='do not export')])
def test_prior_api_events_are_not_a_terminal_transport_failure(tmp_path,mode):
    setup(tmp_path,[retry(),end(),end(**mode)],error=None)
    assert check(tmp_path)=={}


@pytest.mark.parametrize('events',[[retry(2,2)],[retry(),retry()],[retry(),dict(type='user')],
   [retry(session_id='other')],[retry(error_status=503)],[retry(max_retries=True)],
   [retry(attempt=False)],[retry(max_retries=0)],[retry(1,2),retry(2,3)],
   [retry(),dict(type='assistant',session_id='other',error='server_error')]])
def test_cannot_infer_retry_exhaustion_across_another_response_or_trace(tmp_path,events):
    f=setup(tmp_path,events+[end()])
    assert check(tmp_path)['api']==dict(status=502,trace_sha256=package.sha(f))


def test_partial_retries_are_not_exhaustion(tmp_path):
    f=setup(tmp_path,[retry(1,2),end()])
    assert check(tmp_path)['api']==dict(status=502,retries=1,limit=2,exhausted=False,trace_sha256=package.sha(f))


@pytest.mark.parametrize('kind',['bad-json','missing','linked','extra','binary','long','unrelated','duplicate'])
def test_unreadable_or_unrelated_log_keeps_original_exception(tmp_path,kind):
    f=setup(tmp_path,[retry(),end()],error='AgentTimeoutError' if kind=='unrelated' else 'UnknownApiError')
    if kind=='missing':f.unlink()
    elif kind=='linked':
        dest=tmp_path/'elsewhere'
        f.rename(dest)
        f.symlink_to(dest)
    elif kind=='bad-json':f.write_bytes(b'{}\n{bad}\n')
    elif kind=='binary':f.write_bytes(b'\xff\n')
    elif kind=='extra':f.write_text(f.read_text()+'[]\n')
    elif kind=='long':f.write_text(json.dumps(end(result='0'*500000))+'\n')
    elif kind=='duplicate':f.write_text(json.dumps(end())[:-1]+',"is_error":true}\n')
    row=check(tmp_path)
    assert row['exception']==('AgentTimeoutError' if kind=='unrelated' else 'UnknownApiError')
    assert 'api' not in row


def test_long_user_message_is_ignored_when_terminal_evidence_fits(tmp_path):
    f=setup(tmp_path,[dict(type='user',message='0'*505000),retry(),end()])
    assert check(tmp_path)['api']==dict(status=502,retries=1,limit=1,exhausted=True,trace_sha256=package.sha(f))


@pytest.mark.parametrize('which',['current','previous','timeout','legacy-no-digest','new-result','changed-stream','blank','linked','text'])
def test_closed_trial_is_held_with_a_reason_bound_to_the_actual_failure(tmp_path,which,monkeypatch):
    from workspace import trial
    binding=dict(archive_sha256='a'*64)
    base=tmp_path/'public-trials'/binding['archive_sha256']
    stream=setup(base,[retry(),end()],error='AgentTimeoutError' if which=='timeout' else 'UnknownApiError')
    package.save(base/'started.json',dict(permit={'round':3},harbor='0.23.0'))
    monkeypatch.setattr(trial,'permit',lambda *args:{'round':3})
    monkeypatch.setattr(trial,'controls',lambda *args:pytest.fail('attempted to score a held session'))
    row=diagnostics.incident(base,'solver-or-regrade',ValueError(),None)
    if which=='legacy-no-digest':row={'phase':'solver-or-regrade','exception':'ValueError'}
    if which=='previous':
        row['failures']['solve']['exception']='other'
        del row['failures']['solve']['api']
    target=base/'interruption.json'
    if which=='linked':target.symlink_to(tmp_path/'absent')
    elif which=='blank':target.write_text('{}')
    elif which=='text':target.write_text('do not export')
    else:package.save(target,row)
    if which=='new-result':
        f=stream.parent.parent/'result.json'
        f.write_text(f.read_text()+' ')
    if which=='changed-stream':stream.write_text('\n'+stream.read_text())
    before=stream.read_bytes()
    with pytest.raises(ValueError,match='held trial requires inspection') as info:
        trial.audit(tmp_path,'v1',binding)
    note=str(info.value)
    assert 'do not export' not in note and str(base) not in note
    assert ('HTTP 502' in note and '1/1' in note)==(which in ('previous','current'))
    assert ('AgentTimeoutError' in note)==(which=='timeout')
    assert stream.read_bytes()==before and not (base/'finished.json').exists()
