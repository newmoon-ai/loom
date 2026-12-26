"""Read-only hints for script input waits and slow role tools."""
import json
import os
from pathlib import Path
import re
import time

# These are observations. Never replay a command, signal a process or infer a verdict.
MIN_SECONDS=300


def _tool(line,now):
    state=(line/'STATE').read_text().split()
    if state[:1]!=['RUNNING'] or len(state)<3 or state[2] not in ('author','auditor','reviewer'):return
    pid=(line/'.running').read_text().split()[0]
    role='author' if state[2]=='author' else 'reviewer'
    log=max((line/'rounds').glob(role+'-r*.jsonl'),key=lambda p:p.stat().st_mtime_ns)
    info=log.stat()
    if not pid.isdecimal() or int(pid)<=1 or abs(now-info.st_mtime)>120:return
    with log.open('rb') as f:
        f.seek(max(0,info.st_size-8192))
        row=json.loads(f.read(8192).splitlines()[-1])
    if not isinstance(row,dict) or row.get('type')!='tool_progress' or row.get('tool_name')!='Bash':return
    duration=row.get('elapsed_time_seconds')
    if type(duration) not in (int,float) or not MIN_SECONDS<=duration<=86400*7:return
    return pid,state[2],log.name,int(duration)


def _identity(p):
    data=(p/'stat').read_text()
    fields=data[data.rindex(')')+2:].split()
    return fields[0],fields[1],int(fields[19]),int(fields[11])+int(fields[12])


def _scriptless(path,line):
    args=(path/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')
    if not re.fullmatch(rb'python(?:3(?:\.\d+)?)?',args[0].rsplit(b'/',1)[-1]):return False
    for i,token in enumerate(args[1:],1):
        if token==b'-':return os.fsencode(line) in args[i+1:]
        if not re.fullmatch(rb'-[IBusSEq]+',token):return False
    return False


def _grep_without_file(path):
    """Recognize only a simple single-pattern query. Never report arguments."""
    argv=(path/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')
    if not 2<=len(argv)<=12 or argv[0].rsplit(b'/',1)[-1]!=b'grep':
        return False
    if os.readlink(path/'exe') not in ('/bin/grep','/usr/bin/grep'):
        return False
    # Deliberately exclude recursive searches, option arguments, explicit stdin,
    # patterns from a file, and the many ambiguous extended forms.
    tail=argv[1:]
    while tail and re.fullmatch(rb'-[EFGinHosvxchql]+',tail[0]):
        tail=tail[1:]
    if tail[:1]==[b'--']:tail=tail[1:]
    return len(tail)==1 and bool(tail[0]) and not tail[0].startswith(b'-')


def _match(p,line,seconds,uptime,clock,expected):
    state,parent,start,ticks=_identity(p)
    if state!='S' or parent!=expected or ticks>clock:return
    age=uptime-start/clock
    if age<MIN_SECONDS or abs(age-seconds)>60:return
    if (p/'wchan').read_text().strip()!='unix_stream_data_wait':return
    if not re.fullmatch(r'socket:\[\d+\]',os.readlink(p/'fd/0')):return
    if _scriptless(p,line):reason='possible_python_stdin_wait'
    elif _grep_without_file(p):reason='possible_grep_stdin_wait'
    else:return
    counters=dict(x.split(':',1) for x in (p/'io').read_text().splitlines() if ':' in x)
    if int(counters['wchar'])!=0 or int(counters['syscw'])!=0:return
    if _identity(p)!=('S',parent,start,ticks):return
    return dict(pid=int(p.name),age_sec=int(age),start_ticks=start,reason=reason)


def inspect(line,*,proc=Path('/proc'),now=None,clock=None):
    """Report only a matching leaf of this specific role. Missing evidence is inconclusive."""
    try:
        active=_tool(line,time.time() if now is None else now)
        if not active:return []
        root,role,trace,seconds=active
        rate=clock or os.sysconf('SC_CLK_TCK')
        uptime=float((proc/'uptime').read_text().split()[0])
        initial=_identity(proc/root)[2]
        if uptime-initial/rate<seconds-10:return []
        todo=[(root,None)]
        seen=set()
        found=[]
        while todo and len(seen)<256:
            pid,parent=todo.pop()
            if pid in seen or not pid.isdecimal():continue
            seen.add(pid)
            path=proc/pid
            try:
                if path.stat().st_uid!=os.getuid():continue
                if parent and _identity(path)[1]!=parent:continue
                children=(path/'task'/pid/'children').read_text().split()
                todo.extend((q,pid) for q in children)
                if parent and not children:
                    hit=_match(path,line,seconds,uptime,rate,parent)
                    if hit:found.append(dict(task=line.name,role=role,trace=trace,tool_sec=seconds,**hit))
            except (OSError,ValueError,KeyError,IndexError):
                continue
        if _identity(proc/root)[2]!=initial or (line/'.running').read_text().split()[0]!=root:return []
        return found
    except (OSError,ValueError,IndexError,KeyError,TypeError):
        return []


def long_tools(trace,*,active=False,now=None):
    """Report only correlated Bash timings in a bounded trace tail, without commands.

    A progress heartbeat can also be a healthy build. No elapsed time is a
    verdict. Unknown/missing completions must not trigger a retry or a signal.
    """
    import stat
    if not re.fullmatch(r'(?:author|reviewer)-r[1-9]\d*\.jsonl',trace.name):return []
    try:
        if trace.resolve()!=trace:return []
        st=trace.stat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:return []
        limit=4*1024*1024
        with trace.open('rb') as f:
            start=max(0,st.st_size-limit)
            f.seek(start)
            rows=f.read(limit).splitlines()
        if start:rows=rows[1:]
        t=time.time() if now is None else now
        active=active and 0<=t-st.st_mtime<120
    except (OSError,ValueError,RuntimeError):return []
    pending={}
    finished=[]
    last=None
    for raw in rows:
        last=None
        if not any(w in raw for w in (b'tool_use',b'tool_progress',b'tool_result')):continue
        try:evt=json.loads(raw)
        except (ValueError,UnicodeError,RecursionError):continue
        if not isinstance(evt,dict):continue
        session=evt.get('session_id')
        if not isinstance(session,str) or not session:continue
        if evt.get('type')=='tool_progress' and evt.get('tool_name')=='Bash':
            parent=evt.get('parent_tool_use_id')
            seconds=evt.get('elapsed_time_seconds')
            if not isinstance(parent,str) or type(seconds) not in (int,float) or not MIN_SECONDS<=seconds<=604800:
                continue
            key=(session,parent)
            if key in pending and seconds>=pending[key]:
                pending[key]=int(seconds)
                last=key
            continue
        msg=evt.get('message')
        if not isinstance(msg,dict) or not isinstance(msg.get('content'),list):continue
        for item in msg['content']:
            if not isinstance(item,dict):continue
            if (evt.get('type')=='assistant' and item.get('type')=='tool_use' and item.get('name')=='Bash'
                    and isinstance(item.get('id'),str) and item['id']):
                pending[session,item['id']]=0
            elif (evt.get('type')=='user' and item.get('type')=='tool_result'
                    and isinstance(item.get('tool_use_id'),str)):
                seconds=pending.pop((session,item['tool_use_id']),0)
                if not seconds:continue
                note=item.get('content')
                if (item.get('is_error') is True and isinstance(note,str)
                        and re.search(r'(?m)^Command timed out after [0-9]',note[:256])):
                    finished.append(dict(trace=trace.name,seconds=seconds,state='timeout_reported'))
    if active and last is not None:
        finished.append(dict(trace=trace.name,seconds=pending[last],state='in_progress'))
    return finished


def recent_tools(line):
    """Check the latest trace for each role. Only a live role may have an open wait."""
    try:
        words=(line/'STATE').read_text().split()
        recent=[]
        for role in ('author','reviewer'):
            active=(len(words)>2 and words[0]=='RUNNING' and
                    (words[2]==role or (role=='reviewer' and words[2]=='auditor')))
            logs=(line/'rounds').glob(role+'-r*.jsonl')
            latest=max(logs,key=lambda p:p.lstat().st_mtime_ns,default=None)
            if latest:
                recent.extend(dict(task=line.name,**x) for x in long_tools(latest,active=active))
        return recent
    except (OSError,ValueError,RuntimeError):return []


def _gate_text(path,limit):
    """Small, regular local diagnostics only. A rejection may contain private details."""
    import stat
    try:
        info=path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or
                info.st_size>limit or path.resolve()!=path):
            return ''
        with path.open('rb') as f:
            data=f.read(limit+1)
            final=os.fstat(f.fileno())
        if (info.st_ino,info.st_dev,info.st_size,info.st_mtime_ns)!=(
                final.st_ino,final.st_dev,len(data),final.st_mtime_ns):
            return ''
        return data.decode('utf-8')
    except (OSError,ValueError,RuntimeError):
        return ''


def _gate_reason(note):
    title,_,detail=note.partition('\n')
    step={'READY rejected':'final','TRIAL rejected':'initial'}.get(title.strip(),'unknown')
    if not note:return step,'unreadable'
    if 'station history check FAIL' in detail or 'review history:' in detail:return step,'role-history'
    if 'expected one exact PUBLIC_TRIAL' in detail:return step,'signature-format'
    if 'unsafe or private path' in detail:return step,'package-path'
    if '存在已复核问题' in detail:return step,'revision'
    return step,'other'


def recent_rejection(line,*,root=None):
    """Classify a current rejection for operators. This is never proof of acceptance or a retry."""
    line=Path(line)
    gates=line/'gates'
    if not gates.is_dir() or gates.is_symlink():return []
    rejected={};permits={}
    for path in gates.glob('i*-*'):
        match=re.fullmatch(r'i([1-9]\d{0,6})-(rejected\.txt|permit\.json)',path.name)
        if match:
            dest=rejected if match[2]=='rejected.txt' else permits
            dest[int(match[1])]=path
    if not rejected:return []
    def data(path):
        try:return json.loads(_gate_text(path,262144))
        except (ValueError,RecursionError):return None
    def bound(rec,n,key):
        return (isinstance(rec,dict) and rec.get('task')==line.name and type(rec.get('round')) is int
                and rec['round']==n and isinstance(rec.get(key),str)
                and re.fullmatch('[a-f0-9]{64}',rec[key]))
    latest=max(rejected)
    ready=re.fullmatch(r'i([1-9]\d{0,6}) ([a-f0-9]{64})',_gate_text(line/'READY',160).strip())
    if ready and int(ready[1])>=latest:
        accepted=data(gates/'accepted.json')
        if bound(accepted,int(ready[1]),'archive') and accepted['archive']==ready[2]:return []
    # A later signature may have moved to immutable withdrawal history during
    # a new revision. It resolves earlier alerts, never authorizes delivery.
    cutoff=0
    if root is not None and line.is_relative_to(Path(root)):
        prior=Path(root)/'acceptance/withdrawn'/line.name
        try:
            if prior.resolve()==prior and prior.is_dir():
                for folder in prior.iterdir():
                    h=folder.name
                    if not re.fullmatch('[a-f0-9]{64}',h) or folder.resolve()!=folder:continue
                    record=data(folder/'withdrawal.json')
                    accepted=data(folder/'accepted.json')
                    prev=record.get('prior') if isinstance(record,dict) else None
                    if not isinstance(prev,dict):continue
                    n=prev.get('revision')
                    if (type(n) is not int or n<=0 or type(record.get('next_round')) is not int or
                            record['next_round']!=n+1 or record.get('task')!=line.name or
                            record.get('archive')!=h or prev.get('archive')!=h or
                            not bound(accepted,n,'archive') or accepted['archive']!=h or
                            _gate_text(folder/'READY',160).strip()!=f'i{n} {h}'):continue
                    cutoff=max(cutoff,n)
        except (OSError,ValueError,RuntimeError):pass
    if cutoff>latest:return []
    recent=None;count=0
    for n in sorted(set(rejected)|set(permits),reverse=True):
        if n<cutoff:break
        if n in rejected:
            reason=_gate_reason(_gate_text(rejected[n],65536))
            if recent is not None and recent!=reason:break
            recent=reason;count+=1
        if n in permits:
            doc=data(permits[n])
            if isinstance(doc,dict) and bound(doc.get('permit'),n,'archive_sha256'):
                if n>latest:return []
                break
    return [dict(task=line.name,stage='i'+str(latest),step=recent[0],cause=recent[1],repeated=count)]
