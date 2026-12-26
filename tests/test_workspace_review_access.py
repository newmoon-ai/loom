from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace.review_access import labeled_result_paths,staged_sources,rust_doc_sources
from workspace.review_hints import staged_test_inputs


@pytest.mark.parametrize('mode,hit',[('0o700',False),('0o400',False),('0o755',True),
        ('0o644',True),('0o755 if executable else 0o644',True)])
def test_fixture_chmod_and_run(mode,hit):
    blob='copytree(FIXTURES, dst)\nos.chmod(dst,'+mode+')\nrun([src])\n'
    assert staged_test_inputs(blob)==([1] if hit else [])
    assert staged_test_inputs(blob.replace('run(','log('))==[]
    assert staged_test_inputs(blob.replace('FIXTURES','project'))==[]


def test_private_source_and_visible_parent():
    s="""os.chown(root, owner, group)
with open(path,'w') as stream:
    stream.write(CONSUMER_SOURCE)
run(argv)
"""
    assert staged_sources(s)==[3]
    assert staged_sources(s.replace('run(','log('))==[]
    assert staged_sources(s.replace('CONSUMER_SOURCE','metadata'))==[]
    assert staged_sources(s.replace('stream.write','debug.write'))==[]
    assert staged_sources(s.replace('os.chown(root, owner, group)','os.chmod(root, 0o700)'))==[]
    assert staged_sources("target.write_text(probe_source)\ntarget.chmod(0o644)\nrun(args)")==[1]


def test_label_through_output_builder():
    code="""def render(name):
    return os.path.join(base, name.replace('.', '_') + '.json')
res=render(case_name)
args += ['--out', res]
run(args)
"""
    assert labeled_result_paths(code)==[2]
    assert labeled_result_paths(code.replace('case_name','nonce'))==[]
    assert labeled_result_paths(code.replace('--out','--mode'))==[]
    assert labeled_result_paths(code.replace('run(args)','log(args)'))==[]
    assert labeled_result_paths(code.replace('name.replace','scrub(name).replace'))==[]
    assert labeled_result_paths(code.replace('name.replace','index[name].replace'))==[]
    assert labeled_result_paths(code.replace("os.path.join(base, name.replace('.', '_') + '.json')","base / name"))==[2]


def test_documentation_pattern_is_not_ordinary_source():
    source='include_str!'
    assert rust_doc_sources('DOCTEST=True\npattern=re.compile("'+source+'")')==[2]
    assert rust_doc_sources('print("'+source+'")\n# doctest')==[]
    assert rust_doc_sources('pattern=re.compile("'+source+'")')==[]
    assert rust_doc_sources('pattern=re.compile(test)\n# doctest '+source)==[]


@pytest.mark.parametrize('f',[labeled_result_paths,staged_sources,staged_test_inputs,rust_doc_sources])
def test_bad_checker_is_not_a_positive(f):
    assert f('copytree(write( --out include_str! doctest ')==[]

@pytest.mark.parametrize('helper',['_hidden_source','private_test_template','_hidden_consumer_code'])
def test_local_source_helper_staging(tmp_path,helper):
    from workspace.review_hints import hints
    code=f"""def install():
    content = {helper}(value)
    try:
        path.write_text(content)
        os.chown(path, user, group)
    finally:
        close()
run(['go','test'])
"""
    assert staged_sources(code)==[4]
    assert staged_sources(code.replace('content =','content: str ='))==[4]
    assert staged_sources(code.replace('content)',helper+'(value))'))==[4]
    assert staged_sources(code.replace('content)','metadata)'))==[]
    assert staged_sources(code.replace(helper,'public_source'))==[]
    assert staged_sources(code.replace('    try:',"    content = public_input\n    try:"))==[]
    assert staged_sources(code.replace('    try:',"def other():\n    try:"))==[]
    assert staged_sources(code.replace('run([','log(['))==[]
    assert staged_sources(code.replace('os.chown(path, user, group)','path.chmod(0o600)'))==[]
    (tmp_path/'tests').mkdir()
    (tmp_path/'tests'/'checks.py').write_text(code)
    (tmp_path/'instruction.md').write_text('Read the configuration.\n')
    messages=hints(tmp_path)
    assert any('第 4 行' in msg and '消费程序源码' in msg for msg in messages)
    assert sum('编译和执行放在一起' in msg for msg in messages)==1


def test_source_alias_binary_stream_and_missing_assignment():
    src="""async def install():
    src: bytes = self.private_source()
    with target.open('wb') as out:
        out.write(src)
    os.chmod(target,0o644)
run(cmd)
"""
    assert staged_sources(src)==[4]
    assert staged_sources(src.replace(' = self.private_source()',''))==[]
    assert staged_sources(src.replace('out.write(src)','out.write(public_data)'))==[]
