"""Boundary checks for public specifications and denominator accounting."""
from pathlib import Path
import json
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import p19_audit
from workspace import trial,package


def test_reference_must_be_named_in_instruction(tmp_path):
    ws=tmp_path/'workspace'
    (ws/'spec').mkdir(parents=True)
    spec=ws/'spec/POLICY.md'
    spec.write_text('The last field is always quoted.')
    (tmp_path/'hidden').write_text(spec.read_text())
    (ws/'redirect').symlink_to(tmp_path/'hidden')
    instruction='Read the contract at /workspace/spec/POLICY.md before processing.'
    data=dict(tests=['quotes'],status='passed',decision='aligned',reason='Observed a quoted last value.',
              quote='last field is always quoted',source='spec/POLICY.md')
    def check(instruction=instruction,**overrides):
        row='CASE_REVIEW '+json.dumps(dict(data,**overrides))
        return trial.case_review(row,{'quotes':'passed'},instruction,ws)
    assert 'quotes' in check()
    with pytest.raises(ValueError):check(instruction='See other/spec/POLICY.md')
    with pytest.raises(ValueError):check(instruction='Look at redirect',source='redirect')
    with pytest.raises(ValueError):check(instruction='Look at ../hidden',source='../hidden')
    with pytest.raises(ValueError,match=r'quote must be verbatim.*spec/POLICY'):
        check(quote='claim missing from spec')
    with pytest.raises(ValueError):check(source='instruction.md')
    data.pop('source')
    row='CASE_REVIEW '+json.dumps(data)
    with pytest.raises(ValueError,match=r'line 3: quote.*instruction.md.*source'):
        trial.case_review('summary\n\n'+row,{'quotes':'passed'},instruction,ws)


def test_missing_review_reports_size_and_never_fills_data():
    observed={f'case{i}':'passed' for i in range(10)}
    with pytest.raises(ValueError,match=r'missing CASE_REVIEW 10/10: .*case0.*p19 check-review'):
        trial.case_review('summary',observed,'Read this carefully.')
    for ids in ((1,),[],['case0',None]):
        row='CASE_REVIEW '+json.dumps(dict(status='passed',tests=ids,quote='Read this carefully.'))
        with pytest.raises(ValueError,match='non-empty list'):
            trial.case_review(row,observed,'Read this carefully.')


def test_count_retries_once_and_include_stopped():
    rows=[dict(adapter='01-bugfix',stage='delivered',accepted=True,trial=str(i),replay='eval'+str(i),
               archive=f'{i:064x}',reward=0,attempts=4) for i in range(20)]
    for i in (0,1):rows[i].update(accepted=False,stage='stopped')
    before=p19_audit.tally(rows)['total']
    assert (before['accepted'],before['opened'],before['rate'])==(18,20,90)
    assert not before['above_ninety']
    rows[0].update(stage='delivered',accepted=True)
    assert p19_audit.tally(rows)['total']['above_ninety']
    rows[-1]['replay']=rows[2]['trial']
    assert p19_audit.tally(p19_audit.uniquely(rows))['total']['accepted']==17


def test_manifest_prevents_dropping_a_line(tmp_path):
    p=tmp_path/'cohort.json'
    row={'task':'p19-01-a__b','path':'local/lanes/01/lines/p19-01-a__b'}
    p.write_text(json.dumps([row]))
    old=package.sha(p)
    assert p19_audit.cohort(p,old)==[row]
    p.write_text(json.dumps([row,row]))
    with pytest.raises(ValueError):p19_audit.cohort(p,old)
    with pytest.raises(ValueError):p19_audit.cohort(p,package.sha(p))


@pytest.mark.parametrize('key',['go','rust','ruby','python'])
def test_non_public_resolver_binds_the_exact_pin(key,monkeypatch):
    import p19_receive
    expected=package.toolchains.settings(key)
    def cached(k):
        assert k==key
        return expected['config']
    monkeypatch.setattr(package,'cached',cached)
    assert p19_receive.resolve(key,True)==['--pull=false','--build-context',expected['pin']+'=docker-image://'+expected['alias']]
    def offlimits(k):raise AssertionError('public build cannot depend on the offline cache')
    monkeypatch.setattr(package,'cached',offlimits)
    assert p19_receive.resolve(key,False)==['--pull']


def test_parallel_inspections_keep_order_and_all_admission_errors(tmp_path):
    records=[dict(task='p19-01-a__'+k,path='local/lanes/01/lines/p19-01-a__'+k,repo='a__'+k,
                  adapter='01-bugfix',intake='f'*64) for k in ('z','a','b')]
    prior=p19_audit.check_all(tmp_path,records,True)
    result=p19_audit.check_all(tmp_path,records,True,2)
    assert prior==result and [r['task'] for r in result]==[r['task'] for r in records]
    assert all(r['stage']=='invalid' and not r['accepted'] for r in result)
    assert p19_audit.tally(result)['total']['opened']==3
    for invalid in [False,0,None,-1,9]:
        with pytest.raises(ValueError,match='workers'):
            p19_audit.check_all(tmp_path,records,True,invalid)
