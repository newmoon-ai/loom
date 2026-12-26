"""The private initial check is advisory and never writes an approval."""
import json
from pathlib import Path
import os
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import p19_author
from workspace import package,trial


def fixture(line):
    b={'task_name':'terminal-bench/'+line.name,'archive_sha256':'5'*64}
    for path in ('gates','review','snap/i2'):
        (line/path).mkdir(parents=True)
    (line/'STATE').write_text('RUNNING i2 auditor 2026')
    (line/'snap/i2/VERSION').write_text('v8\n')
    gate=line/'gates/i2-workspace.json'
    gate.write_text(json.dumps(dict(binding=b,version='v8',phase='initial',status='PASS')))
    (line/'gates/i2-audit.json').write_text(json.dumps(dict(gate=package.sha(gate))))
    f=line/'review/i2-findings.md'
    f.write_text('review\nPUBLIC_TRIAL '+b['archive_sha256']+'\n')
    return b,f


def fingerprint(root):
    return {f.relative_to(root):(f.read_bytes(),f.stat().st_mtime_ns) if f.is_file() else None
            for f in root.rglob('*')}


def test_check_initial_via_interface_read_only(tmp_path,monkeypatch,capsys):
    b,f=fixture(tmp_path)
    before=fingerprint(tmp_path)
    monkeypatch.setattr(p19_author,'context',lambda *,write:(tmp_path,{}) if write is False else pytest.fail('write'))
    monkeypatch.setattr(sys,'argv',['p19','check-initial','v8'])
    monkeypatch.setattr(package,'verify',lambda *args:b)
    monkeypatch.setattr(trial,'grant',lambda *args:pytest.fail('never grant'))
    monkeypatch.setattr(trial,'permit_record',lambda *args:pytest.fail('not a permit'))
    p19_author.main()
    view=json.loads(capsys.readouterr().out)
    assert view==dict(task=tmp_path.name,round='i2',version='v8',archive_sha256='5'*64,
                      report_sha256=package.sha(f),format_valid=True,signable=False)
    assert fingerprint(tmp_path)==before
    assert not (tmp_path/'review/i2-TRIAL').exists()


@pytest.mark.parametrize('bad',['wrong-task','wrong-version','author','old-stage','wrong-digest','decorated',
                                'inside-marker','double','gate-change','newer-audit','link','final','not-pass'])
def test_non_current_or_invalid_initial(tmp_path,bad):
    line=tmp_path
    b,f=fixture(line)
    entry=f.read_text()
    if bad=='wrong-task':b['task_name']+='x'
    if bad=='wrong-version':(line/'snap/i2/VERSION').write_text('v7')
    if bad=='author':(line/'STATE').write_text('RUNNING i2 author 2026')
    if bad=='old-stage':(line/'STATE').write_text('IDONE i2 audited=READY')
    if bad=='wrong-digest':f.write_text(entry.replace('5','6'))
    if bad=='decorated':f.write_text(chr(96)+entry.splitlines()[1]+chr(96))
    if bad=='inside-marker':
        (line/'review/i2-TRIAL').write_text(entry)
        f.write_text('See marker')
    if bad=='double':f.write_text(entry*2)
    if bad=='gate-change':(line/'gates/i2-audit.json').write_text('{"gate":"bad"}')
    if bad=='newer-audit':os.utime(f,(2,2))
    if bad=='link':
        f.rename(line/'other')
        f.symlink_to(line/'other')
    if bad in ('final','not-pass'):
        gate=line/'gates/i2-workspace.json'
        gate.write_text(gate.read_text().replace('initial','final') if bad=='final' else gate.read_text().replace('PASS','FAIL'))
        (line/'gates/i2-audit.json').write_text(json.dumps(dict(gate=package.sha(gate))))
        f.write_text(entry)
    before=fingerprint(line)
    with pytest.raises(ValueError):
        trial.check_initial(line,'v8',b)
    assert fingerprint(line)==before


@pytest.mark.parametrize('case',['missing','other','double','decorated','marker','matching','reverse'])
def test_initial_bugfix_signatures(tmp_path,case):
    line=tmp_path/'p19-01-owner__repo'
    b,f=fixture(line)
    entry='INCIDENT_REVIEW '+b['archive_sha256']+'\n'
    if case=='other':f.write_text(f.read_text()+entry.replace('5','6'))
    if case=='double':f.write_text(f.read_text()+entry*2)
    if case=='decorated':f.write_text(f.read_text()+'- '+entry)
    if case=='marker':(f.parent/'i2-TRIAL').write_text(entry)
    if case=='matching':f.write_text(f.read_text()+entry)
    if case=='reverse':f.write_text(entry+f.read_text())
    before=fingerprint(line)
    if case in ('matching','reverse'):
        result=trial.check_initial(line,'v8',b)
        assert result['format_valid'] and result['signable'] is False
    else:
        with pytest.raises(ValueError,match='INCIDENT_REVIEW'):
            trial.check_initial(line,'v8',b)
    assert before==fingerprint(line)


def test_other_pipeline_no_incident_draft(tmp_path):
    line=tmp_path/'p19-02-owner__repo'
    b,_=fixture(line)
    before=fingerprint(line)
    assert trial.check_initial(line,'v8',b)['format_valid']
    assert before==fingerprint(line)


@pytest.mark.parametrize('case',['valid','old-gate','missing','no-evidence','blank-evidence','wrong-archive',
                                 'duplicate','stale-signal','missing-source','draft-changed'])
def test_observation_review_uses_current_request_and_archive(tmp_path,case,monkeypatch):
    from workspace import receipt_checks
    line=tmp_path/'p19-03-owner__repo'
    b,review=fixture(line)
    pkg=p19_author.paths(line,'v8')[0]
    checks=pkg/'tests/checks.py'
    checks.parent.mkdir(parents=True)
    checks.write_text('ok = r.returncode == 0 and r.stdout == b"PASS"\n')
    h=b['archive_sha256']
    gate=line/'gates/i2-workspace.json'
    audit=line/'gates/i2-audit.json'
    doc=json.loads(gate.read_text())
    request=receipt_checks.initial(pkg,h)
    assert request and request['lines']==[1]
    if case!='old-gate':
        doc['receipt_review']=request
        gate.write_text(json.dumps(doc))
        audit.write_text(json.dumps(dict(gate=package.sha(gate))))
    if case=='stale-signal':checks.write_text('\n'+checks.read_text())
    if case=='missing-source':checks.unlink()
    entry='OBSERVATION_REVIEW '+h+'\n'
    if case=='wrong-archive':entry=entry.replace(h,'1'*64)
    if case=='missing':review.write_text(review.read_text()+'independent findings\n')
    elif case!='old-gate':
        if case=='duplicate':entry+=entry
        if case!='no-evidence':
            note='   ' if case=='blank-evidence' else 'The independent output check rejected an empty invoice.'
            entry+='OBSERVATION_EVIDENCE '+note+'\n'
        review.write_text(review.read_text()+entry)
    real=receipt_checks.reviewed
    if case=='draft-changed':
        def intervening_write(*args):
            real(*args)
            review.write_text(review.read_text()+'later edit\n')
        monkeypatch.setattr(receipt_checks,'reviewed',intervening_write)
    before=fingerprint(line)
    if case in ('valid','old-gate'):
        result=trial.check_initial(line,'v8',b)
        assert result['format_valid'] and not result['signable']
        assert result['report_sha256']==package.sha(review)
    else:
        expected=('review changed' if case=='draft-changed' else 'receipt observation review is stale'
                  if case in ('stale-signal','missing-source') else 'OBSERVATION_EVIDENCE'
                  if case in ('blank-evidence','no-evidence') else 'OBSERVATION_REVIEW')
        with pytest.raises(ValueError,match=expected):
            trial.check_initial(line,'v8',b)
    if case!='draft-changed':assert fingerprint(line)==before
    assert not (line/'gates/i2-permit.json').exists()
    assert not (line/'author-trials').exists()
