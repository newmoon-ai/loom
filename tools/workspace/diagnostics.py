"""Optional non-model diagnostics on the immutable package, outside all signing paths."""
from pathlib import Path
import json
import re
import sys

from . import case_paths,harbor,package,runner
from .package import need,sha,save


def destination(line,version,identity):
    """The role may write only to its own private diagnostic directory."""
    need(re.fullmatch(r'v[1-9]\d*',version) and re.fullmatch('[a-f0-9]{64}',identity),'invalid version or archive')
    m=re.match(r'^RUNNING i[1-9]\d* (author|auditor) ',(line/'STATE').read_text())
    need(m and not (line/'STOP').exists() and not (line/'READY').exists(),'expected active implementation')
    root=line/('work' if m[1]=='author' else 'review')
    need(root.resolve()==root and Path.cwd().is_relative_to(root),'start in your role directory')
    if m[1]=='auditor':root=root/'ws'
    dest=root/'p19-probes'/(version+'-'+identity)
    need(dest.resolve()==dest,'linked probe directory')
    need(not (line/'public-trials'/identity).exists() and not (line/'author-trials'/(identity+'.permit.json')).exists(),
         'authorized or measured: inspect the formal evidence instead')
    return dest


def controls(archive,root,binding):
    """Check both non-model arms. No credentials, permits, solver, publishing or retries."""
    ident=sha(archive)
    need(binding['archive_sha256']==ident and root.resolve()==root,'mismatched probe input')
    need(not root.exists(),'diagnostic exists, inspect '+str(root))
    hv=harbor.version()
    root.mkdir(mode=0o700,parents=True)
    save(root/'diagnostic.json',dict(archive=ident,task=binding['task_name'],harbor=hv,signable=False))
    result={}
    print('Private controls only. Logs:',root,flush=True)
    for k,target in [('oracle',1),('nop',0)]:
        print('Checking',k,flush=True)
        job=root/'jobs'/k
        harbor.control(archive,job,k)
        path,observation=runner.measurement(job,binding,k,hv)
        if k=='oracle':
            need((path/'agent/oracle.txt').is_file(),'missing oracle output')
            case_paths.advise(path,observation)
        save(root/(k+'.json'),observation)
        result[k]=observation
        print(k,observation['passed'],'/',observation['tests'],'score',observation['reward'],flush=True)
        need(observation['reward']==target,'unexpected '+k+' reward')
    a,b=result['oracle'],result['nop']
    need(sha(archive)==ident and a['task_checksum']==b['task_checksum'] and a['trial']!=b['trial'],
         'inputs or trial identity disagree')
    names=lambda data:{r['name'] for r in data['test_results']}
    left,right=names(a),names(b)
    if left!=right:
        diff=dict(only_oracle=sorted(left-right),only_nop=sorted(right-left))
        save(root/'different-cases.json',diff)
        raise ValueError('different oracle/nop test sets, see '+str(root/'different-cases.json'))
    report=dict(archive=ident,harbor=hv,tests=len(left),oracle=a['passed'],nop=b['passed'],
                oracle_evidence=sha(root/'oracle.json'),nop_evidence=sha(root/'nop.json'),signable=False)
    save(root/'report.json',report)
    return report


# Never include arbitrary error text, paths, or agent output in a queue summary.
KNOWN_FAILURES=frozenset("""
    UnknownApiError AgentTimeoutError AgentSetupTimeoutError EnvironmentStartTimeoutError
    VerifierTimeoutError RewardFileNotFoundError RewardFileEmptyError
    RewardFileParseError DockerBuildError DockerComposeError
    TimeoutError TimeoutExpired FileNotFoundError ValueError RuntimeError
    OSError PermissionError AssertionError CalledProcessError TypeError
    setup
""".split())


def _unique_pairs(pairs):
    out=dict(pairs)
    need(len(out)==len(pairs),'ambiguous record')
    return out


def _retry_series(lines,last,status):
    # Only the final consecutive run from the same API call can explain this result.
    session=last.get('session_id')
    if not isinstance(session,str) or not session:return {}
    series=[]
    for i,raw in enumerate(reversed(lines)):
        event=json.loads(raw,object_pairs_hook=_unique_pairs)
        if not isinstance(event,dict):break
        if i==0 and event.get('type')=='assistant' and event.get('error'):
            if event.get('session_id')!=session:return {}
            continue
        if event.get('type')!='system' or event.get('subtype')!='api_retry':break
        attempt,limit,code=(event.get(k) for k in ('attempt','max_retries','error_status'))
        if (event.get('session_id')!=session or not all(type(v) is int for v in (attempt,limit,code))
                or code!=status or not 1<=attempt<=limit<=100):
            return {}
        series.append((attempt,limit))
    if not series:return {}
    count,limit=series[0]
    if series!=[(i,limit) for i in range(count,0,-1)]:return {}
    return dict(retries=count,limit=limit,exhausted=count==limit)


def _api_failure(path):
    """Diagnose a failed CLI result without exporting message text or authorizing a retry."""
    if path.resolve()!=path or not path.is_file():return None
    before=path.stat()
    if before.st_nlink!=1 or not 0<before.st_size<=1024**3:return None
    with path.open('rb') as f:
        offset=max(0,before.st_size-256*1024)
        f.seek(offset)
        chunk=f.read(256*1024)
    if offset:chunk=chunk.partition(b'\n')[2]
    lines=chunk.rstrip(b'\r\n').split(b'\n')
    last=json.loads(lines.pop(),object_pairs_hook=_unique_pairs)
    if not isinstance(last,dict):return None
    code=last.get('api_error_status')
    if (last.get('type')!='result' or last.get('is_error') is not True
            or last.get('terminal_reason')!='api_error' or type(code) is not int or not 400<=code<600):
        return None
    record=dict(status=code,trace_sha256=sha(path))
    after=path.stat()
    if (before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns):
        return None
    try:
        record.update(_retry_series(lines,last,code))
    except (ValueError,RecursionError):
        pass
    return record


def stage_failure(job):
    """Report concrete Harbor failures independently of the numeric reward."""
    if not job.is_dir():return None
    if job.resolve()!=job:return {'diagnostic':'unreadable'}
    roots=[p for p in job.glob('pkg__*') if p.is_dir()]
    if len(roots)!=1 or roots[0].resolve()!=roots[0]:return {'diagnostic':'no unique trial'}
    root=roots[0]
    row={}
    for rel,key,column in [('result.json','exception','exception_info'),
                           ('verifier/invalid.json','invalid','invalid_reason')]:
        path=root/rel
        try:
            if not path.exists():
                if key=='exception':row['diagnostic']='result missing'
                continue
            need(path.resolve()==path and path.is_file() and path.stat().st_size<=4*1024*1024,'unexpected record')
            data=package.read(path)
            raw=data.get(column)
            if key=='exception':
                if raw is None:continue
                raw=raw.get('exception_type')
            row[key]=raw if isinstance(raw,str) and raw in KNOWN_FAILURES else 'other'
            row[key+'_sha256']=sha(path)
        except Exception:
            row[key]='unreadable'
    if (root/'exception.txt').is_file() and 'exception' not in row:
        row['exception']='unclassified'
    if row.get('exception') in (None,'UnknownApiError','unclassified','other'):
        try:
            api=_api_failure(root/'agent/claude-code.txt')
        except (OSError,ValueError,RecursionError,RuntimeError):
            api=None
        if api:
            row.setdefault('exception','AgentApiError')
            row['api']=api
    return row or None


def held_message(base):
    """Show only a reason verified against the original Harbor receipts, including legacy holds."""
    generic='held trial requires inspection'
    try:
        frozen=package.read(base/'interruption.json')
        if frozen['first_failure']!='solve':return generic
        old=frozen['failures']['solve']
        verified=stage_failure(base/'session/solve/job')
        if (not verified or not verified.get('exception_sha256')
                or verified['exception_sha256']!=old.get('exception_sha256')):
            return generic
        name=verified['exception']
        if old.get('exception') not in ('other',name):return generic
        if name=='AgentTimeoutError':
            return generic+'。真实作答超过时限（AgentTimeoutError）。保留原始记录，不签收或重跑本版。'
        if name not in ('UnknownApiError','AgentApiError'):return generic
        api=verified.get('api')
        if not api or ('api' in old and old['api']!=api):return generic
        retry=(f"，重试 {api['retries']}/{api['limit']} 次" if 'retries' in api else '')
        return (generic+f"。真实作答遇到 HTTP {api['status']}{retry}，没有正常结束。"
                "保留中断记录，不签收或重跑本版。核实所属队列恢复后再推进。")
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError):
        return generic


def comparison_failure(base):
    # Reconstruct the two original measurements without launching anything.
    session=base/'session'
    if not (session/'solve.json').is_file() or not (session/'eval/job/result.json').is_file():
        return None
    original=package.read(session/'solve.json')
    need(original['archive_sha256']==base.name and
         original['submission_sha256']==sha(session/'captured/submission.tar.gz'),'unbound answer')
    _,a=runner.measurement(session/'solve',original,runner.native.AGENT,original['harbor_version'])
    _,b=runner.measurement(session/'eval',original,'submission',original['harbor_version'])
    need(all(a[k]==original[k] for k in a) and a['trial']!=b['trial'] and
         all(a[k]==b[k] for k in ('workspace_sha256','task_name','task_checksum','archive_sha256')),
         'different trial inputs')
    left,right=({r['name']:r['status'] for r in rec['test_results']} for rec in (a,b))
    if left==right:return None
    return dict(exception='RegradeMismatch',solve_passed=a['passed'],solve_tests=a['tests'],
                eval_passed=b['passed'],eval_tests=b['tests'],different_ids=len(left.keys()^right.keys()),
                different_status=sum(left[i]!=right[i] for i in left.keys()&right.keys()),
                solve_sha256=a['trial_sha256'],eval_sha256=b['trial_sha256'])


def incident(base,phase,exc,at):
    record=dict(at=at,phase=phase,exception=type(exc).__name__)
    for key in ('oracle','nop','solve','eval'):
        folder=base/('jobs' if key in ('oracle','nop') else 'session')/key/'job'
        try:
            row=stage_failure(folder)
        except Exception:
            row={'diagnostic':'unreadable'}
        if row:
            record.setdefault('failures',{})[key]=row
            record.setdefault('first_failure',key)
    if 'first_failure' not in record:
        try:
            diff=comparison_failure(base)
        except Exception:
            diff=None
        if diff:
            record.update(first_failure='comparison',failures=dict(comparison=diff))
    return record


def private_destination(directory,binding,*,check_storage=False):
    """Offer the other layout only after a completed private check of the same archive."""
    need(type(check_storage) is bool,'invalid storage mode')
    first=directory.with_name('direct-'+directory.name)
    other=directory.with_name('other-layout-'+directory.name)
    need(first.resolve()==first and other.resolve()==other,'linked self-check directory')
    need(not other.exists(),'both layouts reserved, inspect '+str(other))
    if not first.exists():
        return first
    need(first.is_dir() and (first/'report.json').is_file(),
         'prior self-check incomplete, inspect '+str(first))
    metadata=package.read(first/'diagnostic.json')
    expected=dict(archive=binding['archive_sha256'],task=binding['task_name'],
                  image=binding['image'],signable=False)
    storage=metadata.get('storage_fixture',False) if isinstance(metadata,dict) else None
    if storage is True:expected['storage_fixture']=True
    need(type(storage) is bool and metadata==expected and metadata['signable'] is False,
         'wrong private diagnostic identity')
    need(storage!=check_storage,'layout already attempted, inspect '+str(first))
    report=package.read(first/'report.json')
    need(isinstance(report,dict) and report.get('signable') is False and
         report.get('storage_fixture',False) is storage and
         {k:v for k,v in report.items() if k!='arms'}==expected and
         isinstance(report.get('arms'),dict) and set(report['arms'])=={'oracle','nop'},
         'invalid private report')
    for arm,target in (('oracle',1),('nop',0)):
        path=first/arm/'observed.json'
        entry=report['arms'][arm]
        need(isinstance(entry,dict) and entry.get('evidence')==sha(path),'changed private evidence')
        result=package.read(path)
        need(isinstance(result,dict) and result.get('image')==binding['image'] and
             result.get('arm')==arm and result.get('storage_fixture',False) is storage and
             (not storage or result.get('signable') is False) and
             type(result.get('launcher_exit')) is int and result['launcher_exit']==0 and
             type(result.get('reward')) in (int,float) and result['reward']==target and
             all(type(result.get(key)) is int and entry.get(key)==result[key] for key in ('passed','tests')),
             'inconsistent private evidence')
    return other


def self_check(archive,root,binding,*,check_storage=False):
    """Private, one-shot checks using the exact frozen inputs, outside all signing paths."""
    from . import receiver
    ident=sha(archive)
    need(binding['archive_sha256']==ident and root.resolve()==root,'mismatched self-check input')
    need(not root.exists(),'self-check already attempted, inspect '+str(root))
    root.mkdir(mode=0o700,parents=True)
    metadata=dict(archive=ident,task=binding['task_name'],image=binding['image'],signable=False)
    if check_storage:metadata['storage_fixture']=True
    save(root/'diagnostic.json',metadata)
    print('Private diagnostic only. Layout:', 'volume + read-only mount' if check_storage else 'default',
          'Logs:',root,flush=True)
    if check_storage:
        print('This invocation covers the mounted layout only. Check the default workspace separately.',flush=True)
    pkg=package.unpack(archive,root/'unpacked')
    need(package.digest(package.inventory(pkg))==binding['inventory_sha256'] and
         package.check_image(binding['image'])==binding['git'],'different input tree or image')
    counts={}
    cases=None
    seen=set()
    for arm,target in (('oracle',1),('nop',0)):
        options={'check_storage':True} if check_storage else {}
        result=receiver.check_in_container(pkg,binding['image'],arm,root/arm,**options)
        if check_storage:
            need(result.get('storage_fixture') is True and result.get('signable') is False,
                 'storage fixture was not measured')
        need(result['image']==binding['image'] and result['container'] not in seen and
             result['arm']==arm and type(result['launcher_exit']) is int and result['launcher_exit']==0,
             'wrong self-check invocation')
        seen.add(result['container'])
        if arm=='oracle':case_paths.advise(root/arm,result)
        names=[row['name'] for row in result['test_results']]
        need(names and len(set(names))==len(names) and (cases is None or names==cases),
             'inconsistent case set')
        cases=names
        print(arm,result['passed'],'/',result['tests'],'score',result['reward'],flush=True)
        need(result['reward']==target,'unexpected '+arm+' score')
        counts[arm]=dict(passed=result['passed'],tests=result['tests'],evidence=sha(root/arm/'observed.json'))
    need(sha(archive)==ident and package.digest(package.inventory(pkg))==binding['inventory_sha256'],
         'inputs changed during self-check')
    report=dict(metadata,arms=counts)
    save(root/'report.json',report)
    scope=('只核实了指定挂载布局，仍须独立核对默认布局。' if check_storage else
           '已完成同档默认布局的参考解与空提交自测。没有独立疑点时无需再做一套私有对照。')
    print(scope+'若仍需验证 Harbor 特有的挂载、属主或调度行为，可用 p19 probe。'
          '私有自测不可签署，初审授权后的正式对照仍须执行。',file=sys.stderr,flush=True)
    return report
