"""One-shot private v2 export of an exact, previously audited set of signed originals."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import re
import tempfile

from . import docker_admission,isolation,lanes,release,trial
from .package import need,read,sha


def choose(snapshot,only):
    """Keep the original denominator and the exact source digests even for a partial run."""
    rows=snapshot['tasks']
    need(snapshot['deep'] is True and rows and len({r['task'] for r in rows})==len(rows)
         and all(type(r['accepted']) is bool for r in rows),'missing deep audit or duplicate task')
    eligible={r['task']:r for r in rows if r['accepted']}
    keys=list(only) if only else list(eligible)
    need(keys and len(set(keys))==len(keys) and set(keys)<=set(eligible),'no eligible tasks or invalid selection')
    need(len(snapshot['isolation'])==len(eligible),'missing isolation review')
    traces={t['task']:t for t in snapshot['isolation']}
    need(traces.keys()==eligible.keys(),'incomplete isolation review')
    archives=set()
    trials=set()
    instances=set()
    jobs=[]
    for name,r in eligible.items():
        path=Path(r['path'])
        digest=r['archive']
        need(re.fullmatch(r'p19-(?:0[1-9]|10)-[a-z0-9._-]+',name)
             and r['adapter'] in lanes.LANES and name[4:6]==r['adapter'][:2]
             and re.fullmatch(r'local/(?:wave[0-9]+/)?lanes/'+name[4:6]+'/lines/'+re.escape(name),str(path))
             and re.fullmatch('[a-f0-9]{64}',digest) and digest==r['files']['task.tar']
             and r['stage']=='delivered' and r['origin'] and r['receipts']
             and r['oracle_passed']==r['cases']>r['nop_passed']>=0
             and traces[name]['archive']==digest,'incomplete signed task '+name)
        key=r['origin']['instance_id']
        need(key and key not in instances and digest not in archives and r['trial']!=r['replay']
             and {r['trial'],r['replay']}.isdisjoint(trials),'shared task or trial identity')
        archives.add(digest)
        instances.add(key)
        trials.update((r['trial'],r['replay']))
        if name in keys:
            receipt=next((x for x in r['receipts'] if x['roundtrip'] is True),None)
            need(receipt and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*',receipt['series'])
                 and re.fullmatch('[a-f0-9]{64}',receipt['receipt']),'missing three-way roundtrip')
            jobs.append((r,receipt,traces[name]))
    return jobs


def _separate(paths,protected):
    for i,p in enumerate(paths):
        need(p.is_absolute() and p.resolve()==p and (not p.exists() or p.is_dir()),'unsafe batch path')
        for q in (*paths[i+1:],*protected):
            need(not p.is_relative_to(q) and not q.is_relative_to(p),'overlapping batch or station paths')


def _export(job,root,snapshot,digest,receivers,target,proof,verify_only):
    # Imports are local to keep standalone recipient commands free of station dependencies.
    import p19_audit
    import p19_emit
    r,receipt,trace=job
    name=r['task']
    line=root/r['path']
    source=root/'local-results'/r['adapter']/name
    dest=target/name
    evidence=proof/name
    match=receivers/receipt['series']/name
    need(line.resolve()==line and p19_emit.root_for(line)==root and match.resolve()==match
         and source.resolve()==source and dest.resolve()==dest and evidence.resolve()==evidence,
         'unsafe delivery or receipt path')
    info=p19_audit.p19_input.check(line)
    need(info['pipeline']==r['adapter'] and info['repo']==r['repo'],'changed task identity')

    def guard():
        need(sha(snapshot)==digest and (line/'PUBLISH-HOLD').is_file() and (line/'DELIVERED').is_file()
             and not (line/'STOP').exists() and sha(match/'match.json')==receipt['receipt']
             and p19_emit.file_set(source)==r['files'],'stale source, hold or receipt')
        trial.check_available(line,r['archive'])

    def inspect(folder):
        current=release.recheck(folder,evidence)
        record=read(evidence/'delivery.json')
        need(record['mode']=='docker-load' and record['receipt']==receipt['receipt']
             and current['source']['files']==r['files'] and current['card']['docker_image_id']==receipt['image']
             and current['card']['instance_id']==r['origin']['instance_id'],'delivery evidence mismatch')
        return dict(task=name,archive=r['archive'],files=current['files'],proof=sha(evidence/'delivery.json'),
                    receipt=receipt['receipt'],isolation_signals=len(trace['signals']))

    with p19_emit.publication_lock(line,info):
        guard()
        now=p19_audit.delivered(root,line,info,True)
        need(all(r[k]==v for k,v in now.items()) and isolation.audit_line(root,r)==trace,
             'signed evidence or isolation trace changed')
        if os.path.lexists(dest):
            result=inspect(dest)
            guard()
            return dict(result,status='verified')
        need(not verify_only,'required delivery is absent')
        need(not os.path.lexists(evidence),'partial evidence requires inspection before retry')
        with tempfile.TemporaryDirectory(prefix='.p19-',dir=target) as temp:
            staging=Path(temp)/name
            release.export(source,staging,match,evidence)
            result=inspect(staging)
            guard()
            need(not os.path.lexists(dest),'delivery was claimed during export')
            staging.rename(dest)
        return dict(result,status='created')


def run(snapshot,digest,receivers,target,proof,*,only=(),workers=1,verify_only=False):
    """One result per requested task. Never dispatch agents, change approvals, or transmit data."""
    import p19_audit
    root=p19_audit.ENGINE.parent
    need(type(workers) is int and 1<=workers<=8,'expected 1 to 8 workers')
    need(snapshot.resolve()==snapshot and sha(snapshot)==digest,'audit digest mismatch')
    data=read(snapshot)
    jobs=choose(data,only)
    need(receivers.resolve()==receivers and receivers.is_dir(),'missing receipt store')
    _separate([target,proof],[receivers,snapshot,root/'local',root/'local-results',root/'acceptance',p19_audit.ENGINE])
    if not verify_only:
        for folder in (target,proof):folder.mkdir(parents=True,mode=0o700,exist_ok=True)

    def attempt(job):
        row=job[0]
        try:
            return _export(job,root,snapshot,digest,receivers,target,proof,verify_only)
        except docker_admission.AdmissionStopped as exc:
            return dict(task=row['task'],archive=row['archive'],status='blocked',reason='host_admission',
                        stage=exc.phase,disk_percent=exc.disk,inode_percent=exc.inodes,error=str(exc))
        except Exception as exc:
            return dict(task=row['task'],archive=row['archive'],status='blocked',
                        error=type(exc).__name__+' '+str(exc)[:360])

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results=list(pool.map(attempt,jobs))
    need(sha(snapshot)==digest,'audit changed during export')
    return dict(audit=digest,opened=len(data['tasks']),signed_and_received=sum(r['accepted'] for r in data['tasks']),
                selected=len(jobs),counts=dict(Counter(r['status'] for r in results)),tasks=results,publishable=False)
