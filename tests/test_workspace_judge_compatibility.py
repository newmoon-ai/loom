from pathlib import Path
import json
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace.review_hints import cargo_consumer_hints, python_runner_hints, python_runner_sites, hints
from workspace.prompt import local_build_focus


@pytest.mark.parametrize('check,ok',[
    ("target.get('kind') != ['lib']",True),
    ("'lib' in (target.get('kind') or [])",True),
    ("'lib' not in target['kind']",True),
    ("['lib'] == target['kind']",True),
    ("target['kind'] == 'lib'",True),
    ("set(target['kind']).intersection(['lib','rlib'])",False),
    ("target['kind'] == ['rlib']",False),
    ("target.get('kind') != ['bin']",False),
    ("target.get('name') == 'lib'",False),
    ("'lib' in data['name'] and 'kind' in data",False),
    ("'lib' in target['kind'] or 'rlib' in target['kind']",False),
    ("'lib' in target['kind'] or 'rlib' in alt['kind']",True),
    ("target['kind'] != ['lib'] and target['kind'] != ['rlib']",False),
    ("'lib' in target['kind'] and 'rlib' in target['kind']",True),
])
def test_library_shape(tmp_path,check,ok):
    meta=tmp_path/'task.toml'
    meta.write_text('[loom]\nlanguage="rust"\n')
    code="for target in cargo['targets']:\n    if "+check+": break"
    assert any('crate-type' in s for s in cargo_consumer_hints(tmp_path,code))==ok
    meta.write_text('[loom]\nlanguage="python"\n')
    assert not cargo_consumer_hints(tmp_path,code)


@pytest.mark.parametrize('cmd,hit',[
    ("['python3','-I','-c',driver]",True),
    ("(sys.executable,'-I','-m','tool')",True),
    ("['/usr/bin/python3.12','-IS','runner.py']",True),
    ("['python3','-I','-c','ignored','-B']",True),
    ("['python3','-I','-B',driver]",False),
    ("['python3','-IB','-c',driver]",False),
    ("[sys.executable,'-B','-I','-m','tool']",False),
    ("['python3','runner.py','-I']",False),
    ("['python','-m','runner','-I']",False),
    ("['cc','-I','header']",False),
    ("['python3','-Ifile']",False),
    ("['python3','-I','-W','ignore','-B']",False),
    ("['python3','-Xdev','-I','-c',src]",True),
    ("['fakepython','-I','prog']",False),
])
def test_flag_scope(tmp_path,cmd,hit):
    assert python_runner_sites(tmp_path/'checks.py','args='+cmd,'isolated')==([1] if hit else [])
    assert not python_runner_sites(tmp_path/'tool.go','args='+cmd,'isolated')


@pytest.mark.parametrize('body,found',[
    ('[str(test) for test,_ in result.failures]',True),
    ('set(str(x) for x,tb in out.errors)',True),
    ('[test.id() for test,_ in out.errors]',False),
    ('[str(tb) for test,tb in out.errors]',False),
    ('[str(test) for test,_ in out.details]',False),
    ('# [str(test) for test,_ in out.errors]',False),
])
def test_failure_attribution(tmp_path,body,found):
    assert bool(python_runner_sites(tmp_path/'runner.py',body,'display'))==found


def test_reviewer_only_reads_small_ordinary_sources(tmp_path):
    pkg=tmp_path/'pkg'
    tests=pkg/'tests'
    tests.mkdir(parents=True)
    s="[str(test) for test,_ in out.errors]\n"
    outside=tmp_path/'external.py'
    outside.write_text(s)
    (tests/'bad.py').write_text('if :')
    (tests/'other.py').symlink_to(outside)
    (tests/'huge.py').write_text(s+'#'*524288)
    (tests/'vendor').mkdir()
    (tests/'vendor/other.py').write_text(s)
    assert not python_runner_hints(pkg)
    (tests/'runner.py').write_text(s)
    (tests/'checks.py').write_text("args=['python','-I','-c',driver]\n")
    result=python_runner_hints(pkg)
    assert len(result)==2 and 'checks.py 行 1' in result[0] and 'runner.py 行 1' in result[1]
    assert all(m.startswith('仅供复核') for m in result)
    assert all(m in hints(pkg) for m in result)


def test_internal_prompt(tmp_path):
    line=tmp_path/'p19-09-demo'
    (line/'in').mkdir(parents=True)
    (line/'in/dataset-review.json').write_text(json.dumps(dict(task=line.name, upstream_language='python')))
    assert '-B' in local_build_focus(line,'i4')
    assert not local_build_focus(line,'d1')
