#!/usr/bin/env python3
"""Compare bounded P19 activity samples. Never signal, replay or grade work."""
import argparse
from collections import Counter
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
from p19_audit import cohort, ENGINE
from workspace.input_waits import _identity
from workspace.package import need, sha, save


LIMIT=2*1024*1024
SCHEMA='p19-activity-v1'
ARMS=('jobs/oracle','jobs/nop','session/solve','session/eval')


def ordinary(p):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or p.resolve()!=p:
        raise ValueError('not an ordinary trace')
    return s


def tail(path,limit):
    info=ordinary(path)
    with path.open('rb') as f:
        check=os.fstat(f.fileno())
        if not os.path.samestat(info,check):raise ValueError('trace moved')
        start=max(0,info.st_size-limit)
        if start:
            f.seek(start-1)
            if f.read(1)!=b'\n':
                start+=len(f.readline(limit))
        data=f.read(info.st_size-start)
    return data,info,start


def stamp(v,now):
    if not isinstance(v,str) or len(v)>56:return None
    try:
        dt=datetime.datetime.fromisoformat(v)
        if dt.tzinfo is not None and 0<dt.timestamp()<=now+3:
            return int(dt.timestamp())
    except (ValueError,OverflowError,OSError):pass
    return None


def events(path,now):
    """Report only observed events in this tail. Never publish message or command data."""
    data,meta,pos=tail(path,LIMIT)
    flow={};seen=set();count=Counter();last=None;ts=None
    prev=None;run=0;worst=0;progress=0;bad=0;unpaired=0
    terminal=None
    for raw in data.splitlines(keepends=True):
        pos+=len(raw)
        if not raw.endswith(b'\n'):
            bad+=1
            terminal=None
            continue
        try:item=json.loads(raw)
        except (ValueError,UnicodeError,RecursionError):
            terminal=None
            bad+=1
            continue
        if not isinstance(item,dict):continue
        kind=item.get('type')
        # A session may be resumed. Only the last complete generation marker counts.
        # Neither the CLI outcome nor a verifier log is an acceptance or a grade.
        if kind in ('assistant','user','result','system','tool_progress'):terminal=None
        if kind=='result':
            terminal='unknown'
            if item.get('is_error') is True:terminal='error'
            elif item.get('is_error') is False and item.get('subtype')=='success':terminal='success'
        if kind=='tool_progress':
            progress+=1
            continue
        if kind not in ('assistant','user','result'):continue
        msg=item.get('message')
        blocks=msg.get('content') if isinstance(msg,dict) else None
        useful=kind=='result'
        if isinstance(blocks,list):
            for b in blocks:
                if not isinstance(b,dict):continue
                if kind=='assistant' and b.get('type') in ('text','thinking','redacted_thinking'):
                    useful=True
                if kind=='assistant' and b.get('type')=='tool_use':
                    key=(item.get('session_id'),b.get('id'))
                    if not all(type(a) is str and a for a in key) or key in seen:continue
                    seen.add(key)
                    try:
                        enc=json.dumps([b.get('name'),b.get('input')],sort_keys=True).encode()
                    except (ValueError,RecursionError):continue
                    flow[key]=hashlib.sha256(enc).digest()
                    count['calls']+=1
                    useful=True
                if kind=='user' and b.get('type')=='tool_result':
                    key=(item.get('session_id'),b.get('tool_use_id'))
                    if not all(type(a) is str and a for a in key):continue
                    token=flow.pop(key,None)
                    if token is None:
                        unpaired+=1
                        prev=None;run=0
                        continue
                    useful=True;count['returns']+=1
                    if b.get('is_error') is True:
                        count['errors']+=1
                        run=run+1 if prev==token else 1
                        prev=token
                        worst=max(worst,run)
                    else:prev=None;run=0
        if useful:
            count['messages']+=1
            last=pos
            ts=stamp(item.get('timestamp'),now)
    return dict(last_end=last,last_at=ts,bytes=meta.st_size,inode=meta.st_ino,
                clipped=meta.st_size>LIMIT,counts=dict(count),heartbeats=progress,
                cli_result=terminal,
                open_in_tail=len(flow),unmatched_returns=unpaired,incomplete=bad,
                identical_error_run=worst,latest_identical_errors=run)


def process(line,proc=Path('/proc')):
    """A changing process is supporting evidence only. Refuse PID reuse."""
    try:
        pointer=line/'.running'
        readpid=lambda:tail(pointer,4096)[0].split()[0].decode('ascii')
        pid=readpid()
        if not pid.isdecimal() or int(pid)<=1:return None
        task=proc/pid
        state,parent,start,ticks=_identity(task)
        if state in ('Z','X') or task.stat().st_uid!=os.getuid():return None
        if (task/'cwd').resolve()!=line.parents[1]:return None
        args=(task/'cmdline').read_bytes().split(b'\0')
        if os.fsencode(line) not in args and os.fsencode(line.name) not in args:return None
        if readpid()!=pid or _identity(task)[2]!=start:return None
        return dict(pid=int(pid),start=start,cpu_ticks=ticks)
    except (OSError,ValueError,RuntimeError,IndexError,UnicodeError):return None


def phase(line):
    b,s,start=tail(line/'STATE',4096)
    if start:raise ValueError('state too long')
    p=b.decode().split()
    if not p:raise ValueError('missing state')
    role=stage=None
    if len(p)>=3 and p[0]=='RUNNING' and re.fullmatch('[di][1-9][0-9]*',p[1]):
        if p[2] in ('author','auditor','reviewer'):stage,role=p[1:3]
    label=p[0] if p[0] in ('RUNNING','IDONE','DONE','DSTOP','STOP','READY','FAILED','PENDING') else 'other'
    return label,stage,role,s.st_mtime_ns


def marker(p):
    if not p.exists():return False
    ordinary(p)
    return True


def verifier_activity(work,now):
    """Use only the regular log metadata. Never open verifier content or a score."""
    path=work/'verifier/verifier.log'
    try:info=ordinary(path)
    except FileNotFoundError:return None
    age=now-info.st_mtime
    return dict(bytes=info.st_size,modified_ago_sec=int(age) if age>=0 else None)


def snapshot(line,now):
    state,stage,role,updated=phase(line)
    entry=dict(state=state,stage=stage,role=role,state_since=updated//10**9,
               process=None,role_log=None,trial=[],unstable=False)
    if state!='RUNNING':return entry
    entry['process']=process(line)
    if role:
        key='author' if role=='author' else 'reviewer'
        logs=[p for p in (line/'rounds').glob(key+'-r*.jsonl')
              if re.fullmatch(key+r'-r[1-9][0-9]*\.jsonl',p.name)]
        if logs:
            f=max(logs,key=lambda x:x.lstat().st_mtime_ns)
            entry['role_log']=dict(trace=f.name,**events(f,now))
    for f in sorted((line/'public-trials').glob('*/started.json')):
        q=f.parent
        if not re.fullmatch('[0-9a-f]{64}',q.name):continue
        if not marker(f) or marker(q/'finished.json') or marker(q/'interruption.json'):continue
        arms=[]
        for arm in ARMS:
            for work in sorted((q/arm/'job').glob('pkg__*')):
                if not work.is_dir() or work.resolve()!=work:raise ValueError('trial moved')
                task=dict(arm=arm,result=marker(work/'result.json'),error=marker(work/'exception.txt'))
                trace=work/'agent/claude-code.txt'
                task['verifier_log']=verifier_activity(work,now)
                if arm=='session/solve' and trace.exists():
                    task['events']=events(trace,now)
                arms.append(task)
        entry['trial'].append(dict(archive=q.name,arms=arms))
    if phase(line)!=(state,stage,role,updated):
        entry['unstable']=True
    return entry


def stream_changes(prev,cur):
    if not prev or not cur:return None
    if prev.get('trace')!=cur.get('trace') or prev['inode']!=cur['inode'] or prev['bytes']>cur['bytes']:
        return 'rotated'
    if (cur['last_end'] or 0)>prev['bytes']:return 'event'
    if cur['clipped'] and cur['bytes']-prev['bytes']>=LIMIT:return 'incomplete'
    if cur['incomplete']:return 'incomplete'
    return 'log_only' if cur['bytes']>prev['bytes'] else 'unchanged'


def compare(prev,row):
    if row.get('unstable') or (prev and prev.get('unstable')):return 'read_again'
    if row['state']!='RUNNING':return 'outside_role'
    if not row['role']:return 'read_again'
    if not prev:return 'first_sample'
    if any(prev[k]!=row[k] for k in ('state','role','stage')):return 'phase_changed'
    def structure(d):
        return [(q['archive'],[(t['arm'],t['result'],t['error']) for t in q['arms']]) for q in d['trial']]
    if structure(prev)!=structure(row):return 'trial_changed'
    def streams(d):
        return [d['role_log']]+[t.get('events') for q in d['trial'] for t in q['arms'] if t['arm']=='session/solve']
    old=streams(prev);new=streams(row)
    states=[stream_changes(p,q) for p,q in zip(old,new)]
    if 'event' in states:
        if any(s=='event' and log['latest_identical_errors']>=3 for s,log in zip(states,new)):
            return 'repeated_errors'
        return 'solver_event' if 'event' in states[1:] else 'role_event'
    if None in states or 'rotated' in states or 'incomplete' in states:return 'read_again'
    if not row['process'] or not prev['process']:return 'verify_process'
    if any(row['process'][s]!=prev['process'][s] for s in ('pid','start')):return 'process_changed'
    return 'log_only' if 'log_only' in states else 'unchanged'


def report(root,records,pinned,prior=None,*,check_times=False,candidate_runs=False):
    now=time.time();old={}
    if prior is not None:
        need(prior['schema']==SCHEMA and prior['cohort']==pinned and prior['finished']<now,
             'prior sample does not precede this cohort')
        need([r['task'] for r in prior['items']]==[r['task'] for r in records],'task order changed')
        old={r['task']:r for r in prior['items']}
    rows=[]
    for r in records:
        try:
            line=root/r['path']
            if line.resolve()!=line or not line.is_relative_to(root):raise ValueError('unexpected line')
            row=snapshot(line,now)
            if candidate_runs and not row['unstable']:
                from workspace.candidate_activity import observe as candidate_observation
                row['candidate_runs']=candidate_observation(
                    line,row['stage'],row['role'],old.get(r['task'],{}).get('candidate_runs'))
            if check_times:
                from workspace.selftest_time import observe
                row['private_checks']=observe(line,old.get(r['task'],{}).get('private_checks'))
        except (ValueError,OSError,RuntimeError,IndexError):
            row=dict(unstable=True,state='unknown')
        task=r['task']
        row.update(task=task,observation=compare(old.get(task),row))
        rows.append(row)
    return dict(schema=SCHEMA,cohort=pinned,started=now,finished=time.time(),items=rows,
                since_previous_sec=int(now-prior['finished']) if prior else None,
                observations=dict(Counter(r['observation'] for r in rows)))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cohort',type=Path)
    parser.add_argument('--sha256',required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--previous',type=Path,help='an earlier private sample of this same cohort')
    parser.add_argument('--previous-sha256')
    parser.add_argument('--check-times',action='store_true',help='include private direct and sample timers for each role')
    parser.add_argument('--candidate-runs',action='store_true',help='observe candidate probe completion records separately')
    args=parser.parse_args()
    if bool(args.previous)!=bool(args.previous_sha256):parser.error('pin the previous sample with its SHA256')
    root=ENGINE.parent
    out=args.out.absolute()
    need(out.resolve()==out and not out.exists() and 'tasks' not in out.parts and not any(out.is_relative_to(root/x) for x in
         ('engine','local-results','local','acceptance','p19-v2','tasks')),'use a new private report path')
    records=cohort(args.cohort.absolute(),args.sha256)
    old=None
    if args.previous:
        p=args.previous.absolute()
        need(ordinary(p).st_size<=64*1024*1024,'previous sample too large')
        raw=p.read_bytes()
        need(hashlib.sha256(raw).hexdigest()==args.previous_sha256,'previous sample changed')
        old=json.loads(raw)
    result=report(root,records,args.sha256,old,check_times=args.check_times,candidate_runs=args.candidate_runs)
    need(sha(args.cohort.absolute())==args.sha256,'cohort changed during sampling')
    result['previous_sha256']=args.previous_sha256
    mask=os.umask(0o077)
    try:save(out,result)
    finally:os.umask(mask)
    print(json.dumps(dict(observations=result['observations'],sha256=sha(out)),sort_keys=True))


if __name__=='__main__':main()
