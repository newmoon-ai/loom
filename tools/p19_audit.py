#!/usr/bin/env python3
"""Read-only P19 cohort accounting. One row per admission, regardless of repairs or model score."""
from pathlib import Path
import argparse
from collections import Counter, defaultdict
import datetime
import json
import os
import re
import sys

ENGINE=Path(__file__).resolve().parents[1]
CORE=ENGINE/('core-observed' if (ENGINE/'core-observed').is_dir() else 'core')
sys.path[:0]=[str(ENGINE/'tools'),str(CORE/'tools')]
import p19_input
import p19_author
import p19_emit
from workspace import package,consumer,evidence,trial
from workspace.package import read,sha,need,save


def tally(rows):
    totals={}
    for lane in sorted(set(i['adapter'] for i in rows))+['total']:
        subset=[i for i in rows if lane=='total' or i['adapter']==lane]
        accepted=sum(i['accepted'] for i in subset)
        n=len(subset)
        totals[lane]=dict(opened=n,accepted=accepted,remaining=n-accepted,
                          above_ninety=accepted*10>n*9,
                          rate=round(accepted*100/n,2) if n else None,
                          stages=dict(Counter(i['stage'] for i in subset)))
    return totals


def cohort(path,expected):
    need(sha(path)==expected,'admissions changed')
    records=read(path)
    need(isinstance(records,list) and records and len(records)==len({r['task'] for r in records})==
         len({r['path'] for r in records}),'empty or duplicate cohort')
    for r in records:
        name,rel=r['task'],Path(r['path'])
        need(rel.name==name and re.fullmatch(r'p19-(?:0[1-9]|10)-[a-z0-9._-]+',name) and
             not rel.is_absolute() and '..' not in rel.parts and rel.parts[0]=='local','unsafe admission')
    return records


def delivered(root,line,info,deep,*,retiring_primary=None):
    folder=root/'local-results'/info['pipeline']/line.name
    receipt=root/'acceptance'/info['pipeline']/(line.name+'.json')
    marker=evidence.text(line/'DELIVERED')
    record=read(line/'gates/accepted.json')
    tag='i'+str(record['round'])
    need(record['task']==line.name and record['adapter']==info['pipeline'] and
         evidence.text(line/'READY')==tag+' '+record['archive'] and
         marker==f'{tag} {folder} {record["archive"]}' and
         not (line/'STOP').exists() and
         p19_emit.distinct(line,info,record,retiring_primary=retiring_primary),'unsettled delivery')
    audit=consumer.audit(folder)
    need(read(receipt)==dict(record,files=audit['files'],publishable=False) and
         audit['archive']==record['archive'] and audit['task']=='terminal-bench/'+line.name and
         audit['files'][p19_emit.D+'verify.json']==record['verify'] and
         audit['trial']==record['trial'] and audit['replay']==record['replay'] and
         audit['cases']==record['tests'] and audit['passed']==record['passed'] and
         audit['reward']==record['reward'],'local receipt differs from exported content')
    pkg,dest=p19_author.paths(line,record['version'])
    bind=package.verify(pkg,dest,info,line.name)
    need(bind['archive_sha256']==audit['archive'] and
         p19_emit.file_set(dest/'payload')==audit['files'],'staged and exported files differ')
    if deep:
        os.environ['LOOM_CORE']=str(CORE)
        from workspace import dataset
        dataset.check(pkg,line,bind['archive_sha256'],authority=root)
        final=evidence.final(line,record['round'],record['version'],bind,info)
        need(final==record,'raw station evidence changed')
    from workspace import provenance
    origin=provenance.check(pkg,line,info,authority=root if deep else None,required=False)
    if deep and origin is not None and info['pipeline']=='01-bugfix':
        from workspace import incident
        initial=read(line/'public-trials'/audit['archive']/'started.json')['permit']
        initial_review=line/'review'/('i'+str(initial['round'])+'-findings.md')
        need(sha(initial_review)==initial['review_sha256'],'initial issue review changed')
        incident.reviewed(pkg,evidence.text(initial_review),audit['archive'])
    trial=line/'public-trials'/audit['archive']
    controls=read(trial/'controls.json')
    return dict(archive=audit['archive'],verify=record['verify'],trial=audit['trial'],replay=audit['replay'],
                toolchain=package.toolchains.selected(pkg),cases=audit['cases'],passed=audit['passed'],
                reward=audit['reward'],oracle_passed=controls['oracle']['passed'],
                nop_passed=controls['nop']['passed'],git=bind['git'],base=bind['public_index'],
                files=audit['files'],version=record['version'],revision=record['round'],origin=origin)


def inspect(root,r,deep,in_scope=True):
    line=root/r['path']
    result=dict(task=r['task'],adapter=r['adapter'],source=r.get('source') or None,repo=r['repo'],
                accepted=False,stage='unresolved',state='',path=r['path'])
    try:
        need(sha(line/'intake.json')==r['intake'],'intake changed')
        info=p19_input.check(line)
        need(info['pipeline']==r['adapter'] and info['config_digest']==r['image'] and
             info['repo']==r['repo'] and info['commit']==r['commit'] and
             info.get('upstream_version')==r.get('source'),'cohort identity mismatch')
        raw=(line/'STATE').read_text().split()
        result.update(state=' '.join(raw[:3]),wave=info.get('wave',1),variant=info.get('variant') or '',
                      attempts=len(list((line/'public-trials').glob('*/started.json'))),
                      iterations=len(list((line/'p19-source').glob('*/sealed.json'))),
                      returned=len(list((line/'review').glob('*-REVISE'))),
                      abandoned=len(list((line/'review').glob('*-ABANDON'))))
        if not in_scope:
            result['stage']='pending_release'
        elif (line/'DELIVERED').exists():
            checks=delivered(root,line,info,deep)
            trial.check_available(line,checks['archive'])
            result.update(**checks,accepted=True,stage='delivered')
        elif (line/'STOP').exists():result['stage']='stopped'
        elif (line/'READY').exists():
            if info.get('variant') and not (root/'acceptance/dedup'/(line.name+'.json')).exists():
                result['stage']='dedup'
            else:result['stage']='export_hold'
        elif not raw or raw[0]=='FAILED':result['stage']='dispatch'
        elif raw[0]=='NEW':result['stage']='admitted'
        elif len(raw)>1 and raw[1].startswith('i'):
            stage='implementation'
            vf=line/'work/out/VERSION'
            if vf.is_file() and re.fullmatch(r'v[1-9]\d*',vf.read_text().strip()):
                sealed=line/'p19-source'/vf.read_text().strip()/'sealed.json'
                if sealed.is_file():
                    ident=read(sealed)['archive']
                    need(re.fullmatch('[a-f0-9]{64}',ident),'bad sealed digest')
                    home=line/'public-trials'/ident
                    stage='frozen'
                    if (line/'author-trials'/(ident+'.permit.json')).is_file():stage='authorized'
                    if (home/'started.json').exists():stage='controls'
                    if (home/'session/solve').is_dir():stage='solver'
                    if (home/'session/eval').is_dir():stage='regrade'
                    if (home/'finished.json').exists():stage='final_review'
                    if (home/'interruption.json').exists():stage='interruption'
                    if os.path.lexists(trial.review_record(line,ident)):stage='review_hold'
            if 'audited=BLOCKED' in raw:stage='review_hold'
            result['stage']=stage
        else:result['stage']='design'
    except Exception as exc:
        result.update(stage='invalid',accepted=False,error=type(exc).__name__+' '+str(exc)[:280])
    return result


def uniquely(rows):
    """Quarantine both entries when two lines claim the same artifact or trial."""
    groups=defaultdict(set)
    for i,r in enumerate(rows):
        if not r['accepted']:continue
        for key in ('archive','trial','replay'):
            groups[('archive' if key=='archive' else 'trial',r[key])].add(i)
    for ids in groups.values():
        if len(ids)>1:
            for i in ids: rows[i].update(accepted=False,stage='duplicate',error='shared trial or archive')
    return rows


def check_all(root,records,deep,workers=1,*,installed=None):
    """Preserve roster order. Cross-task identity checks run once in the parent."""
    need(type(workers) is int and 1<=workers<=8,'audit workers must be between 1 and 8')
    selected=[installed is None or r['task'] in installed for r in records]
    if workers==1:
        return uniquely([inspect(root,r,deep,flag) for r,flag in zip(records,selected)])
    from concurrent.futures import ProcessPoolExecutor
    from itertools import repeat
    with ProcessPoolExecutor(max_workers=workers) as pool:
        results=list(pool.map(inspect,repeat(root),records,repeat(deep),selected))
    need(len(results)==len(records) and all(a['task']==b['task'] for a,b in zip(results,records)),
         'missing or mismatched inspection results')
    return uniquely(results)


def unique_split_keys(pairs):
    mapping={}
    for key,value in pairs:
        need(key not in mapping,'duplicate task in split assignments')
        mapping[key]=value
    return mapping


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cohort',type=Path)
    parser.add_argument('--sha256',required=True)
    parser.add_argument('--deep',action='store_true',help='check original evidence for every exported task')
    parser.add_argument('--workers',type=int,choices=range(1,9),default=1,help='parallel task inspections')
    parser.add_argument('--out',type=Path,help='private report, outside the delivery tree')
    parser.add_argument('--receiver-root',type=Path,
                        help='require separate build/load, delivery and control receipts under SERIES/TASK/')
    parser.add_argument('--decision-review',action='store_true',
                        help='locate advisory notes near possible admission errors, without exporting review text')
    parser.add_argument('--gate-holds',action='store_true',
                        help='report latest unresolved reviewer rejections by category, without raw text')
    parser.add_argument('--tool-times',action='store_true',
                        help='report long tool heartbeats and timeouts in recent role traces, without commands')
    parser.add_argument('--input-waits',action='store_true',
                        help='include private diagnostic hints for interactive Python input waits')
    parser.add_argument('--score-history',action='store_true',
                        help='reconstruct scores for all authorized starts, including retired packages')
    parser.add_argument('--source-groups',action='store_true',
                        help='compare changed files and group related repositories for dataset splits')
    parser.add_argument('--isolation-review',action='store_true',
                        help='check offline launch settings and flag session records for private review')
    parser.add_argument('--origin-review',action='store_true',
                        help='require reviewed source metadata and unique instance IDs on every accepted task')
    parser.add_argument('--training-review',action='store_true',
                        help='bind training notices and dependency archives to the prior frozen source')
    parser.add_argument('--split-assignments',type=Path,
                        help='check a JSON object mapping every accepted task ID to its dataset split')
    parser.add_argument('--release-scope',type=Path,metavar='TASKS',
                        help='progress only: pin the installed v2 directories at start, keep every admission in totals')
    args=parser.parse_args()
    if args.release_scope and not (args.out and args.deep and args.receiver_root and args.isolation_review and
                                   args.origin_review and args.training_review and args.source_groups):
        parser.error('--release-scope requires a deep progress report with receivers, origins, isolation, training and source groups')
    if args.release_scope and (args.split_assignments or args.score_history):
        parser.error('use the full cohort audit for split assignments and score history')
    if args.split_assignments and not args.source_groups:parser.error('--split-assignments requires --source-groups')
    if args.gate_holds and not args.out:parser.error('--gate-holds requires --out')
    if args.tool_times and not args.out:parser.error('--tool-times requires --out')
    if args.input_waits and not args.out:parser.error('--input-waits requires --out')
    if args.isolation_review and not (args.deep and args.out):parser.error('--isolation-review requires --deep and --out')
    if args.origin_review and not (args.deep and args.out):parser.error('--origin-review requires --deep and --out')
    if args.training_review and not (args.deep and args.out):parser.error('--training-review requires --deep and --out')
    if args.source_groups and not (args.deep and args.out):parser.error('--source-groups requires --deep and --out')
    if args.score_history and not (args.deep and args.out):parser.error('--score-history requires --deep and --out')
    if args.receiver_root and not args.deep:parser.error('--receiver-root requires --deep')
    root=ENGINE.parent
    records=cohort(args.cohort.absolute(),args.sha256)
    scope=None
    if args.release_scope:
        from workspace import release_scope
        scope=release_scope.start(root,args.release_scope,records)
        need(not args.out.resolve().is_relative_to(scope['directory']),'report inside delivery scope')
        rows=check_all(root,records,args.deep,args.workers,installed=scope['entries'])
    else:
        rows=check_all(root,records,args.deep,args.workers)
    if args.receiver_root:
        from workspace.receipts import qualify
        exported=tally(rows)
        qualify(root,args.receiver_root.absolute(),rows)
    need(sha(args.cohort.absolute())==args.sha256,'admissions changed during inspection')
    result=dict(as_of=datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
                cohort_sha256=args.sha256,deep=args.deep,totals=tally(rows),tasks=rows)
    if args.receiver_root:result['export_totals']=exported
    if args.decision_review:
        from workspace import decision_review
        result['decision_review']=[note for r in rows if r['accepted'] for note in decision_review.inspect(root,r)]
    if args.gate_holds:
        from workspace.input_waits import recent_rejection
        result['gate_holds']=[x for r in records for x in recent_rejection(root/r['path'],root=root)]
    if args.tool_times:
        from workspace.input_waits import recent_tools
        result['tool_times']=[hint for r in records for hint in recent_tools(root/r['path'])]
    if args.input_waits:
        from workspace.input_waits import inspect as input_waits
        result['input_waits']=[hint for r in records for hint in input_waits(root/r['path'])]
    if args.isolation_review:
        from workspace.isolation import audit_line
        result['isolation']=[audit_line(root,row) for row in rows if row['accepted']]
    if args.origin_review:
        from workspace import provenance
        result['instances']=provenance.index(rows)
    if args.score_history:
        from workspace.score_history import build
        result['score_history']=build(root,rows,args.workers)
        need(sha(args.cohort.absolute())==args.sha256,'admissions changed during history inspection')
    if args.source_groups:
        from workspace import source_groups
        result['source_groups']=source_groups.build(root,rows)
        result['training_links']=source_groups.training_links(result['source_groups'],rows)
        if args.split_assignments:
            assignments=args.split_assignments.absolute()
            before=sha(assignments)
            mapping=json.loads(assignments.read_bytes(),object_pairs_hook=unique_split_keys)
            result['split_check']=source_groups.verify_split(result['training_links'],mapping)
            need(sha(assignments)==before,'split assignments changed during audit')
            result['split_check']['sha256']=before
        need(sha(args.cohort.absolute())==args.sha256,'admissions changed during source comparison')
    if args.training_review:
        from workspace import notices
        result['training_review']=notices.build(root,rows)
        need(sha(args.cohort.absolute())==args.sha256,'admissions changed during license comparison')
    if scope:
        result['release_scope']=release_scope.finish(root,scope,rows)
        need(sha(args.cohort.absolute())==args.sha256,'admissions changed during installed release check')
    if args.out:
        out=args.out.absolute()
        need(out.resolve()==out and not out.is_relative_to(root/'local-results'),'private report location required')
        save(out,result)
    print(json.dumps(result['totals'],sort_keys=True))
    bad=[i for i in rows if i['stage'] in ('invalid','duplicate','receiver_invalid')]
    for r in bad:print(r['task'],r['error'],file=sys.stderr)
    return 1 if bad else 2 if any(i['stage']=='receiver_pending' for i in rows) else 0


if __name__=='__main__':sys.exit(main())
