"""Independent identity, transcript, file and reviewer bindings for P19."""
from pathlib import Path
import json
import os
import re
import subprocess as sp
import sys
import hashlib
import runpy

from .package import need,sha,read,digest
from . import trial
from p19_author import paths

META=re.compile(r'role=(author|reviewer) round=(\d+) rc=(\d+) start=([^\r\n]+?) end=([^\r\n]+?) session=(\S+) resumed=(\S+) (.+) prompt=(.+)')


def text(p):
    sha(p)
    return p.read_text().strip()


def stage(line,role,n,expected=None):
    """Anchor a completed round to the role session, compact dispatch and original input."""
    folder=line/'rounds'
    meta=folder/(role+'-r'+str(n)+'.meta')
    row=META.fullmatch(text(meta))
    sid=text(line/('session.'+role))
    need(row and row[1]==role and row[2]==str(n) and row[6]==sid and row[7]==('no' if n==1 else sid),
         'role, round or session continuity mismatch')
    p=Path(row[9])
    need(p.parent==line/'in' and p.resolve()==p and p.is_file(),'wrong dispatch source')
    link=p.with_suffix('.binding.json')
    label=None;recovery=None
    if link.is_file():
        record=read(link)
        name=record['original']
        need(Path(name).name==name and p.name==f'with-inbox-{role}-r{n}.txt' and
             sha(p)==record['prompt_sha256'] and
             record['role']==role and record['round']==n,'prompt changed')
        if sha(line/'in'/name)!=record['original_sha256']:
            # A pre-snapshot reviewer retry could replace the original. Never accept
            # an inferred prompt, a different digest or an unverified continuation.
            from . import review_retry
            need('source' not in record,'prompt changed')
            recovery=review_retry.check(line,role,n,name,record['original_sha256'])
        if 'source' in record:
            original=p.with_suffix('.source')
            need(record['source']==original.name and original.resolve()==original and
                 original.is_file() and original.stat().st_nlink==1 and
                 sha(original)==record['original_sha256'],'frozen prompt source changed')
        label=Path(name).stem.split('-')[-1]
    if expected is not None:
        need(label==expected and row[3]=='0' and 'result=success ' in row[8],'no successful '+role+' dispatch for '+expected)
    raw=folder/(meta.stem+'.jsonl')
    need(raw.is_file() and raw.resolve()==raw and raw.stat().st_size>0,'missing raw role stream')
    result=dict(n=n,role=role,stage=label,rc=int(row[3]),meta=sha(meta),stream=sha(raw),prompt=sha(p),session=sha(line/('session.'+role)))
    if recovery:result['review_input_recovery']=recovery
    return result


def latest(line,role,tag):
    folder=line/'rounds'
    n=len(list(folder.glob(role+'-r*.meta')))
    need(n>0 and n==len(list(folder.glob(role+'-r*.jsonl'))),'incomplete '+role+' stream')
    row=stage(line,role,n,tag)
    raw=folder/f'{role}-r{n}.jsonl'
    sid=text(line/('session.'+role))
    calls=set()
    results=set()
    init=0
    done=False
    with raw.open('rb') as f:
        for record in f:
            obj=json.loads(record)
            need(not done and obj.get('session_id',sid)==sid,'session change or result followed by data')
            if obj.get('type')=='system' and obj.get('subtype')=='init':
                init+=1
                need(obj.get('session_id')==sid,'session mismatch')
            if obj.get('type') in ('user','assistant'):
                for block in (obj.get('message') or {}).get('content') or []:
                    if not isinstance(block,dict):continue
                    if block.get('type')=='tool_use':
                        k=block['id']
                        need(k and k not in calls,'repeated tool ID')
                        calls.add(k)
                    if block.get('type')=='tool_result':
                        k=block['tool_use_id']
                        need(k in calls and k not in results,'unmatched tool result')
                        results.add(k)
            if obj.get('type')=='result':
                need(obj.get('is_error') is False and obj.get('subtype')=='success' and obj.get('session_id')==sid,
                     'unsuccessful '+role)
                done=True
    need(done and init==1 and calls and calls==results,'incomplete '+role+' tool history')
    need(sha(raw)==row['stream'],'unstable log')
    return dict(row,tools=len(calls))


def history(line):
    need(text(line/'session.author')!=text(line/'session.reviewer'),'author and reviewer must be independent')
    root=Path(os.environ['LOOM_CORE'])/'tools'
    if (root/'trace_continuity.py').exists():
        tool=sp.run([sys.executable,'-IB',root/'trace_continuity.py',line],capture_output=True,text=True)
        need(tool.returncode==0,'station history check '+tool.stdout.strip()[-180:])
    streams=[]
    for role in ('author','reviewer'):
        n=len(list((line/'rounds').glob(role+'-r*.meta')))
        need(n==len(list((line/'rounds').glob(role+'-r*.jsonl'))),'unsettled history')
        for i in range(1,n+1):
            record=stage(line,role,i)
            streams.append(record)
    for row in streams:
        if 'review_input_recovery' in row:
            from . import review_retry
            need(row['role']=='reviewer' and row['rc']==0 and
                 review_retry.resolved_candidate(line,row['stage'],row['n'])==row['review_input_recovery'],
                 'unverified candidate review repeat')
    # A previous completed, compacted segment is never an extra opinion. Bind
    # any such historical pair to an actual rejection, never to an approval.
    repeated={}
    for row in streams:
        # Early sessions predate binding sidecars. Keep the unlabelled row in
        # the digest and continuity checks, never as a labelled opinion.
        if (row['role']=='reviewer' and row['stage'] is not None
                and row['stage'].startswith('i') and row['rc']==0):
            repeated.setdefault(row['stage'],[]).append(row)
    for label,rows in repeated.items():
        if len(rows)<2:continue
        need(len(rows)==2 and rows[0]['n']+1==rows[1]['n'],'ambiguous repeated reviewer dispatch')
        inspect=runpy.run_path(str(root/'p19_history.py'))['rejected_summary']
        try:note=inspect(line,rows[0]['n'])
        except (OSError,KeyError,TypeError,AttributeError) as exc:
            raise ValueError('malformed rejected reviewer evidence') from exc
        need(note['stage']==label and note['approves'] is False
             and [v for _,v in note['streams']]==[r['stream'] for r in rows],
             'unverified rejected reviewer dispatch')
    if any(row['rc'] for row in streams):
        # The portable engine and the station must validate the same completed role chain.
        check=runpy.run_path(str(root/'p19_history.py'))['check_continuations']
        try:check(line,streams)
        except (OSError,KeyError,TypeError,AttributeError) as exc:
            raise ValueError('malformed or missing role continuation evidence') from exc
    return digest(streams)


def _approved_repository(line,c,info):
    """Preserve exact IDs and allow the documented lowercase slug with full source proof."""
    repo=info['repo']
    if not isinstance(repo,str) or not repo:
        return False
    declared=c.get('repo_id')
    if declared==repo:
        return True
    # Compare ASCII GitHub identifiers only. No path cleanup, prefix match or
    # Unicode folding. The committed candidate and its digest remain unchanged.
    if (not re.fullmatch(r'[A-Za-z0-9-]+__[A-Za-z0-9_.-]+',repo)
            or declared!=repo.lower()
            or not re.fullmatch(r'p19-[0-9]{2}-'+re.escape(declared),line.name)):
        return False
    source=c.get('material')
    revision=info.get('commit')
    image=info.get('config_digest')
    slug=repo.replace('__','/',1)
    return (isinstance(source,dict) and source.get('repo')==repo
            and c.get('repository') in (slug,'https://github.com/'+slug)
            and isinstance(revision,str) and re.fullmatch('[0-9a-f]{40}',revision) is not None
            and c.get('commit')==source.get('commit')==revision
            and isinstance(image,str) and re.fullmatch('sha256:[0-9a-f]{64}',image) is not None
            and source.get('superset_id')==c.get('superset_id',image)==image)


def design(line,info):
    candidate='d'+text(line/'ROUND')
    marker=line/'review'/(candidate+'-CONVERGED')
    need(re.fullmatch('d[1-9][0-9]*',candidate),'invalid design round')
    doc=line/'snap'/candidate/'candidate.json'
    c=read(doc)
    need(c['verdict']=='PROPOSE' and c['line_id']==line.name and _approved_repository(line,c,info),
         'design must identify the approved line and input')
    need('OVERALL PASS' in text(line/'gates'/(candidate+'-schema.txt')),'candidate schema is not approved')
    findings=line/'review'/(candidate+'-findings.md')
    need(text(findings) and not any((line/'review'/(candidate+'-'+k)).exists() for k in ('ABANDON','REVISE')),
         'design verdict unresolved')
    result=dict(round=candidate,candidate=sha(doc),marker=sha(marker),review=sha(findings))
    identity=c.get('material',{}).get('superset_id') or c.get('superset_id')
    if identity!=info['config_digest']:
        from .candidate_correction import bind
        result['correction']=bind(line,info,result)
    return result


def preapproval(line,n,version,binding,info):
    tag=f'i{n}'
    gate=line/'gates'/(tag+'-workspace.json')
    audit=line/'gates'/(tag+'-audit.json')
    row=read(gate)
    begin=read(audit)
    need(row['status']=='PASS' and row['binding']==binding and row['version']==version and
         row['design']==design(line,info) and begin['gate']==sha(gate) and
         row['author']==latest(line,'author',tag),'author or gate changed')
    need(text(line/'snap'/tag/'VERSION')==version,'stale author version')
    report=tag+'-report.md'
    need(row['report']==sha(line/'snap'/tag/report)==sha(line/'work/out'/report),'report changed during review')
    reviewer=latest(line,'reviewer',tag)
    need(reviewer['n']>begin['reviewer_prior'] and reviewer['session']!=row['author']['session'],'missing independent reviewer')
    found=line/'review'/(tag+'-findings.md')
    need(text(found) and found.stat().st_mtime_ns>=audit.stat().st_mtime_ns,'review filed before audit')
    return dict(author=row['author'],reviewer=reviewer,history=history(line),review=sha(found),
                gate=sha(gate),audit=sha(audit),design=row['design'],report=row['report'])


def discovery_capture(work,folder,meta,event):
    """Pin one full export rejected only at response identity validation."""
    from datetime import datetime
    from . import runner
    need(set(event)=={'phase','exception','at'} and event['phase']=='solver-or-regrade'
         and event['exception']=='ValueError' and isinstance(event['at'],str)
         and datetime.fromisoformat(event['at']).tzinfo is not None,'different solver incident')
    need(re.fullmatch(r'pkg__[a-zA-Z0-9_-]+',meta['trial']),'bad original trial')
    raw=work/'solve/job'/meta['trial']/'agent/claude-code.txt'
    session=folder/'session.jsonl'
    need(sha(raw)==meta['raw_cli_sha256'] and sha(session)==meta['session_sha256']
         and sha(folder/'submission.tar.gz')==meta['submission_sha256'],
         'discovery capture changed')
    need(runner._solver_identity(session,meta)==runner.DISCOVERY_REVISION,
         'not the pinned Discovery response model')
    return dict(reason='discovery-response-revision',response_model=runner.DISCOVERY_REVISION,
                raw_cli_sha256=meta['raw_cli_sha256'])


def recovery_proof(line,version,archive):
    """Tie an export repair, if any, to the operator's separate record and original answer."""
    from p19_emit import root_for
    home=line/'public-trials'/archive
    receipt=root_for(line)/'acceptance/recovery'/line.name/(archive+'.json')
    local=home/'recovery'
    finished=read(home/'finished.json')
    if not any((os.path.lexists(receipt),os.path.lexists(local),'recovery_sha256' in finished)):
        return {}
    from . import regrade_recovery as recovery
    if read(receipt).get('reason') in (recovery.REASON, *recovery.PREFLIGHT):
        return recovery.proof(line,version,archive,receipt)
    interrupted=local/'interruption.json'
    event=read(interrupted)
    meta=read(home/'session/solve.json')
    note=dict(task=line.name,archive=archive,version=version,interruption=sha(interrupted),
              trial=meta['trial'],session=meta['session_sha256'],submission=meta['submission_sha256'],
              reason='harbor-canary',permit=sha(home/'started.json'))
    reason=read(receipt).get('reason')
    if reason=='discovery-response-revision':
        answer=line/'p19-source'/version/'payload/rollout/run-001'
        need({p.name for p in local.iterdir()}=={'interruption.json','intent.json'},'wrong recovery files')
        note.update(discovery_capture(home/'session',answer,meta,event))
    elif reason in ('reviewed-label','reviewed-mount'):
        from . import runner
        original=local/'partial/session.jsonl'
        final=line/'p19-source'/version/'payload/rollout/run-001/session.jsonl'
        need(sha(final)==note['session'] and {x.name for x in original.parent.iterdir()}=={'session.jsonl'},
             'recovered export changed')
        if reason=='reviewed-mount':
            need(runner._projection(home/'session/solve').get('redact_mounts') is True,
                 'wrong mount projection')
            repair=runner.native.checked_mount_export(original,final)
        else:
            repair=runner.native.checked_export_prefix(original,final)
        note.update(reason=reason,prefix_sha256=sha(original),raw_cli_sha256=meta['raw_cli_sha256'],**repair)
    need(event['phase']=='solver-or-regrade' and event['exception']=='ValueError' and
         finished['recovery_sha256']==sha(receipt)==sha(local/'intent.json') and
         read(receipt)==note,'operator recovery does not match the measured answer')
    return dict(recovery=finished['recovery_sha256'])


def final(line,n,version,binding,info):
    tag=f'i{n}'
    evidence=preapproval(line,n,version,binding,info)
    grant=trial.permit(line,version,binding)
    initial=read(line/'gates'/f"i{grant['round']}-permit.json")
    need(initial['report']==trial.original_report(line,grant) and initial['gate']==grant['gate_sha256'] and
         initial['audit']==grant['audit_sha256'] and initial['review']==grant['review_sha256'],
         'initial report or review digest drift')
    need(initial['permit']==grant and initial['reviewer']['session']==evidence['reviewer']['session'] and
         initial['reviewer']['n']<evidence['reviewer']['n'] and initial['author']['n']<evidence['author']['n'] and
         initial['design']==evidence['design'] and n>grant['round'],'initial review not bound to final task')
    for role in ('author','reviewer'):
        row=initial[role]
        data=stage(line,role,row['n'],f"i{grant['round']}")
        need(all(row[k]==v for k,v in data.items()),'initial role proof changed')
    marker=line/'review'/(tag+'-READY')
    need(marker.stat().st_mtime_ns>=(line/'gates'/(tag+'-audit.json')).stat().st_mtime_ns,'premature READY')
    result=trial.audit(line,version,binding)
    evidence.update(recovery_proof(line,version,binding['archive_sha256']))
    from . import presolve
    evidence.update(presolve.check(line,version,binding,grant,operator=True))
    align=trial.aligned(line,n,version,result,reviewer=True)
    return dict(evidence,round=n,version=version,task=line.name,adapter=info['pipeline'],permit=grant,
                approval=sha(marker),signatures=align,archive=binding['archive_sha256'],
                verify=result['verify_sha256'],trial=result['trial'],replay=result['replay'],
                reward=result['reward'],tests=result['tests'],passed=result['passed'])
