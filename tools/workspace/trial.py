"""A signed trial is one transaction on one frozen archive. No fallback to a legacy image."""
from pathlib import Path
import datetime
import hashlib
import json
import os
import re
import sys
import time

from . import harbor,package,runner
from .package import need,sha,read,save
from p19_author import paths


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def signature(text,key,value):
    rows=[s.strip() for s in text.splitlines() if s.strip().split(' ',1)[0]==key]
    need(rows==[key+' '+value],'expected one exact '+key+' '+value)


def case_review(body,observed,instruction,workspace=None):
    """Mechanically check coverage and quotes. Independent readers assess their meaning."""
    def clean(x):
        return ' '.join(x.split()) if isinstance(x,str) else ''
    covered={}
    references={'instruction.md':clean(instruction)}
    for number,row in enumerate(body.splitlines(),1):
        if not row.strip().startswith('CASE_REVIEW '):continue
        entry=runner.native.loads(row.strip()[len('CASE_REVIEW '):])
        ids=entry['tests']
        status=entry['status']
        quote=clean(entry['quote'])
        src=entry.get('source','instruction.md')
        need(isinstance(src,str),f'CASE_REVIEW line {number}: expected a public contract reference')
        if src not in references:
            need(workspace is not None,'expected a public contract reference')
            package.check_path(src)
            doc=workspace/src
            need(re.search(r'(?<![\w./-])(?:/workspace/|\./)?'+re.escape(src)+r'(?![\w/-])',instruction)
                 and doc.resolve()==doc and doc.is_file() and doc.stat().st_nlink==1,
                 'document must be named directly in instruction.md')
            references[src]=clean(doc.read_text())
        need(isinstance(ids,list) and ids and all(isinstance(k,str) for k in ids),
             f'CASE_REVIEW line {number}: tests must be a non-empty list of case IDs')
        if len(quote)<8 or quote not in references[src]:
            advice=(' 引用独立规范请显式写 source，值为题面直接点名的 workspace 内相对路径。'
                    if src=='instruction.md' else ' 请逐字核对此条 source 指向的公开原文。')
            raise ValueError(f'CASE_REVIEW line {number}: quote must be verbatim (8+ characters) '
                             f'in {src[:160]} for {str(ids)[:160]}.'+advice)
        reason=clean(entry['reason'])
        need(len(reason)>=12,'explain observed behavior against the requirement')
        need((status=='passed' and entry['decision']=='aligned') or
             (status=='failed' and entry['decision']=='model_error' and len(ids)==1),
             'review unresolved or grouped failures')
        for key in ids:
            need(key not in covered and observed.get(key)==status,'unexpected or repeated case '+str(key)[:180])
            covered[key]=reason
    missing=sorted(set(observed)-set(covered))
    need(not missing,f'missing CASE_REVIEW {len(missing)}/{len(observed)}: {str(missing[:6])[:280]}. '
         '每个实际用例恰好覆盖一次，按相同依据组织通过项，失败项逐条解释。核对后执行 p19 check-review。')
    return covered


def permit_record(line,version,binding,n):
    tag='i'+str(n)
    review=line/'review'/(tag+'-findings.md')
    marker=line/'review'/(tag+'-TRIAL')
    gate=line/'gates'/(tag+'-workspace.json')
    audit=line/'gates'/(tag+'-audit.json')
    snap=line/'snap'/tag
    sha(review)
    signature(review.read_text(),'PUBLIC_TRIAL',binding['archive_sha256'])
    need((snap/'VERSION').read_text().strip()==version and read(gate)['binding']==binding,'initial review mismatch')
    need(read(audit)['gate']==sha(gate) and review.stat().st_mtime_ns>=audit.stat().st_mtime_ns and
         marker.stat().st_mtime_ns>=audit.stat().st_mtime_ns,'initial review was not issued in the reviewer round')
    return dict(task=line.name,version=version,round=n,archive_sha256=binding['archive_sha256'],
                intake_sha256=sha(line/'intake.json'),review_sha256=sha(review),marker_sha256=sha(marker),
                gate_sha256=sha(gate),audit_sha256=sha(audit),session=sha(line/'session.reviewer'))


def grant(line,version,binding,n):
    from . import dataset
    from p19_emit import root_for
    if len(line.parents)>=4:
        dataset.check(paths(line,version)[0],line,binding['archive_sha256'],authority=root_for(line))
    home=line/'author-trials'
    need(home.resolve()==home,'unsafe permit directory')
    home.mkdir(exist_ok=True)
    record=permit_record(line,version,binding,n)
    ident=binding['archive_sha256']
    need(not (line/'public-trials'/ident).exists(),'attempt already exists; no second model')
    permit=home/(ident+'.permit.json')
    if not permit.exists():save(permit,record)
    need(read(permit)==record,'another permit exists')
    active=home/'permit.json'
    if active.exists() and read(active)!=record:
        old=read(active)
        need(old['round']<n and read(home/(old['archive_sha256']+'.permit.json'))==old,'permit lineage')
        prior=home/('i'+str(old['round'])+'.superseded.json')
        need(not os.path.lexists(prior),'superseded permit already recorded')
        active.rename(prior)
    if not active.exists():save(active,record)
    return record


def review_record(line,archive):
    from p19_emit import root_for
    need(re.fullmatch(r'[a-f0-9]{64}',archive),'invalid QA archive identity')
    return root_for(line)/'acceptance/qa'/line.name/(archive+'.json')


class PreSolveReviewHold(ValueError):
    """An operator request to revise this exact archive before a model is invoked."""


def check_available(line,archive):
    """The isolated author can stat its own hold, without access to operator records."""
    path=review_record(line,archive)
    try:
        path.lstat()
    except FileNotFoundError:
        return
    raise PreSolveReviewHold('本归档复核中，保留原许可和已有证据，请按反馈退修，不启动模型。')


def original_report(line,grant):
    """Match the original author snapshot to the gate digest pinned by the permit."""
    n=grant['round']
    need(type(n) is int and n>0,'bad initial report round')
    tag=f'i{n}'
    gate=line/'gates'/(tag+'-workspace.json')
    report=line/'snap'/tag/(tag+'-report.md')
    need(sha(gate)==grant['gate_sha256'],'initial report gate drift')
    row=read(gate)
    need(row['status']=='PASS' and row['phase']=='initial' and row['version']==grant['version'] and
         row['binding']['archive_sha256']==grant['archive_sha256'] and
         sha(report)==row['report'] and sha(gate)==grant['gate_sha256'],
         'initial report snapshot changed. Preserve the historical files and use a new version')
    return row['report']


def permit(line,version,binding,active=False):
    home=line/'author-trials'
    record=read(home/(binding['archive_sha256']+'.permit.json'))
    need(permit_record(line,version,binding,record['round'])==record,'initial signature has changed')
    if active:
        check_available(line,binding['archive_sha256'])
        original_report(line,record)
        need(read(home/'permit.json')==record and not (line/'STOP').exists() and
             not (line.parents[1]/'PAUSE').exists(),'trial is not currently authorized')
    return record


def controls(root,binding,version):
    data={}
    for k,score in [('oracle',1),('nop',0)]:
        trial,meta=runner.measurement(root/'jobs'/k,binding,k,version)
        need(meta['reward']==score,'unexpected '+k+' reward')
        if k=='oracle':
            need((trial/'agent/oracle.txt').is_file(),'missing oracle log')
            meta['oracle_log_sha256']=sha(trial/'agent/oracle.txt')
        data[k]=meta
    a,b=data['oracle'],data['nop']
    need(a['trial']!=b['trial'] and a['task_checksum']==b['task_checksum'],'different control input')
    need([r['name'] for r in a['test_results']]==[r['name'] for r in b['test_results']],
         'different oracle/nop test sets')
    return data


def feedback(line,version,binding,base,ctl,meta):
    _,dest=paths(line,version)
    need(len({x['trial'] for x in (ctl['oracle'],ctl['nop'],meta,meta['eval'])})==4,'trial identity reused')
    need(meta['task_checksum']==ctl['oracle']['task_checksum'] and
         [r['name'] for r in ctl['oracle']['test_results']]==[r['name'] for r in meta['test_results']],
         'model and controls need identical task checksums and test sets')
    return dict(task=line.name,version=version,archive_sha256=binding['archive_sha256'],
                verify_sha256=sha(dest/'payload/rollout/run-001/verify.json'),
                controls_sha256=sha(base/'controls.json'),model=runner.MODEL,effort=runner.EFFORT,
                trial=meta['trial'],replay=meta['eval']['trial'],tests=meta['tests'],passed=meta['passed'],
                reward=meta['reward'],test_results=meta['test_results'],valid=True)


def unused(line,version,binding):
    """Require the original live signature and no transaction, including partial state."""
    grant=permit(line,version,binding,active=True)
    base=line/'public-trials'/binding['archive_sha256']
    need(base.resolve()==base and not os.path.lexists(base),
         'attempt exists, inspect evidence before proceeding')
    return grant


def capture_guidance(phase,exc):
    """Fixed private advice only. Preserve the interruption and one-shot policy."""
    if (phase=='solver-or-regrade' and type(exc) is ValueError
            and exc.args==('unsupported link or special artifact',)):
        return ('收卷时发现链接或特殊文件。请在自测副本按公开用法复现，检查 .libs 等目录。'
                '让构建脚本在工作区外的临时目录生成产物，保留答题改动。'
                '保留原始记录，不签收或重跑本版。修订后按新版本流程验证。')
    return ''


def run(line,version,binding,*,resume_controls=False):
    pkg,dest=paths(line,version)
    archive=dest/'payload/task.tar'
    from . import docker_admission
    grant=permit(line,version,binding,active=True) if resume_controls else unused(line,version,binding)
    docker_admission.before_trial()
    need(os.environ['LOOM_SOLVE_MODEL']==runner.MODEL and Path(os.environ['LOOM_SOLVE_SOCKET']).is_socket(),
         'approved Flash model socket not configured')
    need(os.environ['LOOM_SOLVE_URL'].rstrip('/') in ('http://localhost','http://127.0.0.1') and
         os.environ['LOOM_SOLVE_KEY'],'expected scoped station transport')
    hv=harbor.version()
    package.cached(package.toolchains.selected(pkg))
    ident=sha(archive)
    need(ident==binding['archive_sha256'],'wrong archive')
    base=line/'public-trials'/ident
    from . import presolve
    if resume_controls:
        docker_admission.before_trial()
        ctl=presolve.claim(line,version,binding,grant,hv)
    else:
        need(base.resolve()==base and not base.exists(),'attempt exists, inspect evidence before proceeding')
        harbor.engine_ready()
        need(unused(line,version,binding)==grant and sha(archive)==ident,
             'approval or archive changed during engine preflight')
        docker_admission.before_trial()
        base.mkdir(parents=True)
        save(base/'started.json',dict(at=now(),permit=grant,harbor=hv))
    from . import build_start
    boot=None
    phase='controls'
    try:
        if not resume_controls:
            for k in ('oracle','nop'):
                phase=k
                print(now(),'Harbor',k,flush=True)
                harbor.control(archive,base/'jobs'/k,k)
            try:
                ctl=controls(base,binding,hv)
            except ValueError as exc:
                boot=build_start.prepare(line,version,binding,grant,hv,base,phase,exc)
                if boot is None:raise
                arm=boot['action']
                need(arm in ('oracle','nop'),'expected one missing control')
                phase=arm
                harbor.control(archive,base/'jobs'/arm,arm)
                ctl=controls(base,binding,hv)
                peer='nop' if arm=='oracle' else 'oracle'
                need(package.digest(ctl[peer])==boot['peer'],'control changed')
            save(base/'controls.json',ctl)
        for k,v in ctl.items():
            print(k,v['passed'],'/',v['tests'],'score',v['reward'],flush=True)
        phase='pre-solve'
        need(package.verify(pkg,dest,read(line/'intake.json'),line.name)==binding,'frozen source drift')
        need(grant==permit(line,version,binding,active=True),'permit changed')
        phase='solver-or-regrade'
        print(now(),'one Claude Code solve and independent regrade',flush=True)
        try:
            meta=runner.single(dest/'payload',base/'session',binding,hv)
        except ValueError as exc:
            if resume_controls or boot is not None:raise
            boot=build_start.prepare(line,version,binding,grant,hv,base,phase,exc)
            if boot is None:raise
            work=base/'session'
            need(boot['action']=='eval' and sha(work/'solve.json')==boot['capture'],
                 'only the completed answer may be graded')
            meta=runner.finish_capture(dest/'payload',work,binding,hv,read(work/'solve.json'))
        phase='postcheck'
        save(base/'feedback.json',feedback(line,version,binding,base,ctl,meta))
        final=dict(at=now(),feedback_sha256=sha(base/'feedback.json'))
        if resume_controls:
            final['continued_before_solve']=sha(base/presolve.NAME)
        if boot is not None:
            marker=sha(base/build_start.FOLDER/'decision.json')
            need(read(base/build_start.FOLDER/'decision.json')==boot,'start claim changed')
            build_start.completed(base,binding,dest/'payload',hv,ctl,meta,marker)
            final[build_start.MARKER]=marker
        save(base/'finished.json',final)
    except BaseException as exc:
        from .diagnostics import incident
        save(base/'interruption.json',incident(base,phase,exc,now()))
        hint=capture_guidance(phase,exc)
        if hint:
            try:print(hint,file=sys.stderr,flush=True)
            except (OSError,ValueError):pass
        raise


def audit(line,version,binding):
    _,dest=paths(line,version)
    base=line/'public-trials'/binding['archive_sha256']
    start=read(base/'started.json')
    need(start['permit']==permit(line,version,binding) and start['harbor']=='0.23.0','trial permit mismatch')
    if os.path.lexists(base/'interruption.json'):
        from .diagnostics import held_message
        raise ValueError(held_message(base))
    ctl=controls(base,binding,start['harbor'])
    need(ctl==read(base/'controls.json'),'controls and raw measurements disagree')
    meta=runner.audit(dest/'payload',base/'session',binding,start['harbor'])
    result=feedback(line,version,binding,base,ctl,meta)
    need(read(base/'feedback.json')==result and read(base/'finished.json')['feedback_sha256']==sha(base/'feedback.json'),
         'feedback and observed results disagree')
    from . import presolve,build_start
    build_start.completed(base,binding,dest/'payload',start['harbor'],ctl,meta,
                          read(base/'finished.json').get(build_start.MARKER))
    presolve.check(line,version,binding,start['permit'])
    return result


def check_initial(line,version,binding):
    """Check only the reviewer's own initial draft. No marker, grant or dispatch."""
    state=line/'STATE'
    state_id=sha(state)
    stage=re.match(r'^RUNNING (i[1-9]\d*) auditor ',state.read_text())
    need(stage and re.fullmatch('v[1-9][0-9]*',version),'requires an active implementation review')
    tag=stage[1]
    archive=binding.get('archive_sha256','')
    need(re.fullmatch('[a-f0-9]{64}',archive) and binding.get('task_name')=='terminal-bench/'+line.name,
         'wrong task or archive')
    gate=line/'gates'/(tag+'-workspace.json')
    audit=line/'gates'/(tag+'-audit.json')
    snap=line/'snap'/tag/'VERSION'
    review=line/'review'/(tag+'-findings.md')
    refs={f:sha(f) for f in (gate,audit,snap,review)}
    current=read(gate)
    need(current.get('phase')=='initial' and current.get('status')=='PASS' and
         current.get('version')==version==snap.read_text().strip() and
         package.digest(current.get('binding'))==package.digest(binding) and
         read(audit).get('gate')==refs[gate],'not the active initial review')
    need(review.stat().st_mtime_ns>=audit.stat().st_mtime_ns,'draft predates the current review')
    body=review.read_text()
    try:
        signature(body,'PUBLIC_TRIAL',archive)
    except ValueError:
        raise ValueError(f'请核对 review/{review.name}。初审通过时独立一行写 PUBLIC_TRIAL、一个半角空格和本版归档摘要。'
                         '只写一次，去掉引号、反引号、缩进符号或列表标记。只写在 TRIAL 标记中无效。') from None
    if line.name.startswith('p19-01-'):
        try:
            signature(body,'INCIDENT_REVIEW',archive)
        except ValueError:
            raise ValueError(f'请核对 review/{review.name}。缺陷修复还需独立复现并核实公开依据。'
                             '同意初审后在本轮 findings 单独一行写 INCIDENT_REVIEW、一个半角空格和本版归档摘要。'
                             '应与 PUBLIC_TRIAL 同档，各写一次。') from None
    if current.get('receipt_review') is not None:
        from . import receipt_checks
        receipt_checks.reviewed(paths(line,version)[0],current['receipt_review'],body,archive)
    need(sha(state)==state_id and all(sha(f)==h for f,h in refs.items()),'review changed during check')
    return dict(task=line.name,version=version,round=tag,archive_sha256=archive,
                report_sha256=refs[review],format_valid=True,signable=False)


def check_draft(line,version,result):
    """Read-only feedback on the current role's draft. Creates no approvals."""
    state=(line/'STATE').read_text()
    m=re.match(r'^RUNNING (i[1-9]\d*) (author|auditor) ',state)
    need(m and result['task']==line.name and result['version']==version,'no active implementation draft for this version')
    tag=m[1]
    reviewer=m[2]=='auditor'
    pkg,_=paths(line,version)
    record=(line/'review'/(tag+'-findings.md') if reviewer else line/'work/out'/(tag+'-alignment.md'))
    role='REVIEWER' if reviewer else 'AUTHOR'
    before=sha(record)
    body=record.read_text()
    stamp=result['archive_sha256']+' '+result['verify_sha256']
    signature(body,'PUBLIC_'+role+'_ALIGNED',stamp)
    observed={e['name']:e['status'] for e in result['test_results']}
    rules=package.rendered_instruction(pkg)
    ws=pkg/'environment/workspace'
    decisions=case_review(body,observed,rules,ws)
    if reviewer:
        author=line/'snap'/tag/(tag+'-alignment.md')
        sha(author)
        need(decisions!=case_review(author.read_text(),observed,rules,ws),'reviewer must assess the cases independently')
    need(sha(record)==before and (line/'STATE').read_text()==state,'draft or round changed')
    return dict(draft=record.name,sha256=before,tests=len(decisions),coverage='complete',approval=False)


def aligned(line,n,version,result,reviewer=False):
    tag='i'+str(n)
    pkg,dest=paths(line,version)
    stamp=result['archive_sha256']+' '+result['verify_sha256']
    roles={'AUTHOR':line/'snap'/tag/(tag+'-alignment.md')}
    if reviewer:roles['REVIEWER']=line/'review'/(tag+'-findings.md')
    decisions=[]
    records={}
    for role,document in roles.items():
        records[role]=sha(document)
        if role=='AUTHOR':
            need(sha(line/'work/out'/document.name)==records[role],'author alignment changed')
        else:
            need(document.stat().st_mtime_ns>=(line/'gates'/(tag+'-audit.json')).stat().st_mtime_ns,
                 'review did not originate in this audit')
        body=document.read_text()
        signature(body,'PUBLIC_'+role+'_ALIGNED',stamp)
        observed={e['name']:e['status'] for e in result['test_results']}
        decisions.append(case_review(body,observed,package.rendered_instruction(pkg),pkg/'environment/workspace'))
    if reviewer:
        need(decisions[0]!=decisions[1],'the reviewer must independently assess observed cases')
    return records
