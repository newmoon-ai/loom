"""Signed exclusions for generated top-level output, never a post-hoc cleanup."""
from pathlib import Path
import os
import subprocess as sp
import sys
import tarfile
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import package


def fixture(p,exclude):
    import json
    task={'loom':{'category':'10-env-build'},'artifacts':[dict(source='/workspace',exclude=exclude)]}
    (p/'environment/workspace').mkdir(parents=True)
    (p/'task.toml').write_text('artifacts = [{source="/workspace",exclude='+json.dumps(exclude)+'}]\n'
                               '[loom]\ncategory = "10-env-build"\n')
    return task


@pytest.mark.parametrize('excluded',[['.git'],['.git','./bundle'],['.git','./build'],['.git','./build','./bundle']])
def test_exact_generated_output_only(tmp_path,excluded):
    starter=tmp_path/'environment/workspace'
    cfg=fixture(tmp_path,excluded)
    answer=tmp_path/'answer'
    answer.mkdir()
    assert package.source_outputs(cfg,starter)==tuple(excluded[1:])
    package.check_source_outputs(tmp_path,answer,cfg['artifacts'])
    if len(excluded)>1:
        with pytest.raises(ValueError,match='differ'):
            package.check_source_outputs(tmp_path,answer,[dict(source='/workspace',exclude=['.git'])])
        with pytest.raises(ValueError,match='differ'):
            package.check_source_outputs(tmp_path,answer,cfg['artifacts']*2)
        (answer/excluded[1]).symlink_to('absent')
        with pytest.raises(ValueError,match='excluded path'):
            package.check_source_outputs(tmp_path,answer,cfg['artifacts'])
        assert (answer/excluded[1]).is_symlink()


@pytest.mark.parametrize('name',['build','bundle'])
@pytest.mark.parametrize('kind',['directory','file','broken'])
def test_output_must_be_absent_at_start(tmp_path,name,kind):
    cfg=fixture(tmp_path,['.git','./build','./bundle'])
    start=tmp_path/'environment/workspace'
    target=start/name
    if kind=='directory':target.mkdir()
    if kind=='file':target.write_text('starter')
    if kind=='broken':target.symlink_to('missing')
    with pytest.raises(ValueError,match='starter'):
        package.source_outputs(cfg,start)


@pytest.mark.parametrize('exclude',[[],['./build'],['.git','build'],['.git','./build*'],['.git','../bundle'],
                                     ['.git','./lib'],['.git','./build','./build'],['.git','./src/build']])
def test_no_arbitrary_exclusions(tmp_path,exclude):
    cfg=fixture(tmp_path,exclude)
    with pytest.raises(ValueError,match='collect just'):
        package.source_outputs(cfg,tmp_path/'environment/workspace')


@pytest.mark.parametrize('field',['source','service'])
def test_other_mount_or_service_not_allowed(tmp_path,field):
    cfg=fixture(tmp_path,['.git','./build'])
    cfg['artifacts'][0][field]='other'
    with pytest.raises(ValueError):
        package.source_outputs(cfg,tmp_path/'environment/workspace')


def test_no_scratch_exclusions_on_other_lanes(tmp_path):
    cfg=fixture(tmp_path,['.git','./bundle'])
    cfg['loom']['category']='07-migration'
    with pytest.raises(ValueError,match='build task'):
        package.source_outputs(cfg,tmp_path/'environment/workspace')


def test_archive_keeps_nested_sources_and_does_not_follow_links(tmp_path):
    cfg=fixture(tmp_path,['.git','./build','./bundle'])
    src=tmp_path/'answer'
    for name in ('build','bundle','src/build','src/bundle','src/builder'):
        d=src/name
        d.mkdir(parents=True)
        (d/'source.c').write_text(name)
    (src/'bundle/lib.so').symlink_to('source.c')
    dest=tmp_path/'data.tar'
    sp.run(['tar','cf',str(dest),*['--exclude='+x for x in cfg['artifacts'][0]['exclude']],
            '-C',str(src),'.'],check=True)
    with tarfile.open(dest) as t:
        assert {m.name for m in t if not m.isdir()}=={'./src/build/source.c','./src/bundle/source.c',
                                                      './src/builder/source.c'}
    assert os.readlink(src/'bundle/lib.so')=='source.c'


@pytest.mark.parametrize('excluded',[['.git','./build'],['.git','./bundle'],['.git','./build','./bundle']])
def test_review_compares_live_and_collected_trees_only_for_scratch(tmp_path,excluded):
    from workspace import review_hints
    fixture(tmp_path,excluded)
    (tmp_path/'tests').mkdir()
    (tmp_path/'tests/checks.py').write_text('pass\n')
    (tmp_path/'instruction.md').write_text('Build this project offline.')
    before={f:f.read_bytes() for f in tmp_path.rglob('*') if f.is_file()}
    note,=review_hints.scratch_output_hints(tmp_path)
    assert '收卷时才排除' in note and '工作区' in note
    assert '逐项' in note and '预置' in note and 'compare-examples' in note
    assert '不能' in note and '源码' in note
    for name in ('./build','./bundle'):
        assert (name in note)==(name in excluded)
    assert review_hints.hints(tmp_path).count(note)==1
    assert before=={f:f.read_bytes() for f in tmp_path.rglob('*') if f.is_file()}


@pytest.mark.parametrize('case',['absent','empty','plain','wrong','other','starter','symbol','loop','large','malformed'])
def test_ignore_unconfirmed_scratch_without_following_or_echoing(tmp_path,case):
    from workspace import review_hints
    pkg=tmp_path/'pkg'
    path=pkg/'task.toml'
    fixture(pkg,{'plain':['.git'],'wrong':['.git','./x-secret-path']}.get(case,['.git','./build']))
    if case=='absent':path.unlink()
    if case=='empty':path.write_text('')
    if case=='other':path.write_text(path.read_text().replace('10-env-build','02-feature'))
    if case=='starter':(pkg/'environment/workspace/build').touch()
    if case=='symbol':
        dest=tmp_path/'outer'
        path.rename(dest)
        path.symlink_to(dest)
    if case=='loop':
        path.unlink()
        path.symlink_to(path)
    if case=='large':path.write_text(path.read_text()+'#'+'x'*132000)
    if case=='malformed':path.write_text('loom = "raw"')
    assert review_hints.scratch_output_hints(pkg)==[]
