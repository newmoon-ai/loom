from pathlib import Path
import json
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace.review_hints import gem_index_hints,cargo_consumer_hints,hints
from workspace.prompt import local_build_focus


@pytest.fixture
def tree(tmp_path):
    root=tmp_path/'environment/workspace'
    root.mkdir(parents=True)
    (tmp_path/'task.toml').write_text('[loom]\nlanguage="ruby"\n')
    return root


@pytest.mark.parametrize('text',[
    'IO.popen(%w[git ls-files -z --] + excludes)',
    'files = %x{git ls-files -z}',
    'Open3.capture2("git", "ls-files", "-z")',
    "system('git','ls-files')"])
def test_git_enumeration_is_a_private_advisory(tmp_path,tree,text):
    target=tree/'secret-name.gemspec'
    text='module Unknown\n  '+text+' # private-fixture\n'
    target.write_text(text)
    result=gem_index_hints(tmp_path)
    assert len(result)==1 and '第 2 行' in result[0] and '.git' in result[0]
    assert 'secret-name' not in result[0] and 'private-fixture' not in result[0]
    assert result[0] in hints(tmp_path) and target.read_text()==text


@pytest.mark.parametrize('kind',['other','binary','comment','non-ruby','no-file',
                                 'symlink','oversize','odd-meta','no-index'])
def test_ignore_unrelated_or_unreadable_sources(tmp_path,tree,kind):
    text='files = %x{git ls-files}'
    p=tree/'item.gemspec'
    if kind=='other':p=tree/'file.rb'
    if kind=='binary':p.write_bytes(b'\xffgit ls-files')
    if kind=='comment':text='  # '+text
    if kind=='no-index':text='git status'
    if kind=='no-file':p=tree/'embedded/item.gemspec';p.parent.mkdir()
    if kind=='symlink':
        (tree/'else').write_text(text)
        p.symlink_to(tree/'else')
    if kind=='oversize':text=text+' '*262144
    if kind=='non-ruby':(tmp_path/'task.toml').write_text('[loom]\nlanguage="go"')
    if kind=='odd-meta':(tmp_path/'task.toml').write_text('loom = "ruby"')
    if not p.exists():p.write_text(text)
    assert not gem_index_hints(tmp_path)


@pytest.mark.parametrize('stage,language,lane,expected',[
    ('i1','ruby','08',True),('i4','ruby','09',True),('d1','ruby','08',False),
    ('i1','rust','05',True),('i2','rust','03',False),('i1','go','05',False)])
def test_roles_only_get_relevant_reminders(tmp_path,stage,language,lane,expected):
    line=tmp_path/('p19-'+lane+'-example')
    (line/'in').mkdir(parents=True)
    p=line/'in/dataset-review.json'
    assert not local_build_focus(line,stage)
    p.write_text(json.dumps(dict(task=line.name,upstream_language=language)))
    assert bool(local_build_focus(line,stage)) is expected
    p.write_text(json.dumps(dict(task='different',upstream_language=language)))
    assert not local_build_focus(line,stage)


def test_cargo_package_name_is_distinct_from_manual_linkage(tmp_path,tree):
    (tmp_path/'task.toml').write_text('[loom]\nlanguage="rust"')
    code="args=['rustc','--extern','api=libapi.rlib','-C','panic=abort']"
    def focus(text):
        return [s for s in cargo_consumer_hints(tmp_path,text) if '包身份' in s]
    assert not focus(code)
    (tree/'Cargo.toml').write_text('[package]\nname="api-lib"')
    assert len(focus(code))==1 and not focus(code.replace('--extern','--version'))
    (tmp_path/'task.toml').write_text('[loom]\nlanguage="go"')
    assert not focus(code)

@pytest.mark.parametrize('role',['author','reviewer'])
@pytest.mark.parametrize('language,runtime',[
    ('java','JDK'),('php','PHP CLI'),('javascript','Node.js'),('csharp','.NET SDK')])
def test_candidate_sees_reviewed_runtime_before_implementation(tmp_path,role,language,runtime):
    from workspace import prompt,toolchains
    path=tmp_path/'in/dataset-review.json'
    path.parent.mkdir()
    path.write_text(json.dumps(dict(task=tmp_path.name,upstream_language=language)))
    assert 'runtime' in toolchains.settings(language)
    hint=prompt.candidate_focus(tmp_path,'d1',role)
    assert 'toolchain="'+language+'"' in hint and runtime in hint
    assert not prompt.candidate_focus(tmp_path,'i1',role)
    assert not local_build_focus(tmp_path,'d1')
    for invalid in [dict(task='another',upstream_language=language),
                    dict(task=tmp_path.name,upstream_language=[language]),
                    dict(task=tmp_path.name,upstream_language='invented')]:
        path.write_text(json.dumps(invalid))
        assert not prompt.candidate_focus(tmp_path,'d2',role)


@pytest.mark.parametrize('role',['author','reviewer'])
@pytest.mark.parametrize('lane',sorted(json.loads(
    (Path(__file__).resolve().parents[1]/'tools/workspace/lanes.json').read_text())))
def test_candidate_has_the_full_offline_choices_in_each_lane(tmp_path,lane,role):
    from workspace import prompt,profile,toolchains
    line=tmp_path/('p19-'+lane[:2]+'-org__example')
    (line/'in').mkdir(parents=True)
    (line/'intake.json').write_text(json.dumps(dict(
        pipeline=lane,repo='org__example',commit='a'*40,config_digest='sha256:'+'1'*64)))
    (line/'in/dataset-review.json').write_text(json.dumps(dict(
        task=line.name,upstream_language='java')))
    src=line/'in'/('review-d1.txt' if role=='reviewer' else 'd1.txt')
    actual=prompt.compose(line,role,src,1)
    assert actual.count('toolchain="java" 提供 JDK')==1
    adapter=profile.render(prompt.HERE.parents[1]/'adapters'/lane)
    for text in [actual,adapter['prompts/candidate/'+role.upper()+'.md']]:
        assert '四选一' not in text and '基座必须可重建' in text
        assert '语言偏好本身不作退修条件' in text
        assert '真实调用链' in text and '简短的用户请求' in text
        for key in toolchains.SOURCES:
            assert key in text
            assert toolchains.header(key)[0].split(',',1)[0] in text
    assert not (line/'work').exists()
