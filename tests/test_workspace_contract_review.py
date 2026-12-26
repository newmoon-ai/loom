from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace.review_hints import hints,tuple_fields,paired_inputs


def test_discarded_public_member_is_located_inside_quoted_driver():
    code='x=1\ndriver = r"""\nfor a,b,c,_ in invoke(data):\n    print(a,b,c)\n"""'
    assert tuple_fields(code,'Each event is one 4-tuple.')==[(3,4)]
    assert tuple_fields(code,'Each line gives an event.')==[]
    assert tuple_fields(code,'You may emit 3-tuples.')==[]
    assert tuple_fields('return = 42','4-tuples')==[]
    assert tuple_fields('a = "for # in 123"','4-tuples')==[]


def test_discarded_comprehension_and_fully_checked_iteration():
    assert tuple_fields('x=[a for _,a in out]','2 tuples')==[(1,1)]
    assert tuple_fields('for a,b in out:\n  use(a,b)','2-tuples')==[]


def test_duplicated_input_is_same_scope_only():
    code="""def evaluate():
    scenario_check("first","one.json")
    scenario_check("second","two.json")
    scenario_check("third","one.json")
def other():
    scenario_check("foreign","one.json")
"""
    assert paired_inputs(code)==[(2,4)]
    assert paired_inputs('while (')==[]


@pytest.mark.parametrize('line',[
    'scenario_check("two","one",ignore=True)',
    'scenario_check("two","one",expected)',
    'scenario_check("two",name)',
    'scenario_check("one","one")',
    'check("two","one")',
])
def test_unrelated_checks_do_not_produce_duplicate_warning(line):
    assert paired_inputs('scenario_check("one","one")\n'+line)==[]


def test_timing_and_error_precedence_are_advisory(tmp_path):
    (tmp_path/'instruction.md').write_text('Anchor may be any time.\nIf already started, return an error.')
    messages=hints(tmp_path)
    assert any('差值' in line for line in messages)
    assert any('重复调用' in line for line in messages)
    assert (tmp_path/'instruction.md').read_text().endswith('an error.')


def test_checks_and_public_attachment_must_be_related(tmp_path):
    (tmp_path/'tests').mkdir()
    check=tmp_path/'tests/checks.py'
    check.write_text('for a,_,c in events:\n    emit(a,c)\ncheck_fixture("A","X")\ncheck_fixture("B","X")')
    ws=tmp_path/'environment/workspace'
    ws.mkdir(parents=True)
    (ws/'CONTRACT.md').write_text('Every 3-tuple must include a count.')
    instruction=tmp_path/'instruction.md'
    instruction.write_text('See the public materials.')
    assert not any('解包时' in t for t in hints(tmp_path))
    instruction.write_text('See CONTRACT.md.')
    assert any('第 2 项' in t for t in hints(tmp_path))
    assert any('3 和 4' in t for t in hints(tmp_path))
    (ws/'CONTRACT.md').unlink()
    (ws/'CONTRACT.md').symlink_to(tmp_path/'other.md')
    (tmp_path/'other.md').write_text('Every 3-tuple must include a count.')
    assert not any('解包时' in t for t in hints(tmp_path))

@pytest.mark.parametrize('spec',[
    'Enum reserved ranges are **closed** [start,end].',
    'Out-of-range timestamps return an error.',
    'Other envelope fields (including any application fields) are ignored.',
])
def test_extreme_value_checks_describe_visible_contract(tmp_path,spec):
    (tmp_path/'instruction.md').write_text(spec)
    assert any('刚刚越界' in t for t in hints(tmp_path))


def test_unrelated_language_in_generic_document(tmp_path):
    (tmp_path/'instruction.md').write_text('The database is closed. Remove ignored files. Include all timestamps.')
    assert not any('刚刚越界' in t for t in hints(tmp_path))
