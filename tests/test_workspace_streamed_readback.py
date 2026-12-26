"""Station readbacks must verify bytes on the host without trusting returned paths."""
import io
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import receiver_output as out,receiver_restore as wr,receiver_inputs as ri,runner,package


def tree(tmp_path):
    root=tmp_path/'answer/files/0'
    root.mkdir(parents=True)
    (root/'a').mkdir()
    (root/'a'/'x').write_bytes(b'\x00BINARY\n'+bytes(range(256))*1100)
    (root/'a'/'x').chmod(0o751)
    (root/'a'/'empty').mkdir()
    (root/'a!').write_bytes(b'')
    (root/'z').write_bytes('测试'.encode())
    (root/'\nmessage').write_bytes(b'\0'*77)
    (root/'雪').write_bytes(b'tiny')
    return root


def args(root):
    return [sys.executable,'-I','-S','-B','-c',out.SEND,str(root)]


def test_independent_bytes(tmp_path):
    src=tree(tmp_path)
    digest=runner.native.tree_hash(src)
    data=sp.check_output(args(src))
    assert b'BINARY' in data
    assert out.verify(src,digest,io.BytesIO(data).read)==digest
    assert out._receive(args(src),src,digest,20)==digest


@pytest.mark.parametrize('which',['header','trailer','size','name','mode','content','extra','truncated',
                                  'unexpected','digest','removed','exec','adddir','renamed','hidden'])
def test_forgery(tmp_path,which):
    src=tree(tmp_path)
    digest=runner.native.tree_hash(src)
    data=sp.check_output(args(src))
    if which=='header':data=b'x'+data[1:]
    if which=='trailer':data=data[:-1]+b'x'
    if which=='size':data=data[:len(out.START)+5]+b'\xff'*8+data[len(out.START)+13:]
    if which=='name':data=data.replace(b'a/x',b'../',1)
    if which=='mode':data=data.replace(b'\x49a/x',b'\x00a/x',1)
    if which=='content':data=data.replace(b'BINARY',b'FORGED',1)
    if which=='extra':data+=b'\0'
    if which=='truncated':data=data[:-1000]
    if which=='unexpected':data=data[:-4]+out.HEADER.pack(b'f',1,0,0)+b'q'+out.END
    if which=='digest':digest='7'*64
    if which=='removed':(src/'a!').unlink()
    if which=='exec':(src/'a/x').chmod(0o600)
    if which=='adddir':(src/'a'/'z').mkdir()
    if which=='renamed':(src/'z').rename(src/'other')
    if which=='hidden':(src/'.extra').touch()
    with pytest.raises(ValueError):out.verify(src,digest,io.BytesIO(data).read)


@pytest.mark.parametrize('which',['link','hard','fifo','setid','root'])
def test_links_and_special_files_fail_closed(tmp_path,which):
    src=tree(tmp_path)
    digest=runner.native.tree_hash(src)
    data=sp.check_output(args(src))
    if which=='link':(src/'l').symlink_to(tmp_path)
    if which=='hard':os.link(src/'a/x',src/'hard')
    if which=='fifo':os.mkfifo(src/'p')
    if which=='setid':(src/'a/x').chmod(0o4755)
    if which=='root':
        (tmp_path/'alternative').symlink_to(src)
        src=tmp_path/'alternative'
    with pytest.raises(ValueError):out.verify(src,digest,io.BytesIO(data).read)
    assert sp.run(args(src),capture_output=True,timeout=10).returncode!=0


@pytest.mark.parametrize('which',['timeout','nonzero','oversize','eof'])
def test_exit_status_and_bounds(tmp_path,which):
    src=tree(tmp_path)
    digest=runner.native.tree_hash(src)
    command=args(src)
    if which=='nonzero':command[-2]+='\nraise SystemExit(12)\n'
    if which=='timeout':command[-2]='import time;time.sleep(20)'
    if which=='oversize':command[-2]='import sys\nwhile True:sys.stdout.buffer.write(b"X"*65536)'
    if which=='eof':command[-2]='pass'
    with pytest.raises(sp.TimeoutExpired if which=='timeout' else ValueError):
        out._receive(command,src,digest,0.2 if which=='timeout' else 10)


@pytest.mark.parametrize('which',['ok','legacy','removed','wrong','mismatch','duplicate','no-import',
                                  'early','late','forged','different','changed','private','not-submission'])
def test_evidence(which):
    h='1'*64
    arm='submission'
    names=list(wr.HOST_STEPS)
    r=dict(workspace_import=h,workspace_readback=out.VERSION,arm=arm,
           empty_anonymous_volume=True,sealed_inputs={'tests':'c'*64},
           workspace={'before':h,'after':h})
    if which=='ok':return wr.validate(arm,r,names)
    if which=='legacy':
        del r['workspace_readback']
        return wr.validate(arm,r,list(wr.STEPS))
    if which=='removed':del r['workspace_readback']
    if which=='wrong':r['workspace_readback']='other'
    if which=='mismatch':names=list(wr.STEPS)
    if which=='duplicate':names.insert(5,names[5])
    if which=='no-import':del r['workspace_import']
    if which=='early':names[5]='cp'
    if which=='late':names[11]='cp'
    if which=='forged':
        arm='nop'
        r={'workspace_readback':out.VERSION}
        names=['run','stop']
    if which=='different':names[5],names[11]=names[11],names[5]
    if which=='changed':r['workspace']['after']='2'*64
    if which=='private':r['private_transfer']=True
    if which=='not-submission':arm='oracle'
    with pytest.raises(ValueError):wr.validate(arm,r,names)


@pytest.mark.parametrize('which',['pilot','both','off','other','arm','extra','bad','link','mode','old'])
def test_scoped_policy(tmp_path,monkeypatch,which):
    d=tmp_path
    for module,name in [(ri,'in'),(wr,'restore'),(out,'readback')]:
        monkeypatch.setattr(module,'POLICY',d/(name+'.json'))
    def put(p,v):
        p.write_text(json.dumps(v))
        p.chmod(0o600)
    put(ri.POLICY,dict(version='sealed-inputs-v1',receipt=str(d/'one'),v2pack=str(d/'two')))
    put(wr.POLICY,dict(version='restore-v1',inputs=package.sha(ri.POLICY)))
    proof=d/'one/receipt32/p19-01-example/submission'
    other=d/'two/v2pack11/p19-02-example/submission'
    for p in (proof,other):p.parent.mkdir(parents=True)
    spec=dict(version=out.VERSION,restore=package.sha(wr.POLICY),lanes=['v2pack'])
    if which=='off':
        assert not out.enabled(proof,'submission')
        return
    if which=='extra':spec.update(other=True)
    if which=='both':spec['lanes'].append('receipt')
    if which=='bad':spec['lanes']=['receipt']
    if which=='old':spec['restore']='0'*64
    put(out.POLICY,spec)
    if which=='mode':out.POLICY.chmod(0o644)
    if which=='link':os.link(out.POLICY,d/'another')
    if which in ('mode','bad','link','extra','old'):
        with pytest.raises(ValueError):out.enabled(other,'submission')
        return
    if which=='other':
        assert not out.enabled(d/'else/receipt32/p19-01-example/submission','submission')
        return
    if which=='arm':
        assert not out.enabled(other,'oracle')
        return
    assert out.enabled(proof,'submission') is (which=='both')
    assert out.enabled(other,'submission')


@pytest.mark.parametrize('which',['ok','cid','scope','log','path','interrupted'])
def test_invocation(tmp_path,monkeypatch,which):
    src=tree(tmp_path)
    digest=runner.native.tree_hash(src)
    cid='e'*64
    proof=tmp_path/'submission'
    proof.mkdir()
    log=proof/'docker.log'
    called=[]
    def receive(cmd,d,h,timeout):
        assert cmd[:7]==['docker','exec','--user','0:0','--workdir','/',cid]
        assert cmd[-7:]==['/usr/bin/python3','-I','-S','-B','-c',out.SEND,'/workspace']
        assert d==src and h==digest and timeout==600
        called.append(True)
        if which=='interrupted':raise RuntimeError('interrupted')
        return digest
    monkeypatch.setattr(out,'_receive',receive)
    key='before'
    if which=='cid':cid='x'*64
    if which=='scope':key='foo'
    if which=='log':log=tmp_path/'log'
    if which=='path':src=src.parent
    def run():return out.readback(cid,{'dir':src,'hash':digest},proof,key,log,600)
    if which=='ok':assert run()==digest
    else:
        with pytest.raises(RuntimeError if which=='interrupted' else ValueError):run()
    if which in ('ok','interrupted'):
        assert called==[True]
        record=json.loads(log.with_suffix('.steps.jsonl').read_text())
        assert record['step']=='restore-read-before'
        assert record['exit_code']==(0 if which=='ok' else None)
        assert not log.exists()
    else:assert not called
