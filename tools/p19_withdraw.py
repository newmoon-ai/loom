#!/usr/bin/env python3
"""Return a locally signed, unpublished P19 delivery to its original authors. Default is dry run."""
from pathlib import Path
import argparse
from contextlib import ExitStack
import fcntl
import json
import os
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import p19_audit
import p19_author
import p19_emit
from workspace import trial
from workspace.evidence import text
from workspace.package import need,sha,read,save
from workspace_coordinator import event


def unpaired(root,line,info):
    # A signed secondary waiting for its peer has four staged files and no export.
    suffix=info.get('variant','')
    need(re.fullmatch(r'-q[0-9]{2}',suffix) and line.name.endswith(suffix)
         and all(not os.path.lexists(p) for p in (line/'DELIVERED',
             root/'local-results'/info['pipeline']/line.name,
             root/'acceptance'/info['pipeline']/(line.name+'.json'),
             root/'acceptance/dedup'/(line.name+'.json'))),
         'expected an unexported secondary before pair review')
    previous=read(line/'gates/accepted.json')
    version=previous['version']
    pkg,dest=p19_author.paths(line,version)
    binding=p19_audit.package.verify(pkg,dest,info,line.name)
    os.environ['LOOM_CORE']=str(p19_audit.CORE)
    record=p19_audit.evidence.final(line,previous['round'],version,binding,info)
    need(previous==record,'pre-export signatures or evidence changed')
    audit=p19_audit.consumer.audit(dest/'payload')
    need(audit['task']=='terminal-bench/'+line.name and audit['archive']==previous['archive']
         and audit['files'][p19_emit.D+'verify.json']==previous['verify']
         and audit['trial']==previous['trial'] and audit['replay']==previous['replay']
         and audit['cases']==previous['tests'] and audit['passed']==previous['passed']
         and audit['reward']==previous['reward'],'staged evidence changed')
    return dict(audit,version=version,revision=previous['round'])


def rejected_trace(root,line,info,n,refusal):
    """Evidence for quarantine only. An export must still pass every consumer check."""
    hold=line/'gates'/f'i{n}-export-hold.txt'
    need(hold.is_file() and hold.resolve()==hold and hold.stat().st_nlink==1 and
         isinstance(refusal,str) and sha(hold)==refusal and
         all(not os.path.lexists(p) for p in (line/'DELIVERED',
             root/'local-results'/info['pipeline']/line.name,
             root/'acceptance'/info['pipeline']/(line.name+'.json'),
             root/'acceptance/dedup'/(line.name+'.json'))),'expected a refused export with no local delivery')
    accepted=read(line/'gates/accepted.json')
    version=accepted['version']
    pkg,dest=p19_author.paths(line,version)
    binding=p19_audit.package.verify(pkg,dest,info,line.name)
    os.environ['LOOM_CORE']=str(p19_audit.CORE)
    # final() checks both signatures and replays the original capture, controls and regrade.
    need(accepted==p19_audit.evidence.final(line,n,version,binding,info),'refused signatures changed')
    src=dest/'payload'
    files=p19_emit.file_set(src)
    name=p19_emit.D
    meta=read(src/name/'verify.json')
    need(accepted['round']==n and accepted['archive']==files['task.tar']==meta['archive_sha256'] and
         accepted['verify']==files[name+'verify.json'] and
         meta['session_sha256']==files[name+'session.jsonl'] and
         meta['submission_sha256']==files[name+'submission.tar.gz'] and
         meta['task_name']=='terminal-bench/'+line.name and meta['trial']==accepted['trial'] and
         meta['eval']['trial']==accepted['replay'],'refused payload changed')
    try:
        p19_audit.package.check_trace(src/name/'session.jsonl')
    except ValueError as exc:
        need(str(exc) in ('local CLI credential in trace','private host metadata in answer trace',
             'private resolver in answer trace','private relay configuration in answer trace') and
             text(hold)=='ValueError '+str(exc) and sha(hold)==refusal,'different privacy hold')
    else:
        raise ValueError('expected reproducible privacy refusal')
    return dict(revision=n,version=version,archive=accepted['archive'],files=files,refused_trace=refusal)


def request(line,info,archive,finding_hash,pair_hash=None):
    root=p19_emit.root_for(line)
    need(re.fullmatch('[a-f0-9]{64}',archive),'exact archive digest required')
    source=root/'acceptance/qa'/line.name/(archive+'.json')
    need(sha(source)==finding_hash,'QA finding changed')
    finding=read(source)
    need(finding['task']==line.name and finding['archive']==archive and
         isinstance(finding['reason'],str) and finding['reason'].strip() and
         type(finding['issue']) is int and finding['issue']>0,'unbound QA finding')
    n=int(text(line/'IROUND'))
    next_input=line/'in'/f'i{n+1}.txt'
    need(text(line/'STATE').startswith(f'IDONE i{n} audited=READY rc=0 ') and
         text(line/'READY')==f'i{n} '+archive and
         not any(os.path.lexists(line/name) for name in ('STOP','PAUSE','PUBLISHED','COORD-RULING')) and
         not os.path.lexists(next_input) and (line/'PUBLISH-HOLD').is_file(),
         'expected an idle, held local delivery without pending inputs')
    notes=[]
    for f in (root/'acceptance/dedup').glob('*.json'):
        pair=read(f)
        if line.name in (pair['task'],pair['peer']):notes.append((f,pair))
    exported=os.path.lexists(line/'DELIVERED')
    if pair_hash is None:
        need(not notes,'protect both sides of a signed pair')
    else:
        need(exported and info.get('variant')=='-q02' and line.name.endswith('-q02') and len(notes)==1,
             'only a released second task with a single dependent review may retire that review')
        path,note=notes[0]
        need(path.name==line.name+'.json' and sha(path)==pair_hash and note['task']==line.name
             and note['peer']==line.name[:-4] and note['archive']==archive and note['decision']=='independent',
             'wrong archived pair or digest')
    if 'refused_trace' in finding:
        need(not exported and not notes and pair_hash is None,'unpublished and unpaired trace required')
        previous=rejected_trace(root,line,info,n,finding['refused_trace'])
    else:
        previous=(p19_audit.delivered(root,line,info,deep=True) if exported else unpaired(root,line,info))
    need(previous['revision']==n and previous['archive']==archive and previous['version']==finding['version'],
         'signed revision mismatch')
    return dict(task=line.name,pipeline=info['pipeline'],archive=archive,version=previous['version'],
                exported=exported,prior=previous,issue=finding['issue'],reason=finding['reason'],finding=finding_hash,
                status=sha(line/'workspace-status.md'),state=sha(line/'STATE'),hold=sha(line/'PUBLISH-HOLD'),
                next_round=n+1,retired_pair=pair_hash)


def withdraw(line,info,archive,finding_hash,apply=False,*,pair_hash=None,dataset_review=None):
    """Keep READY in place until the prior payload and every receipt are safely out of circulation."""
    root=p19_emit.root_for(line)
    with ExitStack() as stack:
        workspace=stack.enter_context((line/'gates/workspace.lock').open('a'))
        fcntl.flock(workspace,fcntl.LOCK_EX)
        if apply:stack.enter_context(p19_emit.publication_lock(line,info))
        export=stack.enter_context((line/'gates/export.lock').open('a'))
        fcntl.flock(export,fcntl.LOCK_EX)
        plan=request(line,info,archive,finding_hash,pair_hash)
        if dataset_review is not None:
            need(dataset_review['task']==line.name and dataset_review['prior_archive']==archive
                 and dataset_review['use']=='training' and dataset_review['source_reviewed'] is True
                 and dataset_review['intake']==sha(line/'intake.json'),'wrong dataset review')
            plan['dataset_review']=p19_audit.package.digest(dataset_review)
            flags=(root/'acceptance/dataset'/(line.name+'.json'),line/'in/dataset-review.json')
            need(not any(os.path.lexists(f) for f in flags),'do not replace an earlier dataset review')
        parent=root/'acceptance/withdrawn'/line.name
        dest=parent/archive
        need(dest.resolve()==dest and not os.path.lexists(dest),'withdrawal already recorded or unsafe destination')
        if not apply:return dict(plan,applied=False)
        parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        pipeline=info['pipeline']
        sources=[]
        if pair_hash is not None:
            sources.append((root/'acceptance/dedup'/(line.name+'.json'),'pair.json'))
        if plan['exported']:
            sources.extend([(line/'DELIVERED','DELIVERED'),
                            (root/'local-results'/pipeline/line.name,'delivery'),
                            (root/'acceptance'/pipeline/(line.name+'.json'),'receipt.json')])
        sources.extend([(line/'gates/accepted.json','accepted.json'),
                        (line/'workspace-status.md','workspace-status.md')])
        notice=(f"站内复核 #{plan['issue']}，{plan['version']} 已撤回，原实跑和双签保留。\n"
                +plan['reason']+"\n请在原题号下创建新版本，用新归档重新初审、验题、复判与终审。"
                "禁止覆盖旧版或复用旧答卷。\n")
        changes=[]
        dest.mkdir(mode=0o700)
        try:
            save(dest/'withdrawal.json',dict(plan,at=trial.now()))
            (dest/'STATE').write_bytes((line/'STATE').read_bytes())
            need(sha(dest/'STATE')==plan['state'],'line state changed during preparation')
            for path,name in sources:
                path.rename(dest/name)
                changes.append((path,dest/name))
            if pair_hash is not None:need(sha(dest/'pair.json')==pair_hash,'pair changed during withdrawal')
            need(read(dest/'accepted.json')['archive']==archive,'archival copy changed')
            if 'refused_trace' in plan['prior']:
                marker=line/'gates'/f"i{plan['next_round']-1}-export-hold.txt"
                (dest/'export-hold.txt').write_bytes(marker.read_bytes())
                need(sha(dest/'export-hold.txt')==plan['prior']['refused_trace'],'privacy hold changed')
            if plan['exported']:
                need(p19_emit.file_set(dest/'delivery')==plan['prior']['files'] and
                     read(dest/'receipt.json')['files']==plan['prior']['files'],'archived export changed')
            else:
                _,staged=p19_author.paths(line,plan['version'])
                need(p19_emit.file_set(staged/'payload')==plan['prior']['files'] and
                     not os.path.lexists(root/'acceptance/dedup'/(line.name+'.json')),
                     'staged answer or pair changed')
            if dataset_review is not None:
                for flag in flags:
                    flag.parent.mkdir(parents=True,exist_ok=True)
                    need(flag.parent.resolve()==flag.parent,'unsafe dataset directory')
                    with flag.open('x') as out:
                        changes.append((flag,None))
                        json.dump(dataset_review,out,indent=2,ensure_ascii=False)
                        out.write('\n')
                need(sha(flags[0])==sha(flags[1]),'different dataset review')
            for path in (line/'workspace-status.md',line/'in'/f"i{plan['next_round']}.txt"):
                with path.open('x') as out:
                    changes.append((path,None))
                    out.write(notice)
            need(sha(line/'PUBLISH-HOLD')==plan['hold'] and sha(line/'STATE')==plan['state'] and
                 text(line/'READY')==f"i{plan['prior']['revision']} "+archive,'held delivery changed')
            (line/'READY').rename(dest/'READY')
        except BaseException:
            for path,target in reversed(changes):
                if target is None:path.unlink()
                else:target.rename(path)
            dest.rename(parent/(archive+'.aborted-'+os.urandom(6).hex()))
            raise
        event(line,f"WITHDRAW {archive} REOPEN i{plan['next_round']} issue={plan['issue']}")
        return dict(plan,applied=True)


def mark_pair_hold(line,dest,plan):
    """Project the signed hold for local inspection. The immutable history stays authoritative."""
    flag=line/'PAIR-PAUSE'
    need(not os.path.lexists(flag),'a local pair hold already exists')
    note={k:plan[k] for k in ('task','archive','peer','peer_archive','issue','pair')}
    note['history_sha256']=sha(dest/'pause.json')
    # Never truncate an unrelated marker. The link fails closed on concurrent creation.
    tmp=dest/'.hold-stage'
    save(tmp,note)
    try:
        os.link(tmp,flag)
    finally:
        tmp.unlink()


def pause_pair(line,info,archive,primary_archive,finding_hash,pair_hash,apply=False):
    """Unlist the signed secondary only. The QA finding belongs to its primary."""
    root=p19_emit.root_for(line)
    name=p19_emit.family(line,info)
    need(info.get('variant')=='-q02' and all(isinstance(h,str) and re.fullmatch('[a-f0-9]{64}',h)
         for h in (archive,primary_archive,finding_hash,pair_hash)) and archive!=primary_archive,
         'need one secondary, both versions, primary finding and exact pair review')
    group=p19_emit.group_lines(root,info,name)
    need(set(group)=={name,line.name} and group[line.name]==line,'expected a single released secondary')
    primary=group[name]
    lane=info['pipeline']
    pair=root/'acceptance/dedup'/(line.name+'.json')
    finding=root/'acceptance/qa'/name/(primary_archive+'.json')
    out=root/'local-results'/lane/line.name
    receipt=root/'acceptance'/lane/(line.name+'.json')
    dest=root/'acceptance/pair-history'/line.name/pair_hash
    with ExitStack() as stack:
        def lock(path):
            handle=stack.enter_context(path.open('a'))
            fcntl.flock(handle,fcntl.LOCK_EX)
        for t in (primary,line):lock(t/'gates/workspace.lock')
        if apply:stack.enter_context(p19_emit.publication_lock(line,info))
        for t in (primary,line):lock(t/'gates/export.lock')
        main_info=p19_audit.p19_input.check(primary)
        need(main_info['pipeline']==lane and not main_info.get('variant') and
             main_info['repo']==info['repo'] and p19_emit.root_for(primary)==root,'primary intake changed')
        need(dest.resolve()==dest and not os.path.lexists(dest),'review was already archived')
        def check():
            need(p19_emit.group_lines(root,info,name)==group,'family changed')
            need(sha(pair)==pair_hash and sha(finding)==finding_hash,'changed pair or finding')
            note=read(pair)
            need(note['task']==line.name and note['peer']==name and note['archive']==archive and
                 note['peer_archive']==primary_archive and note['decision']=='independent','wrong pair')
            need(not os.path.lexists(root/'acceptance/qa'/line.name/(archive+'.json')),
                 'the secondary has its own finding and requires separate review')
            for doc in pair.parent.glob('*.json'):
                if doc==pair:continue
                record=read(doc)
                need(not {name,line.name}.intersection((record['task'],record['peer'])),'additional pair dependency')
            for t,h in ((primary,primary_archive),(line,archive)):
                n=int(text(t/'IROUND'))
                need(text(t/'STATE').startswith(f'IDONE i{n} audited=READY rc=0 ') and
                     text(t/'READY')==f'i{n} '+h and (t/'PUBLISH-HOLD').is_file() and
                     not any(os.path.lexists(t/a) for a in ('PUBLISHED','STOP','PAUSE','COORD-RULING',f'in/i{n+1}.txt')),
                     'expected idle and unpublished signed versions')
        check()
        qa=read(finding)
        a=p19_audit.delivered(root,primary,main_info,True)
        b=p19_audit.delivered(root,line,info,True,retiring_primary=(name,primary_archive,finding_hash))
        need(qa['task']==name and qa['archive']==a['archive']==primary_archive and
             qa['version']==a['version'] and type(qa['issue']) is int and qa['issue']>0 and
             isinstance(qa['reason'],str) and qa['reason'].strip() and b['archive']==archive,
             'wrong signed archives or finding')
        plan=dict(task=line.name,archive=archive,version=b['version'],peer=name,peer_archive=primary_archive,
                  finding=finding_hash,issue=qa['issue'],pair=pair_hash,files=b['files'],
                  signature=sha(line/'gates/accepted.json'),ready=sha(line/'READY'),state=sha(line/'STATE'),
                  receipt=sha(receipt),marker=sha(line/'DELIVERED'))
        if not apply:return dict(plan,applied=False)
        dest.mkdir(mode=0o700,parents=True)
        changed=[]
        try:
            save(dest/'pause.json',dict(plan,at=trial.now()))
            check()
            for src,filename in ((line/'DELIVERED','DELIVERED'),(out,'delivery'),(receipt,'receipt.json'),(pair,'pair.json')):
                need(src.resolve()==src,'linked pair evidence')
                src.rename(dest/filename)
                changed.append((src,dest/filename))
            need(sha(dest/'pair.json')==pair_hash and sha(dest/'receipt.json')==plan['receipt'] and
                 sha(dest/'DELIVERED')==plan['marker'] and p19_emit.file_set(dest/'delivery')==b['files'] and
                 sha(line/'gates/accepted.json')==plan['signature'] and sha(line/'READY')==plan['ready'] and
                 sha(line/'STATE')==plan['state'] and sha(finding)==finding_hash,'pair history changed')
            kept=unpaired(root,line,info)
            need(kept['archive']==archive and kept['files']==b['files'],'staged secondary changed')
            mark_pair_hold(line,dest,plan)
        except BaseException:
            for src,saved in reversed(changed):saved.rename(src)
            dest.rename(dest.with_name(pair_hash+'.aborted-'+os.urandom(6).hex()))
            raise
        event(line,f"PAIR_RECHECK {pair_hash} HOLD {archive} peer={primary_archive} issue={qa['issue']}")
        return dict(plan,applied=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('line',type=Path)
    parser.add_argument('--archive',required=True)
    parser.add_argument('--finding-sha256',required=True)
    parser.add_argument('--pair-sha256',help='retire the exact review for a released secondary before revising it')
    parser.add_argument('--pause-for-primary',metavar='PRIMARY_ARCHIVE',
                        help='unlist the sole secondary during primary QA, keep its original signatures and run')
    parser.add_argument('--dataset-review',type=Path,help='optional source review for a new training-data version')
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    line,info=p19_author.context(args.line)
    if args.pause_for_primary is not None:
        if not args.pair_sha256 or args.dataset_review:parser.error('need exact pair hash and no dataset change')
        result=pause_pair(line,info,args.archive,args.pause_for_primary,args.finding_sha256,args.pair_sha256,args.apply)
        print(json.dumps({k:result[k] for k in ('task','archive','peer','peer_archive','issue','applied')}))
        return
    plan=withdraw(line,info,args.archive,args.finding_sha256,args.apply,pair_hash=args.pair_sha256,
                  dataset_review=read(args.dataset_review) if args.dataset_review else None)
    print(json.dumps({k:plan[k] for k in ('task','archive','version','next_round','issue','exported','applied')}))


if __name__=='__main__':main()
