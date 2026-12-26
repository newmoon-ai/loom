"""Classify closed CLI streams; never execute tools or approve an interrupted solve."""
import json,re,sys
from pathlib import Path

NETWORK=re.compile(r'^API Error: (502|503|504) upstream connection error(?:[. ]|$)')
BANNER=b'[claude-code:unrecognized_model] '

def require(ok,why):
    if not ok:raise ValueError(why)

# Archive-only classification. No live retry, solver recovery or reward approval.
COMPACT502=re.compile(r'Prompt is too long · automatic compaction failed: API Error: 502 upstream connection error\. This is a server-side issue, usually temporary — try again in a moment\. If it persists, check your inference gateway \(127\.0\.0\.1:[0-9]{1,5}\)\.')
def compact502(terminal,init,compacting,tools):
    return (init==1 and compacting and tools==0 and terminal.get('is_error') is True
            and terminal.get('subtype')=='success' and type(terminal.get('num_turns')) is int
            and terminal['num_turns']==1 and COMPACT502.fullmatch(str(terminal.get('result',''))) is not None)

def inspect_stream(path,sid=None,*,solver=False,history=False):
    """One live session, only completed tool pairs, one unambiguous terminal event."""
    p=Path(path)
    require(p.resolve()==p.absolute() and p.is_file(),'unsafe stream')
    stat=p.stat()
    seen=set();pending=set();out=None;init=0;retry=False;compacting=False
    def pairs(fields):
        d={}
        for k,v in fields:
            require(k not in d,'duplicate field')
            d[k]=v
        return d
    with p.open('rb') as raw:
        for i,row in enumerate(raw,1):
            require(out is None,'event after terminal')
            # Stock Claude Code emits this one non-JSON model notice after init.
            if solver and init==1 and i==2 and row.startswith(BANNER):
                notice=json.loads(row[len(BANNER):],object_pairs_hook=pairs)
                require(set(notice)=={'model','query_source'} and notice['model']=='deepseek-v4.1-flash'
                        and isinstance(notice['query_source'],str),'unknown notice')
                continue
            e=json.loads(row,object_pairs_hook=pairs)
            require(isinstance(e,dict) and e.get('type'),'invalid event')
            t=e['type']
            if t=='system' and e.get('subtype')=='init':
                init+=1
                if solver and not sid:sid=e.get('session_id')
                require(init==1 and sid and e.get('session_id')==sid,'ambiguous session')
            if 'session_id' in e:require(e['session_id']==sid,'session mismatch')
            if t=='system' and e.get('subtype')=='status' and e.get('status')=='compacting' and init==1:compacting=True
            if t=='result':
                require(sid and e.get('session_id')==sid and type(e.get('is_error')) is bool,'invalid terminal')
                out=e
            message=e.get('message')
            if not isinstance(message,dict):
                require(t not in ('user','assistant'),'invalid message')
                continue
            blocks=message.get('content',[])
            if isinstance(blocks,str):continue
            require(isinstance(blocks,list),'invalid blocks')
            for b in blocks:
                if not isinstance(b,dict):continue
                if b.get('type')=='tool_use':
                    ident=b.get('id')
                    require(t=='assistant' and isinstance(ident,str) and ident and ident not in seen
                            and b.get('name') and 'input' in b,'invalid request')
                    seen.add(ident);pending.add(ident)
                    inp=b['input']
                    cmd=inp.get('command','') if isinstance(inp,dict) else ''
                    if isinstance(cmd,str) and 'author_trial' in cmd and '--retry' in cmd:retry=True
                elif b.get('type')=='tool_result':
                    ident=b.get('tool_use_id')
                    require(t=='user' and ident in pending and 'content' in b,'unmatched tool')
                    pending.remove(ident)
    require(out is not None and not pending and (not solver or init==1),'incomplete stream')
    now=p.stat()
    require((stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns)==(now.st_dev,now.st_ino,now.st_size,now.st_mtime_ns),'unstable stream')
    m=NETWORK.match(str(out.get('result',''))) if out['is_error'] else None
    archived=history and not solver and compact502(out,init,compacting,len(seen))
    return {'http':int(m[1]) if m else (502 if archived else None),'tools':len(seen),'retry':retry,
            'success':out['is_error'] is False and out.get('subtype')=='success'}

def eligible(path,sid):
    try:return bool(sid and inspect_stream(path,sid)['http'])
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,RecursionError):return False

if __name__=='__main__':
    sys.exit(0 if eligible(Path(sys.argv[1]),Path(sys.argv[2]).read_text().strip()) else 1)
