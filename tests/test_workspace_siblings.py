"""Independent, pairwise review of repeated material across admission batches."""
import json
from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import p19_emit
from workspace import package

LANE='01-bugfix'
BASE='p19-01-a__b'


def signed(root,wave,suffix,export=True,repo='a__b'):
    name='p19-01-'+repo+suffix
    line=root/'local'/wave/'lanes/01/lines'/name
    info=dict(variant=suffix,pipeline=LANE,repo=repo)
    dest=root/'local-results'/LANE/name
    home=line/'p19-source/v2/payload'/p19_emit.D
    home.mkdir(parents=True)
    package.save(line/'intake.json',info)
    key='scenario'+(suffix or '-main')
    path=home.parent.parent/'task.tar'
    path.write_text('source '+name)
    archive=package.sha(path)
    verify=home/'verify.json'
    package.save(verify,dict(task_name='terminal-bench/'+name,valid=True,archive_sha256=archive,
                 test_results=[dict(name=key),dict(name='common.build')]))
    record=dict(task=name,adapter=LANE,round=3,archive=archive,verify=package.sha(verify),version='v2',tests=2)
    (line/'gates').mkdir()
    package.save(line/'gates/accepted.json',record)
    if export:
        (dest/p19_emit.D).mkdir(parents=True)
        (dest/'task.tar').write_bytes(path.read_bytes())
        (dest/p19_emit.D/'verify.json').write_bytes(verify.read_bytes())
        (line/'DELIVERED').write_text(f'i3 {dest} {archive}')
    return line,info,record


def review(root,new,other):
    name=new[0].name
    other_suffix=other[1]['variant']
    if other_suffix:name+='+'+other_suffix[1:]
    path=root/'acceptance/dedup'/(name+'.json')
    note=dict(task=new[0].name,peer=other[0].name,archive=new[2]['archive'],peer_archive=other[2]['archive'],
              decision='independent',scenario='different actions',behavior='distinct API',tests='different effects',
              reviewer='reviewer',peer_cases=['scenario'+(other_suffix or '-main')],
              variant_cases=['scenario'+new[1]['variant']])
    path.parent.mkdir(parents=True,exist_ok=True)
    package.save(path,note)
    return path


@pytest.mark.parametrize('later',['-q02','-q03'])
def test_all_exported_siblings_need_review_in_either_order(tmp_path,later):
    primary=signed(tmp_path,'','')
    a=signed(tmp_path,'wave2','-q02',export=later!='-q02')
    b=signed(tmp_path,'wave3','-q03',export=later!='-q03')
    review(tmp_path,a,primary)
    review(tmp_path,b,primary)
    new,first=(a,b) if later=='-q02' else (b,a)
    assert p19_emit.distinct(*first)
    assert not p19_emit.distinct(*new)
    pair=review(tmp_path,b,a)
    assert p19_emit.distinct(*new)
    data=json.loads(pair.read_text())
    for name,value in [('archive','old'),('peer_archive','old'),('decision','pending'),('tests',''),
                       ('peer_cases',['scenario-q03']),('variant_cases',['scenario-q02'])]:
        pair.write_text(json.dumps(dict(data,**{name:value})))
        with pytest.raises(ValueError):p19_emit.distinct(*new)
    pair.write_text(json.dumps(data))
    assert p19_emit.distinct(*new)


def test_primary_can_be_new_material_in_a_supplement(tmp_path):
    primary=signed(tmp_path,'wave2','')
    a=signed(tmp_path,'wave10','-q02',export=False)
    review(tmp_path,a,primary)
    assert p19_emit.distinct(*a)


def test_one_missing_edge_out_of_six_prevents_new_export(tmp_path):
    primary=signed(tmp_path,'','')
    a=signed(tmp_path,'wave2','-q02')
    b=signed(tmp_path,'wave3','-q03')
    c=signed(tmp_path,'wave4','-q04',export=False)
    for new,other in [(a,primary),(b,primary),(c,primary),(b,a),(c,a)]:
        review(tmp_path,new,other)
    assert p19_emit.distinct(*a) and p19_emit.distinct(*b)
    assert not p19_emit.distinct(*c)
    review(tmp_path,c,b)
    assert p19_emit.distinct(*c)


def test_previous_export_rechecked_when_new_sibling_is_delivered(tmp_path):
    primary=signed(tmp_path,'','')
    a=signed(tmp_path,'wave2','-q02')
    b=signed(tmp_path,'wave3','-q03')
    for s in (a,b):review(tmp_path,s,primary)
    assert not p19_emit.distinct(*a) and not p19_emit.distinct(*b)
    review(tmp_path,b,a)
    assert p19_emit.distinct(*a) and p19_emit.distinct(*b)
    (tmp_path/'local-results'/LANE/b[0].name/'task.tar').write_text('drift')
    with pytest.raises(ValueError,match='unchanged'):p19_emit.distinct(*a)


def test_repository_with_suffix_like_name_is_a_separate_family(tmp_path):
    primary=signed(tmp_path,'','')
    signed(tmp_path,'wave3','',repo='a__b-q03')
    a=signed(tmp_path,'wave2','-q02',export=False)
    review(tmp_path,a,primary)
    assert p19_emit.distinct(*a)


@pytest.mark.parametrize('which',['main','sibling'])
def test_ambiguous_line_location_is_rejected(tmp_path,which):
    primary=signed(tmp_path,'','')
    a=signed(tmp_path,'wave2','-q02')
    b=signed(tmp_path,'wave3','-q03',export=False)
    review(tmp_path,a,primary)
    review(tmp_path,b,primary)
    review(tmp_path,b,a)
    signed(tmp_path,'wave4','' if which=='main' else '-q02',export=False)
    with pytest.raises(ValueError,match='unique line'):p19_emit.distinct(*b)


def test_partial_or_moved_export_cannot_skip_sibling_review(tmp_path):
    primary=signed(tmp_path,'','')
    a=signed(tmp_path,'wave2','-q02')
    b=signed(tmp_path,'wave3','-q03',export=False)
    review(tmp_path,a,primary)
    review(tmp_path,b,primary)
    (tmp_path/'local-results'/LANE/a[0].name).rename(tmp_path/'old')
    assert not p19_emit.distinct(*b)
    (a[0]/'DELIVERED').unlink()
    receipt=tmp_path/'acceptance'/LANE/(a[0].name+'.json')
    receipt.parent.mkdir(parents=True)
    package.save(receipt,a[2])
    assert not p19_emit.distinct(*b)
    review(tmp_path,b,a)
    with pytest.raises(ValueError,match='unchanged'):p19_emit.distinct(*b)


def test_sibling_under_review_keeps_the_other_from_being_signed_off(tmp_path):
    primary=signed(tmp_path,'','')
    a=signed(tmp_path,'wave2','-q02')
    b=signed(tmp_path,'wave3','-q03',export=False)
    review(tmp_path,a,primary)
    review(tmp_path,b,primary)
    review(tmp_path,b,a)
    qa=tmp_path/'acceptance/qa'/a[0].name/(a[2]['archive']+'.json')
    qa.parent.mkdir(parents=True)
    qa.write_text('review pending')
    with pytest.raises(ValueError,match='退修'):p19_emit.distinct(*b)


def test_concurrent_export_only_releases_one_until_pair_is_checked(tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    import fcntl
    primary=signed(tmp_path,'','')
    a=signed(tmp_path,'wave2','-q02',export=False)
    b=signed(tmp_path,'wave3','-q03',export=False)
    for line,info,record in (a,b):
        review(tmp_path,(line,info,record),primary)
        home=line/'p19-source/v2/payload'/p19_emit.D
        for f in ('session.jsonl','submission.tar.gz'):(home/f).write_text('fixture')
        (line/'PUBLISH-HOLD').touch()
        (line/'snap/i3').mkdir(parents=True)
        (line/'snap/i3/VERSION').write_text('v2')
    gate=Barrier(2,timeout=10)
    def final(line,*args):
        gate.wait()
        return package.read(line/'gates/accepted.json')
    monkeypatch.setattr(p19_emit.evidence,'final',final)
    monkeypatch.setattr(package,'verify',lambda *args:{})
    original=p19_emit.distinct
    def check(line,info,record):
        lockfile=tmp_path/'acceptance/export-locks'/(BASE+'.lock')
        with lockfile.open('a') as other,pytest.raises(BlockingIOError):
            fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return original(line,info,record)
    monkeypatch.setattr(p19_emit,'distinct',check)
    with ThreadPoolExecutor(2) as pool:
        def export(x):return p19_emit.emit(x[0],x[1],3)
        assert sorted(pool.map(export,(a,b)))==['DELIVERED','PENDING_DEDUP']
        assert sum((x[0]/'DELIVERED').exists() for x in (a,b))==1
        review(tmp_path,b,a)
        assert list(pool.map(export,(a,b)))==['DELIVERED','DELIVERED']
    assert all((x[0]/'DELIVERED').exists() and original(*x) for x in (a,b))
    assert not list((tmp_path/'local-results').rglob('*.lock'))


def test_publication_lock_is_per_lane_and_repo(tmp_path):
    import fcntl
    a=signed(tmp_path,'wave2','-q02',export=False)
    with p19_emit.publication_lock(*a[:2]):
        for key in ('p19-02-a__b','p19-01-a__c'):
            with (tmp_path/'acceptance/export-locks'/(key+'.lock')).open('a') as other:
                fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)
