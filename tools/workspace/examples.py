"""Ordinary author-written functional examples. Never a source of approval or solver data."""
from pathlib import Path
import os
import shutil
import sys
import time

from . import diagnostics,package,private_scratch,receiver,runner
from .package import need,sha,save


def contrast(result,expected):
    """Compare a prior expectation with private observations, without changing the report."""
    need(expected in ('full','loss') and result.get('signable') is False,
         'expect full or loss on a private example')
    if 'after' in result or 'before' in result:
        need('after' in result and 'before' in result,'both versions required')
        return dict(before=contrast(result['before'],expected),after=contrast(result['after'],expected),
                    signable=False)
    n=result['tests']
    need(type(n) is int and n>0,'missing measurements')
    baseline=None
    if 'both_passed' in result:
        same=result['both_passed']
        bad=result['both_failed']
        loss=result['passed_to_failed']
        gain=result['failed_to_passed']
        need(all(type(v) is int and v>=0 for v in (same,bad)) and
             all(isinstance(s,list) and all(isinstance(k,str) and k for k in s) for s in (loss,gain))
             and len(set(loss+gain))==len(loss)+len(gain)
             and same+bad+len(loss)+len(gain)==n,'inconsistent comparison')
        baseline=same+len(loss)
        passed=same+len(gain)
    else:
        passed=result['passed']
        need(type(passed) is int and 0<=passed<=n,'inconsistent result')
    if baseline is not None and baseline<n:
        outcome='check-baseline'
    elif (expected=='full')==(passed==n):
        outcome='as-expected'
    elif expected=='full':
        outcome='unexpected-loss'
    else:
        outcome='unexpected-full-score'
    return dict(expected=expected,baseline_passed=baseline,passed=passed,tests=n,
                outcome=outcome,signable=False)


def show_contrast(result,expected,err):
    """Annotate only command output. The declared intent cannot change a test or a grade."""
    if expected is None:return result
    view=contrast(result,expected)
    current=view.get('after',view)
    note={'check-baseline':'基准样例没有全过。先查基准，不能据此判定变体。',
          'unexpected-loss':'原预期应全过。独立核实合法输出与失分原因，排查误扣。',
          'unexpected-full-score':'原预期应失分。核实变体确实缺少核心行为后，排查漏判。',
          'as-expected':'得分方向符合预期。仍需核对失分项、实际行为和比例是否合理。'}
    print('私有对照，仅供核实。'+note[current['outcome']],file=err)
    return dict(result,contrast=view)


def prior_reference(line,version,previous,binding):
    """Verify an earlier control artifact. No previous script or model session is run."""
    import re
    from . import revision,trial
    need(all(re.fullmatch(r'v[1-9]\d{0,7}',v or '') for v in (version,previous)) and
         int(previous[1:])<int(version[1:]),'expected an earlier frozen version')
    def fingerprint(v):
        h,inventory,config=revision.inspect(line,v)
        proof=line/'p19-source'/v/'build/build.json'
        receipt=package.read(proof)
        need(receipt['task_name']=='terminal-bench/'+line.name and receipt['archive_sha256']==h
             and receipt['inventory_sha256']==package.digest(inventory),'unbound control example')
        tree={k:item for k,item in inventory.items() if k.startswith('environment/')}
        need('environment/Dockerfile' in tree and 'environment/workspace' in tree,
             'missing sample environment')
        return h,receipt,package.digest([tree,config['environment'],receipt['git']])
    old,prior,before=fingerprint(previous)
    new,current,after=fingerprint(version)
    need(new!=old and before==after and package.digest(current)==package.digest(binding),
         'different starting environments or current task')
    base=line/'public-trials'/old
    need(base.resolve()==base,'linked control history')
    observed=base/'controls.json'
    checksum=sha(observed)
    controls=trial.controls(base,prior,package.read(base/'started.json')['harbor'])
    need(package.digest(package.read(observed))==package.digest(controls) and checksum==sha(observed),
         'earlier controls differ from the captured trials')
    oracle=controls['oracle']
    need(oracle['agent']=='oracle' and oracle['archive_sha256']==old and
         oracle['task_name']==binding['task_name'] and oracle['valid'] is True and
         oracle['reward']==1 and re.fullmatch(r'pkg__[a-zA-Z0-9_-]+',oracle['trial']),
         'invalid earlier reference')
    source=base/'jobs/oracle/job'/oracle['trial']/'artifacts/workspace'
    need(source.resolve()==source and source.is_dir(),'missing ordinary oracle workspace')
    package.inventory(source)
    need(runner.tree_hash(source)==oracle['workspace_sha256'],'earlier workspace drift')
    return source,dict(version=previous,archive=old,workspace=oracle['workspace_sha256'],
                       controls_sha256=checksum,environment=before,signable=False)


def readback_failure(root,meta):
    """Recognize only a stopped private setup, before tests were copied or launched."""
    import json
    import math
    reason='already attempted, inspect '+str(root)
    need(root.resolve()==root and root.is_dir() and meta['signable'] is False
         and meta['kind']=='private-example' and
         {p.name for p in root.iterdir()}=={'diagnostic.json','check','source','unpacked'},reason)
    proof=root/'check'
    need(proof.resolve()==proof and proof.is_dir() and
         {p.name for p in proof.iterdir()} in ({'docker.log','docker.steps.jsonl'},
              {'docker.log','docker.steps.jsonl','docker.request.json'}),reason)
    files=[root/'diagnostic.json',proof/'docker.log',proof/'docker.steps.jsonl']
    request=proof/'docker.request.json'
    if os.path.lexists(request):files.insert(1,request)
    need(all(p.resolve()==p and p.is_file() and p.stat().st_nlink==1 and p.stat().st_size<=65536 for p in files),reason)
    bound={p.name:sha(p) for p in files}
    if request.name in bound:
        import re
        data=package.read(request)
        need(isinstance(data,dict) and set(data)=={'label','image'} and data['image']==meta['image']
             and isinstance(data['label'],str) and re.fullmatch(r'io\.loom\.receiver=[a-f0-9]{32}',data['label']),reason)
    need(package.digest(package.read(files[0]))==package.digest(meta),reason)
    steps=[json.loads(line) for line in files[-1].read_text().splitlines()]
    patterns=[['run','exec','cp','exec','exec','stop']]
    if request.name in bound:
        patterns.append(['run','exec','private-put-workspace','exec','exec','stop'])
    need([s.get('step') for s in steps] in patterns and
         all(set(s)=={'step','elapsed','exit_code'} and type(s['exit_code']) is int and s['exit_code']==0
             and type(s['elapsed']) in (int,float) and math.isfinite(s['elapsed']) and s['elapsed']>=0
             for s in steps),reason)
    snap=root/'source'
    need(snap.resolve()==snap and snap.is_dir(),reason)
    package.inventory(snap)
    need(runner.tree_hash(snap)==meta['workspace'] and all(sha(p)==bound[p.name] for p in files),reason)
    return dict(aborted_before_verifier=bound,workspace=meta['workspace'],archive=meta['archive'],signable=False)


def example_root(original,meta,*,creating):
    # No automatic execution. A fresh explicit check may follow a failed setup
    # once, in a different directory. An existing grade is never retried.
    extra=original.with_name(original.name+'-readback')
    if creating:
        need(not os.path.lexists(extra),'already attempted, inspect '+str(extra))
        if not os.path.lexists(original):
            return original,None
        return extra,readback_failure(original,meta)
    if os.path.lexists(extra):
        need(extra.resolve()==extra and extra.is_dir(),'linked readback')
        history=readback_failure(original,meta)
        need(package.digest(package.read(extra/'setup-history.json'))==package.digest(history),
             'inconsistent readback history')
        return extra,history
    return original,None


def check(line,version,archive,binding,workspace,*,private_modes=False,prior_oracle=None):
    """Time one private example including Docker admission, copying and cleanup."""
    started=time.monotonic()
    try:
        return _check(line,version,archive,binding,workspace,
                      private_modes=private_modes,prior_oracle=prior_oracle)
    finally:
        elapsed=time.monotonic()-started
        if elapsed>=300:
            try:
                print(f'本次单个私有样本已耗时 {elapsed:.0f} 秒。慢样本请逐个调用，别把长循环塞进一次命令。'
                      '中断后先查进程和本版 report.json。保留有效报告，缺失不等于判错。'
                      '自测不替代正式验题。',file=sys.stderr,flush=True)
            except (OSError,ValueError):
                pass


def _private_guidance(dest):
    """Report only this role's time on this exact version. Never affect a result."""
    import re
    import stat
    try:
        # Only metadata, never open any report or follow a sample symlink.
        prefix='example-'+dest.name+'-'
        count=seconds=0
        with os.scandir(dest.parent) as entries:
            for index,entry in enumerate(entries):
                if index>=4096:return
                if not entry.name.startswith(prefix):continue
                suffix=entry.name[len(prefix):]
                if not re.fullmatch(r'[a-f0-9]{64}(?:-owner)?(?:-readback)?',suffix):continue
                if not entry.is_dir(follow_symlinks=False):continue
                try:
                    fd=os.open(entry.path,os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY)
                    try:
                        start=os.stat('diagnostic.json',dir_fd=fd,follow_symlinks=False)
                        end=os.stat('report.json',dir_fd=fd,follow_symlinks=False)
                    finally:
                        os.close(fd)
                except OSError:
                    continue
                if not (stat.S_ISREG(start.st_mode) and stat.S_ISREG(end.st_mode)):continue
                count+=1
                seconds+=max(0,end.st_mtime-start.st_mtime)
        if count>=10 or (count>=6 and seconds>=180) or (count>=2 and seconds>=600):
            print(f'本角色本版已有 {count} 份私有样例报告，逐份耗时合计约 {seconds:.0f} 秒。'
                  '自测没有数量门槛。若正确实现通过、关键错误会失分、已知阻断有结论，请推进当前阶段。'
                  '只补能改变结论的不同情形，勿批量枚举同类写法。重大问题仍须修复，正式验题照常执行。',
                  file=sys.stderr,flush=True)
    except (OSError,ValueError,TypeError,AttributeError):
        pass


def example_inventory(source):
    """Report a build side effect without following links or changing the sample."""
    try:
        return package.inventory(source)
    except ValueError as exc:
        if (len(exc.args)==1 and isinstance(exc.args[0],str)
                and exc.args[0].startswith('linked or special member ')):
            try:
                print('自测副本含链接或特殊文件。若由公开脚本生成，请把构建和安装目录移到工作区外，'
                      '确认直接按题面操作后可交卷。',file=sys.stderr,flush=True)
            except (OSError,ValueError):pass
        raise


def _check(line,version,archive,binding,workspace,*,private_modes=False,prior_oracle=None):
    ident=sha(archive)
    need(binding['archive_sha256']==ident and binding['task_name']=='terminal-bench/'+line.name,
         'wrong task or archive')
    dest=diagnostics.destination(line,version,ident)
    previous=None
    need((workspace is None)!=(prior_oracle is None),'select exactly one private sample')
    if prior_oracle is not None:
        source,previous=prior_reference(line,version,prior_oracle,binding)
    else:
        source=Path(workspace).absolute()
        role=dest.parent.parent
        need(source.resolve()==source and source.is_dir() and role in source.parents
             and not source.is_relative_to(dest.parent) and not dest.parent.is_relative_to(source),
             'provide a separate ordinary source directory under your own work or review/ws')
    initial=example_inventory(source)
    need(any(h!='d' for h,_ in initial.values()),'no example files')
    digest=runner.tree_hash(source)
    if previous:need(digest==previous['workspace'],'earlier workspace changed')
    tag='-owner' if private_modes else ''
    original=dest.with_name('example-'+dest.name+'-'+digest+tag)
    metadata=dict(kind='private-example',archive=ident,task=binding['task_name'],image=binding['image'],
                  workspace=digest,private_modes=private_modes,signable=False)
    root,history=example_root(original,metadata,creating=True)
    need(root.resolve()==root and not os.path.lexists(root),'already attempted, inspect '+str(root))
    root.mkdir(mode=0o700,parents=True)
    if history:
        save(root/'setup-history.json',history)
    save(root/'diagnostic.json',metadata)
    if previous:save(root/'prior-reference.json',previous)
    print('Private functional example only. Logs:',root,flush=True)
    snapshot=root/'source'
    shutil.copytree(source,snapshot,symlinks=True,copy_function=shutil.copy)
    need(package.inventory(snapshot)==initial and runner.tree_hash(snapshot)==digest and
         runner.tree_hash(source)==digest,'example changed during copy')
    if private_modes:
        # Only the disposable copy changes. Preserve all executable bits.
        snapshot.chmod(0o700)
        for key,(h,_) in initial.items():
            f=snapshot/key
            f.chmod(0o700 if h=='d' else 0o600|(f.stat().st_mode&0o111))
        need(package.inventory(snapshot)==initial and runner.tree_hash(snapshot)==digest,
             'private mode check changed executable bits or bytes')
    pkg=package.unpack(archive,root/'unpacked')
    need(package.digest(package.inventory(pkg))==binding['inventory_sha256'] and
         package.check_image(binding['image'])==binding['git'],'different input tree or image')
    # Restore into a fresh, empty mount. Never accept pre-existing logs.
    probe=root/'check'
    result=receiver.check_in_container(pkg,binding['image'],'submission',probe,
                                       dict(dir=snapshot,hash=digest),private_example=True)
    need(result['image']==binding['image'] and result['arm']=='submission' and
         private_scratch.valid_example(result) and result['workspace']==dict(before=digest,after=digest)
         and type(result['launcher_exit']) is int and result['launcher_exit']==0,
         'inconsistent private example measurement')
    need(package.read(probe/'observed.json')==result and sha(archive)==ident and
         package.digest(package.inventory(pkg))==binding['inventory_sha256'] and
         runner.tree_hash(snapshot)==digest and runner.tree_hash(source)==digest,
         'example, inputs or record changed during measurement')
    need(diagnostics.destination(line,version,ident)==dest,'role or approval changed')
    report=dict(metadata,passed=result['passed'],tests=result['tests'],reward=result['reward'],
                evidence=sha(probe/'observed.json'),timings=sha(probe/'docker.steps.jsonl'))
    if previous:
        need((source,previous)==prior_reference(line,version,prior_oracle,binding) and
             package.read(root/'prior-reference.json')==previous and
             diagnostics.destination(line,version,ident)==dest,'prior reference changed')
    if history:
        need(example_root(original,metadata,creating=False)==(root,history),'changed setup during readback')
    save(root/'report.json',report)
    _private_guidance(dest)
    if previous:return dict(report,prior_reference=previous)
    return report


def _observed_example(parent,task,image,archive,workspace,private_modes):
    """Read an existing private result and rederive its cases from verifier output."""
    import re
    need(isinstance(workspace,str) and re.fullmatch('[a-f0-9]{64}',workspace),'expected workspace digest')
    root=parent.with_name('example-'+parent.name+'-'+workspace+('-owner' if private_modes else ''))
    meta=dict(kind='private-example',archive=archive,task=task,image=image,workspace=workspace,
              private_modes=private_modes,signable=False)
    root,_=example_root(root,meta,creating=False)
    need(package.digest(package.read(root/'diagnostic.json'))==package.digest(meta),'different diagnostic scope')
    files=package.inventory(root/'source')
    need(runner.tree_hash(root/'source')==workspace,'changed sample')
    proof=root/'check'
    v=proof/'verifier'
    for f in ('ctrf.json','reward.json'):
        if os.path.lexists(v/f):sha(v/f)
    from . import lanes
    kind=lanes.by_name(task)
    score=receiver.read_score(v,kind)
    grades=runner.checked_cases(proof,score,kind)
    obs=package.read(proof/'observed.json')
    need(obs['arm']=='submission' and obs['image']==image and
         obs['workspace']==dict(before=workspace,after=workspace) and private_scratch.valid_example(obs) and
         type(obs['launcher_exit']) is int and obs['launcher_exit']==0 and obs['verifier_log']==sha(v/'verifier.log')
         and type(obs['reward']) in (int,float) and obs['reward']==score and
         package.digest({k:obs[k] for k in grades})==package.digest(grades),'inconsistent example measurement')
    report=dict(meta,passed=grades['passed'],tests=grades['tests'],reward=obs['reward'],
                evidence=sha(proof/'observed.json'),timings=sha(proof/'docker.steps.jsonl'))
    need(package.digest(package.read(root/'report.json'))==package.digest(report),'inconsistent example report')
    return files,{t['name']:t['status'] for t in grades['test_results']}


def compare(line,version,archive,binding,first,second,*,private_modes=False):
    """Compare two completed private observations. Never dispatch or infer approval."""
    h=sha(archive)
    need(h==binding['archive_sha256'] and binding['task_name']=='terminal-bench/'+line.name,
         'wrong task or archive')
    need(first!=second,'use distinct samples')
    dest=diagnostics.destination(line,version,h)
    def load_example(identity):
        return _observed_example(dest,binding['task_name'],binding['image'],h,identity,private_modes)
    left,a=load_example(first)
    right,b=load_example(second)
    need(a.keys()==b.keys(),'case identifiers differ')
    changed=sorted(k for k in left.keys()|right.keys() if left.get(k)!=right.get(k))
    need(changed and sha(archive)==h and diagnostics.destination(line,version,h)==dest,
         'unaltered samples or changed approval')
    return dict(archive=h,first=first,second=second,private_modes=private_modes,signable=False,
                changed_files=len(changed),paths=changed[:12],tests=len(a),
                passed_to_failed=sorted(k for k in a if a[k]=='passed' and b[k]=='failed'),
                failed_to_passed=sorted(k for k in a if a[k]=='failed' and b[k]=='passed'),
                both_passed=sum(a[k]==b[k]=='passed' for k in a),
                both_failed=sum(a[k]==b[k]=='failed' for k in a))


def compare_revisions(line,version,against,first,second,*,private_modes=False):
    """Check if the same pair of samples still differs under a revised verifier."""
    import re
    from . import revision
    need(all(re.fullmatch('v[1-9][0-9]*',v or '') for v in (version,against)) and
         int(against[1:])<int(version[1:]),'supply an earlier version with --against')
    saved=[]
    def measure(v):
        h,inv,cfg=revision.inspect(line,v)
        dest=line/'p19-source'/v
        archive=dest/'payload/task.tar'
        proof=dest/'build/build.json'
        receipt=package.read(proof)
        seal=package.read(dest/'sealed.json')
        need(seal==dict(task=line.name,archive=h,receipt=sha(proof)) and
             package.digest(inv)==receipt['inventory_sha256'],'unbound example history')
        environment={k:q for k,q in inv.items() if k.startswith('environment/')}
        need('environment/Dockerfile' in environment and 'environment/workspace' in environment,'no environment')
        saved.append((v,h,sha(proof),archive,diagnostics.destination(line,v,h)))
        result=compare(line,v,archive,receipt,first,second,private_modes=private_modes)
        need(result['both_failed']==0 and not result['failed_to_passed'],
             'the unchanged sample must pass both versions')
        return (environment,cfg.get('environment'),receipt['git']),result
    initial,left=measure(against)
    current,right=measure(version)
    need(package.digest(initial)==package.digest(current),'different starting environments')
    need(left['archive']!=right['archive'],'same archive')
    for v,h,build,archive,folder in saved:
        d=archive.parent.parent
        need(sha(archive)==h and sha(d/'build/build.json')==build and
             package.read(d/'sealed.json')==dict(task=line.name,archive=h,receipt=build) and
             diagnostics.destination(line,v,h)==folder,'archive or approval changed')
    prior=set(left['passed_to_failed'])
    now=set(right['passed_to_failed'])
    return dict(against=against,version=version,before=left,after=right,
                no_longer_detected=bool(prior and not now),
                newly_detected=bool(now and not prior),
                previous_failure_names_only=sorted(prior-now),current_failure_names_only=sorted(now-prior),
                signable=False,reuse_trial=False)
