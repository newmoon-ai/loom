"""V2 acceptance tests. The small local image fixture only exercises metadata validation."""
from pathlib import Path
import hashlib
import io
import json
import sys
import tarfile
import tomllib

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import package,scaffold
from workspace import release_archive as arc,release_image as img
import p19_receive


ID='p19-01-one__demo'
H='1'*64
IID='sha256:'+'f'*64
REF=arc.tag(ID,'1.0.0',H,IID)


@pytest.mark.parametrize('version',['1.0.0','1.5.0','1.0.4','1.0.5','2.1.3-rc+4','0.0.0'])
def test_one_reversible_environment_line_and_no_change_to_signed_bytes(tmp_path,version):
    p=tmp_path/'pkg'
    info=dict(pipeline='01-bugfix',repo='one__demo',dockerfile_sha256=H)
    scaffold.init(p,tmp_path/ID,info,'v1')
    work=p/'environment/workspace'
    (work/'file with space').write_text('code')
    for name in ('task.toml','instruction.md','LICENSE.md','solution/solve.sh','tests/checks.py'):
        f=p/name
        f.write_text(f.read_text().replace('P19_REPLACE_ME','unit test only'))
    (work.parent/'Dockerfile').write_text(package.recipe(work,H))
    cfg=p/'task.toml'
    cfg.write_text(cfg.read_text().replace('version = "1.0.0"',f'version = "{version}"'))
    assert tomllib.loads(cfg.read_text())['task']['version']==version
    orig=tmp_path/'orig.tar'
    old=arc.canonical(p,orig)
    ref=arc.tag(ID,version,old,IID)
    assert ':v'+arc.version_token(version)+'-' in ref
    before=cfg.read_bytes()
    after=arc.bind(before,ref)
    cfg.write_bytes(after)
    assert after.splitlines()[after.splitlines().index(b'[environment]')+1]==f'docker_image = "{ref}"'.encode()
    assert after.count(b'\n')==before.count(b'\n')+1
    assert tomllib.loads(after.decode())['environment']['docker_image']==ref
    with pytest.raises(ValueError):package.check(p)
    with pytest.raises(ValueError):package.check(p,info,ID,image_ref=ref)
    with pytest.raises(ValueError):package.check(p,image_ref=ref[:-1]+'0')
    v2=tmp_path/'task.tar'
    assert arc.canonical(p,v2,ref)!=old
    assert p19_receive.reference(v2)==ref and p19_receive.reference(orig) is None
    with pytest.raises(ValueError):package.unpack(v2,tmp_path/'wrong')
    restored=package.unpack(v2,tmp_path/'out',image_ref=ref)
    file=restored/'task.toml'
    file.write_bytes(arc.bind(file.read_bytes(),ref,reverse=True))
    assert file.read_bytes()==before
    assert arc.canonical(restored,tmp_path/'restored.tar')==old
    assert orig.read_bytes()==(tmp_path/'restored.tar').read_bytes()


def test_independent_task_versions_are_safe_for_tags_and_readmes():
    assert REF==f'localhost/loom-p19/{ID}:v1-{H[:16]}-{IID[7:19]}'
    assert arc.version_token('1.0.4')=='1.0.4'
    assert arc.version_token('1.5.0')=='1.5.0'
    special=['1.0.4+local','a/b:c','9'*100+'.0.0',None,'版本 3','x\n# note']
    tokens={arc.version_token(v) for v in special}
    assert len(tokens)==len(special)
    assert all(v.startswith('meta') and len(v)==20 and v.isalnum() for v in tokens)
    assert all(v!=arc.version_label(v) for v in special)
    for value in (0,False,{},''):
        with pytest.raises(ValueError):arc.tag(ID,value,H,IID)


def test_extra_wrong_or_misplaced_reference_fails_closed():
    raw=b'[environment]\ncpus = 1\n'
    stamped=arc.bind(raw,REF)
    with pytest.raises(ValueError):arc.bind(stamped,REF)
    with pytest.raises(ValueError):arc.bind(stamped,REF+'a',reverse=True)
    with pytest.raises(ValueError):arc.bind(stamped.replace(b'[environment]\n',raw),REF,reverse=True)
    with pytest.raises(ValueError):arc.bind(raw+raw,REF)
    with pytest.raises(ValueError):arc.bind(raw+b'docker_image="elsewhere"\n',REF)
    with pytest.raises(ValueError):arc.tag('../outside','1.0.0',H,IID)


def test_eight_files_and_exact_five_line_checksums(tmp_path):
    d=tmp_path/ID
    (d/arc.RUN).mkdir(parents=True)
    for f in arc.ALL:(d/f).write_text(f)
    values=arc.layout(d)
    lines=arc.checksums(values)
    assert len(lines.encode())==444 and len(lines.splitlines())==5
    assert [s.split('  ')[1] for s in lines.splitlines()]==[
        'task.tar','image.tar.gz',arc.RUN+'session.jsonl',arc.RUN+'submission.tar.gz',arc.RUN+'verify.json']
    (d/'extra').mkdir()
    with pytest.raises(ValueError):arc.layout(d)
    (d/'extra').rmdir()
    (d/'image.tar.gz').unlink()
    with pytest.raises(ValueError):arc.layout(d)
    (d/'image.tar.gz').symlink_to(d/'task.tar')
    with pytest.raises(ValueError):arc.layout(d)


def image_fixture(tmp_path,problem):
    entries={}
    def write(name,obj):
        entries[name]=json.dumps(obj).encode()
    def blob(data):
        by=data if type(data)==bytes else json.dumps(data).encode()
        digest=hashlib.sha256(by).hexdigest()
        path='blobs/sha256/'+digest
        entries[path]=by
        return path,dict(digest='sha256:'+digest,size=len(by))
    path,layer=blob(b'fixture')
    config,descriptor=blob(dict(os='linux',architecture='amd64',config=dict(WorkingDir='/workspace'),
                     rootfs=dict(diff_ids=[IID if problem=='layers' else layer['digest']])))
    _,pointer=blob(dict(schemaVersion=2,config=descriptor,layers=[layer]))
    repo,version=REF.rsplit(':',1)
    pointer['annotations']={'io.containerd.image.name':REF,'org.opencontainers.image.ref.name':version}
    write('index.json',dict(schemaVersion=2,manifests=[pointer]*(2 if problem=='second' else 1)))
    write('oci-layout',dict(imageLayoutVersion='1.0.0'))
    write('manifest.json',[dict(Config=config,Layers=[path],RepoTags=[REF+'a' if problem=='tag' else REF])])
    write('repositories',{repo:{version:'test'}})
    if problem=='hash':entries[path]=b'damaged'
    if problem=='extra':entries['other']=b'no'
    if problem=='unused':blob(b'undeclared layer')
    out=tmp_path/'image.tar.gz'
    with tarfile.open(out,'w:gz') as f:
        for name,value in entries.items():
            entry=tarfile.TarInfo(name)
            entry.size=len(value)
            f.addfile(entry,io.BytesIO(value))
            if problem=='duplicate' and name=='index.json':f.addfile(entry,io.BytesIO(value))
    return out,descriptor['digest'],layer['digest']


def test_docker_and_oci_refer_to_same_single_saved_image(tmp_path):
    file,ident,layer=image_fixture(tmp_path,'clean')
    assert img.scan(file,REF,ident)==[layer]
    with pytest.raises(ValueError):img.scan(file,REF,IID)
    with pytest.raises(ValueError):img.scan(file,REF+'2',ident)


@pytest.mark.parametrize('bad',['tag','layers','second','hash','extra','duplicate','unused','occupied','sum'])
def test_reject_before_loading_changed_or_ambiguous_image(tmp_path,bad,monkeypatch):
    file,ident,_=image_fixture(tmp_path,bad)
    monkeypatch.setattr(img,'installed',lambda ref:IID if bad=='occupied' else None)
    monkeypatch.setattr(img.sp,'run',lambda *a,**kw:pytest.fail('attempted to load'))
    with pytest.raises(ValueError):
        img.load_image(file,REF,ident,H if bad=='sum' else package.sha(file),tmp_path,{})
    assert not (tmp_path/'load.log').exists()

@pytest.mark.parametrize('mode',['docker-load','force-build'])
def test_arm_progress_never_corrupts_delivery_json(tmp_path,monkeypatch,capsys,mode):
    from workspace import release
    folder=tmp_path/ID
    pkg=tmp_path/'pkg'
    proof=tmp_path/'proof'
    proof.mkdir()
    (proof/'isolated.json').write_text('{}')
    (folder/arc.RUN).mkdir(parents=True)
    (folder/arc.RUN/'verify.json').write_text(json.dumps(dict(task_checksum=H,workspace_sha256=H)))
    source=dict(task=ID,archive=H,trial='real-trial-id')
    obs={arm:dict(passed=int(arm!='nop'),tests=1,reward=int(arm!='nop'))
         for arm in ('submission','oracle','nop')}
    card=dict(docker_image=REF,docker_image_id=IID,image_sha256=H,task_sha256=H,controls=obs)
    mock=dict(task=ID,archive_sha256=H,git={},image=IID,no_cache=True,loaded=True,started=True)
    monkeypatch.setattr(release.package,'git_proof',lambda *a:{})
    monkeypatch.setattr(release.images,'load_image',lambda *a:mock)
    monkeypatch.setattr(release.isolation,'probe',lambda *a,**kw:None)
    monkeypatch.setattr(release.runner,'unpack_workspace',
        lambda *args: (dict(task_checksum=H,trial=source['trial']),{'/workspace':H}))
    def check(pkg,iid,arm,dst,answer):
        dst.mkdir()
        (dst/'observed.json').write_text(json.dumps(obs[arm]))
        return obs[arm]
    monkeypatch.setattr(release.receiver,'check_in_container',check)
    monkeypatch.setattr(release.receiver,'check_results',lambda *a:None)
    result=release.assess(folder,pkg,proof,source,card,build=mock if mode=='force-build' else None)
    print(json.dumps(result,sort_keys=True))
    output=capsys.readouterr()
    assert json.loads(output.out)==result
    assert output.err.splitlines()==[f"{ID} {mode} {arm} {v['passed']} / 1" for arm,v in obs.items()]


@pytest.mark.parametrize('fail',[False,True])
def test_release_stages_atomically_and_discards_scratch(tmp_path,monkeypatch,fail):
    from workspace import release as r
    src=tmp_path/'signed'/ID
    dst=tmp_path/'final'/ID
    proof=tmp_path/'checks'
    receipt=tmp_path/'receipts'
    scratch=tmp_path/'scratch'
    scratch.mkdir(mode=0o700)
    monkeypatch.setattr(r.tempfile,'tempdir',str(scratch))
    seen=[]
    def project(source,staging,tmp,iid):
        assert source==src and iid==IID and staging.name==ID
        assert staging.is_relative_to(dst.parent) and tmp.parent.parent==scratch
        assert tmp.parent.stat().st_mode & 0o777==0o700
        tmp.mkdir()
        staging.mkdir(parents=True)
        (staging/'task.tar').write_bytes(b'fixture')
        seen.append((staging,tmp))
        return REF,{},tmp
    def validate(folder,tmp,scan):
        assert folder==seen[0][0] and tmp.parent==seen[0][1].parent
        assert tmp!=seen[0][1] and seen[0][1].exists()
        tmp.mkdir()
        return dict(source={},card={},files={}),tmp
    def assess(folder,pkg,*args,**kwargs):
        assert pkg.is_dir() and not dst.exists() and folder==seen[0][0]
        if fail:raise ValueError('injected replay failure')
        return dict(mode='docker-load')
    monkeypatch.setattr(r.receipts,'recheck',lambda *a,**kw:dict(image=IID,receipt=H))
    monkeypatch.setattr(r,'read',lambda f:{})
    monkeypatch.setattr(r.docs,'score',lambda _: {})
    monkeypatch.setattr(r.arc,'project',project)
    monkeypatch.setattr(r.images,'export_image',lambda *a:None)
    monkeypatch.setattr(r,'build_docs',lambda *a:({},{}))
    monkeypatch.setattr(r,'validate',validate)
    monkeypatch.setattr(r,'assess',assess)
    monkeypatch.setattr(r.arc,'layout',lambda _: {})
    if fail:
        with pytest.raises(ValueError,match='injected replay failure'):
            r.export(src,dst,receipt,proof)
        assert not list(dst.parent.iterdir()) and not (proof/'delivery.json').exists()
    else:
        record=r.export(src,dst,receipt,proof)
        assert (dst/'task.tar').read_bytes()==b'fixture' and list(dst.parent.iterdir())==[dst]
        assert json.loads((proof/'delivery.json').read_text())==record
    assert len(seen)==1 and not list(scratch.iterdir())

def test_installed_is_an_exact_local_lookup(monkeypatch):
    def inspect(args,**kw):
        assert args==['docker','image','inspect','--format','{{.Id}}',REF]
        assert kw==dict(capture_output=True,text=True,timeout=60)
        return img.sp.CompletedProcess(args,0,IID+'\n','')
    monkeypatch.setattr(img.sp,'run',inspect)
    assert img.installed(REF)==IID


@pytest.mark.parametrize('prefix',['Error response from daemon: ','Error: '])
def test_installed_accepts_only_absence_of_this_tag(monkeypatch,prefix):
    monkeypatch.setattr(img.sp,'run',lambda cmd,**kw:img.sp.CompletedProcess(
        cmd,1,'\n',prefix+'No such image: '+REF+'\n'))
    assert img.installed(REF) is None


@pytest.mark.parametrize('text',['','\n',IID+'\n'+IID+'\n','sha256:ff',IID+' ','[]','<no value>'])
def test_installed_rejects_bad_success(monkeypatch,text):
    monkeypatch.setattr(img.sp,'run',lambda cmd,**kw:img.sp.CompletedProcess(cmd,0,text,''))
    with pytest.raises(ValueError):
        img.installed(REF)


@pytest.mark.parametrize('rc,out,err',[
    (1,'','no daemon'),
    (1,'',''),
    (1,'','Error: No such image: '+REF+'-other'),
    (1,'','Error: No such image: '+REF+'\nconnection lost'),
    (1,IID,'Error: No such image: '+REF),
    (2,'','Error: No such image: '+REF),
    (125,'','Error response from daemon: No such image: '+REF),
])
def test_uncertain_lookup_does_not_authorize_retag(monkeypatch,tmp_path,rc,out,err):
    calls=[]
    def inspect(args,**kw):
        calls.append(args[2])
        return img.sp.CompletedProcess(args,rc,out,err)
    monkeypatch.setattr(img.sp,'run',inspect)
    with pytest.raises(img.sp.CalledProcessError):
        img.export_image(tmp_path/'image.tar.gz',REF,IID,tmp_path)
    assert calls==['inspect']


def test_lookup_timeout_fails_closed(monkeypatch,tmp_path):
    def timeout(cmd,**kw):
        assert cmd[2]=='inspect'
        raise img.sp.TimeoutExpired(cmd,kw['timeout'])
    monkeypatch.setattr(img.sp,'run',timeout)
    with pytest.raises(img.sp.TimeoutExpired):
        img.export_image(tmp_path/'image.tar.gz',REF,IID,tmp_path)
