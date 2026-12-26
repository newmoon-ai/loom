"""Direct receiver tests have no Docker, Harbor or station dependency."""
from pathlib import Path
import copy
import io
import tarfile
import os
import sys
import subprocess as sp
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import receiver as rc


@pytest.fixture
def measurements():
    build=dict(image='sha256:'+'1'*64)
    def score(arm,key,grades):
        tests=[{'name':str(i),'status':'passed' if ok else 'failed'} for i,ok in enumerate(grades)]
        return dict(image=build['image'],arm=arm,tests=len(grades),test_results=tests,
                    container=key*64,passed=sum(grades),failed=len(grades)-sum(grades),
                    reward=int(all(grades)),launcher_exit=0,workspace={})
    seen=dict(oracle=score('oracle','a',[1,1]),nop=score('nop','b',[0,0]),
              submission=score('submission','c',[1,0]))
    seen['submission']['workspace']={'before':'answer','after':'answer'}
    expected=copy.deepcopy(seen['submission'])
    expected['workspace_sha256']='answer'
    return seen,expected,build


def test_a_failed_solver_is_valid_if_identical(measurements):
    rc.check_results(*measurements)


@pytest.mark.parametrize('bad',['changed-failure','wrong-nop','wrong-ref','before','after','same-container',
                                'other-image','absent','exit','pseudo-exit','mixed-types','extra-case','renamed',
                                'skipped','repeated','wrong-score'])
def test_invalid_receiver_evidence(measurements,bad):
    seen,_,_=measurements
    solver=seen['submission']
    if bad=='changed-failure':solver['test_results'][0]['status'],solver['test_results'][1]['status']='failed','passed'
    if bad=='wrong-nop':seen['nop'].update({k:seen['oracle'][k] for k in ('reward','passed','failed','test_results')})
    if bad=='wrong-ref':seen['oracle'].update({k:seen['nop'][k] for k in ('reward','passed','failed','test_results')})
    if bad in ('before','after'):solver['workspace'][bad]='different'
    if bad=='same-container':solver['container']=seen['nop']['container']
    if bad=='other-image':solver['image']='other'
    if bad=='absent':del seen['nop']
    if bad=='exit':solver['launcher_exit']=70
    if bad=='pseudo-exit':solver['launcher_exit']=False
    if bad=='mixed-types':solver['failed']=True
    if bad=='extra-case':solver['test_results'].append(dict(name='extra',status='passed'))
    if bad=='renamed':seen['nop']['test_results'][1]['name']='another'
    if bad=='skipped':solver['test_results'][1]['status']='skipped'
    if bad=='repeated':solver['test_results'][1]['name']='0'
    if bad=='wrong-score':solver['reward']=1
    with pytest.raises(ValueError):rc.check_results(*measurements)


@pytest.mark.parametrize('reward',['2','nan','Infinity','-1','0.5','true',''])
def test_bad_measured_reward(tmp_path,reward):
    (tmp_path/'reward.txt').write_text(reward)
    (tmp_path/'verifier.log').write_text('valid log')
    with pytest.raises(ValueError):rc.read_score(tmp_path)


def test_invalid_marker_precedes_reward(tmp_path):
    (tmp_path/'reward.txt').write_text('1\n')
    (tmp_path/'verifier.log').write_text('text')
    assert rc.read_score(tmp_path)==1
    (tmp_path/'invalid.json').write_text('{}')
    with pytest.raises(ValueError):rc.read_score(tmp_path)


def test_direct_launcher_status_always_checked(tmp_path,monkeypatch):
    pkg=tmp_path/'pkg'
    pkg.mkdir()
    (pkg/'task.toml').write_text('[environment]\ncpus=2\nmemory_mb=1024\n[agent]\ntimeout_sec=2\n[verifier]\ntimeout_sec=30\n')
    ops=[]
    cid='a'*64
    def fake(cmd,**kwargs):
        ops.append(cmd)
        if cmd[1]=='run':return sp.CompletedProcess(cmd,0,cid.encode())
        if cmd[1]=='exec' and cmd[-1]=='/tests/test.sh':
            return sp.CompletedProcess(cmd,70,b'')
        return sp.CompletedProcess(cmd,0,b'')
    monkeypatch.setattr(rc.sp,'run',fake)
    d=tmp_path/'proof'
    with pytest.raises(ValueError,match='rc 70'):
        rc.check_in_container(pkg,'sha256:'+'c'*64,'oracle',d)
    assert ops[-1]==['docker','stop','-t','2',cid]
    assert ops[-2][1:3]==['cp',cid+':/logs/verifier']
    assert any('2000:2000' in c and c[-1]=='/solution/solve.sh' for c in ops)
    assert any('0:0' in c and c[-1]=='/tests/test.sh' for c in ops)
    assert '--network=none' in ops[0] and '--pull=never' in ops[0]
    assert not (d/'observed.json').exists()


@pytest.mark.parametrize('reason',['proof-inside','used','wrong-filename','id'])
def test_never_builds_on_malformed_envelope(tmp_path,monkeypatch,reason):
    folder=tmp_path/'task-id'
    folder.mkdir()
    path=folder/'task.tar'
    output=tmp_path/'proof'
    if reason=='proof-inside':output=folder/'unexpected'
    if reason=='used':output.mkdir()
    if reason=='wrong-filename':path=folder/'other.tar'
    monkeypatch.setattr(rc.consumer,'audit',lambda folder:dict(task='terminal-bench/another-id'))
    with pytest.raises(ValueError):
        rc.verify_delivery(path,output,lambda *a,**kw:pytest.fail('early build'),offline=False,roundtrip=True)
    assert not list(folder.iterdir())


@pytest.mark.parametrize('mismatch',['before','after'])
def test_submission_uses_private_scratch_and_rejects_tree_changes(tmp_path,monkeypatch,mismatch):
    from pathlib import Path
    pkg=tmp_path/'pkg'
    pkg.mkdir()
    (pkg/'task.toml').write_text('[environment]\ncpus=2\nmemory_mb=1024\n[agent]\ntimeout_sec=2\n[verifier]\ntimeout_sec=30\n')
    scratch=tmp_path/'scratch'
    scratch.mkdir(mode=0o700)
    monkeypatch.setattr(rc.tempfile,'tempdir',str(scratch))
    cid='a'*64
    calls=[]
    def fake(args,**kw):
        calls.append(args)
        if args[0]=='run':return cid.encode()
        if args[:2]==['cp',cid+':/workspace']:
            assert args[2]=='-'
            fp=kw['workspace_snapshot']
            assert os.fstat(fp.fileno()).st_mode & 0o777==0o600
            assert len(list(scratch.iterdir()))==1
            key='before' if sum(a[:2]==args[:2] for a in calls)==1 else 'after'
            with tarfile.open(fileobj=fp,mode='w:') as archive:
                archive.add(answer,arcname='workspace')
                if key==mismatch:archive.addfile(tarfile.TarInfo('workspace/extra'))
        return b''
    monkeypatch.setattr(rc,'docker',fake)
    answer=tmp_path/'answer'
    answer.mkdir()
    evidence=tmp_path/'proof'
    with pytest.raises(ValueError,match='submitted tree changed at '+mismatch):
        rc.check_in_container(pkg,'sha256:'+'c'*64,'submission',evidence,
                              dict(dir=answer,hash=rc.runner.native.tree_hash(answer)))
    assert calls[-1]==['stop','-t','2',cid]
    assert not list(scratch.iterdir()) and not (evidence/'observed.json').exists()
    assert sum(a[:2]==['cp',cid+':/workspace'] for a in calls)==(1 if mismatch=='before' else 2)


@pytest.mark.parametrize('category',[
    '01-bugfix','02-feature','03-terminal','04-program-rebuild','05-spec-to-repo',
    '06-refactor','07-migration','08-ci-gates','09-test-eng','10-env-build'])
@pytest.mark.parametrize('private',[False,True])
def test_submission_reads_workspace_twice_on_every_lane(tmp_path,monkeypatch,category,private):
    import shutil
    from workspace import observer
    pkg=tmp_path/'pkg'
    pkg.mkdir()
    (pkg/'task.toml').write_text('[environment]\ncpus=2\nmemory_mb=1024\n[agent]\ntimeout_sec=2\n'
        '[verifier]\ntimeout_sec=30\n[loom]\ncategory="'+category+'"\n'
        '[task]\nname="suite/p19-'+category[:2]+'-example"\n')
    inp=pkg/'environment/workspace'
    inp.mkdir(parents=True)
    (inp/'executable').write_bytes(b'input')
    source=tmp_path/'answer'
    source.mkdir()
    (source/'input').write_text('kept')
    digest=rc.runner.native.tree_hash(source)
    scratch=tmp_path/'tmp'
    scratch.mkdir(mode=0o700)
    if private:
        monkeypatch.setenv('LOOM_P19_READBACK',str(scratch))
        from types import SimpleNamespace
        monkeypatch.setattr(shutil,'disk_usage',lambda _:SimpleNamespace(free=64*1024**3))
    else:
        monkeypatch.delenv('LOOM_P19_READBACK',raising=False)
    cid='e'*64
    seen=[]
    def engine(args,**kw):
        if args[0]=='run':return cid.encode()
        if args[:2]==['cp',cid+':/workspace']:
            assert args[2]=='-'
            seen.append('after' if 'before' in seen else 'before')
            if private:assert len(list(scratch.iterdir()))==1
            with tarfile.open(fileobj=kw['workspace_snapshot'],mode='w:') as archive:
                archive.add(source,arcname='workspace')
        if args[:2]==['cp',cid+':/logs/verifier']:
            v=Path(args[2]);v.mkdir()
            (v/'verifier.log').write_text('fresh')
        return b''
    monkeypatch.setattr(rc,'docker',engine)
    monkeypatch.setattr(rc,'read_score',lambda *a:1)
    monkeypatch.setattr(rc.runner,'checked_cases',lambda *a:{})
    monkeypatch.setattr(observer,'check_submission',lambda *a:seen.append('observe'))
    monkeypatch.setattr(rc.package,'check_source_outputs',lambda *a:seen.append('outputs'))
    result=rc.check_in_container(pkg,'sha256:'+'5'*64,'submission',tmp_path/'proof',
                                 dict(dir=source,hash=digest))
    assert seen==(['outputs'] if category=='10-env-build' else ['observe'] if category==observer.CATEGORY else [])+['before','after']
    assert result['workspace']==dict(before=digest,after=digest)
    assert not list(scratch.iterdir())


def _tar(entries):
    data=io.BytesIO()
    with tarfile.open(fileobj=data,mode='w:') as archive:
        for name,kind,mode,text in entries:
            member=tarfile.TarInfo(name)
            member.type=kind
            member.mode=mode
            member.size=len(text)
            archive.addfile(member,io.BytesIO(text))
    return data


def test_read_only_snapshot_preserves_native_tree_digest(tmp_path):
    root=tmp_path/'workspace';root.mkdir()
    (root/'.github').mkdir()
    (root/'empty').mkdir()
    (root/'file').write_bytes(b'\0script\n')
    (root/'file').chmod(0o751)
    (root/'.github/config').write_bytes(b'rules')
    (root/'.github/config').chmod(0o440)
    entries=[('workspace',tarfile.DIRTYPE,0o555,b''),
             ('workspace/file',tarfile.REGTYPE,0o551,b'\0script\n'),
             ('workspace/.github',tarfile.DIRTYPE,0o555,b''),
             ('workspace/.github/config',tarfile.REGTYPE,0o444,b'rules'),
             ('workspace/empty',tarfile.DIRTYPE,0o555,b'')]
    wanted=rc.runner.native.tree_hash(root)
    assert rc._archive_tree(_tar(entries))==wanted
    for changes in [[('workspace/file',tarfile.REGTYPE,0o550,b'\0script\n')],
                    [('workspace/file',tarfile.REGTYPE,0o551,b'\0script!')],[]]:
        assert rc._archive_tree(_tar(entries[:1]+changes+entries[2:]))!=wanted
    assert rc._archive_tree(_tar(entries[:-1]))!=wanted


@pytest.mark.parametrize('bad',['symlink','link','fifo','device','badpath','absolute','parent','duplicate',
                                'no_root','no_dir','file_as_parent','header_only','trailing','alias','outside'])
def test_workspace_tar_rejects_invalid_layout_and_nonfiles(bad):
    root=('workspace',tarfile.DIRTYPE,0o555,b'')
    member=('workspace/note',tarfile.REGTYPE,0o444,b'x')
    entries=[root,member]
    kinds={'symlink':tarfile.SYMTYPE,'link':tarfile.LNKTYPE,'fifo':tarfile.FIFOTYPE,'device':tarfile.CHRTYPE}
    if bad in kinds:entries.append(('workspace/other',kinds[bad],0o555,b''))
    names=dict(badpath='workspace/./x',absolute='/workspace/entry',parent='workspace/../out',
               alias='workspace//other',outside='extra',no_dir='workspace/folder/x',
               file_as_parent='workspace/note/x')
    if bad in names:entries.append((names[bad],tarfile.REGTYPE,0o444,b'x'))
    if bad=='no_root':entries=entries[1:]
    if bad=='duplicate':entries.append(member)
    fp=_tar(entries)
    if bad=='header_only':fp=io.BytesIO(fp.getvalue()[:1536])
    if bad=='trailing':fp.write(b'not part of this archive')
    with pytest.raises((ValueError,tarfile.TarError)):rc._archive_tree(fp)


def test_docker_readback_is_private_and_does_not_log_file_bytes(tmp_path,monkeypatch):
    log=tmp_path/'docker.log'
    cmd=['cp','3'*64+':/workspace','-']
    def run(argv,**kw):
        assert argv==['docker',*cmd] and kw['stdin']==sp.DEVNULL
        kw['stdout'].write(b'private workspace')
        return sp.CompletedProcess(argv,0)
    monkeypatch.setattr(rc.sp,'run',run)
    with rc.tempfile.TemporaryFile(dir=tmp_path) as f:
        assert rc.docker(cmd,log=log,workspace_snapshot=f)==b''
        f.seek(0)
        assert f.read()==b'private workspace'
        with pytest.raises(ValueError):rc.docker(cmd,log=log,workspace_snapshot=f,capture=True)
        with pytest.raises(ValueError):rc.docker(['cp','a:/tests','-'],log=log,workspace_snapshot=f)
    assert log.read_bytes()==b''
    import json
    steps=[json.loads(s) for s in log.with_suffix('.steps.jsonl').read_text().splitlines()]
    assert len(steps)==1 and steps[0]['step']=='cp' and steps[0]['exit_code']==0
