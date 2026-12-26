"""A single local tag, exported from the verified clean image. No pull or push."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess as sp
import tarfile
import tempfile

from . import docker_admission,package
from .package import sha,need

DIGEST=re.compile('sha256:[0-9a-f]{64}')


def validate_manifest(records,sizes,ref,iid):
    """Docker automatic and OCI loaders must select the same single tag, config and layers."""
    def blob(digest):
        need(DIGEST.fullmatch(digest),'invalid content digest')
        return 'blobs/'+digest.replace(':','/')
    def desc(obj):
        path=blob(obj['digest'])
        need(sizes[path]==obj['size'],'incorrect OCI descriptor size')
        return path
    repo,version=ref.rsplit(':',1)
    need(records['oci-layout']=={'imageLayoutVersion':'1.0.0'},'unsupported image layout')
    index=records['index.json']
    need(index['schemaVersion']==2 and len(index['manifests'])==1,'one saved image required')
    pointer=index['manifests'][0]
    meta=pointer['annotations']
    need(meta['io.containerd.image.name']==ref and meta['org.opencontainers.image.ref.name']==version,
         'wrong OCI reference')
    manifest=records[desc(pointer)]
    native=records['manifest.json']
    need(len(native)==1 and native[0]['RepoTags']==[ref] and manifest['schemaVersion']==2 and
         desc(manifest['config'])==native[0]['Config']==blob(iid),'wrong saved image, ID or tag')
    paths=[desc(o) for o in manifest['layers']]
    need(paths==native[0]['Layers'] and paths,'image layers changed')
    remaining={k for k in sizes if k.startswith('blobs/')}-{desc(pointer),blob(iid),*paths}
    if remaining:
        # Docker Engine can include one extra v1 compatibility JSON descriptor per layer.
        # These objects are content-addressed, but not referenced by the OCI manifest.
        need('repositories' in records and len(remaining)==len(paths),'unexpected compatibility metadata')
        chain={}
        for name in remaining:
            desc1=records.get(name)
            need(isinstance(desc1,dict) and
                 set(desc1)<={'id','created','os','parent','architecture','config','container_config'} and
                 desc1.get('os')=='linux' and desc1.get('architecture','amd64')=='amd64' and
                 type(desc1.get('container_config')) is dict and
                 re.fullmatch('[a-f0-9]{64}',desc1.get('id','')) and desc1['id'] not in chain,
                 'undeclared or invalid image blob')
            chain[desc1['id']]=desc1.get('parent')
        heads=set(chain)-set(chain.values())
        need(len(heads)==1,'ambiguous legacy layer chain')
        current=heads.pop()
        while current is not None:
            need(current in chain,'bad legacy layer chain')
            current=chain.pop(current)
        need(not chain and records['repositories'].get(repo,{}).get(version)==paths[-1].split('/')[-1],
             'unlinked legacy metadata')
    config=records[blob(iid)]
    need(config['os']=='linux' and config['architecture']=='amd64' and
         config['config']['WorkingDir']=='/workspace' and not config['config'].get('Volumes') and
         not config['config'].get('Entrypoint'),'unexpected image settings')
    layers=config['rootfs']['diff_ids']
    need([blob(d) for d in layers]==paths,'image layers differ from rootfs')
    legacy=records.get('repositories')
    if legacy is not None:
        need(set(legacy)=={repo} and set(legacy[repo])=={version},'unexpected legacy tag')
    return layers


def scan(path,ref,iid):
    """Validate an uncompressed-layer Docker save inside gzip without extracting anything."""
    need(path.resolve()==path and path.is_file() and path.stat().st_nlink==1 and
         0<path.stat().st_size<=5*1024**3,'unexpected image archive')
    records={}
    sizes={}
    total=0
    with gzip.open(path,'rb') as raw,tarfile.open(fileobj=raw,mode='r|',bufsize=256*1024) as archive:
        for m in archive:
            if m.isdir() and m.name in ('blobs','blobs/sha256'):continue
            total+=m.size
            is_blob=re.fullmatch(r'blobs/sha256/([a-f0-9]{64})',m.name)
            need(m.isfile() and not m.issparse() and m.name not in sizes and len(sizes)<512
                 and total<10*1024**3 and (is_blob or m.name in
                 ('manifest.json','index.json','repositories','oci-layout')),'non-standard image archive')
            sizes[m.name]=m.size
            with archive.extractfile(m) as f:
                if m.size<1024**2:
                    data=f.read()
                    digest=hashlib.sha256(data).hexdigest()
                    if data.startswith((b'{',b'[')):
                        try:records[m.name]=json.loads(data)
                        except (UnicodeError,ValueError):
                            need(is_blob,'invalid image metadata')
                else:
                    need(is_blob,'oversize image metadata')
                    digest=hashlib.file_digest(f,'sha256').hexdigest()
                if is_blob:need(digest==is_blob.group(1),'image blob changed')
        # Force validation of the outer gzip checksum.
        need(not raw.read(1024**2).strip(b'\x00') and not raw.read(1),'extra gzip content')
    return validate_manifest(records,sizes,ref,iid)


def installed(ref):
    """Look up one exact local tag without enumerating the daemon's image store."""
    # A missing ref is the only negative lookup. In particular a timeout, a
    # daemon error, or a malformed ID cannot give us permission to retag.
    result=sp.run(['docker','image','inspect','--format','{{.Id}}',ref],
                  capture_output=True,text=True,timeout=60)
    if result.returncode:
        missing=(f'Error response from daemon: No such image: {ref}',f'Error: No such image: {ref}')
        if result.returncode==1 and not result.stdout.strip() and result.stderr.strip() in missing:
            return None
        result.check_returncode()
    values=result.stdout.splitlines()
    need(len(values)==1 and DIGEST.fullmatch(values[0]),'ambiguous local image')
    return values[0]


def check_id(ref,iid,layers):
    value=sp.check_output(['docker','image','inspect','--format','[{{json .Id}},{{json .RootFS.Layers}}]',ref],
                          timeout=120,text=True)
    need(json.loads(value)==[iid,layers],'different image ID or rootfs after load')


def export_image(path,ref,iid,proof):
    need(DIGEST.fullmatch(iid) and installed(ref) in (None,iid),'tag is already used by another image')
    if not installed(ref):
        sp.run(['docker','image','tag',iid,ref],check=True,timeout=120)
    need(installed(ref)==iid,'tag conflict')
    # No shell pipeline. Both exit statuses are checked and the uncompressed temp file is private.
    with tempfile.TemporaryDirectory(dir=proof) as td:
        raw=Path(td)/'image.tar'
        with (proof/'save.log').open('xb') as log:
            sp.run(['docker','image','save','--output',str(raw),ref],stderr=log,check=True,timeout=1800)
            with path.open('xb') as out:
                if shutil.which('pigz'):
                    sp.run(['pigz','-c','-n','-3','-p','3',str(raw)],stdout=out,stderr=log,check=True,timeout=1800)
                else:
                    with raw.open('rb') as f,gzip.GzipFile(filename='',mode='wb',fileobj=out,
                                                           compresslevel=3,mtime=0) as target:
                        shutil.copyfileobj(f,target,1024**2)
    return sha(path)


def load_image(path,ref,iid,digest,proof,git):
    from . import isolation
    import p19_receive
    need(sha(path)==digest and installed(ref) in (None,iid),'different image file or occupied local tag')
    layers=scan(path,ref,iid)
    with (proof/'load.log').open('x+b') as log:
        docker_admission.run(['docker','image','load','--input',str(path)],log,timeout=1800)
    need(('Loaded image: '+ref) in (proof/'load.log').read_text().splitlines() and sha(path)==digest,
         'load did not restore the expected local tag')
    check_id(ref,iid,layers)
    need(p19_receive.inspect_image(iid)==layers and package.check_image(iid)==git,
         'loaded starting tree differs from the signed workspace')
    isolation.probe(iid,proof/'isolated.json',observation='observation_sha256' in git)
    return dict(image=iid,tag=ref,layers=layers,load=sha(proof/'load.log'),isolation=sha(proof/'isolated.json'))
