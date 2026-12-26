"""Read existing private container timers. These observations cannot establish a grade."""
from collections import Counter
from contextlib import contextmanager
import hashlib
from itertools import islice
import json
import math
import os
import re
import stat


_PROBES = re.compile(
    r'(?:direct-v[1-9][0-9]*-[0-9a-f]{64}(?:-storage)?|'
    r'example-v[1-9][0-9]*-[0-9a-f]{64}-[0-9a-f]{64}(?:-owner)?(?:-readback)?)'
)
_TIMERS = {'run':'start', 'stop':'stop', 'cp':'copy', 'exec':'setup',
           'private-read-logs':'copy',
           'private-put-workspace':'copy', 'private-put-tests':'copy',
           'private-hash-workspace':'copy', 'private-hash-tests':'copy',
           '/solution/solve.sh':'solution', '/tests/test.sh':'judge'}
_LIMIT = 65536
_MAX_ENTRIES = 2048


@contextmanager
def _directory(root, *parts):
    """Walk relative paths through open descriptors. Never follow a probe link."""
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        for name in parts:
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _timer(line, base, name, arm):
    with _directory(line, *base, name, arm) as folder:
        filename = 'docker.steps.jsonl'
        before = os.stat(filename, dir_fd=folder, follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or before.st_size>_LIMIT:
            raise ValueError('unsafe timer')
        raw = os.open(filename,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=folder)
        with os.fdopen(raw,'rb') as f:
            def key(st):
                return st.st_ino,st.st_dev,st.st_mtime_ns,st.st_ctime_ns,st.st_size,st.st_nlink
            if key(os.fstat(f.fileno()))!=key(before):raise ValueError('timer replaced')
            data = f.read(_LIMIT+1)
            if (len(data)!=before.st_size or key(os.fstat(f.fileno()))!=key(before)
                    or key(os.stat(filename,dir_fd=folder,follow_symlinks=False))!=key(before)):
                raise ValueError('timer changing')
    return data,before.st_mtime


def _unique(pairs):
    if len(dict(pairs))!=len(pairs):raise ValueError('duplicate timer key')
    return dict(pairs)


def _step_log(data):
    """Avoid adding open or failed sequences into completed duration totals."""
    if not data or not data.endswith(b'\n'):
        return 'unfinished', {}
    if data.count(b'\n')>256 or len(data)>_LIMIT:raise ValueError('timer too large')
    seq=[]
    durations=Counter()
    failed=False
    for line in data.splitlines():
        row=json.loads(line,object_pairs_hook=_unique)
        if (not isinstance(row,dict) or set(row)!={'step','exit_code','elapsed'}
                or row['step'] not in _TIMERS):
            raise ValueError('unknown timer format')
        seconds=row['elapsed']
        rc=row['exit_code']
        if (type(seconds) not in (int,float) or not 0<=seconds<86400
                or not math.isfinite(seconds) or not (rc is None or type(rc) is int)):
            raise ValueError('invalid timer')
        failed |= rc!=0
        key=_TIMERS[row['step']]
        seq.append(key)
        durations[key]+=seconds
    if seq[0]!='start' or 'start' in seq[1:] or 'stop' in seq[:-1] or seq.count('judge')>1:
        raise ValueError('ambiguous sequence')
    if failed:return 'failed', {}
    if seq[-1]!='stop':return 'unfinished', {}
    if 'judge' not in seq:return 'no_judge', {}
    return 'complete', durations


def _role(line, base):
    counts=Counter()
    seconds=Counter()
    stamp=None
    evidence=hashlib.sha256()
    try:
        with _directory(line,*base) as d, os.scandir(d) as entries:
            names=sorted(e.name for e in islice(entries,_MAX_ENTRIES+1))
        if len(names)>_MAX_ENTRIES:
            counts['limited']+=1
            names=[]
    except FileNotFoundError:
        names=[]
    except (OSError,ValueError):
        counts['unknown']+=1
        names=[]
    for name in names:
        if not _PROBES.fullmatch(name):continue
        example=name.startswith('example-')
        for arm in (('check',) if example else ('oracle','nop','submission')):
            try:
                data,when=_timer(line,base,name,arm)
                label,times=_step_log(data)
            except FileNotFoundError:
                # Direct checks may only execute a subset of arms.
                continue
            except (OSError,ValueError,TypeError,OverflowError,RecursionError):
                counts['unknown']+=1
                continue
            evidence.update(name.encode()+b'\0'+arm.encode()+b'\0'+hashlib.sha256(data).digest())
            counts[label]+=1
            if label=='complete':
                counts['example' if example else 'direct']+=1
                seconds.update(times)
                stamp=when if stamp is None else max(stamp,when)
    return dict(counts=dict(counts),seconds={k:round(v,3)for k,v in seconds.items()},
                last_close_mtime=stamp,sha256=evidence.hexdigest())


def observe(line, prior=None):
    """A second independent signal for roles whose enclosing tool is still open."""
    result={}
    for role,base in [('author',('work','p19-probes')),('reviewer',('review','ws','p19-probes'))]:
        r=_role(line,base)
        r['change']='first_sample'
        c=r['counts']
        uncertain=lambda v:any(v.get(k) for k in ('unknown','limited'))
        if uncertain(c):r['change']='incomplete'
        elif prior is not None:
            p=prior[role]
            earlier=p['counts']
            n=c.get('complete',0)-earlier.get('complete',0)
            if uncertain(earlier) or n<0:r['change']='read_again'
            elif n>0:
                r['change']='added'
                r['net_complete']=n
            elif r['sha256']!=p['sha256']:r['change']='changed'
            else:r['change']='unchanged'
        result[role]=r
    return result
