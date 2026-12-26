"""Replay a bounded workspace byte stream against a host-known submission.

Only the station opts in. No path, claimed digest or length from the container
is used for host filesystem access. The verifier still comes from docker cp.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import stat
import struct
import subprocess as sp
import time

from . import package,runner
from .package import need


POLICY=Path(__file__).resolve().parents[1]/'p19-station-readback.json'
VERSION='readback-v1'
START=b'workspace-v1\n'
END=b'end\n'
BLOCK=131072
HEADER=struct.Struct('!cIQB')


def enabled(proof,arm):
    from . import receiver_restore
    if arm!='submission' or not os.path.lexists(POLICY):
        return False
    s=POLICY.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid() and s.st_nlink==1 and
         stat.S_IMODE(s.st_mode)==0o600 and 0<s.st_size<=512 and POLICY.resolve()==POLICY,
         'invalid workspace readback policy')
    if not receiver_restore.enabled(proof,arm):
        return False
    spec=package.read(POLICY)
    need(type(spec) is dict and spec.get('lanes') in (['v2pack'],['v2pack','receipt']) and
         spec==dict(version=VERSION,restore=package.sha(receiver_restore.POLICY),lanes=spec['lanes']),
         'workspace readback policy is not bound to restore')
    return any(re.fullmatch(lane+r'[1-9][0-9]*',proof.parent.parent.name)
               for lane in spec['lanes'])


# No untrusted source on sys.path. Open every component relative to its
# directory descriptor and reject links, special files and changes in flight.
SEND=r'''
import os,stat,sys,struct
out=sys.stdout.buffer
flags=os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK
def identity(s):
    return s.st_dev,s.st_ino,s.st_size,s.st_ctime_ns,s.st_mtime_ns,s.st_mode,s.st_nlink
def check(ok):
    if not ok: raise ValueError('workspace entry changed')
def send(parent,entry,name,device=None):
    old=os.stat(entry,dir_fd=parent,follow_symlinks=False)
    directory=stat.S_ISDIR(old.st_mode)
    check((directory or (stat.S_ISREG(old.st_mode) and old.st_nlink==1)) and not old.st_mode&0o7000)
    check(device is None or device==old.st_dev)
    fd=os.open(entry,flags|(os.O_DIRECTORY if directory else 0),dir_fd=parent)
    try:
        check(identity(os.fstat(fd))==identity(old))
        key=name.encode('utf-8')
        size=0 if directory else old.st_size
        out.write(struct.pack('!cIQB',b'd' if directory else b'f',len(key),size,
                              0 if directory else old.st_mode&0o111))
        out.write(key)
        if directory:
            for child in sorted(os.listdir(fd)):
                send(fd,child,child if name=='.' else name+'/'+child,old.st_dev)
        else:
            while size:
                block=os.read(fd,min(size,131072))
                check(block)
                out.write(block)
                size-=len(block)
            check(not os.read(fd,1))
        check(identity(os.fstat(fd))==identity(old))
        check(identity(os.stat(entry,dir_fd=parent,follow_symlinks=False))==identity(old))
    finally:
        os.close(fd)
out.write(b'workspace-v1\n')
send(None,sys.argv[1],'.')
out.write(b'end\n')
out.flush()
'''


def verify(source,expected,read):
    """Read sizes only from the host, compare every frame and hash on the host."""
    need(source.is_absolute() and source.resolve()==source and source.is_dir() and
         type(expected) is str and re.fullmatch('[a-f0-9]{64}',expected),'invalid expected tree')
    def require(data):
        need(read(len(data))==data,'unexpected workspace stream frame')
    require(START)
    result=hashlib.sha256()
    # DFS in name order equals the part-wise ordering in native.tree_hash.
    # Enumerating explicitly also fails closed on unreadable directories.
    stack=[source]
    while stack:
        path=stack.pop()
        rel=path.relative_to(source).as_posix()
        key=rel.encode('utf-8')
        s=path.lstat()
        directory=stat.S_ISDIR(s.st_mode)
        need((directory or (stat.S_ISREG(s.st_mode) and s.st_nlink==1)) and
             not s.st_mode&0o7000,'invalid host workspace member')
        size=0 if directory else s.st_size
        mode=0 if directory else s.st_mode&0o111
        require(HEADER.pack(b'd' if directory else b'f',len(key),size,mode)+key)
        if directory:
            stack.extend(sorted(path.iterdir(),key=lambda x:x.name,reverse=True))
            digest='dir'
        else:
            value=hashlib.sha256()
            while size:
                count=min(size,BLOCK)
                block=read(count)
                need(len(block)==count,'truncated workspace bytes')
                value.update(block)
                size-=count
            digest=value.hexdigest()
        result.update(runner.native.line([rel,digest,mode]))
    require(END)
    need(read(1)==b'','unexpected trailing workspace bytes')
    actual=result.hexdigest()
    need(actual==expected,'submitted tree changed during readback')
    return actual


def _receive(args,source,expected,timeout):
    """Bound time and memory, even for an oversized or unterminated stream."""
    end=time.monotonic()+timeout
    def remaining():
        seconds=end-time.monotonic()
        if seconds<=0:raise sp.TimeoutExpired(['docker','exec'],timeout)
        return seconds
    with sp.Popen(args,stdin=sp.DEVNULL,stderr=sp.DEVNULL,stdout=sp.PIPE,bufsize=0) as child:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(child.stdout,selectors.EVENT_READ)
                pending=bytearray()
                offset=0
                def take(n):
                    nonlocal offset
                    if offset==len(pending):
                        pending.clear()
                        offset=0
                    elif offset>BLOCK:
                        del pending[:offset]
                        offset=0
                    while len(pending)-offset<n:
                        if not selector.select(remaining()):
                            raise sp.TimeoutExpired(['docker','exec'],timeout)
                        block=os.read(child.stdout.fileno(),BLOCK)
                        if not block:break
                        pending.extend(block)
                    result=bytes(pending[offset:offset+n])
                    offset+=len(result)
                    return result
                value=verify(source,expected,take)
                need(child.wait(timeout=remaining())==0,'workspace readback command failed')
                return value
        finally:
            if child.poll() is None:child.kill()


def readback(cid,answer,proof,key,log,timeout):
    source=answer['dir']
    need(re.fullmatch('[a-f0-9]{64}',cid) and key in ('before','after') and
         source==proof.parent/'answer/files/0' and proof.name=='submission' and
         log==proof/'docker.log','invalid workspace readback target')
    cmd=['docker','exec','--user','0:0','--workdir','/',cid,'/usr/bin/env','-i',
         'PATH=/usr/bin:/bin','LANG=C.UTF-8','/usr/bin/python3','-I','-S','-B',
         '-c',SEND,'/workspace']
    started=time.monotonic()
    rc=None
    try:
        actual=_receive(cmd,source,answer['hash'],timeout)
        rc=0
        return actual
    finally:
        with log.with_suffix('.steps.jsonl').open('a') as out:
            out.write(json.dumps(dict(step='restore-read-'+key,exit_code=rc,
                                     elapsed=round(time.monotonic()-started,3)))+'\n')
