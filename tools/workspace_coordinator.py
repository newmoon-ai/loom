#!/usr/bin/env python3
"""The P19 implementation stage. Only this process may issue a permit or mark a local delivery."""
from pathlib import Path
import argparse
import contextlib
import stat
import datetime
import fcntl
import json
import os
import re
import shutil
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import p19_author
import p19_emit
from workspace import evidence,package,trial
from workspace.package import need,sha,read,save
from workspace.evidence import text


def coordinator_access(line):
    """Distinguish station transitions from a role's private validation commands."""
    message=('coordinator only; use p19 check-initial, check-review or check-final '
             'inside the active role, then let the runner finish the round')
    need('LOOM_P19_ROLE' not in os.environ,message)
    # A registered station keeps its authority outside the role-visible line.
    # Check access before touching snapshots, lock files or even a failure state.
    # The actual intake, proof and digest comparisons still run in the gates.
    flag=line/'in/dataset-review.json'
    if flag.is_file() or flag.is_symlink():
        directory=p19_emit.root_for(line)/'acceptance'
        try:
            fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        except OSError:
            raise ValueError(message) from None
        os.close(fd)


def replace(path,value):
    need(path.resolve()==path,'unsafe control path')
    with tempfile.NamedTemporaryFile(dir=path.parent,mode='w',delete=False) as out:
        out.write(value.rstrip()+'\n')
    Path(out.name).replace(path)


def keep(path,value):
    if path.exists():
        need(text(path)==value.strip(),'preserve prior '+path.name)
    else:
        with path.open('x') as out:out.write(value.rstrip()+'\n')


def once(path,data):
    if not path.exists():save(path,data)
    need(read(path)==data,'prior record differs: '+path.name)


def event(line,message):
    stamp=datetime.datetime.now().strftime('%F %T')
    with (line.parents[1]/'EVENTS.log').open('a') as out:
        out.write(stamp+' '+line.name+' '+message+'\n')
    print(message,flush=True)


def state(line,tag,status):
    replace(line/'STATE','IDONE '+tag+' '+status+' '+datetime.datetime.now().strftime('%F %T'))


def gate(line,info):
    version=text(line/'work/out/VERSION')
    pkg,dest=p19_author.paths(line,version)
    from workspace import provenance
    provenance.review_copy(line,p19_emit.root_for(line))
    binding=package.verify(pkg,dest,info,line.name)
    return dict(status='PASS',version=version,binding=binding,design=evidence.design(line,info))


def snapshot(line,tag):
    folder=line/'snap'/tag
    folder.mkdir(exist_ok=True)
    for name in ('VERSION',tag+'-report.md',tag+'-alignment.md'):
        src=line/'work/out'/name
        if not src.exists():continue
        sha(src)
        if not (folder/name).exists():shutil.copyfile(src,folder/name)
        need(sha(src)==sha(folder/name),'snapshot changed: '+name)
        if name==tag+'-report.md':(folder/name).chmod(0o400)


def preserve_initial_report(line,tag,binding,expected):
    """Keep the original report separately from the mutable author and reviewer trees."""
    import hashlib
    archive=binding['archive_sha256']
    need(re.fullmatch('i[1-9][0-9]*',tag) and re.fullmatch('[a-f0-9]{64}',archive) and
         re.fullmatch('[a-f0-9]{64}',expected),'invalid report identity')
    report=line/'snap'/tag/(tag+'-report.md')
    need(sha(report)==expected,'changed initial report')
    parent=p19_emit.root_for(line)/'acceptance/initial-reports'/line.name
    need(parent.resolve()==parent,'linked initial evidence folder')
    parent.mkdir(parents=True,mode=0o700,exist_ok=True)
    file=parent/(tag+'-'+archive+'-'+expected+'.md')
    if not os.path.lexists(file):
        data=report.read_bytes()
        need(hashlib.sha256(data).hexdigest()==expected,'report changed while reading')
        with file.open('xb') as out:
            out.write(data)
        file.chmod(0o400)
    need(sha(file)==expected==sha(report),'different initial report preserved')
    return file


def park_draft(line,info,n):
    from workspace import docker_admission as guard,station_wait
    if os.environ.get('LOOM_BATCH')!='P19-checkpoint':
        return False
    request=station_wait.requested(line,n)
    if not request:
        return False
    version,author=request
    hold=guard.capacity_status()
    need(hold.get('managed') and not hold['available'],'station is no longer holding new drafts')
    need(text(line/'STATE').startswith(f'RUNNING i{n} author '),'wrong role for station wait')
    binding=station_wait.binding(line,info,n,version,author)
    dest=line/'gates'/f"i{n}-station-r{author['n']}.json"
    save(dest,dict(binding=binding,hold=hold))
    if 'permit' in binding:
        phase='before trial, original permit retained'
        status=f'容量暂停，保留 {version} 原初审与许可。先核实没有实跑记录和在途进程，禁止重放未知操作。'
    else:
        phase='before prepare, no review or version consumed'
        status=f'站点暂停了 {version} 的准备，未封版。先核对原草稿、回执和在途进程，再继续。'
    replace(line/'workspace-status.md',status)
    replace(line/'STATE',f'STATION-HOLD i{n} author {sha(dest)}')
    event(line,f'STATION-HOLD i{n} {version} {phase}')
    return True


def wake_draft(line,info,n):
    """Restore the verified candidate and let normal dispatch select the same author input."""
    coordinator_access(line)
    from workspace import station_wait
    record=station_wait.resume_check(line,info,n)
    if record is None:
        return False
    candidate=record['binding']['design']['round']
    if 'permit' in record['binding']:
        version=record['binding']['version']
        replace(line/'workspace-status.md',f'已核实原许可，{version} 尚未启动试答。先核对进程、容量和原回执。'
                f'确认没有在途操作且原版有效才可用原许可执行一次 p19 run {version}。不得重新封包或重签初审。')
    # Preserve the held round, raw history, original input, previous IROUND, and cap.
    replace(line/'STATE',f'DONE {candidate} reviewed=CONVERGED station-released=i{n}')
    event(line,f'STATION-RELEASE i{n} check draft before continuing, no tool replay')
    return True


def finish(line,info,n,rc):
    coordinator_access(line)
    tag=f'i{n}'
    note='PRE-REVIEW'
    try:
        need(rc==0,'author did not close normally')
        if park_draft(line,info,n):
            return
        need(not (line/'work/out/pkg').exists(),'retire the legacy work/out/pkg, use only work/source/vN/pkg')
        snapshot(line,tag)
        report=line/'snap'/tag/(tag+'-report.md')
        need(text(report),'implementation report missing')
        row=gate(line,info)
        row.update(author=evidence.latest(line,'author',tag),report=sha(report))
        version=row['version']
        binding=row['binding']
        ident=binding['archive_sha256']
        home=line/'public-trials'/ident
        if home.exists():
            result=trial.audit(line,version,binding)
            # Do not request a signature for an archive already held on measured evidence.
            pretrial_findings(line,version,ident)
            trial.aligned(line,n,version,result)
            row.update(phase='final',feedback=result)
            note=f'FINAL-REVIEW {version} {ident} {result["verify_sha256"]}。请核对同一份答卷与复判并独立逐项终审，不能重跑。'
        elif (line/'author-trials'/(ident+'.permit.json')).exists():
            pretrial_findings(line,version,ident)
            trial.permit(line,version,binding,active=True)
            raise ValueError(f'许可未用。如发现题面、判据或环境有错误，请评审核查并 REVISE，下一轮另建版本重新初审。'
                             f'若原版有效，作者轮执行一次 p19 run {version} 并对账。不签第二次 TRIAL。')
        else:
            row.update(phase='initial')
            note=f'PRE-REVIEW {version} {ident}。请核实此归档、题面、判据与正反例，初审通过可签 PUBLIC_TRIAL {ident}。'
            from workspace.review_hints import hints
            from workspace import receipt_checks
            candidate=p19_author.paths(line,version)[0]
            observation=receipt_checks.initial(candidate,ident)
            if observation:
                row['receipt_review']=observation
                note+=f'\n若上述复核通过，评审必须在本轮意见中单独写 OBSERVATION_REVIEW {ident} 与另一行 OBSERVATION_EVIDENCE 加空格和实测说明。否则 REVISE。'
            for hint in hints(candidate):note+='\n'+hint
    except Exception as exc:
        row=dict(status='FAIL',error=type(exc).__name__+' '+str(exc)[:700],phase='revision')
        note='需修正 '+row['error']+'。请审阅本轮文件，给出明确修改建议。已有实跑结果请保留，不要重跑。'
    once(line/'gates'/(tag+'-workspace.json'),row)
    keep(line/'gates'/(tag+'-workspace.txt'),'WORKSPACE '+row['status']+'\n'+note)
    replace(line/'workspace-status.md',note)
    replace(line/'IROUND',str(n))
    state(line,tag,'check='+row['status']+' workspace='+row['status']+' rc='+str(rc))
    event(line,f'AUTHOR-END {tag} workspace={row["status"]} rc={rc}')


def begin(line,n):
    coordinator_access(line)
    tag=f'i{n}'
    gate_file=line/'gates'/(tag+'-workspace.json')
    audit=line/'gates'/(tag+'-audit.json')
    if not audit.exists():
        prior=list((line/'rounds').glob('reviewer-r*.meta'))
        found=[f.name for f in (line/'review').glob(tag+'-*') if f.name.split('-',1)[1] in
               ['TRIAL','READY','REVISE','BLOCKED','findings.md']]
        need(not found,'pre-written verdict: '+str(found))
        save(audit,dict(gate=sha(gate_file),reviewer_prior=len(prior),at=trial.now()))
    need(read(audit)['gate']==sha(gate_file),'changed gate')
    keep(line/'in'/('audit-'+tag+'.txt'),'P19 '+tag+' independent review\n'+text(line/'gates'/(tag+'-workspace.txt')))


def pretrial_findings(line,version,archive):
    """Report concrete QA issues on this exact archive, without editing a reviewer verdict."""
    record=trial.review_record(line,archive)
    if not os.path.lexists(record):return
    finding=read(record)
    need(finding['archive']==archive and finding['task']==line.name and finding['version']==version
         and isinstance(finding['reason'],str) and finding['reason'].strip(),'unbound operator finding')
    raise ValueError(f'归档 {version} 存在已复核问题 #{finding["issue"]}。'+finding['reason']+
                     ' 修复后请封新版本重新初审。若复核发现记录有误，请给出对应证据供协调方处理。')


def settle(line,info,n,rc):
    coordinator_access(line)
    tag=f'i{n}'
    markers=[k for k in ('TRIAL','READY','REVISE','BLOCKED') if os.path.lexists(line/'review'/(tag+'-'+k))]
    verdict=markers[0] if len(markers)==1 else 'NOVERDICT'
    if rc!=0:
        replace(line/'workspace-status.md','审核通道中断，保留原始记录，待同会话核查。')
        state(line,tag,'audited=NOVERDICT rc='+str(rc))
        event(line,f'AUDIT-INTERRUPTED {tag} rc={rc}')
        return
    gate_file=line/'gates'/(tag+'-workspace.json')
    row=read(gate_file)
    note='按独立评审要求修订。已冻结包不能原地覆盖。只有对账文字需要补充时沿用同一版本和实跑。'
    if verdict in ('TRIAL','READY'):
        try:
            need(row['status']=='PASS','workspace gate rejected: '+row.get('error',''))
            version=row['version']
            binding=row['binding']
            current=gate(line,info)
            need(all(row[k]==v for k,v in current.items()),'gate changed after review')
            # A measurement fault can be discovered between the initial review and the final one.
            pretrial_findings(line,version,binding['archive_sha256'])
            if verdict=='TRIAL':
                need(row['phase']=='initial','same archive has already been measured')
                evidence_row=evidence.preapproval(line,n,version,binding,info)
                from workspace import provenance,incident
                provenance.check(p19_author.paths(line,version)[0],line,info,authority=p19_emit.root_for(line))
                incident.reviewed(p19_author.paths(line,version)[0],
                                  text(line/'review'/(tag+'-findings.md')),binding['archive_sha256'])
                from workspace import receipt_checks
                receipt_checks.reviewed(p19_author.paths(line,version)[0],row.get('receipt_review'),
                                         text(line/'review'/(tag+'-findings.md')),binding['archive_sha256'])
                preserve_initial_report(line,tag,binding,evidence_row['report'])
                grant=trial.grant(line,version,binding,n)
                once(line/'gates'/(tag+'-permit.json'),dict(evidence_row,permit=grant))
                note=(f'初审已许可 {version} {grant["archive_sha256"]}。本轮在 work/ 内前台执行一次 p19 run {version}，'
                      '正式命令必须单独占一个前台工具调用，不要和环境探针连写。省略 Bash 工具 timeout 参数，'
                      '也不要加 shell timeout、管道或输出重定向。返回成功后核实反馈与逐项结果，'
                      '只写本轮报告和 alignment。旧轮报告及其快照只读，禁止改写或重新复制。若已有本版结果不得另跑。'
                      '若在启动前发现实质错误，保留未用许可，列明证据交评审退修。新包须重新初审。')
            else:
                need(row['phase']=='final','no completed signed trial')
                result=evidence.final(line,n,version,binding,info)
                once(line/'gates/accepted.json',result)
                note='双签核实完成。'
        except Exception as exc:
            why=type(exc).__name__+' '+str(exc)[:700]
            keep(line/'gates'/(tag+'-rejected.txt'),verdict+' rejected\n'+why)
            note='未通过验签 '+why+'。'+note
            verdict='REVISE'
    elif verdict=='BLOCKED':
        note='独立评审请求协调处理，保留全部测量证据。'
    if verdict in ('TRIAL','REVISE'):
        keep(line/'in'/f'i{n+1}.txt',note)
    replace(line/'workspace-status.md',note)
    if verdict=='READY':
        keep(line/'READY',tag+' '+row['binding']['archive_sha256'])
        try:
            emitted=p19_emit.emit(line,info,n)
        except Exception as exc:
            emitted='EXPORT-HOLD'
            replace(line/'gates'/(tag+'-export-hold.txt'),type(exc).__name__+' '+str(exc)[:700])
        event(line,emitted+' '+tag)
    state(line,tag,'audited='+verdict+' rc='+str(rc))
    event(line,'AUDIT-END '+tag+' '+verdict+' rc='+str(rc))


@contextlib.contextmanager
def private_scratch():
    """Only transient verification files. State writes explicitly use the line directory."""
    value=os.environ.get('LOOM_P19_GATE_TMP_ROOT')
    if value is None:
        yield
        return
    root=Path(value)
    info=root.lstat()
    need(root.is_absolute() and root.resolve(strict=True)==root and stat.S_ISDIR(info.st_mode) and
         ((info.st_uid==os.getuid() and stat.S_IMODE(info.st_mode)==0o700) or
          (info.st_uid==0 and stat.S_IMODE(info.st_mode)==0o1777)),
         'unsafe gate scratch parent')
    # Below the reserve use the original station scratch space instead.
    if shutil.disk_usage(root).free<32*1024**3:
        print('P19 gate scratch reserve in use, retaining station default',file=sys.stderr)
        yield
        return
    with tempfile.TemporaryDirectory(dir=root,prefix='loom-gate-') as name:
        leaf=Path(name)
        need(leaf.parent==root and leaf.resolve(strict=True)==leaf and leaf.stat().st_uid==os.getuid()
             and stat.S_IMODE(leaf.stat().st_mode)==0o700,'unsafe gate scratch directory')
        previous=tempfile.tempdir
        env={k:os.environ.get(k) for k in ('TMPDIR','TMP','TEMP')}
        try:
            tempfile.tempdir=name
            os.environ.update(dict.fromkeys(env,name))
            print('P19 private gate scratch active',file=sys.stderr,flush=True)
            yield
        finally:
            tempfile.tempdir=previous
            for key,old in env.items():
                if old is None:
                    os.environ.pop(key,None)
                else:
                    os.environ[key]=old


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['finish','begin','settle','check','station-release'])
    parser.add_argument('line',type=Path)
    parser.add_argument('n',nargs='?',type=int)
    parser.add_argument('rc',nargs='?',type=int,default=0)
    args=parser.parse_args()
    line,info=p19_author.context(args.line)
    if args.action=='check':
        print('WORKSPACE PASS',json.dumps(gate(line,info),sort_keys=True))
        return
    need(args.n and args.n>0,'round required')
    coordinator_access(line)
    with private_scratch(), (line/'gates/workspace.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if args.action=='station-release':
            if not wake_draft(line,info,args.n):
                raise SystemExit(75)
        elif args.action=='begin':begin(line,args.n)
        elif args.action=='finish':finish(line,info,args.n,args.rc)
        else:settle(line,info,args.n,args.rc)


if __name__=='__main__':main()
