from pathlib import Path
import hashlib
import json
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_delivery_queue as q


task='p19-08-project__unit'
archive='a'*64
revision='c'*40
repo='org/tasks'


def data(obj):
    return json.dumps(obj,sort_keys=True).encode()


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def log(p,job='test',code='0'):
    for path, text in [('started','start'),('finished','finish'),('out',''),('fixture.py','pass'),('rc',code)]:
        (p/(job+'.'+path)).write_text(text)


def test_claim(tmp_path):
    with q.claim(tmp_path) as first:
        assert first
        with q.claim(tmp_path) as second:
            assert not second
    with q.claim(tmp_path) as third:
        assert third
    with pytest.raises(BlockingIOError):
        with q.claim(tmp_path):
            raise BlockingIOError()


def test_linked_lock(tmp_path):
    (tmp_path/'work.lock').symlink_to(tmp_path/'other')
    with pytest.raises((ValueError,OSError)):
        with q.claim(tmp_path):
            pytest.fail('must not own linked lock')


@pytest.mark.parametrize('bad',['started','rc','finished','fixture.py','out','nonzero'])
def test_partial_or_failed_job_never_replayed(tmp_path,bad):
    log(tmp_path,code='1' if bad=='nonzero' else '0')
    if bad!='nonzero':
        (tmp_path/('test.'+bad)).unlink()
    state=q.execute_once(tmp_path,'test',lambda:pytest.fail('duplicate execution'))
    assert state==('failed' if bad=='nonzero' else 'unsettled')


def test_idempotent_success_and_missing_receipt(tmp_path):
    calls=[]
    def invoke():
        calls.append(1)
        log(tmp_path)
        return 0
    for _ in range(3):
        assert q.execute_once(tmp_path,'test',invoke)=='complete'
    assert len(calls)==1
    with pytest.raises(ValueError):
        q.execute_once(tmp_path,'another',lambda:0)
    with pytest.raises(ValueError):
        q.receipt(tmp_path,'../test')


@pytest.mark.parametrize('bad',['','sha','admission','image','job','source','quality','omitted','sample','changed'])
def test_recheck_publication_proof(tmp_path,bad):
    quality=dict(archive=archive,task=task,mode='not_sampled',sampled=bad=='sample')
    digests={k:'e'*64 for k in q.EIGHT}
    src={k:digests[k] for k in q.ROLLOUT}
    src['task.tar']=archive
    if bad=='changed':
        digests['rollout/run-001/verify.json']='d'*64
    if bad=='omitted':
        del digests['image.tar.gz']
    proof=tmp_path/'batch'/task
    home=tmp_path/archive
    proof.mkdir(parents=True)
    for name in digests:
        path=home/task/name
        path.parent.mkdir(parents=True,exist_ok=True)
        if bad!='image' or name!='image.tar.gz':
            path.write_bytes(b'data')
    stored=src if bad!='source' else dict(src,extra='e'*64)
    delivery=data(dict(files=digests,source=dict(files=stored)))
    admission=data(dict(archive=archive,identity=digest(delivery),quality=quality))
    (proof/'delivery.json').write_bytes(delivery if bad!='sha' else delivery+b' ')
    (proof/'admission.json').write_bytes(admission if bad!='admission' else admission+b' ')
    (home/'confirmed.json').write_bytes(data(dict(archive=archive,task=task,proof='batch',
        files=digests,delivery=digest(delivery),admission=digest(admission))))
    log(tmp_path,'batch','1' if bad=='job' else '0')
    if bad=='quality':
        quality['mode']='reviewed'
    args=(tmp_path,tmp_path,tmp_path,task,archive,src,quality)
    if bad:
        with pytest.raises(ValueError):
            q.confirmed(*args)
    else:
        assert q.confirmed(*args)=='batch'


def release():
    lane='08-ci'
    files=[dict(path=f'{lane}/{task}/{n}',file=f'{task}/{n}',size=1,sha256='d'*64) for n in sorted(q.EIGHT)]
    batch=dict(tasks=[dict(task=task,archive=archive,lane=lane,files=files)],
               counts={lane:1},count=1,total=8,n=8)
    cert=dict(repo=repo,commit=revision,previous='b'*40,visibility='private',guest=404,tree_sha256='e'*64,
              read_sha256='b'*64,removed=0,files=8,server_count=10,server_bytes=15,size=8,
              tasks=1,counts={lane:1},fetched=10,reused=0,changed=8)
    return batch,cert


@pytest.mark.parametrize('bad',['','commit','repo','visibility','removed','wrong-header','task','sha','lane',
    'file','duplicate','size','counts','partial','server','fetched','changed','guest','parent','path'])
def test_remote_readback_is_the_only_delivery_count(bad):
    batch,cert=release()
    r=batch['tasks'][0]
    if bad=='commit':cert['commit']='d'*40
    if bad=='repo':cert['repo']='another/repo'
    if bad=='visibility':cert['visibility']='public'
    if bad=='removed':cert['removed']=1
    if bad=='task':batch['tasks'].append(r)
    if bad=='sha':r['files'][0]['sha256']='hash'
    if bad=='lane':r['lane']='07-other'
    if bad=='file':r['files'][0]['file']=task+'/extra'
    if bad=='path':r['files'][0]['path']='other/dir'
    if bad=='duplicate':r['files'][0]=r['files'][1]
    if bad=='size':r['files'][0]['size']=0
    if bad=='counts':cert['counts']={'09-other':1}
    if bad=='partial':r['files'].pop()
    if bad=='server':cert['server_count']=8
    if bad=='fetched':cert['fetched']=8
    if bad=='changed':cert['changed']=15
    if bad=='guest':cert['guest']=200
    if bad=='parent':cert['previous']='f'*40
    manifest=data(batch)
    cert['manifest']=digest(manifest) if bad!='wrong-header' else 'e'*64
    args=(manifest,data(cert),repo,revision)
    if bad:
        with pytest.raises(ValueError):
            q.released(*args,parent='b'*40)
    else:
        assert q.released(*args,parent='b'*40)=={task:archive}


def test_queue_bounds_and_publication_conflicts():
    rows=[(20+i,task+str(i),archive) for i in reversed(range(40))]
    assert list(q.next_batch({},rows,200))==[task+str(i) for i in range(26)]
    assert q.next_batch({},rows[:1],80)=={}
    assert q.next_batch({},rows[:1],209)=={task+'39':archive}
    assert q.next_batch({task+'39':archive},rows[:1],209)=={}
    with pytest.raises(ValueError):
        q.next_batch({task+'39':'b'*64},rows[:1],209)
    with pytest.raises(ValueError):
        q.next_batch({},rows+rows[:1],209)
    with pytest.raises(ValueError):
        q.next_batch({},rows,209,capacity=32)
