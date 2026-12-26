#!/usr/bin/env python3
"""Operator-only recovery of a proven replay preflight or cleanup timeout."""
import argparse
import fcntl
import os
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import p19_author
import p19_emit
from workspace import docker_admission, evidence, harbor, isolation, package, runner, trial
from workspace import regrade_recovery as recovery
from workspace.package import need, read, save, sha


def paused(line,version,n):
    tag=f'i{n}'
    need((line/'STATE').read_text().startswith(f'IDONE {tag} audited=BLOCKED rc=0 ')
         and evidence.text(line/'IROUND')==str(n) and evidence.text(line/'work/out/VERSION')==version
         and (line/'PUBLISH-HOLD').is_file(),'line changed or not blocked')
    rule=line/'COORD-RULING'
    sha(rule)
    first=rule.read_text().splitlines()[0]
    need(line.name in first and tag in first and 'BLOCKED' in first and '作者侧必修 0 条' in first,
         'need a coordinator-only block')
    need(not any(os.path.lexists(line/f) for f in ('PAUSE','STOP','PUBLISHED','READY','DELIVERED',
         f'in/i{n+1}.txt',f'snap/i{n+1}',f'gates/i{n+1}-workspace.json',f'review/{tag}-READY',
         'gates/accepted.json')),'new action already started')
    if os.path.lexists(line/'.running'):
        pid=int(evidence.text(line/'.running').split()[0])
        need(pid>0 and not Path('/proc',str(pid)).exists(),'a role is still running')
    for root in (line/'work/source',line/'p19-source'):
        need(not any(int(f.name[1:])>int(version[1:]) for f in root.iterdir()
                     if re.fullmatch('v[1-9][0-9]*',f.name)),'newer version exists')


def inspect(line,info,version,archive,n,author):
    need(re.fullmatch('[a-f0-9]{64}',archive) and re.fullmatch('v[1-9][0-9]*',version)
         and type(n) is int and n>0 and type(author) is int and author>0,'bad operator input')
    paused(line,version,n)
    pkg,dest=p19_author.paths(line,version)
    binding=package.verify(pkg,dest,info,line.name)
    need(binding['archive_sha256']==archive,'wrong frozen archive')
    grant=trial.permit(line,version,binding,active=True)
    home=line/'public-trials'/archive
    payload=dest/'payload'
    work=home/'session'
    stage=work/'captured'
    approval=p19_emit.root_for(line)/'acceptance/recovery'/line.name/(archive+'.json')
    need(approval.resolve()==approval and home.resolve()==home and
         not any(os.path.lexists(p) for p in (approval,home/'finished.json',home/'feedback.json',
              home/'recovery',payload/'rollout')),
         'recovery or delivery already exists')
    start=read(home/'started.json')
    need(start['permit']==grant and start['harbor']=='0.23.0','different permit or runtime')
    need({p.name for p in stage.iterdir()}=={'session.jsonl','submission.tar.gz'}
         and {p.name for p in work.iterdir()}=={'captured','solve','solve.json','eval'},
         'ambiguous capture or replay')
    need(len(list((line/'rounds').glob('author-r*.jsonl')))==author,'later author exists')
    ctl=trial.controls(home,binding,start['harbor'])
    need(ctl==read(home/'controls.json'),'different controls')
    meta=runner.verified_capture(work,stage,binding,start['harbor'])
    need('eval' not in meta and meta==read(work/'solve.json')
         and meta['task_checksum']==ctl['oracle']['task_checksum']
         and [x['name'] for x in meta['test_results']]==[x['name'] for x in ctl['oracle']['test_results']],
         'different original solver evidence')
    isolation.review(work/'solve','solve')
    evidence.history(line)
    note=recovery.record(line,version,archive,n,author,work/'eval',line/'COORD-RULING')
    old=note['retired']['trial']
    originals={meta['trial'],ctl['oracle']['trial'],ctl['nop']['trial']}
    need(len(originals)==3 and old not in originals and sha(stage/'session.jsonl')==note['session']
         and sha(stage/'submission.tar.gz')==note['submission'],'different capture or repeated trial')
    if note['reason'] in recovery.PREFLIGHT:
        from workspace import layer_replay
        need((old is None)==(note['reason']!=recovery.BUILD)
             and note['interruption']==sha(home/'interruption.json')
             and (note['reason']==recovery.RUNTIME
                  or (work/'eval/forge_task_agent.py').read_bytes()==layer_replay.plugin().encode()),
             'not a checked replay preflight')
    else:
        need(old and not os.path.lexists(home/'interruption.json'),'unexpected interruption')
        isolation.review(work/'eval','eval')
    return note,approval,binding,ctl,meta,home,payload


def complete(line,info,version,archive,n,author,apply=None):
    lock=line/'gates/workspace.lock'
    sha(lock)
    with lock.open('rb') as guard:
        fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
        proof=inspect(line,info,version,archive,n,author)
        note,approval,binding,ctl,meta,home,payload=proof
        pin=package.digest(note)
        if apply is None:
            print('Inspected unchanged answer',line.name,meta['trial'],pin)
            return pin
        need(pin==apply and harbor.version()=='0.23.0','operator must approve this exact inspection')
        docker_admission.before_trial()
        paused(line,version,n)
        work=home/'session'
        local=home/'recovery'
        need(trial.permit(line,version,binding,active=True)==read(home/'started.json')['permit']
             and sha(line/'COORD-RULING')==note['ruling'] and not os.path.lexists(local)
             and not os.path.lexists(approval),'authority changed')
        approval.parent.mkdir(parents=True,exist_ok=True)
        save(approval,note)
        local.mkdir(mode=0o700)
        save(local/'intent.json',note)
        with (local/'ruling.md').open('xb') as f:
            f.write((line/'COORD-RULING').read_bytes())
        need(sha(local/'intent.json')==sha(approval) and sha(local/'ruling.md')==note['ruling']
             and runner.native.tree_hash(work/'eval')==note['retired']['tree'],'incident changed')
        (work/'eval').rename(local/'interrupted-eval')
        need(recovery.record(line,version,archive,n,author,local/'interrupted-eval',local/'ruling.md')==note,
             'retired evidence mismatch')
        print('Regrading the original answer',line.name,meta['trial'],flush=True)
        result=runner.finish_capture(payload,work,binding,'0.23.0',meta)
        need(result['eval']['trial']!=note['retired']['trial'] and
             runner.audit(payload,work,binding,'0.23.0')==result,'new replay evidence mismatch')
        isolation.review(work/'eval','eval')
        feedback=trial.feedback(line,version,binding,home,ctl,result)
        paused(line,version,n)
        need(read(approval)==note and sha(line/'COORD-RULING')==note['ruling'],'operator authorization changed')
        if note['reason'] in recovery.PREFLIGHT:
            need(note['interruption']==sha(home/'interruption.json')
                 and not os.path.lexists(local/'interruption.json'),'interruption changed')
            (home/'interruption.json').rename(local/'interruption.json')
        save(home/'feedback.json',feedback)
        save(home/'finished.json',dict(at=trial.now(),feedback_sha256=sha(home/'feedback.json'),
                                       recovery_sha256=sha(approval)))
        need(feedback==trial.audit(line,version,binding) and
             evidence.recovery_proof(line,version,archive)==dict(recovery=sha(approval)),'final audit failed')
        print('Regrade verified, pending independent review',feedback['passed'],feedback['tests'],feedback['replay'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--line',type=Path,required=True)
    parser.add_argument('--version',required=True)
    parser.add_argument('--archive',required=True)
    parser.add_argument('--round',type=int,required=True)
    parser.add_argument('--author-round',type=int,required=True)
    parser.add_argument('--apply',help='exact digest printed by the read-only inspection')
    args=parser.parse_args()
    line,info=p19_author.context(args.line)
    complete(line,info,args.version,args.archive,args.round,args.author_round,args.apply)
