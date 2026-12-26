"""Prevent JSON booleans silently standing in for counts in either trial."""
import copy
from pathlib import Path
import runpy
import sys
import pytest

TOOLS=Path(__file__).resolve().parents[1]/'tools'
sys.path.insert(0,str(TOOLS))
from workspace import runner


def pair():
    solve=dict(trial='solver',task_name='t',archive_sha256='a',task_checksum='id',
               workspace_sha256='tree',submission_sha256='answer',harbor_version='0.23.0',
               reward=0.0,verifier_result={'rewards':{'reward':0}},valid=True,
               test_results=[dict(name='test',status='failed')],tests=1,failed=1,passed=0)
    replay=copy.deepcopy(solve)
    solve.update(tool_calls=1,output_records=1)
    replay.update(trial='regrade',source_trial='solver')
    return solve,replay


@pytest.mark.parametrize('which',[0,1])
@pytest.mark.parametrize('name,value',[('tests',True),('failed',True),('passed',False),
      ('passed',0.0),('tests',1.0),('valid',1),('reward',False),('nested',False),
      ('reward',float('nan')),('failed',0),('tests',0),('test_results',[])])
def test_bad_type_or_count(which,name,value):
    both=pair()
    runner.compare(*both)
    if name=='nested':both[which]['verifier_result']['rewards']['reward']=value
    else:both[which][name]=value
    with pytest.raises(ValueError):runner.compare(*both)


@pytest.mark.parametrize('counter',['output_records','tool_calls'])
def test_boolean_session_count(counter):
    both=pair()
    both[0][counter]=True
    with pytest.raises(ValueError):runner.compare(*both)


def test_matching_bad_shape_on_both_arms_is_still_invalid():
    both=pair()
    for data in both:data['test_results'][0]['name']=1
    with pytest.raises(ValueError):runner.compare(*both)


def test_example_checks_exact_nested_fields_and_order():
    eq=runpy.run_path(str(TOOLS/'workspace/template/tests/checks.py'))['same_typed_json']
    expected={'frames':[{'index':0,'flag':True},{'index':1,'flag':False}],'error':None}
    assert eq(dict(reversed(list(expected.items()))),expected)
    for index,key,value in [(0,'index',False),(1,'index',True),(0,'flag',1),
                            (1,'flag',0),(0,'index','0'),(0,'index',0.0)]:
        got=copy.deepcopy(expected)
        got['frames'][index][key]=value
        assert not eq(got,expected)
    assert not eq({'frames':expected['frames']},expected)
    assert not eq(dict(expected,frames=[]),expected)
    assert not eq(dict(expected,frames=expected['frames'][::-1]),expected)
