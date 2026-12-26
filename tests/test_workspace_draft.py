from pathlib import Path
import json
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace import trial


def prepare(tmp_path):
    line=tmp_path/'line'
    for name in ('work/source/v1/pkg','work/out','snap/i2','review'):
        (line/name).mkdir(parents=True)
    (line/'STATE').write_text('RUNNING i2 author now\n')
    (line/'work/source/v1/pkg/instruction.md').write_text('The program must return the sum and handle negatives.')
    return line,dict(archive_sha256='1'*64,verify_sha256='2'*64,task=line.name,version='v1',
                     test_results=[dict(name='negative',status='failed'),dict(name='positive',status='passed')])


def write(p,role='AUTHOR',desc='Negative number outputs were wrong',stamp=None):
    data=['PUBLIC_'+role+'_ALIGNED '+(stamp or '1'*64+' '+'2'*64)]
    for test,status,quote,reason,decision in (
        ('negative','failed','handle negatives',desc,'model_error'),
        ('positive','passed','return the sum','Added positives match the observed outputs','aligned')):
        data.append('CASE_REVIEW '+json.dumps(dict(tests=[test],status=status,quote=quote,reason=reason,decision=decision)))
    p.write_text('\n'.join(data)+'\n')


def test_draft_never_signs_or_modifies(tmp_path):
    line,result=prepare(tmp_path)
    f=line/'work/out/i2-alignment.md'
    write(f)
    before=f.read_bytes()
    check=trial.check_draft(line,'v1',result)
    assert check['tests']==2 and check['approval'] is False
    assert f.read_bytes()==before and not (line/'READY').exists() and not list((line/'review').iterdir())
    f.write_text(f.read_text().replace('handle negatives','unsourced part'))
    with pytest.raises(ValueError,match='quote'):trial.check_draft(line,'v1',result)
    write(f,stamp='wrong')
    with pytest.raises(ValueError,match='PUBLIC_AUTHOR_ALIGNED'):trial.check_draft(line,'v1',result)


def test_draft_is_bound_to_role_snapshot_and_task(tmp_path):
    line,result=prepare(tmp_path)
    write(line/'snap/i2/i2-alignment.md')
    (line/'STATE').write_text('RUNNING i2 auditor now')
    f=line/'review/i2-findings.md'
    write(f,'REVIEWER')
    with pytest.raises(ValueError,match='independently'):trial.check_draft(line,'v1',result)
    write(f,'REVIEWER','Observed negative fixture produced positive value')
    assert trial.check_draft(line,'v1',result)['draft']==f.name
    for other in (dict(version='v2'),dict(task='another')):
        with pytest.raises(ValueError,match='no active'):trial.check_draft(line,'v1',dict(result,**other))
    (line/'STATE').write_text('DONE i2 auditor')
    with pytest.raises(ValueError):trial.check_draft(line,'v1',result)
