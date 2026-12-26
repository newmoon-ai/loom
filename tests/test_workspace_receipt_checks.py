from pathlib import Path
import sys
import pytest


ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace import receipt_checks as rc


@pytest.mark.parametrize('code',[
    'passed = r.returncode == 0 and r.stdout.strip() == "CASE_OK " + case',
    'expected = "CASE " + name + " PASS"\npassed = result.returncode == 0 and expected in result.stdout.splitlines()',
    'lines = _lines(result.stdout)\nlast = lines[-1]\nif result.returncode == 0 and last == "PASS":\n    check(name, True)',
    'check(k, r.stdout == b"PASS" and 0 == r.returncode)',
    'ok = r.returncode == 0\npassed = ok and r.stdout.strip() == f"CASE {name} PASS"',
])
def test_review_direct_receipt(code):
    assert len(rc.locations(code))==1


@pytest.mark.parametrize('code',[
    'pass_check = result.returncode == 0 and result.stdout == expected',
    'passed = r.returncode == 0 and r.stdout == b"BYPASS"',
    'passed = r.returncode == 0 and r.stdout == b"PASSPORT"',
    'passed = r.returncode == 0 and r.stdout == b"PASS" and verify_files()',
    'passed = r.returncode == 0 and r.stdout == "CASE " + payload + " PASS"',
    'passed = r.returncode == 0 and result.stdout == b"PASS"',
    'passed = r.returncode == 1 and r.stdout == b"PASS"',
    'passed = r.returncode == 0 or r.stdout == b"PASS"',
    'passed = returned_status == "PASS"',
    'message = "PASS"\nmessage = get_report()\nok = r.returncode == 0 and r.stdout == message',
    'last = r.stdout.strip()\ndef another():\n    return r.returncode == 0 and last=="PASS"',
])
def test_no_incidental_marker_gate(code):
    assert rc.locations(code)==[]


def test_new_review_uses_private_gate_and_same_archive(tmp_path):
    h='1'*64
    p=tmp_path/'tests/checks.py'
    p.parent.mkdir()
    p.write_text('passed = r.returncode == 0 and r.stdout.strip() == "PASS"')
    record=rc.initial(tmp_path,h)
    assert record=={'archive':h,'lines':[1]}
    assert '业务结果' in rc.describe(record['lines'])
    valid=f'OBSERVATION_REVIEW {h}\nOBSERVATION_EVIDENCE invoice total mismatch rejected by independent reader'
    rc.reviewed(tmp_path,record,valid,h)
    rc.reviewed(tmp_path,None,'',h)
    for wrong in ('',valid.splitlines()[0],valid.replace(h,'2'*64),valid+'\n'+valid,valid.splitlines()[0]+'\nOBSERVATION_EVIDENCE '):
        with pytest.raises(ValueError):rc.reviewed(tmp_path,record,wrong,h)
    with pytest.raises(ValueError):rc.reviewed(tmp_path,record,valid,'2'*64)
    p.write_text('return_code = r.returncode')
    assert rc.initial(tmp_path,h) is None
    with pytest.raises(ValueError):rc.reviewed(tmp_path,record,valid,h)


def test_invalid_or_external_source_is_not_executed(tmp_path):
    p=tmp_path/'tests/checks.py'
    p.parent.mkdir()
    p.write_text('not valid python')
    assert not rc.find(tmp_path)
    p.write_text('raise RuntimeError("never execute")')
    assert not rc.find(tmp_path)
    p.unlink()
    outside=tmp_path/'other'
    outside.write_text('x=r.returncode==0 and r.stdout=="PASS"')
    p.symlink_to(outside)
    assert not rc.find(tmp_path)


@pytest.mark.parametrize('acknowledged',[True,False])
def test_pretrial_gate_requests_the_observation_before_grant(tmp_path,monkeypatch,acknowledged):
    import workspace_coordinator as coord
    from workspace import incident,provenance
    line=tmp_path/'local/lanes/05/lines/p19-05-demo__lib'
    for name in ('work/out','snap','gates','in','review','tests'):
        (line/name).mkdir(parents=True)
    (line/'tests/checks.py').write_text('passed = r.returncode==0 and r.stdout.strip()=="PASS"')
    (line/'work/out/i1-report.md').write_text('review gate fixture')
    digest='2'*64
    def gate(*unused):
        return dict(version='v1',status='PASS',binding={'archive_sha256':digest},design={})
    calls=[]
    def record(line,version,binding,n):
        calls.append((version,n))
        return binding
    monkeypatch.setattr(coord,'gate',gate)
    monkeypatch.setattr(coord.p19_author,'paths',lambda *unused:(line,None))
    monkeypatch.setattr(coord.evidence,'latest',lambda *unused:{})
    monkeypatch.setattr(coord.evidence,'preapproval',lambda *unused:dict(report=coord.sha(line/'snap/i1/i1-report.md')))
    monkeypatch.setattr(coord,'pretrial_findings',lambda *unused:None)
    monkeypatch.setattr(coord.p19_emit,'root_for',lambda *unused:tmp_path)
    monkeypatch.setattr(provenance,'check',lambda *args,**kw:None)
    monkeypatch.setattr(incident,'reviewed',lambda *args:None)
    monkeypatch.setattr(coord.trial,'grant',record)
    coord.finish(line,{},1,0)
    note=(line/'gates/i1-workspace.txt').read_text()
    assert 'OBSERVATION_REVIEW '+digest in note and 'OBSERVATION_EVIDENCE' in note
    assert 'tests/checks.py 行 1' in note
    (line/'review/i1-TRIAL').touch()
    decision='PUBLIC_TRIAL '+digest
    if acknowledged:
        decision+='\nOBSERVATION_REVIEW '+digest+'\nOBSERVATION_EVIDENCE independent file check rejected an empty output'
    (line/'review/i1-findings.md').write_text(decision)
    coord.settle(line,{},1,0)
    assert calls==([('v1',1)] if acknowledged else [])
    assert (line/'gates/i1-permit.json').exists()==acknowledged
    copies=list((tmp_path/'acceptance/initial-reports'/line.name).glob('i1-*.md'))
    assert len(copies)==int(acknowledged)
    if copies:assert coord.sha(copies[0])==coord.sha(line/'snap/i1/i1-report.md')
    if not acknowledged:
        assert 'OBSERVATION_REVIEW' in (line/'gates/i1-rejected.txt').read_text()


def test_impact_does_not_replace_evidence():
    from workspace import receipt_checks
    text=receipt_checks.describe([4,8])
    assert '实际得分' in text and '仅非核心覆盖不足时记建议' in text
    assert '无真实业务核验' in text and '比例计分实质失真必须退修' in text
    assert '误扣合格实现' in text and '独立实际结果检查' in text


@pytest.mark.parametrize('action',['begin','finish','settle'])
@pytest.mark.parametrize('origin',['author','reviewer','unknown','unreadable','linked'])
def test_role_cannot_change_control_state(tmp_path,monkeypatch,action,origin):
    import workspace_coordinator as coord
    line=tmp_path/'lines'/'test'
    for name in ('in','gates','snap','work/out','review'):
        (line/name).mkdir(parents=True)
    (line/'in/dataset-review.json').write_text('{}')
    (line/'STATE').write_text('RUNNING i5 author\n')
    (line/'IROUND').write_text('4\n')
    monkeypatch.setattr(coord.p19_emit,'root_for',lambda *_:tmp_path)
    monkeypatch.setattr(coord.p19_author,'context',lambda _: (line,{}))
    monkeypatch.delenv('LOOM_P19_ROLE',raising=False)
    if origin=='linked':
        (tmp_path/'acceptance').symlink_to(tmp_path/'lines',target_is_directory=True)
    elif origin!='unreadable':
        (tmp_path/'acceptance').mkdir()
        monkeypatch.setenv('LOOM_P19_ROLE',origin)
    def evidence():
        return {str(p.relative_to(line)):p.read_bytes() if p.is_file() else None
                for p in line.rglob('*')}
    before=evidence()
    monkeypatch.setattr(sys,'argv',['workspace_coordinator.py',action,str(line),'5','0'])
    with pytest.raises(ValueError,match='coordinator only'):
        coord.main()
    assert evidence()==before
    with pytest.raises(ValueError,match='coordinator only'):
        if action=='begin':coord.begin(line,5)
        else:getattr(coord,action)(line,{},5,0)
    assert evidence()==before


def test_registered_station_can_finish_outside_role(tmp_path,monkeypatch):
    import workspace_coordinator as coord
    monkeypatch.delenv('LOOM_P19_ROLE',raising=False)
    line=tmp_path/'lines'/'test'
    (line/'in').mkdir(parents=True)
    (line/'in/dataset-review.json').write_text('{}')
    (tmp_path/'acceptance').mkdir()
    monkeypatch.setattr(coord.p19_emit,'root_for',lambda *_:tmp_path)
    coord.coordinator_access(line)
    assert not list((tmp_path/'acceptance').iterdir())
