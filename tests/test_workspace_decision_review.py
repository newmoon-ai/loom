"""Review reminders must not leak content, change scores or mix archives."""
import hashlib
import json
from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import decision_review as notes


@pytest.mark.parametrize('msg,kind',[
    ('fmt.Errorf remains a false-rejection boundary.\nThis was non-blocking.','qualified_loss'),
    ('建议不阻断。\n新写法正确却误扣全部分数。','qualified_loss'),
    ('Suggestions only. The hex threshold may affect legal checksums.','qualified_loss'),
    ('非阻塞建议\n参考实现也未报失败。','reference_conflict'),
    ('The oracle still fails. Minor issue.','reference_conflict'),
    ('此处未检查。仅作建议。','possible_omission'),
    ('nonblocking because the other version would pass','possible_omission'),
    ('实测误扣，本轮退修。',None),
    ('Nonblocking. The baseline was 0/19.',None),
    ('non-blocking\n'+'review\n'*7+'false rejection',None),
])
def test_flags_are_private_positions(msg,kind):
    hits=notes.positions(msg)
    if kind:
        assert len(hits)==1 and hits[0]['kind']==kind
        assert set(hits[0])=={'kind','line','decision_line'}
    else:assert hits==[]


@pytest.mark.parametrize('drift,rounds',[
    ('none',[2,4]),('old',[4]),('symlink',[2]),('other',[]),('no-permit',[]),('bad',[]),('early',[]),
])
def test_only_cited_reviews_are_examined(tmp_path,drift,rounds):
    tag='b'*64
    line=tmp_path/'task'
    (line/'review').mkdir(parents=True)
    (line/'author-trials').mkdir()
    (line/'READY').write_text('i4 '+tag+'\n')
    body=b'private-review-token\nlegal alternative: false rejection\nnon-blocking'
    for i in [1,2,3,4]:(line/f'review/i{i}-findings.md').write_bytes(body)
    permit=line/'author-trials'/(tag+'.permit.json')
    permit.write_text(json.dumps(dict(round=4 if drift=='early' else 2,archive_sha256=tag,
                                     review_sha256=hashlib.sha256(body).hexdigest())))
    if drift=='old':(line/'review/i2-findings.md').write_bytes(body+b' ')
    if drift=='symlink':
        f=line/'review/i4-findings.md'
        f.unlink()
        f.symlink_to(line/'review/i1-findings.md')
    if drift=='other':(line/'READY').write_text('i4 '+'e'*64)
    if drift=='no-permit':permit.unlink()
    if drift=='bad':permit.write_text('{"round":')
    row=dict(path='task',archive=tag,task='entry')
    before=dict(row)
    result=notes.inspect(tmp_path,row)
    assert row==before and [x['round'] for x in result]==rounds
    assert all(x['advisory'] and x['archive']==tag and x['flags'][0]['line']==2 for x in result)
    assert 'private-review-token' not in json.dumps(result)
