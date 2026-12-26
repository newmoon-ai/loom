"""The parent evaluates actual business results, independently of a child's verdict."""
from pathlib import Path
from subprocess import CompletedProcess
import json
import runpy
import pytest


ROOT=Path(__file__).resolve().parents[1]/'tools/workspace'
observe=runpy.run_path(str(ROOT/'template/tests/checks.py'))['observed_json']
EXPECTED=[{'request':7,'balance':1,'kept':True}]


def run(out,code=0):
    return CompletedProcess(['consumer'],code,stdout=out,stderr=b'')


@pytest.mark.parametrize('out',[
    b'',b'PASS',b'PASS\n',b'{"passed":1}',b'1',b'null',b'[]',
    b'[{"request":7,"balance":true,"kept":true}]',
    b'[{"request":7,"balance":1,"kept":1}]',
    b'[{"request":8,"balance":1,"kept":true}]',
    b'[{"request":7,"balance":NaN,"kept":true}]',
    b'[{"request":7,"balance":1e999,"kept":true}]',
    b'[{"request":7,"balance":2,"balance":1,"kept":true}]',
    json.dumps(EXPECTED)+'\nPASS',json.dumps(EXPECTED*2),b'\xff'])
def test_report_without_the_actual_required_behavior(out):
    assert not observe(run(out),EXPECTED)


def test_parent_verifies_actual_values_and_required_process_completion():
    out=b' [ { "kept": true, "request": 7, "balance": 1 } ] \n'
    assert observe(run(out),EXPECTED)
    assert not observe(run(out,code=1),EXPECTED)
    assert observe(run(b'{"a":[null,false,1.5]}'),{'a':[None,False,1.5]})


def test_design_and_implementation_agree_on_scope_and_negative_controls():
    goal=json.loads((ROOT/'lanes.json').read_text())['05-spec-to-repo'][1]
    assert all(x in goal for x in ('独立目标','消费工程','必要离线依赖','比例计分'))
    assert '打印 PASS' in (ROOT/'design.md').read_text()
    assert '固定成功标记' in (ROOT/'implementation.md').read_text()
