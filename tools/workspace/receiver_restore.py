"""Station-only import into an empty replay volume or verified fresh layer.

An optional second policy enables framed host readbacks of the submitted
workspace. The verifier directory always uses a separate docker cp.
"""
import os
from pathlib import Path
import re
import stat
import tarfile
import tempfile

from . import package,receiver_inputs
from .package import need


POLICY=Path(__file__).resolve().parents[1]/'p19-station-restore.json'
LIMIT=256*1024**2
LABEL='restore-put-workspace'
STEPS=['run','exec',LABEL,'exec','exec','cp','exec','sealed-put-tests',
       'sealed-hash-tests','/tests/test.sh','cp','cp','stop']
HOST_STEPS=STEPS.copy()
HOST_STEPS[5]='restore-read-before'
HOST_STEPS[11]='restore-read-after'


def enabled(proof,arm):
    if arm!='submission' or not os.path.lexists(POLICY):
        return False
    s=POLICY.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid() and s.st_nlink==1 and
         stat.S_IMODE(s.st_mode)==0o600 and 0<s.st_size<=512 and POLICY.resolve()==POLICY,
         'invalid workspace import policy')
    if not receiver_inputs.enabled(proof,arm):
        return False
    need(package.read(POLICY)==dict(version='restore-v1',inputs=package.sha(receiver_inputs.POLICY)),
         'workspace import policy is not bound to sealed inputs')
    return True


def _write(source,fp):
    """Emit only plain directories and files. Oversize trees keep the original transport."""
    need(source.is_absolute() and source.resolve()==source and source.is_dir(),
         'invalid submitted workspace')
    total=0
    with tarfile.open(fileobj=fp,mode='w',format=tarfile.PAX_FORMAT) as tar:
        for path in sorted(source.rglob('*')):
            name=path.relative_to(source)
            need(name.parts and not name.is_absolute() and '..' not in name.parts and
                 path.resolve()==path,'linked workspace entry')
            state=path.lstat()
            need(not state.st_mode&0o7000,'special workspace mode')
            entry=tarfile.TarInfo(name.as_posix())
            entry.mode=stat.S_IMODE(state.st_mode)
            entry.mtime=int(state.st_mtime)
            if stat.S_ISDIR(state.st_mode):
                entry.type=tarfile.DIRTYPE
                tar.addfile(entry)
            else:
                need(stat.S_ISREG(state.st_mode) and state.st_nlink==1,'unsupported workspace entry')
                total+=state.st_size
                if total>LIMIT or fp.tell()+state.st_size>LIMIT:
                    return False
                entry.size=state.st_size
                with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as reader:
                    need(os.path.samestat(state,os.fstat(reader.fileno())),'workspace file replaced')
                    tar.addfile(entry,reader)
                    end=os.fstat(reader.fileno())
                    need((end.st_size,end.st_mtime_ns,end.st_ctime_ns,end.st_nlink)==
                         (state.st_size,state.st_mtime_ns,state.st_ctime_ns,1),'workspace changed')
            if fp.tell()>LIMIT:
                return False
    if fp.tell()>LIMIT:
        return False
    fp.seek(0)
    return True


def upload(invoke,cid,answer,proof,log,timeout,*,layer=False):
    source=answer['dir']
    need(re.fullmatch('[a-f0-9]{64}',cid) and re.fullmatch('[a-f0-9]{64}',answer['hash']) and
         source==proof.parent/'answer/files/0' and proof.name=='submission' and
         log==proof/'docker.log','invalid workspace import target')
    with package.readback_directory() as folder, tempfile.TemporaryFile(dir=folder) as fp:
        if not _write(source,fp):
            return False
        guard='test ! -L /workspace; mountpoint -q /workspace; '
        if layer:
            from .receiver_layer import BARRIER
            guard=BARRIER
        invoke(['exec','-i','--user','0:0','--workdir','/',cid,'/usr/bin/env','-i',
                'PATH=/usr/bin:/bin','LANG=C.UTF-8','/bin/sh','-ec',
                guard +
                'entries=$(LC_ALL=C ls -Aq /workspace); test -z "$entries"; '
                'exec /usr/bin/tar --extract --file=- --directory=/workspace --no-same-owner '
                '--same-permissions --keep-old-files --delay-directory-restore'],
               log=log,timeout=timeout,stdin=fp,transfer=LABEL)
    return True


def validate(arm,result,names,*,proof=None):
    layer='workspace_layer' in result
    if (not layer and 'workspace_import' not in result and 'workspace_readback' not in result and
            not any(s.startswith('restore-') for s in names)):
        return
    sequence=STEPS
    if 'workspace_readback' in result:
        from .receiver_output import VERSION
        need(result['workspace_readback']==VERSION,'invalid workspace readback marker')
        sequence=HOST_STEPS
    if layer:
        from . import receiver_layer
        need(sequence is HOST_STEPS,'layer restore requires an independent readback')
        sequence=HOST_STEPS.copy()
        sequence[1]=receiver_layer.STEP
        receiver_layer.validate(proof,result)
    marker=result.get('workspace_import')
    need(arm=='submission' and result.get('arm')==arm and names==sequence and
         result.get('empty_anonymous_volume') is (not layer) and 'sealed_inputs' in result and
         not any(k in result for k in ('signable','private_transfer','storage_fixture')) and
         isinstance(marker,str) and re.fullmatch('[a-f0-9]{64}',marker) and
         result.get('workspace')==dict(before=marker,after=marker),
         'incomplete workspace import evidence')
