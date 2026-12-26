from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace.review_hints import nullable_fields,hints


def test_none_and_omission_in_the_cli_only():
    code="""def verify(obj):
    return obj.get("file") is None and obj.get("line") is None
"""
    assert nullable_fields(code,'{"file": null, "line": null}')==[2]
    assert nullable_fields(code,'Each file has a line.')==[]
    assert nullable_fields(code,'{"item": null}')==[]
    assert nullable_fields(code,'line '+('a '*100)+'null')==[]


def test_nullable_pair_and_copy():
    code="""def report(row,outcome):
    step = row.get("stage")
    actual = outcome.get("stage")
    if type(step) != type(actual) or step != actual: return False
    return True
"""
    assert nullable_fields(code,'stage is null for a completed run.')==[2,3]
    assert not nullable_fields(code.replace('outcome.get','row.get'),'stage is null')


@pytest.mark.parametrize('expr',[
    'row["stage"] is None',
    'row.get("stage", "missing") is None',
    'row.get("stage") == "success"',
    '"stage" in row and row.get("stage") is None',
    'row.get(spec) is None',
    'row.get(0) is None',
    'row.get("other") is None',
])
def test_distinct_or_unknown_access(expr):
    assert not nullable_fields('def f(row):\n    return '+expr,'stage is null')


def test_scope_and_assignment():
    code="""def verify(row):
    x = row.get('stage')
    x = row['step']
    return x is None
def check(row):
    x = row.get('stage')
    def inner():
        return x is None
    return inner()
"""
    assert not nullable_fields(code,'stage is null')


def test_public_contract_names_the_document(tmp_path):
    part=tmp_path/'environment/workspace/spec'
    part.mkdir(parents=True)
    (part/'RULES.md').write_text('For accepted jobs the stage is null.')
    tests=tmp_path/'tests'
    tests.mkdir()
    (tests/'checks.py').write_text("def check(row):\n    return row.get('stage') is None")
    f=tmp_path/'instruction.md'
    f.write_text('Inspect spec/RULES.md locally.')
    assert any('显式 null' in msg and '行 2' in msg for msg in hints(tmp_path))
    f.write_text('Inspect the jobs.')
    assert not any('通过 get' in msg for msg in hints(tmp_path))


def test_counted_sequence_hint_is_limited_to_public_format(tmp_path):
    part=tmp_path/'environment/workspace/docs'
    part.mkdir(parents=True)
    (tmp_path/'instruction.md').write_text('See docs/archive_format.md')
    (part/'archive_format.md').write_text('1. An unsigned **character count** n.\n2. n bytes with no terminator.')
    assert any('读回长度' in msg for msg in hints(tmp_path))
    (part/'archive_format.md').write_text('Count lines of text without modifying the data.')
    assert not any('读回长度' in msg for msg in hints(tmp_path))
