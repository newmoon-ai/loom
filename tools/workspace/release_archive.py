"""Reversible Harbor v2 metadata projection. Never rewrite a signed source or its rollout."""
from pathlib import Path
import hashlib
import re
import shutil
import tomllib
from . import consumer,package,provenance
from .package import need,sha,read

RUN='rollout/run-001/'
ROLLOUT=tuple(RUN+x for x in ('session.jsonl','submission.tar.gz','verify.json'))
CONTENT=('task.tar','image.tar.gz',*ROLLOUT)
ALL=(*CONTENT,'README.md','task.json','SHA256SUMS')
FORMAT='loom-harbor/v2'


_NUMBER=r'(?:0|[1-9][0-9]*)'
_RELEASE=_NUMBER+r'\.'+_NUMBER+r'\.'+_NUMBER


def version_label(version):
    if version is not None and len(version)<=80 and re.fullmatch(_RELEASE,version):
        return version
    return '版本见 task.json' if version is not None else '未声明版本'


def version_token(version):
    """Harbor's optional version is independent of the internal revision number."""
    need(version is None or (isinstance(version,str) and version),'invalid package version')
    if version_label(version)==version:
        return version.removesuffix('.0.0')
    material=b'none' if version is None else b'str:'+version.encode()
    return 'meta'+hashlib.sha256(material).hexdigest()[:16]


def tag(task,version,original,image):
    need(re.fullmatch(r'p19-(?:0[1-9]|10)-[a-z0-9][a-z0-9_.-]{1,158}',task) and
         re.fullmatch('[a-f0-9]{64}',original) and re.fullmatch('sha256:[a-f0-9]{64}',image),
         'invalid release identity')
    return 'localhost/loom-p19/'+task+':v'+version_token(version)+'-'+original[:16]+'-'+image[7:19]


def bind(data,ref,*,reverse=False):
    key=b'[environment]\n'
    line=('docker_image = "'+ref+'"\n').encode('ascii')
    need(data.count(key)==1 and data.count(line)==int(reverse),'missing or repeated image binding')
    if reverse:
        need(key+line in data,'unexpected image declaration')
        return data.replace(key+line,key,1)
    cfg=tomllib.loads(data.decode('utf-8'))
    need('docker_image' not in cfg['environment'],'already bound')
    raw=data.replace(key,key+line,1)
    cfg['environment']['docker_image']=ref
    need(tomllib.loads(raw.decode('utf-8'))==cfg,'TOML changed outside image binding')
    return raw


def canonical(pkg,archive,ref=None):
    inv=package.check(pkg,image_ref=ref)
    return package.pack(pkg,archive,inv)


def project(src,out,tmp,iid):
    source=consumer.audit(src)
    need(src.name==out.name and source['task']=='terminal-bench/'+src.name and
         out.resolve()==out and not out.exists() and not out.is_relative_to(src),'use a new delivery directory')
    pkg=package.unpack(src/'task.tar',tmp/'original')
    provenance.fields(pkg,required=True)
    name=pkg/'task.toml'
    version=tomllib.loads(name.read_text())['task'].get('version')
    ref=tag(src.name,version,source['archive'],iid)
    need(canonical(pkg,tmp/'original.tar')==source['archive'],'signed tar is not canonical')
    name.write_bytes(bind(name.read_bytes(),ref))
    (out/RUN).mkdir(parents=True,mode=0o755)
    digest=canonical(pkg,out/'task.tar',ref)
    for rel in ROLLOUT:
        shutil.copyfile(src/rel,out/rel)
        need(sha(out/rel)==source['files'][rel],'rollout changed')
    need(digest!=source['archive'],'missing release transformation')
    return ref,source,pkg


def restore(folder,ref,temp):
    """Check both canonical encodings, then validate the exact old quartet, including raw CLI input."""
    pkg=package.unpack(folder/'task.tar',temp/'published',image_ref=ref)
    need(canonical(pkg,temp/'published.tar',ref)==sha(folder/'task.tar'),'non-canonical v2 tar')
    target=temp/'signed'/folder.name
    (target/RUN).mkdir(parents=True)
    for rel in ROLLOUT:
        shutil.copyfile(folder/rel,target/rel)
    path=pkg/'task.toml'
    data=path.read_bytes()
    path.write_bytes(bind(data,ref,reverse=True))
    original=canonical(pkg,target/'task.tar')
    need(original==read(target/RUN/'verify.json')['archive_sha256'],'different signed content')
    source=consumer.audit(target)
    path.write_bytes(data)
    need(source['task']=='terminal-bench/'+folder.name and source['archive']==original,'wrong source identity')
    return source,pkg


def layout(folder):
    need(folder.resolve()==folder and folder.is_dir() and
         {p.relative_to(folder).as_posix() for p in folder.rglob('*')}==
         set(ALL)|{'rollout','rollout/run-001'},'delivery v2 must contain exactly eight files')
    return {f:sha(folder/f) for f in ALL}


def checksums(values):
    return ''.join(values[r]+'  '+r+'\n' for r in CONTENT)


def encoding(data):
    import json
    return (json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False)+'\n').encode()
