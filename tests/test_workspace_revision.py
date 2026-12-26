"""A change summary explains a diff. It never certifies a measurement."""
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import revision,package


def archive(line,version,seconds=1800,extra='',config_mode=0o644,exec_mode=0o755,variant='original',statement=None,docs=None):
    d=line/'p19-source'/version
    pkg=d/'build/unpacked/pkg'
    (pkg/'tests').mkdir(parents=True)
    (pkg/'solution').mkdir()
    (pkg/'tests/checks.py').write_text(variant)
    (pkg/'solution/solve.sh').write_text('reference')
    (pkg/'solution/solve.sh').chmod(exec_mode)
    (pkg/'task.toml').write_text(f'[agent]\ntimeout_sec = {seconds}\n'+extra)
    (pkg/'task.toml').chmod(config_mode)
    (d/'payload').mkdir()
    if statement is not None:(pkg/'instruction.md').write_text(statement)
    for name,value in (docs or {}).items():
        target=pkg/'environment/workspace'/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(value)
    inv=package.inventory(pkg)
    ident=package.pack(pkg,d/'payload/task.tar',inv)
    receipt=d/'build/build.json'
    package.save(receipt,dict(task_name='terminal-bench/'+line.name,archive_sha256=ident,
                             inventory_sha256=package.digest(inv)))
    package.save(d/'sealed.json',dict(archive=ident,receipt=package.sha(receipt),task=line.name))
    return dict(archive_sha256=ident)


def test_same_tests_timeout_change(tmp_path):
    line=tmp_path/'task'
    first=archive(line,'v4')
    final=archive(line,'v5',3600)
    before=package.inventory(line)
    delta=revision.compare(line,'v5','v4')
    assert delta['prior_archive']==first['archive_sha256'] and delta['archive']==final['archive_sha256']
    assert delta['agent_timeout_only'] and delta['agent_seconds']==[1800,3600]
    assert delta['differences']==1 and delta['sections']=={'task.toml':1}
    assert not delta['signable'] and not delta['reuse_trial']
    assert '仅改变 agent.timeout_sec' in revision.hint(line,'v5',final)
    assert '无法确认' in revision.hint(line,'v5',first)
    assert revision.hint(line,'v4',first)==''
    assert package.inventory(line)==before and not (line/'public-trials').exists()


@pytest.mark.parametrize('kwargs',[
    dict(extra='[verifier]\ntimeout_sec = 45\n'),dict(exec_mode=0o644),dict(variant='updated'),
    dict(config_mode=0o755),dict(seconds='true'),dict(seconds='nan'),dict(seconds=0),
    dict(extra='[environment]\ncpus = 1\n')])
def test_other_changes_require_a_new_assessment(tmp_path,kwargs):
    line=tmp_path/'task'
    archive(line,'v1')
    b=archive(line,'v2',**dict({'seconds':3600},**kwargs))
    assert not revision.compare(line,'v2','v1')['agent_timeout_only']
    assert '仅改变' not in revision.hint(line,'v2',b)


@pytest.mark.parametrize('file',['build/unpacked/pkg/tests/checks.py','payload/task.tar','build/build.json'])
def test_change_summary_fails_closed_but_hint_is_optional(tmp_path,file):
    line=tmp_path/'task'
    archive(line,'v1')
    current=archive(line,'v2',3600)
    (line/'p19-source/v1'/file).write_text('{}')
    with pytest.raises(ValueError):
        revision.compare(line,'v2','v1')
    assert '无法确认' in revision.hint(line,'v2',current)
    for version in ('../v1','v0','v2'):
        with pytest.raises(ValueError):
            revision.compare(line,'v2',version)

def test_referenced_documents_across_frozen_versions(tmp_path):
    line=tmp_path/'task'
    first='Use docs/rules.md and docs/retired.md. Do not edit the SDK.'
    second='Read /workspace/docs/rules.md and sdk/README.md and docs/example.md'
    docs={'docs/rules.md':'rule text','docs/retired.md':'old','sdk/README.md':'sample','src/README.md':'internal'}
    archive(line,'v1',statement=first,docs=docs)
    new={'docs/rules.md':'rule text','sdk/README.md':'revised','src/README.md':'internal','docs/example.md':'new'}
    binding=archive(line,'v2',statement=second,docs=new)
    prior=package.inventory(line)
    delta=revision.compare(line,'v2','v1')
    by_path={r['path']:r for r in delta['referenced_documents']}
    assert {k:v['content'] for k,v in by_path.items()}=={
        'docs/rules.md':'same','docs/retired.md':'removed','sdk/README.md':'changed','docs/example.md':'added'}
    assert not by_path['docs/retired.md']['current_reference']
    assert not by_path['docs/example.md']['prior_reference']
    hint=revision.hint(line,'v2',binding)
    assert 'docs/rules.md' in hint and '无关文档无需修改' in hint and 'sdk/README.md' not in hint
    assert 'rule text' not in hint and 'internal' not in hint and package.inventory(line)==prior
    assert not delta['signable'] and not delta['reuse_trial']


def test_document_hint_quiet_for_same_statement(tmp_path):
    line=tmp_path/'task'
    kwargs=dict(statement='See docs/notes.md',docs={'docs/notes.md':'original'})
    archive(line,'v1',**kwargs)
    binding=archive(line,'v2',variant='judge changed',**kwargs)
    assert 'docs/notes.md' not in revision.hint(line,'v2',binding)


def test_literal_document_names_only():
    from workspace.review_hints import named_documents
    s='Read /workspace/docs/name.md or sdk/README.md and docs/name.md or README.md'
    assert named_documents(s)==['docs/name.md','sdk/README.md','README.md']
    assert named_documents('Read ./docs/checks.md. See README.md.')==['docs/checks.md','README.md']
    for value in ('../docs/old.md','/private/docs/old.md','secret/../docs/old.md','https://outside.test/docs/old.md',
                  '/workspace/docs/old.md.txt','./docs/old.md.backup','docs/old.md/path','foo:README.md'):
        assert not named_documents(value)
