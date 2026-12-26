from pathlib import Path
import json
import subprocess as sp
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import diagnostics,package,receiver


@pytest.mark.parametrize('bad_stage',['entry','solve','stop'])
def test_private_container_checks_require_clean_exit(tmp_path,monkeypatch,bad_stage):
    pkg=tmp_path/'pkg'
    pkg.mkdir()
    (pkg/'task.toml').write_text('[environment]\ncpus=2\nmemory_mb=1024\n[agent]\ntimeout_sec=2\n[verifier]\ntimeout_sec=30\n')
    events=[]
    cid='e'*64
    def run(cmd,**kwargs):
        events.append(cmd)
        if cmd[1]=='run':return sp.CompletedProcess(cmd,0,cid.encode())
        if cmd[1]=='exec' and 'test -x /solution &&' in cmd[-1] and bad_stage=='entry':
            return sp.CompletedProcess(cmd,1)
        if cmd[1]=='exec' and cmd[-1]=='/solution/solve.sh':
            assert '2000:2000' in cmd
            return sp.CompletedProcess(cmd,126)
        if cmd[1]=='stop' and bad_stage=='stop':return sp.CompletedProcess(cmd,125)
        return sp.CompletedProcess(cmd,0)
    monkeypatch.setattr(receiver.sp,'run',run)
    proof=tmp_path/'check'
    rc={'entry':1,'solve':126,'stop':125}[bad_stage]
    with pytest.raises(ValueError,match=f'rc {rc}'):
        receiver.check_in_container(pkg,'sha256:'+'1'*64,'oracle',proof)
    assert events[-1]==['docker','stop','-t','2',cid]
    assert not any('/tests/test.sh' in cmd or cid+':/tests' in cmd for cmd in events)
    assert not (proof/'observed.json').exists()
    steps=[json.loads(line) for line in (proof/'docker.steps.jsonl').read_text().splitlines()]
    assert len(steps)==len(events) and steps[-1]['step']=='stop'
    assert any(step['exit_code']==rc for step in steps)
    assert not any(cid in json.dumps(step) for step in steps)


@pytest.mark.parametrize('storage',[False,True])
@pytest.mark.parametrize('fault',['none','image','inventory','case','container','exit','oracle','nop','unknown'])
def test_self_check_never_mints_a_signature_or_reuses_files(tmp_path,monkeypatch,fault,storage,capsys):
    archive=tmp_path/'task.tar'
    archive.write_text('fixture')
    tree=tmp_path/'package'
    tree.mkdir()
    image='sha256:'+'b'*64
    binding=dict(archive_sha256=package.sha(archive),task_name='test/sample',image=image,
                 git={'tree':'ok'},inventory_sha256=package.digest({}))
    root=tmp_path/'fresh'
    monkeypatch.setattr(package,'unpack',lambda *a:tree)
    monkeypatch.setattr(package,'check_image',lambda _: {'tree':'changed' if fault=='image' else 'ok'})
    if fault=='inventory':(tree/'extra').write_text('extra')
    calls=[]
    def check(pkg,iid,arm,proof,**options):
        assert options==({'check_storage':True} if storage else {})
        assert iid==image and pkg==tree
        calls.append(arm)
        proof.mkdir()
        (proof/'verifier').mkdir()
        (proof/'verifier/verifier.log').write_text("run ['app', '/tmp/invalid-job.json'] exit 2 stdout '' stderr ''\n")
        if fault=='unknown':raise sp.TimeoutExpired('docker',10)
        value=int(arm=='oracle') if fault!=arm else int(arm=='nop')
        item=dict(test_results=[{'name':'bad' if arm=='nop' and fault=='case' else 'one'}],arm=arm,
                  image=iid,container='same' if fault=='container' else arm,launcher_exit=31 if fault=='exit' else 0,
                  passed=value,tests=1,reward=value)
        if storage:item.update(storage_fixture=True,signable=False)
        package.save(proof/'observed.json',item)
        return item
    monkeypatch.setattr(receiver,'check_in_container',check)
    if fault=='none':
        report=diagnostics.self_check(archive,root,binding,check_storage=storage)
        assert package.read(root/'report.json')==report
        assert report['signable'] is False
        assert report.get('storage_fixture',False)==storage
        assert report['arms']['oracle']['passed']==1 and report['arms']['nop']['passed']==0
        warning=capsys.readouterr().err
        assert warning.count('次路径带有可能暗示预期的词')==1
        assert '私有自测不可签署' in warning and '正式对照仍须执行' in warning and 'p19 probe' in warning
        assert ('无需再做' in warning)==(not storage)
        assert ('仍须独立核对默认布局' in warning)==storage
    else:
        with pytest.raises((ValueError,sp.TimeoutExpired)):
            diagnostics.self_check(archive,root,binding,check_storage=storage)
        assert not (root/'report.json').exists()
    assert package.read(root/'diagnostic.json')['signable'] is False
    count=len(calls)
    with pytest.raises(ValueError,match='attempted'):
        diagnostics.self_check(archive,root,binding,check_storage=storage)
    assert count==len(calls)
    if fault in ('image','inventory'):assert not calls
    elif fault in ('oracle','exit','unknown'):assert calls==['oracle']
    else:assert calls==['oracle','nop']

@pytest.mark.parametrize('storage',[True,False])
def test_storage_probe_has_private_mounts_only(tmp_path,monkeypatch,storage):
    pkg=tmp_path/'pkg'
    pkg.mkdir()
    (pkg/'task.toml').write_text('[environment]\ncpus=1\nmemory_mb=1024\n[agent]\ntimeout_sec=2\n[verifier]\ntimeout_sec=30\n')
    proof=tmp_path/'probe'
    cid='e'*64
    calls=[]
    def invoke(cmd,**kwargs):
        calls.append(cmd)
        if cmd[0]=='run':return cid.encode()
        if cmd[0]=='exec' and (not storage or cmd[-1]==receiver.STORAGE_CHECK):raise ValueError('here')
    monkeypatch.setattr(receiver,'docker',invoke)
    with pytest.raises(ValueError,match='here'):
        receiver.check_in_container(pkg,'sha256:'+'1'*64,'nop',proof,check_storage=storage)
    assert calls[-1]==['stop','-t','2',cid]
    launch=calls[0]
    assert '--network=none' in launch and '--pull=never' in launch and '--rm' in launch
    marker=proof/'empty-mount'
    assert marker.exists()==storage
    if storage:
        assert launch.count('--mount')==2 and 'type=volume,dst=/workspace' in launch
        assert 'type=bind,src='+str(marker)+',dst=/tmp/p19-readonly-fixture,readonly' in launch
        assert marker.stat().st_size==0 and marker.stat().st_mode&0o777==0o444
    else:assert '--mount' not in launch
    with pytest.raises(ValueError,match='private controls'):
        receiver.check_in_container(pkg,'sha256:'+'1'*64,'submission',tmp_path/'answer',check_storage=True)
    assert not (tmp_path/'answer').exists()


@pytest.mark.parametrize('fragment',['comma,dir','quote"dir','line\nbreak'])
def test_private_storage_fixture_rejects_ambiguous_destinations(tmp_path,fragment):
    base=tmp_path/fragment
    base.mkdir()
    with pytest.raises(ValueError,match='unsafe diagnostic path'):
        receiver.storage_fixture(base)
    assert not list(base.iterdir())


@pytest.mark.parametrize('text,flag',[
    ("run(['cp', '-al', '--', src, dest])",True),
    ("run(['/usr/bin/cp', '--link', src, dest])",True),
    ("os.link(src, dest)",True),
    ("dst.hardlink_to(src)",True),
    ("for p in Path('/tmp').iterdir(): p.unlink()",True),
    ("run(['cp','-a',src,dest])",False),
    ("Path('/tmp/myfile').unlink()",False),
    ("dirs = os.listdir('/tmp')",False),
])
def test_storage_hints_are_private(tmp_path,text,flag):
    from workspace import review_hints
    tests=tmp_path/'tests'
    tests.mkdir()
    (tests/'checks.py').write_text(text)
    found=[n for n in review_hints.hints(tmp_path) if '--check-storage' in n]
    assert len(found)==int(flag)
    if found:assert '仅供复核' in found[0] and 'checks.py 行 1' in found[0]


@pytest.mark.parametrize('storage',[True,False])
@pytest.mark.parametrize('fault',['none','partial','broken','link','identity','wrongmode',
                                  'armed','stale','arm','score','image','status','blocked'])
def test_private_layout_selection(tmp_path,storage,fault):
    binding={'task_name':'test/sample','archive_sha256':'a'*64,'image':'sha256:'+'1'*64}
    root=tmp_path/('v2-'+'a'*64)
    def choose(mode):
        return diagnostics.private_destination(root,binding,check_storage=mode)
    first=choose(storage)
    assert first==root.with_name('direct-'+root.name) and not first.exists()
    first.mkdir()
    with pytest.raises(ValueError,match='incomplete'):
        choose(not storage)
    meta=dict(archive=binding['archive_sha256'],task=binding['task_name'],image=binding['image'],signable=False)
    if storage:meta.update(storage_fixture=True)
    package.save(first/'diagnostic.json',meta)
    report=dict(meta,arms={})
    for arm in ['oracle','nop']:
        d=first/arm
        d.mkdir()
        record=dict(arm=arm,image=binding['image'],reward=int(arm=='oracle'),launcher_exit=0,
                    passed=int(arm=='oracle'),tests=1)
        if storage:record.update(storage_fixture=True,signable=False)
        if arm=='nop':
            if fault=='score':record['reward']=1
            if fault=='image':record['image']='wrong'
            if fault=='arm':record['arm']='oracle'
            if fault=='wrongmode':record['storage_fixture']=not storage
            if fault=='status':record['launcher_exit']=70
        path=d/'observed.json'
        package.save(path,record)
        report['arms'][arm]=dict(evidence=package.sha(path),passed=record['passed'],tests=1)
    if fault=='broken':del report['arms']['nop']
    if fault=='identity':report['archive']='b'*64
    if fault=='armed':report['signable']=True
    if fault=='stale':path.write_text('{}')
    if fault=='link':
        moved=tmp_path/'old'
        path.rename(moved)
        path.symlink_to(moved)
    if fault=='blocked':root.with_name('other-layout-'+root.name).mkdir()
    if fault!='partial':package.save(first/'report.json',report)
    with pytest.raises(ValueError):
        choose(storage)
    if fault!='none':
        with pytest.raises(ValueError):
            choose(not storage)
        return
    other=choose(not storage)
    assert other==root.with_name('other-layout-'+root.name)
    assert not other.exists() and not root.exists()
    other.mkdir()
    for flag in [True,False]:
        with pytest.raises(ValueError,match='reserved'):
            choose(flag)
    assert package.read(first/'report.json')==report
