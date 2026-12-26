from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import harbor_once as native
import p19_resume
from workspace import evidence,package

LABEL=b'disk-hardlinks-multiroot'
ALT=b'disk-hardlink-repeated-root'
EVENT=b'{"type":"assistant","text":"'+LABEL+b'"}\n'
HEAD=b'{"type":"stdin"}\n'


@pytest.mark.parametrize('name',[LABEL,ALT])
def test_reviewed_disk_checks_are_complete_fields(name):
    for line in (b'"'+name+b'"',b'\\\"'+name+b'\\",',b','+name+b'\\n',b','+name+b','):
        native.safe(line)
    other=b'"sk-'+b'A'*27+b'"'
    for line in (b'"foo'+name+b'"',b'"'+name+b's"',b'"'+name.upper()+b'"',
                 b'"'+name[2:]+b'"',b'"'+name+b'-suffix"',b'"'+name+b'!x"',
                 b'"disk-hardlinks-invented-other"',other,b','+name+b','+other,
                 other+b','+name+b',',b','+name+b',Bearer '+b'k'*30,
                 b','+name+b',-----BEGIN '+b'PRIVATE KEY-----'):
        with pytest.raises(ValueError,match='possible secret'):
            native.safe(line)


@pytest.mark.parametrize('prior,following',[
    (b'',EVENT),(HEAD[:-1],EVENT),(HEAD,b''),(HEAD,b'{"type":"result"}\n'),
    (HEAD,EVENT.replace(b'assistant',b'result')),(HEAD,EVENT.replace(b'disk',b'sk')),
    (HEAD+EVENT,EVENT),
])
def test_export_rejects_different_incident(tmp_path,prior,following):
    partial=tmp_path/'partial';partial.write_bytes(prior)
    new=tmp_path/'new';new.write_bytes(prior+following)
    with pytest.raises(ValueError):
        native.checked_export_prefix(partial,new)


def test_refuse_changed_prefix(tmp_path):
    partial=tmp_path/'partial';partial.write_bytes(HEAD)
    new=tmp_path/'new';new.write_bytes(HEAD.replace(b'stdin',b'start')+EVENT)
    with pytest.raises(ValueError,match='mismatch'):
        native.checked_export_prefix(partial,new)
    new.write_bytes(HEAD+EVENT)
    assert native.checked_export_prefix(partial,new)['prefix_lines']==1


def test_recovery_requires_raw_trace_and_short_capture(tmp_path,monkeypatch):
    stage=tmp_path/'captured';stage.mkdir()
    prefix=stage/'session.jsonl';prefix.write_bytes(HEAD)
    trial=tmp_path/'trial';(trial/'agent').mkdir(parents=True)
    cli=trial/'agent/claude-code.txt';cli.write_bytes(EVENT)
    monkeypatch.setattr(p19_resume.runner,'measurement',lambda *args:(trial,{}))
    monkeypatch.setattr(p19_resume.runner,'execute',lambda *a,**kw:pytest.fail('must not dispatch'))
    monkeypatch.setattr(p19_resume.runner,'collect_answer',lambda *a:pytest.fail('not verified'))
    args=tmp_path,stage,{},'0.23.0',tmp_path/'new'
    with pytest.raises(ValueError,match='different raw'):
        p19_resume._rebuild(*args,package.sha(prefix),'different')
    (stage/'submission.tar.gz').touch()
    with pytest.raises(ValueError,match='partial export'):
        p19_resume._rebuild(*args,package.sha(prefix),package.sha(cli))
    with pytest.raises(ValueError,match='pin both'):
        p19_resume.resume(tmp_path,{},'v1','archive','event',prefix='only')


def test_export_receipt_is_bound_to_trial_and_prefix(tmp_path):
    line=tmp_path/'local/lanes/01/lines/case'
    home=line/'public-trials/hash'
    (home/'session').mkdir(parents=True)
    local=home/'recovery'
    prefix=local/'partial/session.jsonl'
    final=line/'p19-source/v1/payload/rollout/run-001/session.jsonl'
    for f,data in ((prefix,HEAD),(final,HEAD+EVENT)):
        f.parent.mkdir(parents=True)
        f.write_bytes(data)
    package.save(home/'started.json',dict(permit=True))
    package.save(local/'interruption.json',dict(phase='solver-or-regrade',exception='ValueError'))
    package.save(home/'session/solve.json',dict(trial='solver',session_sha256=package.sha(final),
                 raw_cli_sha256='raw',submission_sha256='answer'))
    receipt=tmp_path/'acceptance/recovery/case/hash.json'
    receipt.parent.mkdir(parents=True)
    note=dict(task='case',archive='hash',version='v1',interruption=package.sha(local/'interruption.json'),
              trial='solver',session=package.sha(final),submission='answer',reason='reviewed-label',
              permit=package.sha(home/'started.json'),prefix_sha256=package.sha(prefix),raw_cli_sha256='raw',
              **native.checked_export_prefix(prefix,final))
    for f in (receipt,local/'intent.json'):
        package.save(f,note)
    package.save(home/'finished.json',dict(recovery_sha256=package.sha(receipt)))
    assert evidence.recovery_proof(line,'v1','hash')=={'recovery':package.sha(receipt)}
    prefix.write_bytes(b'changed\n')
    with pytest.raises(ValueError):
        evidence.recovery_proof(line,'v1','hash')


@pytest.mark.parametrize('before,after',[
    (b'\\"',b'\\"'),(b'\x60',b'\x60'),(b' ',b','),(b' ',b'\\n'),
    (b'/',b'\\n'),(b'/',b' '),(b'\\n',b' '),
])
def test_review_only_the_exact_observed_fixture_name(before,after):
    name=b'disk-auto-excludes-dirs'
    native.safe(before+name+after)
    for v in (b'other'+name,name+b'-other',name[2:],name.upper(),name+b'V',
              name.replace(b'auto',b'opts')):
        with pytest.raises(ValueError,match='possible secret'):
            native.safe(before+v+after)
    for v in (b' sk-'+b'x'*31,b' Bearer '+b'k'*30,b' -----BEGIN '+b'PRIVATE KEY-----'):
        for data in (v+b' '+before+name+after,before+name+after+v):
            with pytest.raises(ValueError,match='possible secret'):native.safe(data)


def test_refuse_other_disk_boundaries():
    name=b'disk-auto-excludes-dirs'
    for s in (name,b'='+name+b' ',b'/'+name+b'.',b' '+name+b'"',b'\x60'+name+b' '):
        with pytest.raises(ValueError,match='possible secret'):
            native.safe(s)


@pytest.mark.parametrize('before,label,after',[
    (b'\\"',b'disk-sparse-uses-blocks',b'\\"'),
    (b'\x60',b'disk-directories-excluded-errors',b'\x60'),
    (b'\x60',b'task-synchronous-subtasks',b'\x60'),
])
def test_reviewed_inline_names_are_exact_and_do_not_mask_other_matches(before,label,after):
    good=before+label+after
    native.safe(good+b' '+good)
    for altered in (label.upper(),label[2:],b'other-'+label,label+b'-copy',label[:-1]+b'x'):
        with pytest.raises(ValueError,match='possible secret'):
            native.safe(before+altered+after)
    for bad in (label,b'/'+label+after, before+label+b'.', label+after,before+label,
                b'sk-'+b'u'*21,b'Bearer '+b'k'*30,b'-----BEGIN '+b'PRIVATE KEY-----'):
        for data in (bad,good+b' '+bad,bad+b' '+good):
            with pytest.raises(ValueError,match='possible secret'):native.safe(data)


def test_fixture_escaping_does_not_extend_to_inline_names():
    with pytest.raises(ValueError,match='possible secret'):
        native.safe(b'"disk-sparse-uses-blocks"')
    for label in (b'disk-directories-excluded-errors',b'task-synchronous-subtasks'):
        with pytest.raises(ValueError,match='possible secret'):
            native.safe(b'\\"'+label+b'\\"')
