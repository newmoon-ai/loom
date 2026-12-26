"""A station refusal can park a draft or an unused trial permit. It never seals or grades anything."""
import json
import os
import re
from . import docker_admission as guard,evidence,package
from .package import need,sha,read


LAUNCH='"$LOOM_PY" -IB "$LOOM_CORE/../tools/p19_author.py"'
CD='cd "$LINE_DIR/work" && '
# The documented one-line function forwards to exactly the same CLI.
FORWARD='p19() { '+LAUNCH+' "$@"; }'


def direct(command,version,*,trial=False):
    """Match literal CLI forms only. Never evaluate shell text from an agent."""
    if not isinstance(command,str):
        return None
    cmd=command.strip()
    choices=(('run','P19_TRIAL_HOLD'),('hold-trial','P19_CHECK_HOLD')) if trial else (
        ('prepare','P19_PREPARE_HOLD'),('hold-draft','P19_DRAFT_HOLD'))
    for action,marker in choices:
        suffix=' '+action+' '+version
        for prefix in ('',CD):
            if cmd in (prefix+'p19'+suffix,prefix+LAUNCH+suffix,
                       FORWARD+'\n'+prefix+'p19'+suffix,prefix+FORWARD+'; p19'+suffix):
                return marker
    return None


def requested(line,n):
    """Only recognize an explicit clean stop after one correlated station refusal."""
    role='author'
    folder=line/'rounds'
    k=len(list(folder.glob('author-r*.meta')))
    raw=folder/f'author-r{k}.jsonl'
    if not k or not raw.is_file() or raw.resolve()!=raw:
        return None
    with raw.open('rb') as f:
        f.seek(max(0,raw.stat().st_size-65536))
        tail=f.read().splitlines()
    if not tail or not any(token in tail[-1] for token in (b'P19_CAPACITY_WAIT',b'P19_TRIAL_WAIT')):
        return None
    final=json.loads(tail[-1])
    if final.get('type')!='result' or not isinstance(final.get('result'),str):
        return None
    match=re.fullmatch(r'P19_(CAPACITY|TRIAL)_WAIT (v[1-9][0-9]{0,5})',final['result'].strip())
    if not match:
        return None
    is_trial=match[1]=='TRIAL'
    v=match[2]
    row=evidence.latest(line,role,f'i{n}')
    need(row['n']==k,'different author')
    last=None
    with raw.open('rb') as f:
        for record in f:
            item=json.loads(record)
            if item.get('type') not in ('user','assistant'):
                continue
            for b in (item.get('message') or {}).get('content') or ():
                if not isinstance(b,dict):
                    continue
                if b.get('type')=='tool_use':
                    if is_trial and b.get('name')=='Bash':
                        args=b.get('input')
                        need(isinstance(args,dict) and not args.get('run_in_background'),
                             'inspect possible background trial work')
                    last=(b,None)
                if b.get('type')=='tool_result':
                    if is_trial and isinstance(b.get('content'),str):
                        need('running in background with ID' not in b['content'],
                             'inspect possible background trial work')
                    if last is None or last[1] is not None or b.get('tool_use_id')!=last[0].get('id'):
                        last=None
                    else:
                        last=(last[0],b)
    need(sha(raw)==row['stream'] and last and last[1],'unsettled prepare command')
    call,result=last
    args=call.get('input')
    marker=direct(args.get('command'),v,trial=is_trial) if isinstance(args,dict) else None
    need(call.get('name')=='Bash' and marker and not args.get('run_in_background'),
         'not a direct, foreground prepare, hold-draft, run or hold-trial. Confirm no pending work or reports. '
         'Use the matching read-only command by itself: '
         +CD+LAUNCH+(' hold-trial ' if is_trial else ' hold-draft ')+v+'. Do not replay an unknown operation.')
    value=result.get('content')
    prefixes=['Exit code 75\n']
    note=line/'in/COORD-FEEDBACK.md'
    if note.is_file() and note.resolve()==note:
        prefixes.append(prefixes[0]+note.read_text()[:2500]+'\n')
    phase='trial' if is_trial else 'prepare'
    need(result.get('is_error') is True and isinstance(value,str) and
         any(value.startswith(h+marker+' '+v+'\nstation capacity hold before '+phase)
             for h in prefixes),'unconfirmed station refusal')
    return v,dict(row,station_trial=True) if is_trial else row


def binding(line,info,n,version,author):
    tag=f'i{n}'
    pkg=line/'work/source'/version/'pkg'
    need((line/'PUBLISH-HOLD').is_file() and (line/'in'/(tag+'.txt')).is_file() and
         not any(os.path.lexists(line/p) for p in (
             'COORD-RULING','READY','STOP','PUBLISHED','DELIVERED','PAUSE',
             'gates/accepted.json','gates/'+tag+'-workspace.json','gates/'+tag+'-audit.json',
             'gates/'+tag+'-permit.json','snap/'+tag,
             'in/i'+str(n+1)+'.txt','work/out/'+tag+'-report.md','work/out/'+tag+'-alignment.md')),
         'station wait conflicts with existing work')
    previous=line/'IROUND'
    need((int(evidence.text(previous)) if os.path.lexists(previous) else 0)==n-1,
         'wrong implementation round')
    published=line/'work/out/VERSION'
    prior=evidence.text(published) if os.path.lexists(published) else None
    if not author.get('station_trial'):
        need(not os.path.lexists(line/'p19-source'/version),'station wait conflicts with existing work')
        if prior is not None:
            need(re.fullmatch(r'v[1-9][0-9]*',prior) and int(prior[1:])<int(version[1:]),
                 'draft is not newer')
    for f in (line/'public-trials').glob('*/started.json'):
        need((f.parent/'finished.json').is_file() or (f.parent/'interruption.json').is_file(),
             'unfinished trial')
    if author.get('station_trial'):
        from . import trial
        dest=line/'p19-source'/version
        need(prior==version and dest.resolve()==dest and pkg.resolve()==pkg,'wrong station trial version')
        sealed=package.verify(pkg,dest,info,line.name)
        grant=trial.unused(line,version,sealed)
        need(0<grant['round']<n,'wrong trial round')
        return dict(task=line.name,tag=tag,version=version,author=author,prior=prior,
                    archive=sealed['archive_sha256'],permit=grant,design=evidence.design(line,info),
                    prompt=sha(line/'in'/(tag+'.txt')),intake=sha(line/'intake.json'))
    need((pkg/'task.toml').is_file() and (pkg/'environment/workspace').is_dir(),
         'missing station draft')
    return dict(task=line.name,tag=tag,draft=version,author=author,prior=prior,
                source=package.draft_digest(pkg),design=evidence.design(line,info),
                prompt=sha(line/'in'/(tag+'.txt')),intake=sha(line/'intake.json'))


def ticket(line,n):
    need(os.environ.get('LOOM_BATCH')=='P19-checkpoint','P19 only')
    req=requested(line,n)
    need(req,'missing explicit station request')
    version,author=req
    name=f"i{n}-station-r{author['n']}.json"
    return version,author,line/'gates'/name


def resume_check(line,info,n):
    status=guard.capacity_status()
    need(status.get('managed'),'missing station policy')
    if not status['available']:
        return None
    version,author,path=ticket(line,n)
    signal=evidence.text(line/'STATE')
    need(signal==f"STATION-HOLD i{n} author {sha(path)}",'different station hold')
    record=read(path)
    need(record['hold']['managed'] is True and record['hold']['available'] is False and
         record['binding']==binding(line,info,n,version,author),'station hold changed')
    fresh=guard.capacity_status()
    need(fresh.get('managed'),'missing station policy')
    return record if fresh['available'] else None
