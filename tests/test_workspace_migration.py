from pathlib import Path
import json
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import workspace_coordinator
from workspace import scaffold,package


def test_pretrial_feedback_for_only_the_affected_archive(tmp_path):
    line=tmp_path/'local/wave3/lanes/01/lines/p19-01-a__b-q02'
    line.mkdir(parents=True)
    identity='f'*64
    unrelated='1'*64
    workspace_coordinator.pretrial_findings(line,'v1',identity)
    file=tmp_path/'acceptance/qa'/line.name/(identity+'.json')
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps(dict(task=line.name,archive=identity,version='v1',issue=225,reason='missing result checks')))
    with pytest.raises(ValueError,match='missing result checks'):
        workspace_coordinator.pretrial_findings(line,'v1',identity)
    workspace_coordinator.pretrial_findings(line,'v2',unrelated)
    assert file.exists() and not (line/'STOP').exists()


def test_preserve_custom_and_frozen_files(tmp_path,monkeypatch):
    pkg=tmp_path/'v1/pkg'
    dest=tmp_path/'evidence'
    scaffold.init(pkg,tmp_path,dict(pipeline='02-feature',repo='one__demo',dockerfile_sha256='a'*64),'v1')
    judge=pkg/'tests/judge.py'
    checks=pkg/'tests/checks.py'
    checks.write_text('custom checks')
    latest=judge.read_bytes()
    assert (pkg/'solution').stat().st_mode & 0o777==0o755
    judge.write_text('my own verifier')
    assert scaffold.sync_judge(pkg,dest) is False
    assert judge.read_text()=='my own verifier'
    judge.write_text('prior untouched template')
    old=package.sha(judge)
    monkeypatch.setattr(scaffold,'LEGACY_JUDGE',{old})
    dest.mkdir()
    with pytest.raises(ValueError):scaffold.sync_judge(pkg,dest)
    assert package.sha(judge)==old
    dest.rmdir()
    assert scaffold.sync_judge(pkg,dest)
    assert judge.read_bytes()==latest and checks.read_text()=='custom checks'
    assert package.sha(pkg.parent/('prior-judge-'+old+'.py'))==old
    assert not scaffold.sync_judge(pkg,dest)


def test_followup_review_restricts_only_active_use_of_the_exact_grant(tmp_path,monkeypatch):
    from workspace import trial
    line=tmp_path/'local/wave2/lanes/03/lines/p19-03-a__b-q02'
    home=line/'author-trials'
    home.mkdir(parents=True)
    old,new='a'*64,'b'*64
    def record(line,version,binding,n):
        folder=line/'snap'/f'i{n}'
        folder.mkdir(parents=True,exist_ok=True)
        report=folder/f'i{n}-report.md'
        gate=line/'gates'/f'i{n}-workspace.json'
        if not gate.exists():
            report.write_text('reviewed')
            gate.parent.mkdir(exist_ok=True)
            package.save(gate,dict(report=package.sha(report),status='PASS',phase='initial',version=version,binding=binding))
        return dict(round=n,version=version,archive_sha256=binding['archive_sha256'],gate_sha256=package.sha(gate))
    monkeypatch.setattr(trial,'permit_record',record)
    v3=dict(archive_sha256=old)
    v4=dict(archive_sha256=new)
    first=trial.grant(line,'v3',v3,3)
    assert trial.permit(line,'v3',v3,active=True)==first
    file=tmp_path/'acceptance/qa'/line.name/(old+'.json')
    file.parent.mkdir(parents=True)
    file.write_text('review pending')
    with pytest.raises(ValueError,match='退修'):
        trial.run(line,'v3',v3)
    assert not (line/'public-trials').exists()
    assert trial.permit(line,'v3',v3)==first
    second=trial.grant(line,'v4',v4,5)
    assert package.read(home/'i3.superseded.json')==first
    assert trial.permit(line,'v4',v4,active=True)==second
    assert trial.permit(line,'v3',v3)==first
    file.unlink()
    with pytest.raises(ValueError,match='authorized'):
        trial.permit(line,'v3',v3,active=True)
    file.symlink_to(tmp_path/'absent')
    with pytest.raises(ValueError,match='退修'):
        trial.check_available(line,old)
    assert trial.permit(line,'v4',v4,active=True)==second


@pytest.mark.parametrize('status', ['held', 'other', 'absent', 'wrong_version', 'interrupted'])
def test_completed_attempt_review_before_alignment(tmp_path,monkeypatch,status):
    station=workspace_coordinator
    line=tmp_path/'local/wave2/lanes/03/lines/p19-03-a__b-q02'
    archive='1'*64
    for folder in ('work/out','snap','gates','public-trials/'+archive):
        (line/folder).mkdir(parents=True)
    (line/'work/out/i6-report.md').write_text('Measurement completed. Alignment withheld.')
    (line/'work/out/VERSION').write_text('v4')
    origin=line/'public-trials'/archive/'started.json'
    origin.write_text('retained')
    monkeypatch.setattr(station,'gate',lambda *a:dict(status='PASS',version='v4',binding={'archive_sha256':archive}))
    monkeypatch.setattr(station.evidence,'latest',lambda *a:'verified role')
    calls=[]
    def audit(*args):
        calls.append('audit')
        if status=='interrupted':raise ValueError('raw evidence unavailable')
        return dict(archive_sha256=archive,verify_sha256='2'*64)
    monkeypatch.setattr(station.trial,'audit',audit)
    if status!='absent':
        ident='3'*64 if status=='other' else archive
        finding=station.trial.review_record(line,ident)
        finding.parent.mkdir(parents=True)
        package.save(finding,dict(archive=ident,task=line.name,version='v3' if status=='wrong_version' else 'v4',
                                  issue=249,reason='field has wrong type'))
    station.finish(line,{},6,0)
    row=package.read(line/'gates/i6-workspace.json')
    assert calls==['audit'] and row['status']=='FAIL' and row['phase']=='revision'
    error=row['error']
    if status=='held':
        assert '#249' in error and 'field has wrong type' in error and 'alignment.md' not in error
    elif status=='wrong_version':
        assert 'unbound operator finding' in error
    elif status=='interrupted':
        assert 'raw evidence unavailable' in error
    else:
        assert 'i6-alignment.md' in error
    assert error in (line/'workspace-status.md').read_text()
    assert origin.read_text()=='retained' and not (line/'READY').exists()
    assert not (line/'snap/i6/i6-alignment.md').exists()


def test_snapshot_readonly_backup_and_review_bound_to_same_archive(tmp_path,monkeypatch):
    from workspace import trial
    line=tmp_path/'local/wave2/lanes/03/lines/p19-03-a__b-q02'
    monkeypatch.setattr(workspace_coordinator.p19_emit,'root_for',lambda path:tmp_path)
    for name in ('work/out','snap','gates'):
        (line/name).mkdir(parents=True)
    tag='i3'
    draft=line/'work/out/i3-report.md'
    draft.write_text('reviewed\n',encoding='utf-8')
    expected=package.sha(draft)
    binding=dict(archive_sha256='e'*64)
    workspace_coordinator.snapshot(line,tag)
    sealed=line/'snap/i3/i3-report.md'
    assert sealed.stat().st_mode&0o777==0o400
    gate=line/'gates/i3-workspace.json'
    package.save(gate,dict(phase='initial',version='v3',status='PASS',binding=binding,report=expected))
    grant=dict(round=3,version='v3',gate_sha256=package.sha(gate),**binding)
    keep=workspace_coordinator.preserve_initial_report
    backup=keep(line,tag,binding,expected)
    assert backup.stat().st_mode&0o777==0o400
    assert backup==keep(line,tag,binding,expected)
    draft.write_text('new content')
    assert trial.original_report(line,grant)==expected==package.sha(backup)
    for mismatch in [dict(version='v2'),dict(archive_sha256='a'*64),dict(gate_sha256='c'*64)]:
        with pytest.raises(ValueError,match='initial report'):
            trial.original_report(line,{**grant,**mismatch})
    sealed.chmod(0o600)
    sealed.write_text('replacement')
    with pytest.raises(ValueError,match='snapshot changed'):
        trial.original_report(line,grant)
    with pytest.raises(ValueError,match='changed initial report'):
        keep(line,tag,binding,expected)
    assert package.sha(backup)==expected
    gate.write_text(gate.read_text()+' ')
    with pytest.raises(ValueError,match='gate drift'):
        trial.original_report(line,grant)


def test_active_permit_checks_original_report_but_history_keeps_old_digest(tmp_path,monkeypatch):
    from workspace import trial
    line=tmp_path/'local/wave2/lanes/03/lines/p19-03-a__b-q02'
    for name in ('author-trials','snap/i2','gates'):
        (line/name).mkdir(parents=True)
    report=line/'snap/i2/i2-report.md'
    report.write_text('reviewed')
    binding=dict(archive_sha256='d'*64)
    gate=line/'gates/i2-workspace.json'
    package.save(gate,dict(phase='initial',version='v2',status='PASS',binding=binding,report=package.sha(report)))
    grant=dict(round=2,version='v2',gate_sha256=package.sha(gate),**binding)
    monkeypatch.setattr(trial,'permit_record',lambda *args:grant)
    for name in (binding['archive_sha256']+'.permit.json','permit.json'):
        package.save(line/'author-trials'/name,grant)
    assert trial.permit(line,'v2',binding,active=True)==grant
    report.write_text('post-review edit')
    with pytest.raises(ValueError,match='snapshot changed'):
        trial.permit(line,'v2',binding,active=True)
    assert trial.permit(line,'v2',binding)==grant
