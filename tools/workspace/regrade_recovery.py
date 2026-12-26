"""Verify a retired replay incident. Never treat an interrupted grade as final."""
from datetime import datetime
import hashlib
import os
import re

from . import evidence, runner
from .package import need, read, sha

REASON='regrade-cleanup-timeout'
PRESTART='regrade-daemon-preflight'
BUILD='regrade-buildkit-prelaunch'
RUNTIME='regrade-runtime-arguments'
PREFLIGHT=(PRESTART,BUILD,RUNTIME)
_TIMEOUT='Exit code 143\nCommand timed out after 2h 0m 0s\n'
_COMMAND='cd "$LINE_DIR/work" && "$LOOM_PY" -IB "$LOOM_CORE/../tools/p19_author.py" run '


def timeout_pair(path,sid,version,*,prestart=None,buildkit=False,runtime_at=None):
    """Bind exactly one foreground call to its own terminal CLI result."""
    target=_COMMAND+version
    requested=[]
    events={}
    with path.open('rb') as src:
        for index,line in enumerate(src,1):
            event=runner.native.loads(line)
            if event.get('type') not in ('assistant','user'):
                continue
            content=event.get('message',{}).get('content')
            if not isinstance(content,list):
                continue
            for item in content:
                if not isinstance(item,dict):
                    continue
                kind=item.get('type')
                if kind=='tool_use':
                    key=item.get('id')
                    args=item.get('input')
                    if (item.get('name')=='Bash' and isinstance(args,dict)
                            and args.get('command')==target):
                        requested.append(key)
                elif kind=='tool_result':
                    key=item.get('tool_use_id')
                else:
                    continue
                if isinstance(key,str):
                    # Retain hashes and offsets, not a second copy of long tool outputs.
                    events.setdefault(key,[]).append((index,hashlib.sha256(line).hexdigest()))
    need(len(requested)==1 and requested[0] and len(events.get(requested[0],[]))==2,
         'need one original call and one closed tool result')
    pair=events[requested[0]]
    selected={}
    with path.open('rb') as src:
        for index,line in enumerate(src,1):
            if index in (pair[0][0],pair[1][0]):
                event=runner.native.loads(line)
                need(event.get('session_id')==sid and event.get('parent_tool_use_id') is None,
                     'different or nested author session')
                blocks=event['message']['content']
                need(len(blocks)==1,'ambiguous timeout event')
                selected[index]=(event,blocks[0])
    request,call=selected[pair[0][0]]
    result,reply=selected[pair[1][0]]
    duration=(datetime.fromisoformat(result['timestamp'])-datetime.fromisoformat(request['timestamp'])).total_seconds()
    need(request['type']=='assistant' and call['type']=='tool_use' and call['name']=='Bash'
         and set(call['input'])<={'command','description'} and call['input']['command']==target
         and result['type']=='user' and reply['type']=='tool_result' and reply['is_error'] is True
         and reply['tool_use_id']==call['id'] and isinstance(reply['content'],str)
         and result['tool_use_result']=='Error: '+reply['content'] and duration>0,
         'wrong author call or result')
    if runtime_at is not None:
        at=datetime.fromisoformat(runtime_at)
        start=datetime.fromisoformat(request['timestamp'])
        finish=datetime.fromisoformat(result['timestamp'])
        last='ValueError: replay requires matching isolated solver context'
        detail=reply['content']
        need(prestart is not None and not buildkit and at.tzinfo is not None
             and start.tzinfo is not None and finish.tzinfo is not None
             and start.replace(microsecond=0)<=at<=finish
             and detail.startswith('Exit code 1\n') and detail.count(last)==1
             and detail.splitlines()[-1]==last,'not the closed runtime context mismatch')
    elif buildkit:
        need(prestart is not None and reply['content'].startswith('Exit code 1\n')
             and reply['content'].splitlines()[-1]=='ValueError: expected one completed trial',
             'not the closed prelaunch failure')
    elif prestart is None:
        need(reply['content'].startswith(_TIMEOUT) and 7200<=duration<7230,
             'not the original two-hour timeout')
    else:
        from .replay_preflight import command
        tail = f"CalledProcessError: Command '{command(prestart)}' returned non-zero exit status 1."
        need(reply['content'].startswith('Exit code 1\n') and reply['content'].splitlines()[-1]==tail,
             'not the exact preflight exit')
    return [list(row) for row in pair]


def halted(evaldir,meta):
    """A complete, matching child trial in a cancelled cleanup is still not a valid job."""
    job=evaldir/'job'
    top=read(job/'result.json')
    stats=top['stats']
    need(top['finished_at'] is None and top['started_at'] and top['n_total_trials']==1
         and (stats['n_completed_trials'],stats['n_running_trials']) in ((0,1),(1,0))
         and not any(stats[k] for k in ('n_retries','n_cancelled_trials','n_errored_trials','n_pending_trials')),
         'unexpected job state')
    children=list(job.glob('*/result.json'))
    need(len(children)==1,'unexpected regrade child count')
    doc=read(children[0])
    child=children[0].parent
    need(child.name==doc['trial_name']!=meta['trial'] and child.name.startswith('pkg__')
         and doc['agent_info']['name']=='submission' and doc['task_name']==meta['task_name']
         and doc['task_checksum']==meta['task_checksum'] and doc['started_at'] and doc['finished_at']
         and not doc.get('exception_info'),'wrong interrupted regrade')
    marker='Cleanup interrupted for '+child.name+', but agent environment stop is shielded and will complete'
    for f in (child/'trial.log',job/'job.log'):
        sha(f)
        need(f.read_text().rstrip().splitlines()[-1]==marker,'not a cleanup interruption')
    verify=child/'verifier'
    need(not any(os.path.lexists(f) for f in (child/'exception.txt',child/'agent/exit-code.txt',verify/'invalid.json'))
         and (verify/'verifier.log').stat().st_size>0 and 0<(verify/'reward.txt').stat().st_size<128,
         'failed regrade or missing verifier evidence')
    score=doc['verifier_result']['rewards']['reward']
    need(runner.native.valid_score(score) and float((verify/'reward.txt').read_text())==score==meta['reward'],
         'interrupted regrade disagrees')
    cases=runner.checked_cases(child,score,runner.lanes.by_name(meta['task_name']))
    need(all(cases[k]==meta[k] for k in ('passed','failed','tests','test_results')),
         'different interrupted cases')
    outputs=runner.native.collected(child,runner.PERMITTED)
    need(set(outputs)=={'/workspace'} and outputs['/workspace'][1]==meta['workspace_sha256'],
         'different interrupted answer')
    need(evaldir.resolve()==evaldir and evaldir.is_dir() and
         all(not x.is_symlink() and (x.is_dir() or (x.is_file() and x.stat().st_nlink==1))
             for x in evaldir.rglob('*')),'linked interrupted job')
    return dict(tree=runner.native.tree_hash(evaldir),trial=child.name,job=sha(job/'result.json'),
                child=sha(children[0]),ctrf=cases['ctrf_sha256'])


def record(line,version,archive,n,author,evaldir,ruling):
    need(type(n) is int and n>0 and type(author) is int and author>0
         and re.fullmatch('v[1-9][0-9]*',version) and re.fullmatch('[a-f0-9]{64}',archive),
         'bad recovery identity')
    tag=f'i{n}'
    base=line/'public-trials'/archive
    grant=read(base/'started.json')['permit']
    need(grant['version']==version and grant['task']==line.name and grant['archive_sha256']==archive
         and grant['round']<n,'wrong original grant')
    gate=line/'gates'/f'{tag}-workspace.json'
    failed=read(gate)
    early=failed==dict(phase='revision',status='FAIL',error='ValueError held trial requires inspection')
    need(early or failed==dict(phase='revision',status='FAIL',error='ValueError exactly one trial required'),
         'not a missing rollout')
    targets=[gate,line/'gates'/f'{tag}-audit.json',line/'review'/f'{tag}-BLOCKED',
             line/'review'/f'{tag}-request.md',line/'review'/f'{tag}-findings.md',line/'snap'/tag/'VERSION']
    files={str(f.relative_to(line)):sha(f) for f in targets}
    need(targets[-1].read_text().strip()==version,'different interrupted snapshot')
    actor=evidence.stage(line,'author',author,tag)
    stream=line/'rounds'/f'author-r{author}.jsonl'
    buildkit=runtime=False
    if early:
        error,=[f for f in (base/'interruption.json',base/'recovery/interruption.json') if os.path.lexists(f)]
        event=read(error)
        buildkit=event.get('first_failure')=='eval'
        runtime=not buildkit and event.get('exception')=='ValueError'
        if runtime:need(isinstance(event.get('at'),str),'missing interruption time')
    pair=timeout_pair(stream,evidence.text(line/'session.author'),version,
                      prestart=base/'session/eval' if early else None,buildkit=buildkit,
                      runtime_at=event['at'] if runtime else None)
    need(actor['stream']==sha(stream),'author stream changed')
    meta=read(base/'session/solve.json')
    need(meta['archive_sha256']==archive and meta['task_name']=='terminal-bench/'+line.name
         and meta['model']==runner.MODEL and meta['effort']==runner.EFFORT,
         'original solve identity changed')
    common=dict(task=line.name,version=version,archive=archive,round=n,author=author,
                bindings=files,actor=actor,ruling=sha(ruling),permit=sha(base/'started.json'),
                controls=sha(base/'controls.json'),solve=sha(base/'session/solve.json'),trial=meta['trial'],
                session=meta['session_sha256'],submission=meta['submission_sha256'])
    if not early:
        return dict(common,reason=REASON,timeout=pair,retired=halted(evaldir,meta))
    from . import replay_preflight
    expected=dict(at=event.get('at'),phase='solver-or-regrade',exception='CalledProcessError')
    if runtime:expected['exception']='ValueError'
    if buildkit:
        expected.update(exception='ValueError',first_failure='eval',failures=event.get('failures'))
    need(event==expected and datetime.fromisoformat(event['at']).tzinfo is not None,
         'wrong preflight incident')
    answer,=[p for p in (base/'session/captured',line/'p19-source'/version/'payload/rollout/run-001')
             if os.path.lexists(p)]
    need(sha(answer/'session.jsonl')==meta['session_sha256'],'different preflight session')
    retired=replay_preflight.original(evaldir,base/'session/solve',meta,answer/'submission.tar.gz',
                                      build_failure=error if buildkit else None,runtime=runtime)
    reason=RUNTIME if runtime else BUILD if buildkit else PRESTART
    return dict(common,reason=reason,call=pair,interruption=sha(error),retired=retired)


def proof(line,version,archive,receipt):
    home=line/'public-trials'/archive
    local=home/'recovery'
    finished=read(home/'finished.json')
    note=read(receipt)
    expected_files={'intent.json','ruling.md','interrupted-eval'}
    if note['reason'] in PREFLIGHT:expected_files.add('interruption.json')
    need(finished['recovery_sha256']==sha(receipt)==sha(local/'intent.json')
         and set(x.name for x in local.iterdir())==expected_files,
         'missing recovery authorization')
    expected=record(line,version,archive,note['round'],note['author'],
                    local/'interrupted-eval',local/'ruling.md')
    feedback=read(home/'feedback.json')
    need(note==expected and feedback['replay'] not in (note['retired']['trial'],note['trial'])
         and feedback['trial']==note['trial'],'wrong replay authorization')
    return dict(recovery=finished['recovery_sha256'])
