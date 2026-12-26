"""Opt-in transfer of sealed tests and solution to a fresh receiver container.

This is inbound only. Submission restore, the two independent workspace
readbacks and verifier output extraction keep their original transports.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tarfile
import tempfile

from . import package
from .package import need


POLICY=Path(__file__).resolve().parents[1]/'p19-station-inputs.json'
SCOPES=('tests','solution')


def enabled(proof,arm):
    """No policy, no change to default or downstream receiver behavior."""
    if not os.path.lexists(POLICY):
        return False
    s=POLICY.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid() and s.st_nlink==1 and
         stat.S_IMODE(s.st_mode)==0o600 and 0<s.st_size<=2048 and POLICY.resolve()==POLICY,
         'invalid receiver input policy')
    spec=package.read(POLICY)
    need(isinstance(spec,dict) and set(spec)=={'version','receipt','v2pack'} and
         spec['version']=='sealed-inputs-v1','unknown receiver input policy')
    for prefix in ('receipt','v2pack'):
        value=spec[prefix]
        need(type(value) is str and Path(value).is_absolute() and
             str(Path(value))==value and '..' not in Path(value).parts and len(Path(value).parts)>=3,
             'invalid receiver evidence root')
        root=Path(value)
        if not proof.is_relative_to(root):
            continue
        parts=proof.relative_to(root).parts
        if not (len(parts)==3 and re.fullmatch(prefix+r'[1-9][0-9]*',parts[0]) and
                re.fullmatch(r'p19-(?:0[1-9]|10)-[a-z0-9][a-z0-9._-]*',parts[1]) and
                parts[2]==arm and arm in ('submission','oracle','nop')):
            continue
        need(root.resolve(strict=True)==root and proof.parent.resolve(strict=True)==proof.parent
             and not os.path.lexists(proof),'invalid receiver evidence target')
        return True
    return False


# Host and container enumerate the same records including the root and all
# directories. Neither expected data nor host paths reach the container.
TREE=r"""
import hashlib,json,os,stat,sys
from pathlib import Path
root=Path(sys.argv[1])
digest=hashlib.sha256()
def visit(p):
    state=p.lstat()
    if state.st_uid!=0 or state.st_gid!=0:
        raise ValueError('bad input owner')
    directory=stat.S_ISDIR(state.st_mode)
    if directory:
        value='dir'
    elif stat.S_ISREG(state.st_mode) and state.st_nlink==1:
        f=hashlib.sha256()
        with p.open('rb') as stream:
            for chunk in iter(lambda:stream.read(1<<20),b''):
                f.update(chunk)
        value=f.hexdigest()
    else:
        raise ValueError('unexpected input member')
    row=[p.relative_to(root).as_posix(),stat.S_IMODE(state.st_mode),value]
    digest.update((json.dumps(row,ensure_ascii=True,separators=(',',':'))+'\n').encode())
    if directory:
        for name in sorted(os.listdir(p)):
            visit(p/name)
visit(root)
print(digest.hexdigest())
"""


def fingerprint(source,tar=None):
    """Include modes and contents in a deterministic digest of an ordinary tree."""
    scope=source.name
    need(scope in SCOPES and source.resolve()==source and source.is_dir(),'invalid sealed input')
    total=0
    digest=hashlib.sha256()
    def visit(path):
        nonlocal total
        rel=path.relative_to(source)
        if path!=source:package.check_path(rel.as_posix())
        state=path.lstat()
        mode=stat.S_IMODE(state.st_mode)
        need(not mode&0o7000 and path.resolve()==path,'linked or special sealed input')
        entry=tarfile.TarInfo((Path(scope)/rel).as_posix())
        entry.mode=mode
        entry.mtime=int(state.st_mtime)
        directory=stat.S_ISDIR(state.st_mode)
        if directory:
            value='dir'
            entry.type=tarfile.DIRTYPE
            if tar is not None:tar.addfile(entry)
        else:
            need(stat.S_ISREG(state.st_mode) and state.st_nlink==1,'linked or special sealed input')
            total+=state.st_size
            need(total<package.MAX,'sealed inputs too large')
            entry.size=state.st_size
            with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as reader:
                need(os.path.samestat(state,os.fstat(reader.fileno())),'sealed input changed')
                h=hashlib.sha256()
                for chunk in iter(lambda:reader.read(1<<20),b''):h.update(chunk)
                value=h.hexdigest()
                if tar is not None:
                    reader.seek(0)
                    tar.addfile(entry,reader)
                end=os.fstat(reader.fileno())
                need((end.st_size,end.st_mtime_ns,end.st_ctime_ns,end.st_nlink)==
                     (state.st_size,state.st_mtime_ns,state.st_ctime_ns,1),'sealed input changed')
        row=[rel.as_posix(),mode,value]
        digest.update((json.dumps(row,ensure_ascii=True,separators=(',',':'))+'\n').encode())
        if directory:
            for child in sorted(path.iterdir(),key=lambda x:x.name):visit(child)
    visit(source)
    return digest.hexdigest()


def upload(invoke,cid,pkg,scope,log,timeout):
    need(scope in SCOPES and re.fullmatch('[a-f0-9]{64}',cid),'invalid sealed transfer')
    base=['exec','-i','--user','0:0','--workdir','/',cid,'/usr/bin/env','-i',
          'PATH=/usr/bin:/bin','LANG=C.UTF-8']
    with package.readback_directory() as folder, tempfile.TemporaryFile(dir=folder) as fp:
        with tarfile.open(fileobj=fp,mode='w',format=tarfile.PAX_FORMAT) as tar:
            expected=fingerprint(pkg/scope,tar)
        fp.seek(0)
        invoke(base+['/bin/sh','-ec','test ! -e "$1"; test ! -L "$1"; '
                     'exec /usr/bin/tar --extract --file=- --directory=/ --no-same-owner '
                     '--same-permissions --keep-old-files','input','/'+scope],
               log=log,timeout=timeout,stdin=fp,transfer='sealed-put-'+scope)
    actual=invoke(base+['/usr/bin/python3','-I','-S','-B','-c',TREE,'/'+scope],
                  log=log,timeout=timeout,capture=True,transfer='sealed-hash-'+scope)
    need(actual==expected.encode()+b'\n','sealed '+scope+' tree changed')
    return expected


def validate(path,arm,result,names,*,verified_pkg=None):
    """Older receipts use docker cp and have no transfer claims."""
    marked=[s for s in names if s.startswith('sealed-')]
    if not marked and 'sealed_inputs' not in result:return
    scopes=('solution','tests') if arm=='oracle' else ('tests',)
    wanted=[f'sealed-{action}-{scope}' for scope in scopes for action in ('put','hash')]
    hashes=result.get('sealed_inputs')
    need(marked==wanted and type(hashes) is dict and set(hashes)==set(scopes)
         and all(type(h) is str and re.fullmatch('[a-f0-9]{64}',h) for h in hashes.values())
         and not any(s.startswith('private-') for s in names),
         'incomplete sealed input evidence')
    for scope in scopes:
        i=names.index('sealed-put-'+scope)
        program='/tests/test.sh' if scope=='tests' else '/solution/solve.sh'
        need(names[i+1]=='sealed-hash-'+scope and i+1<names.index(program)
             and (arm!='oracle' or scope!='tests' or i>names.index('/solution/solve.sh')),
             'sealed input out of order')
        # A V2 load has no builder tree. Its caller supplies the freshly validated inverse projection.
        pkg=path.parent/'build/unpacked/pkg' if verified_pkg is None else verified_pkg
        src=pkg/scope
        need(fingerprint(src)==hashes[scope],'sealed input evidence changed')
