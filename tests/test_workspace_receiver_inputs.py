"""Station inputs are optional, strictly scoped and independently read back."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import receiver_inputs as ri,receiver


CID='4'*64


def fixture(pkg,scope='tests'):
    src=pkg/scope
    src.mkdir(parents=True,mode=0o755)
    (src/'empty').mkdir()
    (src/'a name with 中').write_bytes(b'Hello\n')
    (src/'a name with 中').chmod(0o644)
    (src/'run').write_bytes(b'#!/bin/sh\nexit 0\n')
    (src/'run').chmod(0o755)
    return src


def policy(monkeypatch,root):
    f=root/'policy.json'
    monkeypatch.setattr(ri,'POLICY',f)
    f.write_text(json.dumps(dict(receipt=str(root/'r'),v2pack=str(root/'v'),version='sealed-inputs-v1')))
    f.chmod(0o600)
    return f


@pytest.mark.parametrize('path,arm,ok',[
    ('r/receipt1/p19-01-a__b/oracle','oracle',True),
    ('v/v2pack987/p19-10-x__y-q02/submission','submission',True),
    ('r/receipt1/p19-02-a__b/check','check',False),
    ('r/v2pack9/p19-02-a__b/nop','nop',False),
    ('v/v2pack2/p19-11-x__y/nop','nop',False),
    ('v/v2pack2/p19-02-a__b/nop','oracle',False),
    ('v/v2pack1/temp/p19-02-a__b/submission','submission',False),
    ('public/receipt1/p19-03-a__b/oracle','oracle',False)])
def test_scope(tmp_path,monkeypatch,path,arm,ok):
    p=tmp_path/path
    p.parent.mkdir(parents=True)
    f=policy(monkeypatch,tmp_path)
    assert ri.enabled(p,arm) is ok
    f.unlink()
    assert not ri.enabled(p,arm)


@pytest.mark.parametrize('issue',['permissions','version','oversized','link','aliased','occupied'])
def test_bad_policy(tmp_path,monkeypatch,issue):
    f=policy(monkeypatch,tmp_path)
    p=tmp_path/'r/receipt2/p19-02-a__b/submission'
    p.parent.mkdir(parents=True)
    if issue=='permissions':f.chmod(0o644)
    elif issue=='version':f.write_text('{}')
    elif issue=='oversized':f.write_text(' '*2100)
    elif issue=='link':f.rename(tmp_path/'old');f.symlink_to(tmp_path/'old')
    elif issue=='aliased':p.parent.rmdir();p.parent.symlink_to(tmp_path)
    elif issue=='occupied':p.mkdir()
    with pytest.raises(ValueError):ri.enabled(p,'submission')


@pytest.mark.parametrize('kind',['link','hard','fifo','setid','cache','scope','size','parent-link'])
def test_reject(tmp_path,monkeypatch,kind):
    src=fixture(tmp_path)
    if kind=='link':(src/'a').symlink_to('run')
    if kind=='hard':os.link(src/'run',src/'other')
    if kind=='fifo':os.mkfifo(src/'pipe')
    if kind=='setid':(src/'run').chmod(0o4755)
    if kind=='cache':(src/'oops.pyc').touch()
    if kind=='scope':src=src.rename(tmp_path/'workspace')
    if kind=='size':monkeypatch.setattr(ri.package,'MAX',4)
    if kind=='parent-link':
        (tmp_path/'s').symlink_to(tmp_path)
        src=tmp_path/'s/tests'
    with pytest.raises(ValueError):ri.fingerprint(src)


@pytest.mark.parametrize('scope',['solution','tests'])
def test_modes_and_contents(tmp_path,scope):
    src=fixture(tmp_path,scope)
    digest=ri.fingerprint(src)
    # Compare identical math in a child, with the fixture's owner instead of root.
    script=ri.TREE.replace('st_uid!=0',f'st_uid!={os.getuid()}').replace('st_gid!=0',f'st_gid!={os.getgid()}')
    actual=subprocess.check_output([sys.executable,'-ISB','-c',script,str(src)])
    assert actual==digest.encode()+b'\n'
    (src/'run').chmod(0o700)
    assert ri.fingerprint(src)!=digest
    (src/'run').chmod(0o755)
    assert ri.fingerprint(src)==digest
    (src/'empty').rmdir()
    assert ri.fingerprint(src)!=digest


@pytest.mark.parametrize('scope',['solution','tests'])
def test_stream(tmp_path,scope):
    src=fixture(tmp_path,scope)
    expected=ri.fingerprint(src)
    calls=[]
    def invoke(args,*,timeout,log,transfer,stdin=None,capture=False):
        assert timeout==341 and log==tmp_path/'log'
        assert args[:7]==['exec','-i','--user','0:0','--workdir','/',CID]
        assert expected not in ' '.join(args) and str(tmp_path) not in ' '.join(args)
        calls.append(transfer)
        if stdin:
            assert not capture and '--keep-old-files' in args[-3]
            with tarfile.open(fileobj=io.BytesIO(stdin.read())) as tf:
                assert tf.getnames()==[scope,scope+'/a name with 中',scope+'/empty',scope+'/run']
                assert tf.getmember(scope+'/run').mode==0o755
                assert tf.extractfile(scope+'/run').read()==(src/'run').read_bytes()
                assert all(i.uid==i.gid==0 for i in tf)
        else:
            assert capture and args[-1]=='/'+scope
            return expected.encode()+b'\n'
    assert ri.upload(invoke,CID,tmp_path,scope,tmp_path/'log',341)==expected
    assert calls==['sealed-put-'+scope,'sealed-hash-'+scope]


@pytest.mark.parametrize('case',['stale','wrong','scope','cid','cmd'])
def test_fail_closed(tmp_path,case):
    src=fixture(tmp_path)
    def invoke(*args,**kwargs):
        if case=='stale':raise ValueError('occupied')
        return b'0'*64+b'\n'
    with pytest.raises(ValueError):
        if case=='cmd':
            receiver.docker(['cp'],log=tmp_path/'abc',transfer='sealed-put-tests')
        else:
            ri.upload(invoke,'x' if case=='cid' else CID,tmp_path,
                      'workspace' if case=='scope' else src.name,tmp_path/'log',101)


@pytest.mark.parametrize('case',['old','valid','wrong','partial','reordered','changed','private','not-claimed'])
def test_receipt(tmp_path,case):
    proof=tmp_path/'oracle'
    pkg=tmp_path/'build/unpacked/pkg'
    hashes={k:ri.fingerprint(fixture(pkg,k)) for k in ('solution','tests')}
    names=['run','sealed-put-solution','sealed-hash-solution','exec','/solution/solve.sh',
           'sealed-put-tests','sealed-hash-tests','/tests/test.sh','cp','stop']
    result={'sealed_inputs':hashes}
    if case=='old':return ri.validate(proof,'oracle',{},['run','cp','/solution/solve.sh','cp','/tests/test.sh','stop'])
    if case=='valid':return ri.validate(proof,'oracle',result,names)
    if case=='wrong':hashes['solution']='0'*64
    if case=='partial':names.pop(1)
    if case=='reordered':names[5],names[6]=names[6],names[5]
    if case=='changed':(pkg/'tests/run').write_bytes(b'nothing')
    if case=='private':names.insert(1,'private-put-tests')
    if case=='not-claimed':result={}
    with pytest.raises(ValueError):ri.validate(proof,'oracle',result,names)


@pytest.mark.parametrize('case',['load','changed','different-rebuild','unpacked-missing'])
def test_release_projection_is_authoritative(tmp_path,case):
    proof=tmp_path/'delivery/oracle'
    pkg=tmp_path/'temporary/audit/pkg'
    hashes={k:ri.fingerprint(fixture(pkg,k)) for k in ('solution','tests')}
    names=['run','sealed-put-solution','sealed-hash-solution','exec','/solution/solve.sh',
           'sealed-put-tests','sealed-hash-tests','/tests/test.sh','cp','stop']
    result={'sealed_inputs':hashes}
    if case=='load':
        ri.validate(proof,'oracle',result,names,verified_pkg=pkg)
        with pytest.raises(ValueError):ri.validate(proof,'oracle',result,names)
        return
    other=proof.parent/'build/unpacked/pkg'
    for k in ('solution','tests'):fixture(other,k)
    if case=='different-rebuild':
        (other/'tests/run').write_bytes(b'wrong')
        return ri.validate(proof,'oracle',result,names,verified_pkg=pkg)
    if case=='changed':(pkg/'tests/run').write_bytes(b'changed')
    if case=='unpacked-missing':(pkg/'tests').rename(pkg/'prior')
    with pytest.raises(ValueError):
        ri.validate(proof,'oracle',result,names,verified_pkg=pkg)
