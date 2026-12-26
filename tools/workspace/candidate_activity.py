"""Summarize bounded private candidate run records without reading commands into a report."""
from collections import Counter
import hashlib
from itertools import islice
import os
import re
import stat

from .selftest_time import _directory

_MAX_CHILDREN = 96
_MAX_RECORDS = 256
_MAX_BYTES = 8192
_END = re.compile(rb'test_sh_rc=([0-9]{1,3}) secs=([0-9]{1,5})(?: reward=[01](?:[.][0-9]+)?)?')


def _names(root, parts, limit):
    try:
        with _directory(root,*parts) as fd, os.scandir(fd) as items:
            entries=list(islice(items,limit+1))
            if len(entries)>limit:raise ValueError('directory limit')
            names=[e.name for e in entries if e.is_dir(follow_symlinks=False)]
    except FileNotFoundError:
        return []
    return sorted(names)


def _closed(root,parts):
    def identity(st):
        return st.st_ino,st.st_dev,st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_nlink
    with _directory(root,*parts) as d:
        path='run.txt'
        before=os.stat(path,dir_fd=d,follow_symlinks=False)
        if (not stat.S_ISREG(before.st_mode) or before.st_uid!=os.getuid() or
                before.st_nlink!=1 or before.st_size>_MAX_BYTES):
            raise ValueError('unexpected candidate record')
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=d)
        with os.fdopen(fd,'rb') as f:
            if identity(os.fstat(f.fileno()))!=identity(before):raise ValueError('record moved')
            data=f.read(_MAX_BYTES+1)
            if (len(data)!=before.st_size or identity(os.fstat(f.fileno()))!=identity(before)
                    or identity(os.stat(path,dir_fd=d,follow_symlinks=False))!=identity(before)):
                raise ValueError('record changed')
    if not data.endswith(b'\n'):return None
    lines=data.splitlines()
    if not lines or any(_END.fullmatch(s) for s in lines[:-1]):raise ValueError('multiple endings')
    m=_END.fullmatch(lines[-1])
    if not m:return None
    if int(m[1])>255 or int(m[2])>=86400:raise ValueError('invalid range')
    return before.st_mtime,int(m[1]),int(m[2]),hashlib.sha256(data).digest()


def observe(line,stage,role,prior=None):
    """Report a separate observation only, never infer an official result."""
    if not isinstance(stage,str) or not re.fullmatch('d[1-9][0-9]{0,5}',stage):return None
    if role not in ('author','reviewer'):return None
    base=('work','probe') if role=='author' else ('review','ws')
    counts=Counter()
    stamp=None
    evidence=hashlib.sha256()
    try:
        subdirs=_names(line,base,_MAX_CHILDREN)
        roots=[base]+[base+(s,) for s in subdirs if s!='evidence']
        inspected=0
        for parent in roots:
            path=parent+('evidence',stage)
            for name in _names(line,path,_MAX_RECORDS-inspected):
                inspected+=1
                try:
                    record=_closed(line,path+(name,))
                except FileNotFoundError:
                    continue
                except (OSError,ValueError):
                    counts['unknown']+=1
                    continue
                if record is None:
                    counts['unfinished']+=1
                    continue
                when,rc,seconds,digest=record
                evidence.update(os.fsencode('/'.join(path+(name,)))+b'\0'+digest)
                counts['closed']+=1
                counts['nonzero_exit']+=int(rc!=0)
                counts['reported_seconds']+=seconds
                stamp=when if stamp is None else max(stamp,when)
    except ValueError:
        counts['limited']+=1
    except OSError:
        counts['unknown']+=1
    result=dict(stage=stage,role=role,counts=dict(counts),last_close_mtime=stamp,
                sha256=evidence.hexdigest(),change='first_sample')
    if counts['unknown'] or counts['limited']:
        result['change']='read_again'
    elif prior and (prior.get('stage'),prior.get('role'))==(stage,role):
        old=prior.get('counts') or {}
        n=counts['closed']-old.get('closed',0)
        if n<0 or old.get('unknown') or old.get('limited'):result['change']='read_again'
        elif n>0:
            result.update(change='added',net_closed=n)
        elif result['sha256']!=prior.get('sha256'):result['change']='changed'
        else:result['change']='unchanged'
    return result
