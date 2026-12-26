"""The retry hint is read-only and carries no evidence or retry decision."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import prompt

NOTICE='API Error: Connection lost mid-response. The response above may be incomplete.'
MARK='当前阶段连续两轮回复中途断流'


def setup_history(line,stage='i2'):
    (line/'in').mkdir()
    (line/'rounds').mkdir()
    (line/'intake.json').write_text(json.dumps(dict(pipeline='02-feature',repo='one__demo',
                                                   config_digest='c',commit='a')))
    src=line/'in'/(stage+'.txt')
    src.write_text('frozen private input')
    (line/'session.author').write_text('alice\n')
    for n in (2,3):
        prefix=f'with-inbox-author-r{n}'
        frozen=line/'in'/(prefix+'.source')
        frozen.write_bytes(src.read_bytes())
        msg=line/'in'/(prefix+'.txt')
        msg.write_text('ignored, never insert this previous content')
        record=dict(role='author',round=n,source=frozen.name,original=src.name,
                    original_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                    prompt_sha256=hashlib.sha256(msg.read_bytes()).hexdigest())
        (line/'in'/(prefix+'.binding.json')).write_text(json.dumps(record))
        stem=line/'rounds'/f'author-r{n}'
        stem.with_suffix('.meta').write_text(
            f'role=author round={n} rc=1 start=a end=b session=alice resumed=alice result=success prompt={msg}\n')
        terminal=dict(type='result',is_error=True,subtype='success',session_id='alice',
                      terminal_reason='api_error',result=NOTICE)
        stem.with_suffix('.jsonl').write_text(json.dumps({'noise':'x'*70000})+'\n'+json.dumps(terminal)+'\n')
    return src


@pytest.mark.parametrize('stage',['d1','d2','i1','i2'])
def test_scoped_hint_never_replays_previous_content_or_writes(tmp_path,stage):
    line=tmp_path.resolve()
    src=setup_history(line,stage)
    def state():
        return {p:p.read_bytes() for p in line.rglob('*') if p.is_file()}
    before=state()
    msg=prompt.compose(line,'author',src,4)
    assert msg.count(MARK)==1 and '先核对已有草稿' in msg
    assert '不重放' in msg and '不拆分正式判决' in msg
    assert 'never insert' not in msg and NOTICE not in msg
    assert prompt.compose(line,'author',src,4)==msg and state()==before


@pytest.mark.parametrize('fault',[
    'first','gap','review','missing','symlink','hardlink','folder','huge','rc','stage','meta',
    'sid','session','snap','record','prompt','source','moved','json','overflow','truncated',
    'warning','end','compact','success','error','type','status','prior','foreign'])
def test_no_hint_for_unbound_or_other_failure(tmp_path,fault):
    line=tmp_path.resolve()
    src=setup_history(line)
    stem=line/'rounds'/'author-r2'
    stream=stem.with_suffix('.jsonl')
    prefix=line/'in'/'with-inbox-author-r2'
    meta=stem.with_suffix('.meta')
    bind=prefix.with_suffix('.binding.json')
    role='author'
    n=4
    if fault=='first':n=2
    elif fault=='gap':n=5
    elif fault=='review':role='reviewer'
    elif fault=='missing':stream.unlink()
    elif fault in ('symlink','hardlink','folder'):
        other=line/'data'
        stream.rename(other)
        if fault=='symlink':stream.symlink_to(other)
        elif fault=='hardlink':stream.hardlink_to(other)
        else:stream.mkdir()
    elif fault=='huge':meta.write_text(meta.read_text().replace('result=success','x'*70000))
    elif fault=='rc':meta.write_text(meta.read_text().replace('rc=1 ','rc=10 '))
    elif fault=='stage':bind.write_text(bind.read_text().replace('i2.txt','i1.txt'))
    elif fault=='meta':meta.write_text(meta.read_text().replace('author round','reviewer round'))
    elif fault=='sid':(line/'session.author').write_text('bob')
    elif fault=='session':meta.write_text(meta.read_text().replace('session=alice','session=alice2'))
    elif fault=='snap':prefix.with_suffix('.source').write_text('changed')
    elif fault=='record':bind.write_text('[]')
    elif fault=='prompt':prefix.with_suffix('.txt').write_text('changed')
    elif fault=='source':src.write_text('changed')
    elif fault=='moved':meta.write_text(meta.read_text().replace('r2.txt','r9.txt'))
    elif fault=='json':stream.write_bytes(b'\xff\n')
    elif fault=='overflow':stream.write_text('x'*70000+stream.read_text().splitlines()[-1]+'\n')
    elif fault=='truncated':stream.write_bytes(stream.read_bytes()[:-1])
    elif fault=='warning':stream.write_text(stream.read_text().replace(NOTICE,NOTICE+' extra'))
    elif fault=='end':stream.write_text(stream.read_text()+'{}\n')
    elif fault=='compact':stream.write_text(stream.read_text().replace('api_error','blocking_limit'))
    elif fault=='success':stream.write_text(stream.read_text().replace('true','false'))
    elif fault=='error':stream.write_text(stream.read_text().replace('true','1'))
    elif fault=='type':stream.write_text(stream.read_text().replace('"result"','"assistant"'))
    elif fault=='status':stream.write_text(stream.read_text().replace('success','failure'))
    elif fault=='prior':(line/'rounds'/'author-r3.jsonl').unlink()
    elif fault=='foreign':stream.write_text(stream.read_text().replace('alice','bob'))
    assert MARK not in prompt.compose(line,role,src,n)
