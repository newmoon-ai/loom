from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace.review_exposure import describe,locations


def test_private_manifest_labels_are_joined_to_expected_outcomes():
    src="""write_manifest(path, [('a-decode', p), ('b-close', q), ('pass', s)])
run([cli, path])
expected={'a-decode':('failed','decode'), 'b-close':('failed','close')}
"""
    assert locations(src)=={'manifest':[1]}
    msg,=describe(src)
    assert '仅供复核' in msg and '第 1 行' in msg and 'decode' not in msg and 'close' not in msg
    assert describe(src.replace('a-decode','unrelated'))==[]
    assert describe(src.replace('write_manifest','emit_debug'))==[]
    assert describe(src.replace('run([cli, path])',''))==[]


@pytest.mark.parametrize('uid', ['0','-1','None',"'root'"])
def test_group_only_or_root_ownership_is_not_a_handoff(uid):
    src="copytree(src, probe)\nos.chown(probe, "+uid+", gid)\nrun([exe])\n"
    assert not locations(src)


def test_handoff_and_request_are_independent():
    src="""copytree(src, dst)
os.chown(dst / 'client_test.go', uid, gid)
run([exe, case_label])
"""
    assert locations(src)=={'argument':[3],'client':[2],'ownership':[2]}
    messages=describe(src)
    assert len(messages)==2 and all('仅供复核' in q for q in messages)
    assert locations(src.replace('run([exe, case_label])','log(case_label)'))=={}
    assert locations(src.replace('client_test.go','compiler-cache'))=={'argument':[3]}


@pytest.mark.parametrize('line,feature',[
    ("p=root / item_label", 'path'),
    ("p=join(root, case['id'])",None),
    ("p=root / case['case_id']",'path'),
    ("p=fixtures / 'invalid.tsv'\nq=fixtures / 'missing.txt'",None),
    ("p=tmp / 'invalid.tsv'\nq=tmp / 'missing.txt'",'path'),
    ("payload={'case_id':case_name,'flag':'failed'}\nbody=dumps(payload)",'request'),
    ("payload={'job':case_name,'flag':'failed'}\nbody=dumps(payload)",None),
])
def test_program_inputs(line,feature):
    hits=locations(line+'\nrun([exe])')
    assert set(hits)==({feature} if feature else set())


@pytest.mark.parametrize('code',['if broken:', '('*500, 'bad\0input', '#'*1048577, 'pass\n'*51000])
def test_malformed_or_oversized_is_advisory_only(code):
    assert describe(code)==[]


def test_multiple_sites_only_show_a_bounded_sample():
    src='run([exe, test_name])\n'*70
    msg,=describe(src)
    assert '1, 2, 3, 4, 5, 6 行' in msg and '70' not in msg


def test_exposure_hints_do_not_edit_public_material(tmp_path):
    from workspace.review_hints import hints
    (tmp_path/'tests').mkdir()
    file=tmp_path/'tests/checks.py'
    source="subprocess.run([cli, case_label])\n"
    file.write_text(source)
    (tmp_path/'instruction.md').write_text('Repair the reader.')
    msgs=hints(tmp_path)
    assert any('运行时能看到' in m and '第 1 行' in m for m in msgs)
    assert file.read_text()==source
    assert (tmp_path/'instruction.md').read_text()=='Repair the reader.'


@pytest.mark.parametrize('role,stage',[('author','i1'),('reviewer','audit-i1')])
def test_foreground_tools_have_separate_guidance(tmp_path,role,stage):
    from workspace import package,prompt
    line=tmp_path/'p19-01-local__demo'
    (line/'in').mkdir(parents=True)
    package.save(line/'intake.json',dict(pipeline='01-bugfix',repo='local__demo',commit='a'*40,config_digest='q'))
    msg=prompt.compose(line,role,line/'in'/(stage+'.txt'),2)
    assert '省略工具的 timeout 参数' in msg and 'check-workspace' in msg
    assert 'p19 capacity' in msg and '以当前 available 为准' in msg
    assert '没有输入时去掉 -i' in msg and '短探针仍单独限时' in msg
