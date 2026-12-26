from pathlib import Path
from io import BytesIO
import sys
import hashlib
import tarfile
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import source_groups as groups


def material(data):
    return (hashlib.sha256(data).hexdigest(),bool(data.strip()),len(data))


def item(name,repo,original=None,**kw):
    d=dict(task=name,repo=repo,archive=material(name.encode())[0],public=original or {},
           answer={},reference={},support={})
    d.update(kw)
    return d


def test_changed_sources_connect_related_repositories_transitively():
    a,b,c=map(material,[b'public',b'changed',b'fixed'])
    cohort=[item('one','z',{'file.go':a},reference={'file.go':b}),
            item('two','y',{'vendor/adjacent.go':b},answer={'other.py':c}),
            item('three','x',{'elsewhere.py':c}),item('four','z'),
            item('unrelated','q',{'file.go':a})]
    result=groups.analyze(cohort)
    assert result==groups.analyze(reversed(cohort))
    assert {r['task']:r['group'] for r in result['tasks']}==dict(one='x',two='x',three='x',four='x',unrelated='q')
    assert {(r['arm'],r['path'],r['exposed_path']) for r in result['review']}=={
        ('reference','file.go','vendor/adjacent.go'),('answer','other.py','elsewhere.py')}


def test_only_actual_changes_create_links():
    a,b,c=map(material,[b'  ',b'output',b'public'])
    cohort=[item('one','z',{'unchanged.c':c},reference={'out.bin':b},
                 answer={'empty.go':a,'unchanged.c':c},support={'pkg/tests/private.c':c}),
            item('two','q',{'data.txt':b,'a.go':a,'unchanged.c':c})]
    result=groups.analyze(cohort)
    assert not result['review'] and len({r['group'] for r in result['tasks']})==2
    assert sum(r['pairs'] for r in result['counts'])==3


def test_same_task_answer_and_solution_are_independent_review_items():
    a=material(b'generated')
    result=groups.analyze([item('x','repo',{'visible.cc':a},reference={'output.cc':a},
                               support={'pkg/solution/example.cc':a,'pkg/tests/restore/file.cc':a})])
    assert len(result['review'])==2 and all(r['relation']=='same_task' for r in result['review'])
    assert {r['arm'] for r in result['review']}=={'support','reference'}
    assert sum(r['pairs'] for r in result['counts'])==3
    assert 'generated' not in repr(result)


def test_same_repository_grouped_without_code_match():
    data=groups.analyze([item('x','foo'),item('y','foo'),item('z','xyz')])
    assert not data['review'] and [r['group'] for r in data['tasks']]==['foo','foo','xyz']


def test_duplicate_artifacts_not_allowed():
    with pytest.raises(ValueError):
        groups.analyze([item('x','foo'),item('x','foo')])


def archive(root,items):
    path=root/'example.tar'
    with tarfile.open(path,'w') as t:
        for name,value in items:
            f=tarfile.TarInfo(name)
            if value is None:
                f.type=tarfile.SYMTYPE
                f.linkname='file'
                t.addfile(f)
            else:
                f.size=len(value)
                t.addfile(f,BytesIO(value))
    return path


def test_streaming_files_are_not_extracted(tmp_path):
    a=archive(tmp_path,[('p/file',b'hello'),('p/.git/index',b'ignored'),
                        ('x/unrelated',b'skip'),('pkg/solution/foo.py',b'private')])
    public,private=groups.snapshots(a,'p',hidden=True)
    assert public=={'file':material(b'hello')} and private=={'pkg/solution/foo.py':material(b'private')}
    assert set(tmp_path.iterdir())=={a}


@pytest.mark.parametrize('bad',[('p/file',b'other'),('p/../x',b'x'),('/p/file',b'x'),('p/other',None),('p//file',b'x')])
def test_ambiguous_archives_rejected(tmp_path,bad):
    with pytest.raises(ValueError):
        groups.snapshots(archive(tmp_path,[('p/file',b'x'),bad]),'p')


def links_fixture():
    a,b,c=map(material,[b'public',b'changed',b'fixed'])
    cohort=[item('one','z',{'file.go':a},reference={'file.go':b},answer={'other.py':c}),
            item('two','y',{'vendor/adjacent.go':b,'mirror.go':b,'elsewhere.py':c}),
            item('three','z'),item('four','q',{'file.go':a})]
    rows=[dict(x,accepted=True) for x in cohort]+[dict(task='held',accepted=False)]
    return groups.analyze(cohort),rows


def test_training_links_preserve_direction_and_deduplicate():
    data,rows=links_fixture()
    links=groups.training_links(data,rows)
    assert links['one']['reference_file_matches']==links['one']['submission_file_matches']==['two']
    assert links['two']['public_file_matches_for']==['one']
    assert links['one']['public_file_matches_for']==[]
    assert links['three']['source_group_size']==3 and links['four']['source_group_size']==1
    assert not links['four']['reference_file_matches'] and 'held' not in links
    assert groups.verify_split(links,dict(one='train',two='train',three='train',four='test'))=={
        'tasks':{'train':3,'test':1},'groups':{'train':1,'test':1}}


@pytest.mark.parametrize('bad',['changed','another_repo','missing','duplicate','unlisted','split','same_repo'])
def test_link_guards(bad):
    data,rows=links_fixture()
    if bad=='changed':rows[0]['archive']='different'
    if bad=='another_repo':rows[0]['repo']='different'
    if bad=='missing':rows.pop(0)
    if bad=='duplicate':rows.append(rows[1])
    if bad=='unlisted':data['review'][0]['peer']='unknown'
    if bad=='split':next(x for x in data['tasks'] if x['task']=='two')['group']='moved'
    if bad=='same_repo':next(x for x in data['tasks'] if x['task']=='three')['group']='moved'
    with pytest.raises(ValueError):groups.training_links(data,rows)


@pytest.mark.parametrize('bad',[
    {'one':'train','two':'test','three':'train','four':'valid'},
    {'one':'train','two':'train','three':'valid','four':'valid'},
    {'one':'train','two':'train','three':'train'},
    {'one':'train','two':'train','three':'train','four':''},
    {'one':'train','two':'train','three':'train','four':True},
    {'one':'train','two':'train','three':'train','four':'train','held':'train'},
    ['train'],
])
def test_split_roster_and_groups_are_required(bad):
    with pytest.raises(ValueError):groups.verify_split(groups.training_links(*links_fixture()),bad)


def test_duplicate_ids_in_assignments_rejected():
    import p19_audit,json
    with pytest.raises(ValueError):
        json.loads('{"one":"train","one":"test"}',object_pairs_hook=p19_audit.unique_split_keys)
    assert json.loads('{"task":"train"}',object_pairs_hook=p19_audit.unique_split_keys)==dict(task='train')
