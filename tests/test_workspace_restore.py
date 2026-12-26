"""The isolated replay import must not weaken independent readback."""
import io
import json
import os
from pathlib import Path
import sys
import tarfile

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import receiver_restore as wr,receiver_inputs as ri,receiver,package,runner


def fixture(tmp_path,monkeypatch):
    cfg=tmp_path/'inputs.json'
    cfg.write_text(json.dumps(dict(receipt=str(tmp_path/'in'),v2pack=str(tmp_path/'out'),
                                   version='sealed-inputs-v1')))
    cfg.chmod(0o600)
    monkeypatch.setattr(ri,'POLICY',cfg)
    f=tmp_path/'restore.json'
    monkeypatch.setattr(wr,'POLICY',f)
    f.write_text(json.dumps(dict(inputs=package.sha(cfg),version='restore-v1')))
    f.chmod(0o600)
    p=tmp_path/'in/receipt123/p19-03-ex__repo/submission'
    p.parent.mkdir(parents=True)
    src=p.parent/'answer/files/0'
    src.mkdir(parents=True)
    (src/'empty').mkdir()
    (src/'empty').chmod(0o751)
    (src/'-x 你好').write_bytes(b'\x00ABC\n')
    (src/'-x 你好').chmod(0o751)
    (src/'a').mkdir()
    (src/'a'/'x').write_bytes(b'')
    (src/'a'/'x').chmod(0o600)
    (src/('u'*114)).write_bytes(b'long path')
    return p,src


@pytest.mark.parametrize('which',['ok','v2','policy','inputs','unsigned','other','arm','mixed','old'])
def test_scope(tmp_path,monkeypatch,which):
    p,src=fixture(tmp_path,monkeypatch)
    if which=='v2':
        p=tmp_path/'out/v2pack11/p19-10-x__y/submission'
        p.parent.mkdir(parents=True)
    if which=='policy':wr.POLICY.unlink()
    if which=='inputs':ri.POLICY.unlink()
    if which=='unsigned':p=p.with_name('check')
    if which=='other':p=tmp_path/'tmp/receipt5/p19-08-x__y/submission'
    if which=='arm':p=p.with_name('oracle')
    if which=='mixed':p=tmp_path/'in/v2pack1/p19-04-x__y/submission'
    if which=='old':p=p.parent/'nop'
    assert wr.enabled(p,p.name) is (which in ('ok','v2'))


@pytest.mark.parametrize('which',['link','hard','mode','schema','inputs-changed','occupied','rebound'])
def test_policy(tmp_path,monkeypatch,which):
    p,src=fixture(tmp_path,monkeypatch)
    f=wr.POLICY
    if which=='mode':f.chmod(0o644)
    if which=='link':f.rename(tmp_path/'old');f.symlink_to(tmp_path/'old')
    if which=='hard':os.link(f,tmp_path/'alt')
    if which=='schema':f.write_text('{}')
    if which=='inputs-changed':ri.POLICY.write_text(ri.POLICY.read_text()+' ')
    if which=='occupied':p.mkdir()
    if which=='rebound':f.write_text(json.dumps(dict(inputs='a'*64,version='restore-v1')))
    with pytest.raises(ValueError):wr.enabled(p,p.name)


@pytest.mark.parametrize('bad',['symlink','linkdir','hard','fifo','setid','root'])
def test_content(tmp_path,monkeypatch,bad):
    p,src=fixture(tmp_path,monkeypatch)
    if bad=='symlink':(src/'bad').symlink_to('a/x')
    if bad=='linkdir':(src/'new').symlink_to('empty')
    if bad=='hard':os.link(src/'a/x',src/'other')
    if bad=='fifo':os.mkfifo(src/'out')
    if bad=='setid':(src/'a/x').chmod(0o4755)
    if bad=='root':src.rename(src.with_name('tmp'));src.symlink_to('tmp')
    with pytest.raises(ValueError):wr._write(src,io.BytesIO())


@pytest.mark.parametrize('which',['ok','too-large','stderr','wrong-id','wrong-source','log','wrong-arm'])
def test_stream(tmp_path,monkeypatch,which):
    p,src=fixture(tmp_path,monkeypatch)
    answer=dict(dir=src,hash=runner.native.tree_hash(src))
    log=p/'docker.log'
    cid='e'*64
    calls=[]
    def invoke(args,**kw):
        calls.append(args)
        assert args[:7]==['exec','-i','--user','0:0','--workdir','/',cid]
        assert answer['hash'] not in ' '.join(args) and str(src) not in ' '.join(args)
        assert 'mountpoint -q /workspace' in args[-1] and '--keep-old-files' in args[-1]
        assert kw['transfer']==wr.LABEL and kw['log']==log and kw['timeout']==1300
        with tarfile.open(fileobj=kw['stdin'],mode='r:') as tar:
            paths=sorted(str(x.relative_to(src))for x in src.rglob('*'))
            assert sorted(tar.getnames())==paths
            for t in tar:
                f=src/t.name
                assert (t.mode&0o777)==(f.stat().st_mode&0o777)
                assert t.isdir()==f.is_dir()
                if not t.isdir():assert t.isfile() and tar.extractfile(t).read()==f.read_bytes()
        if which=='stderr':raise RuntimeError('interrupted')
    if which=='too-large':monkeypatch.setattr(wr,'LIMIT',4)
    if which=='wrong-id':cid='123'
    if which=='wrong-source':answer['dir']=src.parent
    if which=='log':log=p/'name.log'
    if which=='wrong-arm':p=p.with_name('oracle')
    if which in ('ok','too-large'):
        assert wr.upload(invoke,cid,answer,p,log,1300) is (which=='ok')
    else:
        with pytest.raises(RuntimeError if which=='stderr' else ValueError):
            wr.upload(invoke,cid,answer,p,log,1300)
    assert len(calls)==int(which in ('ok','stderr'))


@pytest.mark.parametrize('which',['legacy','ok','private','storage','unsigned','wrong-arm',
    'before','after','forged','repeat','deleted','missing','cp-before','cp-log','cp-after','mount',
    'misordered','hash','unexpected','no-sealed'])
def test_evidence(which):
    h='1'*64
    s=list(wr.STEPS)
    r=dict(workspace_import=h,workspace={'before':h,'after':h},empty_anonymous_volume=True,
           sealed_inputs={'tests':'c'*64},arm='submission')
    if which=='legacy':return wr.validate('submission',{},['run','cp','stop'])
    if which=='ok':return wr.validate('submission',r,s)
    if which=='private':r['private_transfer']='exec-v1'
    if which=='storage':r['storage_fixture']=True
    if which=='unsigned':r['signable']=False
    if which=='wrong-arm':r['arm']='nop'
    if which in ('before','after'):r['workspace'][which]='2'*64
    if which=='forged':r['workspace_import']='2'*64
    if which=='repeat':s.insert(3,wr.LABEL)
    if which=='deleted':s[2]='cp'
    if which=='missing':del r['workspace_import']
    if which=='mount':r['empty_anonymous_volume']=False
    if which.startswith('cp-'):s.pop({'cp-before':5,'cp-log':10,'cp-after':11}[which])
    if which=='misordered':s[5],s[9]=s[9],s[5]
    if which=='hash':r['workspace_import']='bad'
    if which=='unexpected':s[2]='restore-fixture'
    if which=='no-sealed':del r['sealed_inputs']
    with pytest.raises(ValueError):wr.validate('submission',r,s)
