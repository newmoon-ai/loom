from pathlib import Path
import json
import re
import subprocess as sp
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import receiver


def _package(tmp_path):
    pkg=tmp_path/'pkg'
    pkg.mkdir()
    (pkg/'task.toml').write_text('[environment]\ncpus=2\nmemory_mb=1024\n[agent]\ntimeout_sec=2\n[verifier]\ntimeout_sec=30\n')
    return pkg


@pytest.mark.parametrize('point',['run','cp','/solution/solve.sh','/tests/test.sh'])
def test_only_transfer_and_cleanup_get_a_longer_wait(tmp_path,monkeypatch,point,capsys):
    pkg=_package(tmp_path)
    target=tmp_path/'private'
    calls=[];cid='a'*64;iid='sha256:'+'1'*64
    def invoke(cmd,*,timeout,**options):
        op=cmd[-1] if cmd[-1] in ('/tests/test.sh','/solution/solve.sh') else cmd[1]
        calls.append((op,cmd,timeout))
        record=json.loads((target/'docker.request.json').read_text())
        assert record['image']==iid and re.fullmatch('io[.]loom[.]receiver=[a-f0-9]{32}',record['label'])
        if op=='run':
            assert cmd[-5:]==['--label',record['label'],iid,'sleep','infinity']
            assert '--network=none' in cmd and '--rm' in cmd and '--pull=never' in cmd
        assert timeout=={'run':1800,'cp':1800,'exec':900,'/solution/solve.sh':12,
                         '/tests/test.sh':60,'stop':1200}[op]
        if op==point:raise sp.TimeoutExpired(cmd,timeout,output=cid.encode())
        return sp.CompletedProcess(cmd,0,cid.encode())
    monkeypatch.setattr(receiver.sp,'run',invoke)
    with pytest.raises(sp.TimeoutExpired):
        receiver.check_in_container(pkg,iid,'oracle',target)
    ops=[v[0] for v in calls]
    assert ops.count('run')==1 and ops.count(point)==1
    assert not (target/'observed.json').exists()
    if point=='run':
        assert ops==['run']
        text=capsys.readouterr().err
        assert '尚未判分' in text and 'io.loom.receiver=' in text and cid not in text
    else:
        assert ops[-1]=='stop' and calls[-1][1][-1]==cid
    steps=[json.loads(line) for line in (target/'docker.steps.jsonl').read_text().splitlines()]
    assert [s['step']for s in steps if s['exit_code'] is None]==[point]


def test_container_labels_are_per_attempt_and_not_reused(tmp_path,monkeypatch):
    labels=[]
    def invoke(cmd,**options):
        labels.append(cmd[-4])
        return sp.CompletedProcess(cmd,0,b'')
    monkeypatch.setattr(receiver.sp,'run',invoke)
    for name in ('a','b'):
        p=tmp_path/name;p.mkdir()
        receiver._launch(p,p/'docker.log',['run'],'sha256:'+'c'*64)
        with pytest.raises(FileExistsError):
            receiver._launch(p,p/'docker.log',['run'],'sha256:'+'c'*64)
    assert len(labels)==len(set(labels))==2

@pytest.mark.parametrize('fault',['timeout','nonzero'])
def test_stop_must_confirm_even_when_score_was_observed(tmp_path,monkeypatch,fault):
    pkg=_package(tmp_path)
    target=tmp_path/'control'
    cid='e'*64
    calls=[]
    def invoke(cmd,*,timeout,**options):
        op=cmd[-1] if cmd[-1]=='/tests/test.sh' else cmd[1]
        calls.append(op)
        if op=='stop':
            assert cmd==['docker','stop','-t','2',cid] and timeout==1200
            if fault=='timeout':raise sp.TimeoutExpired(cmd,timeout)
            return sp.CompletedProcess(cmd,1,b'')
        return sp.CompletedProcess(cmd,0,cid.encode())
    monkeypatch.setattr(receiver.sp,'run',invoke)
    monkeypatch.setattr(receiver,'read_score',lambda *args:0)
    monkeypatch.setattr(receiver.runner,'checked_cases',lambda *args:{'tests':1,'passed':0})
    monkeypatch.setattr(receiver,'sha',lambda *args:'0'*64)
    with pytest.raises(sp.TimeoutExpired if fault=='timeout' else ValueError):
        receiver.check_in_container(pkg,'sha256:'+'1'*64,'nop',target)
    assert calls.count('stop')==calls.count('/tests/test.sh')==calls.count('run')==1
    assert (target/'observed.json').is_file() and calls[-1]=='stop'
    rows=[json.loads(line) for line in (target/'docker.steps.jsonl').read_text().splitlines()]
    assert rows[-1]['step']=='stop' and rows[-1]['exit_code'] in (None,1)
