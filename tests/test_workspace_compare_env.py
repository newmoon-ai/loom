"""A draft comparison cannot create a sealed version, shortcut a trial, or approve it."""
from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_author
from workspace import package,toolchains


@pytest.fixture()
def pair(tmp_path,monkeypatch):
    info=dict(dockerfile_sha256='1'*64)
    line=tmp_path/'task'
    first,store=p19_author.paths(line,'v1')
    draft,_=p19_author.paths(line,'v2')
    for pkg in (first,draft):
        tree=pkg/'environment/workspace'
        tree.mkdir(parents=True)
        (pkg/'task.toml').write_text('[loom]\ntoolchain = "go"\n')
        (tree/'main').write_text('program\n')
        (tree/'main').chmod(0o644)
    (first/'environment/Dockerfile').write_text(package.recipe(first/'environment/workspace',info['dockerfile_sha256']))
    git=package.git_proof(first/'environment/workspace')
    def prior(pkg,dest,identity,task):
        assert (pkg,dest,identity,task)==(first,store,info,'task')
        return dict(archive_sha256='a'*64,git=git,image='sha256:'+'1'*64)
    monkeypatch.setattr(package,'verify',prior)
    monkeypatch.setattr(package,'check_image',lambda _:git)
    return line,info,first,draft


def test_preliminary_comparison_does_not_change_any_draft(pair,monkeypatch):
    line,info,first,draft=pair
    (draft/'tests').mkdir()
    (draft/'tests/test.sh').write_text('latest draft tests')
    result=p19_author.compare_environment(line,info,'v2','v1')
    assert result['draft_only'] and result['same_environment'] and result['image'].startswith('sha256:')
    assert not (draft/'environment/Dockerfile').exists() and not (line/'p19-source').exists()
    (draft/'environment/Dockerfile').write_bytes((first/'environment/Dockerfile').read_bytes())
    assert p19_author.compare_environment(line,info,'v2','v1')['same_environment']
    monkeypatch.setattr(package,'check_image',lambda _:{})
    with pytest.raises(ValueError,match='image unavailable'):
        p19_author.compare_environment(line,info,'v2','v1')
    for v in ['v2',None,'../draft']:
        with pytest.raises(ValueError):p19_author.compare_environment(line,info,'v2',v)


@pytest.mark.parametrize('kind',['mode','contents','delete','extra','recipe','toolchain','symlink'])
def test_change_does_not_offer_prior_image(pair,kind,monkeypatch):
    line,info,_,draft=pair
    main=draft/'environment/workspace/main'
    if kind=='mode':main.chmod(0o755)
    elif kind=='contents':main.write_text('other code')
    elif kind=='delete':main.unlink()
    elif kind=='extra':(main.parent/'extra').mkdir()
    elif kind=='recipe':(draft/'environment/Dockerfile').write_text('unrelated')
    elif kind=='toolchain':(draft/'task.toml').write_text('[loom]\ntoolchain = "python"\n')
    else:(main.parent/'link').symlink_to(main)
    monkeypatch.setattr(package,'check_image',lambda _:pytest.fail('must not launch an image here'))
    if kind=='symlink':
        with pytest.raises(ValueError):p19_author.compare_environment(line,info,'v2','v1')
    else:
        info=p19_author.compare_environment(line,info,'v2','v1')
        assert not info['same_environment'] and 'image' not in info
