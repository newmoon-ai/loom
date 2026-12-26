from pathlib import Path
import json
import sys
import tomllib

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace import provenance as origin, scaffold, package


def subject(tmp_path,*,tool='rust:1.75.0',variant='',category='01-bugfix'):
    rid='AnOwner__tool'
    line=tmp_path/'local/lanes'/category[:2]/'lines'/('p19-'+category[:2]+'-'+rid.lower()+variant)
    inp=line.parents[1]/'superset'/rid/'input.json'
    inp.parent.mkdir(parents=True)
    package.save(inp,dict(repo=rid,commit='a'*40,tool=tool,verified=True))
    info=dict(repo=rid,commit='a'*40,pipeline=category,variant=variant,dockerfile_sha256='0'*64,
              manifest_digest='sha256:'+package.sha(inp))
    (line/'in').mkdir(parents=True)
    package.save(line/'intake.json',info)
    pkg=line/'work/source/v1/pkg'
    pkg.parent.mkdir(parents=True)
    scaffold.init(pkg,line,info,'v1')
    (pkg/'instruction.md').write_text('# Reproduction\n\nA report fails after restoring an input.')
    return line,pkg,info


def edit(pkg,**changes):
    file=pkg/'task.toml'
    text=file.read_text()
    raw,section=text.split('[loom]\n')
    doc=tomllib.loads(section)
    for k,v in changes.items():
        if v is None:doc.pop(k,None)
        else:doc[k]=v
    file.write_text(raw+'[loom]\n'+''.join(k+' = '+json.dumps(v)+'\n' for k,v in doc.items()))


@pytest.mark.parametrize('tool,expected',[
    ('rust:1','rust'),('python:3','python'),('ruby:3','ruby'),('go:1.25,go:1.26','go'),
    ('rust:1,go:1',origin.PLACEHOLDER),('node:17',origin.PLACEHOLDER),
])
def test_prefer_verified_upstream_language(tmp_path,tool,expected):
    line,pkg,info=subject(tmp_path,tool=tool,variant='-q02')
    result=tomllib.loads((pkg/'task.toml').read_text())['loom']
    assert result['toolchain']==result['language']==result['upstream_language']==expected
    assert result['instance_id']=='anowner__tool-p19-01-q02'
    assert result['upstream_commit']==info['commit']
    if expected==origin.PLACEHOLDER:
        with pytest.raises(ValueError):origin.check(pkg,line,info)
    else:
        assert origin.check(pkg,line,info)['provenance']=='upstream'


@pytest.mark.parametrize('lang',['c','cpp'])
def test_compiler_and_primary_language_are_not_synonyms(tmp_path,lang):
    line,pkg,info=subject(tmp_path,tool='cc:12,cmake:3')
    with pytest.raises(ValueError):origin.check(pkg,line,info)
    edit(pkg,language=lang,upstream_language=lang,provenance='subset')
    assert origin.check(pkg,line,info)['toolchain']=='go'


@pytest.mark.parametrize('value',[None,' ','P19_REPLACE_ME'])
@pytest.mark.parametrize('key',sorted(origin.REQUIRED))
def test_no_missing_or_empty_provenance_fields(tmp_path,key,value):
    line,pkg,info=subject(tmp_path)
    edit(pkg,**{key:value})
    with pytest.raises(ValueError):origin.check(pkg,line,info)


@pytest.mark.parametrize('bad',[
    dict(upstream_commit='b'*40),dict(commit='c'*40),dict(repo='other/tool'),dict(category='03-terminal'),
    dict(language='python'),dict(provenance='upstream',upstream_language='python'),dict(language='Go'),
    dict(toolchain='python'),dict(provenance='rewrite'),dict(language_basis='inferred'),
    dict(instance_id='anowner__tool-p19-02'),dict(workspace_name='../hi'),
])
def test_contract_rejects_mismatches(tmp_path,bad):
    line,pkg,info=subject(tmp_path)
    edit(pkg,**bad)
    with pytest.raises(ValueError):origin.check(pkg,line,info)


def test_port_needs_a_real_disclosure_and_separate_instance_id(tmp_path):
    line,pkg,info=subject(tmp_path,variant='-q02',category='03-terminal')
    edit(pkg,provenance='reimplementation',language='python',toolchain='go',language_basis='reference')
    with pytest.raises(ValueError,match='workspace_name'):origin.check(pkg,line,info)
    edit(pkg,workspace_name='buildplan')
    with pytest.raises(ValueError,match='instance_id'):origin.check(pkg,line,info)
    edit(pkg,instance_id='loom-python__buildplan-p19-03-q02')
    for text in ['Python reimplementation.','Python Rust','The Rust subsystem.\n\nPython port of Rust.']:
        (pkg/'instruction.md').write_text('# Intro\n\n'+text)
        with pytest.raises(ValueError,match='opening paragraph'):origin.check(pkg,line,info)
    (pkg/'instruction.md').write_text('# Build report\n\nThis Python 3 port uses Rust sources as reference.')
    out=origin.check(pkg,line,info)
    assert out==origin.fields(pkg)
    assert out['language']=='python' and out['upstream_language']=='rust' and out['repo']=='AnOwner/tool'


def test_review_authenticates_the_human_language_choice(tmp_path):
    line,pkg,info=subject(tmp_path)
    values=origin.fields(pkg)
    values.pop('repo')
    reg=tmp_path/'acceptance/origin'/(line.name+'.json')
    reg.parent.mkdir(parents=True)
    data=dict(task=line.name,reviewer='Independent review',evidence='src/lib.rs',fields=values,intake=package.sha(line/'intake.json'))
    package.save(reg,data)
    with pytest.raises(ValueError):origin.check(pkg,line,info,authority=tmp_path)
    note=line/'in/origin-review.json'
    package.save(note,data)
    assert origin.check(pkg,line,info,authority=tmp_path)['language']=='rust'
    edit(pkg,provenance='subset')
    with pytest.raises(ValueError,match='differs'):origin.check(pkg,line,info,authority=tmp_path)
    note.write_text('{}')
    with pytest.raises(ValueError,match='source changed'):origin.check(pkg,line,info,authority=tmp_path)


def test_old_archive_has_an_explicit_read_only_compatibility_path(tmp_path):
    line,pkg,info=subject(tmp_path)
    edit(pkg,**{k:None for k in origin.MARKERS})
    assert origin.check(pkg,line,info,required=False) is None
    with pytest.raises(ValueError):origin.check(pkg,line,info)
    edit(pkg,upstream_commit='a'*40)
    with pytest.raises(ValueError):origin.check(pkg,line,info,required=False)


def test_index_rejects_collisions_and_separates_starter(tmp_path):
    line,pkg,info=subject(tmp_path)
    item=dict(task=line.name,accepted=True,origin=origin.fields(pkg),adapter=info['pipeline'],version='v3',
              archive='d'*64,git={'commit':'e'*40})
    a,=origin.index([dict(accepted=False),item])
    assert a['task_id']==line.name and a['instance_id']=='anowner__tool-p19-01'
    assert a['upstream_commit']=='a'*40 and a['starter_commit']=='e'*40
    with pytest.raises(ValueError):origin.index([item,dict(item,task='something-else')])
    with pytest.raises(ValueError):origin.index([dict(item,origin=None)])


@pytest.mark.parametrize('string,lang,expected',[
    ('C++ implementation','cpp',True),('C++ implementation','c',False),
    ('Cargo build','go',False),('Go language','go',True),('Python 3','python',True),
])
def test_language_tokens_do_not_match_substrings(string,lang,expected):
    assert origin.mentions(string,lang)==expected


def test_origin_sample_stays_bound_across_revisions(tmp_path):
    line,pkg,info=subject(tmp_path)
    assert not origin.review_copy(line,tmp_path)
    values=origin.fields(pkg)
    values.pop('repo')
    reg=tmp_path/'acceptance/origin'/(line.name+'.json')
    reg.parent.mkdir(parents=True)
    data=dict(task=line.name,reviewer='Independent review',evidence='src/lib.rs',fields=values,
              version='v1',reference='a'*64,intake=package.sha(line/'intake.json'))
    note=line/'in/origin-review.json'
    package.save(note,data)
    with pytest.raises(ValueError,match='source changed'):origin.review_copy(line,tmp_path)
    package.save(reg,data)
    assert origin.review_copy(line,tmp_path)
    assert origin.check(pkg,line,info,authority=tmp_path)['language']=='rust'
    before=reg.read_bytes()
    for change in (dict(version='v2'),dict(reference='b'*64)):
        note.unlink()
        package.save(note,dict(data,**change))
        with pytest.raises(ValueError,match='source changed'):origin.review_copy(line,tmp_path)
        with pytest.raises(ValueError,match='source changed'):origin.check(pkg,line,info,authority=tmp_path)
    note.unlink()
    note.symlink_to(reg)
    with pytest.raises(ValueError,match='source changed'):origin.review_copy(line,tmp_path)
    note.unlink()
    note.hardlink_to(reg)
    with pytest.raises(ValueError,match='source changed'):origin.review_copy(line,tmp_path)
    assert reg.read_bytes()==before
