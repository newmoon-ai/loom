"""Station opt-in must not change the default receiver or the evidence boundary."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import package, receiver, receiver_layer as layer, receiver_output as out
from workspace import receiver_inputs as inp, receiver_restore as wr, receipts

CID='a'*64
IID='sha256:'+'1'*64
DIGEST='3'*64
NAME='p19-05-example'


def put(f,data):
    f.write_text(json.dumps(data))
    f.chmod(0o600)


def setup_case(tmp_path,monkeypatch,kind='receipt'):
    root=tmp_path.resolve()
    for module,name in ((inp,'input'),(wr,'restore'),(out,'readback'),(layer,'layer')):
        monkeypatch.setattr(module,'POLICY',root/(name+'.json'))
    put(inp.POLICY,dict(version='sealed-inputs-v1',receipt=str(root/'receipt'),
                        v2pack=str(root/'v2pack')))
    put(wr.POLICY,dict(version='restore-v1',inputs=package.sha(inp.POLICY)))
    put(out.POLICY,dict(version=out.VERSION,restore=package.sha(wr.POLICY),
                         lanes=['v2pack','receipt']))
    proof=root/kind/(kind+'42')/NAME/'submission'
    src=proof.parent/'answer/files/0'
    src.mkdir(parents=True)
    (src/'solution.txt').write_text('new content')
    spec=dict(version=layer.VERSION,readback=package.sha(out.POLICY),lanes=['05'])
    return proof,dict(dir=src,hash=DIGEST),spec


def launch(proof):
    proof.mkdir()
    put(proof/'docker.request.json',dict(image=IID,label='io.loom.receiver='+'f'*32))


@pytest.mark.parametrize('which',['receipt','v2pack','default','other','lane','big','unselected',
    'extra','old','duplicate','invalid','wrong-root','bad-source','wrong-task','revision',
    'mode','bindings','symlink','readback-off','bad-restore','bad-hash'])
def test_scope_and_binding(tmp_path,monkeypatch,which):
    kind=which if which in ('receipt','v2pack') else 'receipt'
    proof,answer,data=setup_case(tmp_path,monkeypatch,kind)
    arm='submission'
    task='terminal-bench/'+NAME
    if which=='other':arm='oracle'
    if which=='lane':data['lanes']=['01']
    if which=='big':monkeypatch.setattr(layer.private_scratch,'MAX_INPUT',1)
    if which=='unselected':proof=tmp_path.resolve()/'arbitrary'/NAME/'submission'
    if which=='extra':data['other']=1
    if which=='old':data['version']='earlier'
    if which=='duplicate':data['lanes']*=2
    if which=='invalid':data['lanes']=['5']
    if which=='wrong-root':data['lanes']=[]
    if which=='bad-source':answer['dir']=tmp_path.resolve()
    if which=='wrong-task':task='terminal-bench/p19-04-example'
    if which=='revision':data['readback']='e'*64
    if which=='bad-hash':answer['hash']='x'
    if which=='bad-restore':put(wr.POLICY,dict(version='restore-v1',inputs='b'*64))
    if which=='bindings':put(inp.POLICY,dict())
    if which=='readback-off':
        put(out.POLICY,dict(version=out.VERSION,restore=package.sha(wr.POLICY),lanes=['v2pack']))
        data['readback']=package.sha(out.POLICY)
    if which!='default':put(layer.POLICY,data)
    if which=='mode':layer.POLICY.chmod(0o644)
    if which=='symlink':
        dest=layer.POLICY.with_suffix('.other')
        layer.POLICY.rename(dest)
        layer.POLICY.symlink_to(dest)
    if which in ('receipt','v2pack'):
        assert layer.select(proof,arm,answer,task) is True
    elif which in ('default','other','unselected','lane','big','readback-off'):
        assert layer.select(proof,arm,answer,task) is False
    else:
        with pytest.raises(ValueError):
            layer.select(proof,arm,answer,task)


@pytest.mark.parametrize('which',['ok','replay','extra','nonzero','wrong-label','cid','image'])
def test_one_launch_one_confirmation(tmp_path,monkeypatch,which):
    proof,answer,_=setup_case(tmp_path,monkeypatch)
    launch(proof)
    if which=='wrong-label':put(proof/'docker.request.json',dict(image=IID,label='other'))
    called=[]
    def invoke(cmd,**kwargs):
        called.append(cmd)
        assert kwargs==dict(log=proof/'docker.log',timeout=123,capture=True,transfer=layer.STEP)
        assert cmd[:6]==['exec','--user','0:0','--workdir','/',CID]
        assert cmd[6:12]==layer.EXEC
        script=cmd[12]
        assert 'find -P /workspace -xdev -depth -mindepth 1 -delete' in script
        for guard in ('/.dockerenv','/proc/self/mountinfo','/solution','test ! -L /workspace'):
            assert script.index(guard)<script.index('find -P')
        if which=='nonzero':raise ValueError('exec failed')
        if which=='replay':return b'0'*64+b'\n'
        return cmd[-1].encode()+b'\n'+(b'\n' if which=='extra' else b'')
    if which=='ok':
        info=layer.clear(invoke,proof,CID,IID,DIGEST,123)
        assert info==layer.metadata(proof,CID,IID,DIGEST)
        assert layer.metadata(proof,CID,IID,'e'*64)['clear']!=info['clear']
    else:
        with pytest.raises(ValueError):
            layer.clear(invoke,proof,'fail' if which=='cid' else CID,
                        'sha256:'+'e'*64 if which=='image' else IID,DIGEST,123)
    assert len(called)==int(which not in ('wrong-label','cid','image'))


def test_restore_never_clears_a_second_time(tmp_path,monkeypatch):
    proof,answer,_=setup_case(tmp_path,monkeypatch)
    launch(proof)
    def invoke(cmd,**kwargs):
        assert kwargs['transfer']==wr.LABEL and kwargs['stdin'].read(1)
        assert cmd[0]=='exec' and cmd[6]==CID
        script=cmd[-1]
        assert 'find ' not in script and 'mountpoint -q' not in script
        assert script.index('/proc/self/mountinfo')<script.index('ls -Aq')<script.index('/usr/bin/tar')
        assert '--keep-old-files' in script and '--no-same-owner' in script
    assert wr.upload(invoke,CID,answer,proof,proof/'docker.log',123,layer=True)


def record(proof):
    claim=layer.metadata(proof,CID,IID,DIGEST)
    names=list(wr.HOST_STEPS)
    names[1]=layer.STEP
    result=dict(arm='submission',container=CID,image=IID,sealed_inputs={'tests':'4'*64},
                workspace=dict(before=DIGEST,after=DIGEST),empty_anonymous_volume=False,
                workspace_layer=claim,workspace_readback=out.VERSION,workspace_import=DIGEST)
    return result,names


@pytest.mark.parametrize('which',['ok','no-claim','volume','mix','blind','no-tests','no-import',
    'layer-only','oracle','old','non-signing','scratch','private','logs','fixture','identity',
    'claim','binding','host-cp','failed-exec','no-path','wrong-log','after','injected','image',
    'wrong-container','wrong-hash','changed-request','request-missing','legacy','second-clear'])
def test_complete_evidence(tmp_path,monkeypatch,which):
    proof,_,_=setup_case(tmp_path,monkeypatch)
    launch(proof)
    r,n=record(proof)
    if which=='legacy':
        del r['workspace_layer']
        r['empty_anonymous_volume']=True
        wr.validate('submission',r,wr.HOST_STEPS)
        return
    if which=='no-claim':del r['workspace_layer']
    if which=='volume':r['empty_anonymous_volume']=True
    if which=='mix':n[1]='exec'
    if which=='blind':del r['workspace_readback']
    if which=='no-tests':del r['sealed_inputs']
    if which=='no-import':del r['workspace_import']
    if which=='layer-only':r={'workspace_layer':r['workspace_layer']}
    if which=='oracle':r['arm']='oracle'
    if which=='old':r['workspace_layer']['version']='0'
    if which=='non-signing':r['signable']=False
    if which=='scratch':r['private_storage']='tmpfs'
    if which=='private':r['private_transfer']=True
    if which=='logs':r['private_logs']='old'
    if which=='fixture':r['storage_fixture']=True
    if which=='identity':r['workspace_layer']['container']='3'*64
    if which=='claim':r['workspace_layer']['clear']='f'*64
    if which=='binding':r['workspace_layer']['unknown']=1
    if which=='host-cp':n[5]='cp'
    if which=='failed-exec':n.pop(1)
    if which=='no-path':proof=None
    if which=='wrong-log':n[10]='restore-read-before'
    if which=='after':r['workspace']['after']='1'*64
    if which=='injected':n.insert(1,'exec')
    if which=='image':r['image']='sha256:'+'f'*64
    if which=='wrong-container':r['container']='f'*64
    if which=='wrong-hash':r['workspace_import']='2'*64
    if which=='second-clear':n.insert(2,layer.STEP)
    if which=='changed-request':put(proof/'docker.request.json',dict(image=IID,label='io.loom.receiver='+'1'*32))
    if which=='request-missing':(proof/'docker.request.json').unlink()
    if which=='ok':return wr.validate('submission',r,n,proof=proof)
    with pytest.raises((ValueError,FileNotFoundError)):
        wr.validate('submission',r,n,proof=proof)
