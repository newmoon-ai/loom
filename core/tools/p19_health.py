"""Wait on the queue's existing probe and relay events without sending new requests."""
import datetime
import json
import os
from pathlib import Path
import random
import sys
import time


def tail(path):
    if path.resolve()!=path or not path.is_file():
        raise ValueError('missing queue log')
    with path.open('rb') as f:
        f.seek(max(0,os.fstat(f.fileno()).st_size-384000))
        return f.read().splitlines()


def events(rows):
    decoder=json.JSONDecoder()
    for raw in rows:
        try:
            row=raw.decode().strip()
            while row:
                obj,n=decoder.raw_decode(row)
                if isinstance(obj,dict) and 'at' in obj:
                    yield obj
                row=row[n:].lstrip()
        except (ValueError,TypeError):
            continue


def evaluate(rows,now,after=0):
    responses={}
    outcomes=[]
    for event in rows:
        t=datetime.datetime.fromisoformat(event['at']).timestamp()
        if not -3<=now-t<=180:continue
        if 'response' in event:
            responses[event['response']]=event.get('http')
            if event.get('http')!=200:
                outcomes.append((t,False))
        if 'failed' in event:outcomes.append((t,False))
        if 'done' in event and event.get('bytes',0)>0 and responses.get(event['done'])==200:
            outcomes.append((t,True))
    recent=outcomes[-8:]
    good=[t for t,ok in recent if ok]
    # Two consecutive successes recover a degraded queue, including low-volume queues.
    healthy=bool(good and good[-1]>=max(now-105,after) and recent[-1][1] and
        (len(good)*4>=3*len(recent) or len(recent)>=2 and recent[-2][1]))
    return dict(ok=healthy,succeeded=len(good),failed=len(recent)-len(good))


def state(root,after=0):
    markers=[s for s in tail(root/'EVENTS.log') if b' MODEL UP ' in s or b' MODEL DOWN ' in s]
    if not markers or b' MODEL UP ' not in markers[-1]:
        return {'ok':False,'probe':'down'}
    binding=root/'P19_RELAY_LOG'
    if not binding.exists():
        return {'ok':True,'probe':'up'}
    if binding.resolve()!=binding:
        raise ValueError('unexpected relay pointer')
    log=Path(binding.read_text().strip())
    return evaluate(events(tail(log)),time.time(),after)


def wait(line,reason):
    root=line.parents[1]
    start=time.time()
    notice=0
    while True:
        if any(os.path.lexists(p) for p in (line/'STOP',line/'PAUSED',root/'PAUSE')):
            return 75
        try:
            outcome=state(root,start if reason=='retry' else 0)
            if outcome['ok']:return 0
        except (OSError,ValueError,TypeError):
            outcome={'ok':False,'probe':'unavailable'}
        if time.time()>notice:
            print(datetime.datetime.now().isoformat(timespec='seconds'),'P19 waiting',reason,outcome,flush=True)
            notice=time.time()+90
        time.sleep(random.uniform(3,7))


if __name__=='__main__':
    sys.exit(wait(Path(sys.argv[1]),sys.argv[2]))
