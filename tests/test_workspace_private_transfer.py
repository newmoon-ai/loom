from pathlib import Path
import io
import json
import os
import subprocess as sp
import sys
import tarfile

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import private_transfer as tr,runner,receiver,examples,package,selftest_time


def sample(tmp_path):
    p=tmp_path/'source'
    (p/'dir'/'empty').mkdir(parents=True)
    (p/'dir'/'exe').write_bytes(b'#!/bin/sh\n')
    (p/'dir'/'exe').chmod(0o710)
    (p/'dir.1').write_bytes(b' ')
    (p/'--空 格').write_bytes(bytes(range(256))*400)
    (p/'--空 格').chmod(0o600)
    (p/'dir').chmod(0o700)
    (p/'sibling').write_bytes(b'')
    return p


def local_hash(p):
    return sp.check_output([sys.executable,'-I','-S','-B','-c',tr.TREE,str(p)])


@pytest.mark.parametrize('which',['workspace','tests'])
def test_private_copy_is_bounded_and_matches_default(tmp_path,which):
    p=sample(tmp_path)
    assert local_hash(p)==runner.native.tree_hash(p).encode()+b'\n'
    archive=io.BytesIO()
    tr.write_tree(p,which,archive)
    with tarfile.open(fileobj=archive,mode='r:') as tar:
        children=tar.getmembers()
        assert {k.name for k in children}=={str(Path(which)/f.relative_to(p)) for f in p.rglob('*')} | (
               {'tests'} if which=='tests' else set())
        assert len(children)==len(set(e.name for e in children))
        for t in children:
            assert not t.issym() and not t.islnk() and (t.isdir() or t.isfile())
            entry=p/Path(t.name).relative_to(which)
            assert t.mode==entry.lstat().st_mode&0o777
            assert t.uid==t.gid==0
            if t.isfile():assert tar.extractfile(t).read()==entry.read_bytes()
    target=tmp_path/'extract'
    target.mkdir()
    if which=='workspace':(target/which).mkdir()
    sp.run(['tar','--extract','--file=-','--directory='+str(target),'--no-same-owner',
            '--same-permissions','--keep-old-files'],input=archive.getvalue(),check=True)
    assert runner.native.tree_hash(target/which)==runner.native.tree_hash(p)


@pytest.mark.parametrize('what',['symlink','fifo','hard','setuid','limit','root','parent','cache'])
def test_fail_closed_inputs(what,tmp_path,monkeypatch):
    p=sample(tmp_path)
    dest='workspace'
    if what=='symlink':(p/'x').symlink_to(tmp_path)
    if what=='fifo':os.mkfifo(p/'x')
    if what=='hard':os.link(p/'sibling',p/'x')
    if what=='setuid':(p/'sibling').chmod(0o4755)
    if what=='limit':monkeypatch.setattr(package,'MAX',100)
    if what=='root':
        (tmp_path/'other').symlink_to(p)
        p=tmp_path/'other'
    if what=='parent':dest='../'
    if what=='cache':(p/'__pycache__').mkdir()
    with pytest.raises(ValueError):tr.write_tree(p,dest,io.BytesIO())


@pytest.mark.parametrize('change',['contents','directory','mode','symlink','hard'])
def test_altered_tree_cannot_match(tmp_path,change):
    p=sample(tmp_path)
    before=runner.native.tree_hash(p)
    if change=='contents':(p/'sibling').write_text('b')
    if change=='directory':(p/'dir/empty').rmdir()
    if change=='mode':(p/'dir/exe').chmod(0o600)
    if change=='symlink':(p/'link').symlink_to(p/'sibling')
    if change=='hard':os.link(p/'sibling',p/'hard')
    if change in ('symlink','hard'):
        with pytest.raises(sp.CalledProcessError):local_hash(p)
    else:
        raw=local_hash(p)
        assert raw==runner.native.tree_hash(p).encode()+b'\n'
        with pytest.raises(ValueError,match='tree changed'):
            tr.compare(lambda *a,**k:raw,'1'*64,'workspace',before,None,5)


def test_docker_exec_transport_does_not_send_expected_hash(tmp_path):
    p=sample(tmp_path)
    h=runner.native.tree_hash(p)
    calls=[]
    def invoke(cmd,**kw):
        assert cmd[:7]==['exec','-i','--user','0:0','--workdir','/','d'*64]
        assert '-i' in cmd[7:] and '--privileged' not in cmd and h not in str(cmd)
        assert kw['timeout']==7
        calls.append(kw['transfer'])
        if 'stdin' in kw:
            assert kw['stdin'].read(1)
        else:
            assert '-I' in cmd and '-S' in cmd and '-B' in cmd
            assert cmd[-1] in ('/tests','/workspace')
            return h.encode()+b'\n'
    for name in ('workspace','tests'):
        tr.upload(invoke,'d'*64,p,name,None,7)
        assert tr.compare(invoke,'d'*64,name,h,None,7)==h
    assert calls==['private-put-workspace','private-hash-workspace','private-put-tests','private-hash-tests']
    assert all(selftest_time._TIMERS[a]=='copy' for a in calls)


@pytest.mark.parametrize('arm',['oracle','nop','submission'])
def test_no_formal_transfer_without_explicit_private_scope(tmp_path,arm):
    proof=tmp_path/'formal'
    with pytest.raises(ValueError,match='not an isolated private example'):
        receiver.check_in_container(tmp_path/'pkg','sha256:'+'1'*64,arm,proof,private_example=True)
    assert not proof.exists()


@pytest.mark.parametrize('kind',['ok','old','image','extra','invalid','symlink','exec','copy','grade','missing'])
def test_setup_request_is_bound_to_matching_image_only(tmp_path,kind):
    root=tmp_path/'sample'
    proof=root/'check'
    proof.mkdir(parents=True)
    (root/'unpacked').mkdir()
    snap=sample(root)
    image='sha256:'+'3'*64
    meta={'kind':'private-example','signable':False,'image':image,
          'workspace':runner.native.tree_hash(snap),'archive':'a'*64}
    package.save(root/'diagnostic.json',meta)
    request={'label':'io.loom.receiver='+'f'*32,'image':image}
    if kind=='image':request['image']='sha256:'+'7'*64
    if kind=='invalid':request['label']='foreign'
    if kind=='extra':request['unknown']=0
    file=proof/'docker.request.json'
    if kind=='symlink':file.symlink_to(root/'diagnostic.json')
    elif kind!='missing':package.save(file,request)
    (proof/'docker.log').write_text('before setup\n')
    steps=['run','exec','private-put-workspace','exec','exec','stop']
    if kind=='old':steps[2]='cp'
    if kind=='copy':steps.insert(-1,'private-put-tests')
    if kind=='exec':steps.insert(-1,'exec')
    if kind=='grade':steps.insert(-1,'/tests/test.sh')
    (proof/'docker.steps.jsonl').write_text(''.join(
        json.dumps(dict(step=k,exit_code=0,elapsed=1))+'\n' for k in steps))
    if kind in ('ok','old'):
        result=examples.readback_failure(root,meta)
        assert result['signable'] is False
        assert result['aborted_before_verifier'][file.name]==package.sha(file)
    else:
        with pytest.raises(ValueError):examples.readback_failure(root,meta)
