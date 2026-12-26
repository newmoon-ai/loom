"""Faster transport for unsignable private samples. Never used by a delivery."""
from pathlib import Path
import os
import re
import stat
import tarfile
import tempfile

from . import package
from .package import need


# Same ordered digest as harbor_once.tree_hash. Run outside the submitted
# interpreter environment and never send the expected digest to the container.
TREE = r"""
import hashlib, json, os, stat, sys
from pathlib import Path
root=Path(sys.argv[1])
digest=hashlib.sha256()
def visit(p):
    state=p.lstat()
    mode=state.st_mode
    if stat.S_ISDIR(mode):
        value='dir'
        bits=0
    elif stat.S_ISREG(mode) and state.st_nlink==1:
        f=hashlib.sha256()
        with p.open('rb') as stream:
            for chunk in iter(lambda:stream.read(1<<20),b''):
                f.update(chunk)
        value=f.hexdigest()
        bits=mode & 0o111
    else:
        raise ValueError('unsupported file in private check')
    row=[str(p.relative_to(root)),value,bits]
    digest.update((json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n').encode())
    if value=='dir':
        for name in sorted(os.listdir(p)):
            visit(p/name)
visit(root)
print(digest.hexdigest())
"""


def write_tree(source,scope,fp):
    """Build a bounded file/directory stream on the host. No inbound tar."""
    need(scope in ('workspace','tests') and source.resolve()==source and source.is_dir(),
         'invalid private transfer root')
    total=0
    with tarfile.open(fileobj=fp,mode='w',format=tarfile.PAX_FORMAT) as tar:
        for path in [source,*sorted(source.rglob('*'))]:
            name=path.relative_to(source)
            if path!=source:package.check_path(str(name))
            target=Path(scope)/name
            state=path.lstat()
            need(path.resolve()==path and not state.st_mode&0o7000,'linked or special path')
            if path==source and scope=='workspace':
                continue  # preserve mount point, chown follows in the original code
            meta=tarfile.TarInfo(str(target))
            meta.mode=stat.S_IMODE(state.st_mode)
            meta.mtime=int(state.st_mtime)
            if stat.S_ISDIR(state.st_mode):
                meta.type=tarfile.DIRTYPE
                tar.addfile(meta)
            else:
                need(stat.S_ISREG(state.st_mode) and state.st_nlink==1,'linked or special file')
                total+=state.st_size
                need(total<package.MAX,'private sample too large')
                meta.size=state.st_size
                with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
                    need(os.path.samestat(state,os.fstat(f.fileno())),'sample changed')
                    tar.addfile(meta,f)
    fp.seek(0)


def command(cid):
    need(re.fullmatch('[a-f0-9]{64}',cid),'bad private container')
    return ['exec','-i','--user','0:0','--workdir','/',cid,'/usr/bin/env','-i',
            'PATH=/usr/local/bin:/usr/bin:/bin','LANG=C.UTF-8']


def upload(invoke,cid,src,scope,run,timeout):
    with package.readback_directory() as folder, tempfile.TemporaryFile(dir=folder) as fp:
        write_tree(src,scope,fp)
        invoke(command(cid)+['tar','--extract','--file=-','--directory=/','--no-same-owner',
                           '--same-permissions','--keep-old-files'],
               log=run,timeout=timeout,stdin=fp,transfer='private-put-'+scope)


def compare(invoke,cid,scope,expected,run,timeout):
    need(scope in ('workspace','tests') and re.fullmatch('[0-9a-f]{64}',expected),'bad digest')
    value=invoke(command(cid)+['python3','-I','-S','-B','-c',TREE,'/'+scope],
                 log=run,timeout=timeout,capture=True,transfer='private-hash-'+scope)
    need(value==expected.encode()+b'\n','private '+scope+' tree changed')
    return expected
