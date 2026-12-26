from pathlib import Path
import json
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import foreground as fg


@pytest.fixture
def signed(tmp_path,monkeypatch):
    line=tmp_path/'local/wave2/lanes/01/lines/p19-01-a__b-q02'
    for k in ('in','work/out','gates','author-trials'):
        (line/k).mkdir(parents=True)
    (line/'PUBLISH-HOLD').touch()
    (line/'work/out/VERSION').write_text('v4\n')
    key='1'*64
    grant=dict(archive_sha256=key,round=3,task=line.name,version='v4')
    (line/'author-trials/permit.json').write_text(json.dumps(grant))
    (line/'gates/i3-permit.json').write_text(json.dumps({'permit':grant}))
    (line/'gates/i3-workspace.json').write_text(json.dumps(dict(binding={'archive_sha256':key},phase='initial',status='PASS')))
    env=dict(BASH_DEFAULT_TIMEOUT_MS='7200000',BASH_MAX_TIMEOUT_MS='86400000',LOOM_BATCH='P19-checkpoint')
    def approved(p,v,b,active):
        assert active and p==line and v=='v4' and b['archive_sha256']==key
        fg.trial.check_available(p,key)
        return grant
    monkeypatch.setattr(fg.trial,'permit',approved)
    return line,line/'in/i4.txt',env,key


def test_only_first_activation_of_exact_grant_gets_station_max(signed):
    line,prompt,env,key=signed
    assert fg.select(line,'author',prompt,env)=='86400000'
    assert fg.select(line,'reviewer',prompt,env)=='7200000'
    assert fg.select(line,'author',line/'in/i5.txt',env)=='7200000'
    assert fg.select(line,'author',prompt,dict(env,LOOM_BASH_DEFAULT_MS='111111'))=='111111'
    assert fg.select(line,'author',prompt,dict(env,LOOM_BATCH='other'))=='7200000'
    assert fg.select(line,'author',prompt,dict(env,BASH_MAX_TIMEOUT_MS='12345678'))=='12345678'
    (line/'public-trials'/key).mkdir(parents=True)
    assert fg.select(line,'author',prompt,env)=='7200000'


def test_withdrawal_or_unbound_grant_keeps_default(signed):
    line,prompt,env,key=signed
    held=fg.trial.review_record(line,key)
    held.parent.mkdir(parents=True)
    held.touch()
    assert fg.select(line,'author',prompt,env)=='7200000'
    held.unlink()
    assert fg.select(line,'author',prompt,env)=='86400000'
    (line/'work/out/VERSION').write_text('v5\n')
    assert fg.select(line,'author',prompt,env)=='7200000'
    (line/'work/out/VERSION').write_text('v4\n')
    (line/'gates/i3-permit.json').write_text('{"permit": {}}')
    assert fg.select(line,'author',prompt,env)=='7200000'
    (line/'author-trials/permit.json').write_text('invalid')
    assert fg.select(line,'author',prompt,env)=='7200000'


def blocked(line, turn):
    gate = line/'gates'/f'i{turn}-workspace.json'
    gate.write_text(json.dumps({'phase':'revision','status':'FAIL'}))
    (line/'gates'/f'i{turn}-audit.json').write_text(json.dumps({'gate':fg.sha(gate)}))
    (line/'review').mkdir(exist_ok=True)
    (line/'review'/f'i{turn}-BLOCKED').write_text('halted')
    (line/'review'/f'i{turn}-request.md').write_text('needs a decision')
    (line/'IROUND').write_text(str(turn)+'\n')
    prompt = line/'in'/f'i{turn+1}.txt'
    prompt.write_text('review current status before using the unused permit')
    return prompt


@pytest.mark.parametrize('count',[1, 2, 4])
def test_valid_unspent_permit_after_blocked_rounds(signed, count):
    line,_,env,key = signed
    for n in range(4,4+count):
        prompt = blocked(line,n)
    assert fg.select(line,'author',prompt,env)=='86400000'
    assert fg.select(line,'reviewer',prompt,env)=='7200000'
    assert fg.select(line,'author',prompt,dict(env,LOOM_BASH_DEFAULT_MS='9000'))=='9000'
    (line/'public-trials'/key).mkdir(parents=True)
    assert fg.select(line,'author',prompt,env)=='7200000'


@pytest.mark.parametrize('change',['wrong-turn', 'empty', 'alias', 'different-dir',
    'gap', 'gate', 'request', 'audit', 'blocked-alias', 'release', 'STOP', 'PAUSE',
    'COORD-RULING', 'READY', 'DELIVERED', 'PUBLISHED', 'version', 'hold', 'retired'])
def test_delayed_activation_is_not_permission(signed, change):
    line,_,env,key = signed
    blocked(line,4)
    prompt = blocked(line,5)
    if change == 'wrong-turn':
        (line/'IROUND').write_text('4')
    elif change == 'empty':
        prompt.write_text('')
    elif change == 'alias':
        prompt.unlink()
        prompt.symlink_to(line/'in/i5.txt')
    elif change == 'different-dir':
        prompt = line/prompt.name
        prompt.write_text('other')
    elif change == 'gap':
        (line/'review/i4-BLOCKED').unlink()
    elif change == 'gate':
        (line/'gates/i4-workspace.json').write_text('{}')
    elif change == 'request':
        (line/'review/i5-request.md').unlink()
    elif change == 'audit':
        (line/'gates/i4-audit.json').write_text('[]')
    elif change == 'blocked-alias':
        (line/'review/i4-BLOCKED').unlink()
        (line/'review/i4-BLOCKED').symlink_to(line/'review/i5-BLOCKED')
    elif change == 'release':
        (line/'gates/i3-permit.json').unlink()
    elif change == 'version':
        (line/'work/out/VERSION').write_text('v5')
    elif change == 'hold':
        (line/'PUBLISH-HOLD').unlink()
    elif change == 'retired':
        held=fg.trial.review_record(line,key)
        held.parent.mkdir(parents=True)
        held.touch()
    else:
        (line/change).touch()
    assert fg.select(line,'author',prompt,env)=='7200000'
