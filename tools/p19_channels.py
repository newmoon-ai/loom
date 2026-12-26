#!/usr/bin/env python3
"""Read bounded relay-log tails. No network, restarts or changes to the task queue."""
import argparse
import datetime
import json
import math
import os
from pathlib import Path
import stat
import time

LIMIT=4*1024*1024
MAX_LINE=32768


def tail(path):
    before=path.lstat()
    if (path.resolve()!=path or not stat.S_ISREG(before.st_mode)
            or before.st_uid!=os.getuid() or before.st_nlink!=1):
        raise ValueError('not an ordinary relay log')
    with path.open('rb') as f:
        if not os.path.samestat(before,os.fstat(f.fileno())):raise ValueError('changed file')
        start=max(0,before.st_size-LIMIT)
        if start:
            f.seek(start-1)
            aligned=f.read(1)==b'\n'
        else:
            aligned=True
        raw=f.read(before.st_size-start)
        after=path.lstat()
        if (len(raw)!=before.st_size-start or not os.path.samestat(before,after)
                or after.st_size<before.st_size
                or after.st_size==before.st_size and after.st_mtime_ns!=before.st_mtime_ns):
            raise ValueError('changed log')
    partial=bool(raw and not raw.endswith(b'\n'))
    if not aligned:raw=raw.partition(b'\n')[2]
    return raw.split(b'\n')[:-1],bool(start),partial


def summarize(rows,now,window):
    """Count complete requests and TLS outcomes independently. Do not copy any log fields."""
    decoder=json.JSONDecoder()
    calls={}
    conflicts=set()
    delays=([],[])
    primary=[]
    alternate=[]
    ignored=invalid=orphan=0
    for line in rows:
        if not line:continue
        if len(line)>MAX_LINE:
            invalid+=1
            continue
        try:
            s=line.decode().strip()
        except UnicodeError:
            invalid+=1
            continue
        while s:
            try:
                obj,size=decoder.raw_decode(s)
                s=s[size:].lstrip()
                if not isinstance(obj,dict) or not isinstance(obj.get('at'),str):
                    invalid+=1
                    continue
                stamp=datetime.datetime.fromisoformat(obj['at'])
                if stamp.tzinfo is None:raise ValueError('ambiguous time')
                ts=stamp.timestamp()
            except (ValueError,TypeError,OverflowError,OSError,RecursionError):
                invalid+=1
                break
            if not now-window<=ts<=now:
                ignored+=1
                continue
            if obj.get('stage')=='tls':
                idx=obj.get('index')
                if (type(idx) is not int or idx not in (0,1)
                        or not isinstance(obj.get('result'),str) or not obj['result']):
                    invalid+=1
                    continue
                target=primary if idx==0 else alternate
                ok=obj['result']=='connected'
                target.append((ts,ok))
                delay=obj.get('ms')
                if ok and type(delay) is int and 0<=delay<=3600000:
                    delays[idx].append(delay)
                continue
            keys=[k for k in ('request','response','failed','done') if k in obj]
            if not keys:continue
            if len(keys)!=1 or type(obj[keys[0]]) is not int or obj[keys[0]]<0:
                invalid+=1
                continue
            kind=keys[0]
            key=obj[kind]
            if kind=='request':
                if key in calls:conflicts.add(key)
                else:calls[key]=(ts,'started')
                continue
            if key not in calls:
                orphan+=1
                continue
            last,state=calls[key]
            if ts<last or state=='complete':
                conflicts.add(key)
            elif kind=='failed':
                calls[key]=(ts,'failed')
            elif state=='failed':
                continue
            elif kind=='response' and state=='started':
                calls[key]=(ts,'responded' if obj.get('http')==200 else 'failed')
            elif kind=='done' and state=='responded':
                size=obj.get('bytes')
                calls[key]=(ts,'complete' if type(size) is int and size>0 else 'failed')
            else:
                conflicts.add(key)
    counts={'complete':0,'failed':0,'unresolved':0,'ambiguous':len(conflicts)}
    for key,(_,state) in calls.items():
        if key not in conflicts:counts[state if state in counts else 'unresolved']+=1
    def series(observed):
        if not observed:return dict(connected=0,errors=0,last='none',last_age_sec=None)
        observed.sort(key=lambda e:e[0])
        ok=sum(x[1] for x in observed)
        return dict(connected=ok,errors=len(observed)-ok,
                    last='connected' if observed[-1][1] else 'error',
                    last_age_sec=round(now-observed[-1][0],3))
    one,two=series(primary),series(alternate)
    for data,values in zip((one,two),delays):
        values.sort()
        data['timed']=len(values)
        data['p50_ms']=values[(len(values)-1)//2] if values else None
        data['p95_ms']=values[math.ceil(.95*len(values))-1] if values else None
        total=data['errors']+data['connected']
        data['error_fraction']=round(data['errors']/total,4) if total else None
    # Timestamps can coincide or arrive out of order. Equal-time good events
    # do not provide evidence of a primary failure after the last success.
    success=max((t for t,ok in primary if ok),default=-math.inf)
    faults=[t for t,ok in primary if not ok and t>success]
    one['errors_since_success']=len(faults)
    recent_fallback=bool(faults) and any(t>=faults[0] and ok for t,ok in alternate)
    if len(faults)>=5:
        warning='primary_unavailable'
    elif len(primary)>=10 and one['errors']*5>=len(primary):
        warning='primary_errors'
    else:
        warning=None
    if not primary:
        activity='alternate_only' if alternate else 'no_handshake'
    elif primary[-1][1]:
        activity='primary_connected'
    else:
        last_good=max((t for t,ok in primary if ok),default=-math.inf)
        first_bad=min(t for t,ok in primary if not ok and t>=last_good)
        recovered=any(t>=first_bad and ok for t,ok in alternate)
        activity='primary_error_alternate_connected' if recovered else 'primary_error'
    return dict(observation=activity,primary=one,alternate=two,requests=len(calls),
                route_warning=warning,alternate_after_errors=recent_fallback,
                counts=counts,unpaired_events=orphan,invalid=invalid,out_of_window=ignored)


def report(paths,now,window):
    results=[]
    for i,path in enumerate(paths):
        try:
            rows,clipped,partial=tail(path)
            data=summarize(rows,now,window)
            results.append(dict(index=i,read=True,clipped=clipped,partial=partial,**data))
        except (ValueError,OSError,RuntimeError,OverflowError):
            results.append(dict(index=i,read=False))
    read=[r for r in results if r['read']]
    total=lambda key:sum(r['counts'][key] for r in read)
    # A connection is not a request. Count only complete non-empty HTTP 200
    # request chains whose start is in this window. Never infer task success.
    complete=total('complete')
    failed=total('failed')
    summary=dict(complete=complete,failed=failed,unresolved=total('unresolved'),
                 ambiguous=total('ambiguous'),complete_per_minute=round(complete*60/window,2),
                 settled_success_fraction=round(complete/(complete+failed),4) if complete+failed else None,
                 affected=[r['index'] for r in read if r['route_warning']],
                 alternate_after_errors=[r['index'] for r in read if r['alternate_after_errors']],
                 unreadable=len(results)-len(read),clipped=sum(r['clipped'] for r in read),
                 invalid=sum(r['invalid'] for r in read),unpaired=sum(r['unpaired_events'] for r in read))
    return dict(schema='p19-channels-v1',until=now,seconds=window,logs=results,summary=summary)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('logs',nargs='+',type=Path)
    parser.add_argument('--seconds',type=int,default=900)
    args=parser.parse_args()
    if not 1<=args.seconds<=86400 or len(args.logs)>64:parser.error('expected 1 to 64 logs and 1 to 86400 seconds')
    result=report([p.absolute() for p in args.logs],time.time(),args.seconds)
    print(json.dumps(result,sort_keys=True))
    return 0 if all(r.get('read') for r in result['logs']) else 2


if __name__=='__main__':raise SystemExit(main())
