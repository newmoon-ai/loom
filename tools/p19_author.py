#!/usr/bin/env python3
"""The author/reviewer interface for a single frozen P19 workspace package."""
from pathlib import Path
import argparse
import json
import os
import re
import sys

TOOLS=Path(__file__).resolve().parent
ENGINE=TOOLS.parent
sys.path.insert(0,str(TOOLS))


def need(ok,reason):
    if not ok:
        raise ValueError(reason)


def context(line=None,write=False):
    core=Path(os.environ['LOOM_CORE'])
    need(core in (ENGINE/'core',ENGINE/'core-observed') and core.resolve()==core,'wrong core')
    sys.path.insert(0,str(core/'tools'))
    import p19_input
    line=Path(line or os.environ['LINE_DIR'])
    need(os.environ['LOOM_BATCH']=='P19-checkpoint' and
         line.parent==Path(os.environ['LOOM_ROOT'])/'lines','P19 only')
    info=p19_input.check(line,adapter=os.environ['LOOM_ADAPTER'])
    daemon=os.environ.get('LOOM_FORCE_DOCKER_HOST') or os.environ['LOOM_DOCKER_HOST']
    need(daemon.startswith('unix:///') and os.environ['DOCKER_HOST']==daemon,'isolated daemon required')
    if write:
        need(not (line/'STOP').exists() and re.match(r'^RUNNING i[1-9]\d* author ',(line/'STATE').read_text()),
             'writes only during the implementation author round')
        need(Path.cwd().is_relative_to(line/'work'),'first run cd "$LINE_DIR/work" in the author shell')
    return line,info


def paths(line,version):
    need(re.fullmatch('v[1-9][0-9]*',version),'expected v1, v2, ...')
    pkg=line/'work/source'/version/'pkg'
    dest=line/'p19-source'/version
    need(pkg.resolve()==pkg and dest.resolve()==dest,'linked source or evidence')
    return pkg,dest


def compare_environment(line,info,version,against):
    """Offer an existing image for private draft checks only when the exact starting tree agrees."""
    from workspace import package,toolchains
    need(against and version!=against,'compare-env requires --against and distinct versions')
    draft,_=paths(line,version)
    pkg,prior=paths(line,against)
    binding=package.verify(pkg,prior,info,line.name)
    env=draft/'environment'
    package.sha(draft/'task.toml')
    need(env.resolve()==env and env.is_dir() and
         {p.name for p in env.iterdir()} in ({'workspace'},{'workspace','Dockerfile'}),
         'incomplete or unexpected draft environment')
    before=package.inventory(pkg/'environment/workspace')
    current=package.inventory(env/'workspace')
    different=sorted(k for k in set(before)|set(current) if before.get(k)!=current.get(k))
    reported=dict(version=version,against=against,archive=binding['archive_sha256'],
                  workspace_differences=len(different),examples=different[:12],
                  same_toolchain=toolchains.selected(pkg)==toolchains.selected(draft),
                  draft_only=True,same_environment=False)
    if different or not reported['same_toolchain']:return reported
    recipe=package.recipe(env/'workspace',info['dockerfile_sha256'],toolchains.selected(draft))
    df=env/'Dockerfile'
    if os.path.lexists(df):
        package.sha(df)
        if df.read_bytes()!=recipe.encode():return reported
    if (pkg/'environment/Dockerfile').read_bytes()!=recipe.encode():return reported
    need(package.check_image(binding['image'])==binding['git'],'prior image unavailable or changed')
    need(package.inventory(env/'workspace')==current,'draft changed during inspection')
    return dict(reported,same_environment=True,image=binding['image'],git=binding['git'])


def review_note(result):
    """Explain how to check the observation without predicting the verdict."""
    tests=result['test_results']
    missing=sum(e['status']=='failed' for e in tests)
    text=f'本版 {len(tests)} 项。独立撰写逐项 CASE_REVIEW，核对 quote 和 source。'
    if missing:
        text+=(f'实测 {missing} 项未通过。先从公开约定独立推导预期，再核对实际观测与判据。'
               '清单核对失败条目的字段类型，恢复任务核对此次动作和历史记录各自是否列入报告。'
               '有序参数要保留重复次数，分清缺项、值不同和仅顺序不同，再检查依赖同一序列的文件。'
               '同一处差异可能影响单项和完整报告，每个失分项仍需分别核对。'
               '确认是答卷错误则保留原分。公开要求不唯一或判据有误则退修并保留旧证据。')
    return text+(f"提交本轮说明前运行 p19 check-review {result['version']} 只读检查。"
                 "仅修正文档时沿用原实跑和复判。")


def signal_hold(version,action,exc):
    """Only before an unsealed draft. The coordinator validates the whole record."""
    marker='P19_DRAFT_HOLD' if action=='hold-draft' else 'P19_PREPARE_HOLD'
    print(marker+' '+version,file=sys.stderr)
    print(str(exc),file=sys.stderr)
    print('若上一条是独立的前台命令，且无在途任务、未写本轮报告或对账，'
          '立即结束本轮，仅回复 P19_CAPACITY_WAIT '+version+'。保留草稿。',file=sys.stderr)
    print('若混用了重定向、管道、分号或其他操作，不重跑 prepare。'
          '仅在确认没有在途任务、未封版、未写本轮报告或对账后，单独前台运行这条只读检查，'
          '不要追加任何命令。执行结果未知时交给协调员核实。',file=sys.stderr)
    print('cd "$LINE_DIR/work" && "$LOOM_PY" -IB "$LOOM_CORE/../tools/p19_author.py" hold-draft '+version,
          file=sys.stderr)
    sys.exit(75)


def draft_status(line,pkg,dest,version):
    """Return a refusal or availability. Never prepare, mutate or claim a reservation."""
    from workspace import docker_admission as guard
    state=(line/'STATE').read_text()
    match=re.match(r'^RUNNING (i[1-9][0-9]*) author ',state)
    need(match,'implementation author only')
    tag=match[1]
    need(not os.path.lexists(dest) and (pkg/'task.toml').is_file() and
         (pkg/'environment/workspace').is_dir(),'expected existing unsealed draft')
    need(not any(os.path.lexists(line/q) for q in (
        'STOP','PAUSE','READY','COORD-RULING','work/out/'+tag+'-report.md',
        'work/out/'+tag+'-alignment.md','snap/'+tag,'gates/'+tag+'-permit.json',
        'gates/'+tag+'-workspace.json')),'draft already reported, stopped or under review')
    try:
        guard.before_prepare()
    except guard.CapacityHold as exc:
        need(not os.path.lexists(dest),'version appeared while checking')
        signal_hold(version,'hold-draft',exc)
    print('No capacity refusal. Check the draft, receipts and pending operations before preparing. '
          'Do not replay an operation with unknown outcome.')


def wait_trial(line,version,binding,action):
    """Report only a refusal before an unused permit. Never synthesize a retry."""
    from workspace import docker_admission as guard,trial
    tag=(line/'STATE').read_text().split()[1]
    need(re.fullmatch(r'i[1-9][0-9]*',tag) and
         (line/'work/out/VERSION').read_text().strip()==version and
         not any(os.path.lexists(line/q) for q in (
             'STOP','PAUSE','READY','COORD-RULING','work/out/'+tag+'-report.md',
             'work/out/'+tag+'-alignment.md','snap/'+tag,'gates/'+tag+'-permit.json',
             'gates/'+tag+'-workspace.json')),'trial already reported, stopped or under review')
    grant=trial.unused(line,version,binding)
    need(0<grant['round']<int(tag[1:]),'wrong trial round')
    try:
        guard.before_trial()
    except guard.TrialCapacityHold as exc:
        need(grant==trial.unused(line,version,binding),'changed trial permit')
        marker='P19_CHECK_HOLD' if action=='hold-trial' else 'P19_TRIAL_HOLD'
        print(marker+' '+version,file=sys.stderr)
        print(str(exc),file=sys.stderr)
        print('确认是独立前台命令、没有在途操作、未写本轮报告或对账时，立即结束本轮，仅回复 '
              'P19_TRIAL_WAIT '+version+'。保留许可，不重签。若命令混用了其他步骤，'
              '确认没有在途操作后只能单独前台执行以下只读核对。结果未知时交给协调员。',file=sys.stderr)
        print('cd "$LINE_DIR/work" && "$LOOM_PY" -IB "$LOOM_CORE/../tools/p19_author.py" hold-trial '+version,
              file=sys.stderr)
        sys.exit(75)
    print('No capacity refusal. Confirm no pending operation before using the existing permit.')


def official_run(line,version,binding,**options):
    """Use the assigned author scratch root if a nested probe is too long for the relay."""
    import hashlib
    import stat
    import tempfile
    from workspace import trial
    cached=tempfile.tempdir
    tmp=os.environ.get('TMPDIR')
    try:
        # solver_socket.bridge uses a short pathname for the single socket.
        # A long probe must not redirect that operation to a disallowed directory.
        actual=tempfile.gettempdir()
        if len(os.fsencode(actual))>80:
            origin=Path(actual)
            digest=hashlib.sha256(os.fsencode(line)+b'\x00author').hexdigest()[:24]
            root=next((d for d in origin.parents if d.parent.name=='.p19-'+digest and
                       re.fullmatch(r'w(?:[0-9]|[1-5][0-9]|6[0-3])',d.name)),None)
            need(root is not None and len(os.fsencode(root))<=80 and origin.is_absolute()
                 and origin.resolve(strict=True)==origin,'restore the short station TMPDIR before p19 run')
            for d in (root.parent,root):
                s=d.lstat()
                need(stat.S_ISDIR(s.st_mode) and s.st_uid==os.getuid() and stat.S_IMODE(s.st_mode)==0o700,
                     'expected private author scratch before p19 run')
            # Check creation before a one-shot permit can be consumed.
            with tempfile.TemporaryDirectory(dir=root,prefix='p19-'):
                pass
            os.environ['TMPDIR']=tempfile.tempdir=str(root)
        return trial.run(line,version,binding,**options)
    finally:
        tempfile.tempdir=cached
        if tmp is None:
            os.environ.pop('TMPDIR',None)
        else:
            os.environ['TMPDIR']=tmp


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['env-status','capacity','hold-draft','hold-trial','init','brief','sync-tests','prepare','inspect','verify','probe','run','resume-controls','check-final','check-review','check-initial','bases','compare-env','changes','self-check','check-workspace','compare-examples'])
    parser.add_argument('version',nargs='?')
    parser.add_argument('--against',help='earlier sealed version for compare-env, changes or compare-examples')
    parser.add_argument('--check-storage',action='store_true',help='separate private check on a volume with a read-only temporary mount, does not cover the default layout')
    parser.add_argument('--prior-oracle',metavar='VERSION',help='check the captured reference workspace from an earlier version of this task')
    parser.add_argument('--workspace',type=Path,help='private example directory for check-workspace')
    parser.add_argument('--private-modes',action='store_true',help='check a disposable copy with owner-only source access')
    parser.add_argument('--samples',nargs=2,metavar=('BASE','CHANGED'),help='workspace digests of two completed private examples')
    parser.add_argument('--expect',choices=('full','loss'),
                        help='compare private sample score against a prior expectation without granting approval')
    args=parser.parse_args()
    if args.check_storage and args.action!='self-check':
        parser.error('--check-storage only applies to private self-check')
    if args.expect and args.action not in ('check-workspace','compare-examples'):
        parser.error('--expect only applies to private check-workspace or compare-examples')
    if (args.action=='compare-examples')!=(args.samples is not None):
        parser.error('use --samples BASE CHANGED exclusively with compare-examples')
    if args.private_modes and args.action not in ('check-workspace','compare-examples'):
        parser.error('--private-modes only applies to check-workspace or compare-examples')
    action,version=args.action,args.version
    if int(args.workspace is not None)+int(args.prior_oracle is not None)!=int(action=='check-workspace'):
        parser.error('use exactly one of --workspace or --prior-oracle exclusively with check-workspace')
    if args.against is not None and action not in ('compare-env','changes','compare-examples'):
        parser.error('--against only applies to compare-env, changes or compare-examples')
    if action=='env-status':
        if version is not None:
            parser.error('env-status takes no version or names')
        names=('LINE_DIR','LOOM_CORE','LOOM_ROOT','LOOM_BATCH','LOOM_ADAPTER',
               'LOOM_PY','DOCKER_HOST','TMPDIR')
        print(json.dumps({key:bool(os.environ.get(key)) for key in names},sort_keys=True))
        return
    line,info=context(write=action in ('init','hold-draft','hold-trial','sync-tests','prepare','run','resume-controls'))
    note=line/'in/COORD-FEEDBACK.md'
    if note.is_file() and note.resolve()==note:
        print(note.read_text()[:2500],file=sys.stderr,flush=True)
    if action=='capacity':
        if version is not None:
            parser.error('capacity takes no version or names')
        from workspace.docker_admission import capacity_status
        print(json.dumps(capacity_status(),sort_keys=True))
        return
    if action=='bases':
        from workspace.toolchains import settings,SOURCES
        print(json.dumps({k:settings(k) for k in SOURCES},indent=2))
        return
    need(version is not None,'supply the source version')
    pkg,dest=paths(line,version)
    if action=='hold-draft':
        return draft_status(line,pkg,dest,version)
    if action in ('brief','sync-tests'):
        from workspace import brief
        if action=='brief':
            summary=brief.report(pkg,info.get('pipeline'))
            need(summary,'expected a readable instruction.md in the current draft')
            print(json.dumps(summary,ensure_ascii=False))
            return
        for hint in brief.notices(pkg,info.get('pipeline')):
            print(hint,file=sys.stderr,flush=True)
    if action=='changes':
        from workspace import revision
        need(args.against,'changes requires --against')
        print(json.dumps(revision.compare(line,version,args.against),indent=2))
        return
    if action=='compare-env':
        print(json.dumps(compare_environment(line,info,version,args.against),indent=2))
        return
    if action=='init':
        from workspace.scaffold import init
        need(not dest.exists(),'a frozen version already exists')
        return init(pkg,line,info,version)
    from workspace import package
    if action in ('sync-tests','prepare'):
        from workspace.scaffold import sync_judge
        sync_judge(pkg,dest)
        if action=='sync-tests':
            from workspace.fixture_seal import seal_inputs
            changed=seal_inputs(pkg,dest)
            print(json.dumps(dict(version=version,launcher_updated=changed,sealed=False)))
            return
        from workspace import dataset,provenance
        dataset.check(pkg,line)
        provenance.check(pkg,line,info)
        from workspace import incident
        incident.check(pkg)
        from workspace.docker_admission import CapacityHold
        try:
            package.prepare(pkg,dest,info,line.name)
        except CapacityHold as exc:
            if os.path.lexists(dest):
                raise
            signal_hold(version,action,exc)
    binding=package.verify(pkg,dest,info,line.name)
    if action=='hold-trial':
        return wait_trial(line,version,binding,action)
    if action=='check-initial':
        from workspace import trial
        print(json.dumps(trial.check_initial(line,version,binding),indent=2))
        return
    if action=='prepare':
        out=line/'work/out/VERSION'
        need(out.resolve()==out,'linked VERSION')
        out.parent.mkdir(parents=True,exist_ok=True)
        out.write_text(version+'\n')
    if action=='compare-examples':
        from workspace import examples
        if args.against is not None:
            result=examples.compare_revisions(line,version,args.against,*args.samples,private_modes=args.private_modes)
            need(result['after']['archive']==binding['archive_sha256'],'different current version')
        else:
            result=examples.compare(line,version,dest/'payload/task.tar',binding,*args.samples,private_modes=args.private_modes)
        print(json.dumps(examples.show_contrast(result,args.expect,sys.stderr),indent=2))
        return
    if action=='check-workspace':
        from workspace import examples
        result=examples.check(line,version,dest/'payload/task.tar',binding,args.workspace,
                              private_modes=args.private_modes,prior_oracle=args.prior_oracle)
        print(json.dumps(examples.show_contrast(result,args.expect,sys.stderr),indent=2))
        return
    if action in ('inspect','prepare','probe','self-check'):
        from workspace import revision
        delta=revision.hint(line,version,binding)
        if delta:print(delta,file=sys.stderr,flush=True)
    if action in ('inspect','prepare'):
        from workspace.review_hints import hints
        for hint in hints(pkg):print(hint,file=sys.stderr,flush=True)
    if action in ('probe','self-check'):
        from workspace import diagnostics
        directory=diagnostics.destination(line,version,binding['archive_sha256'])
        if action=='self-check':
            need(not (directory/'report.json').exists(),'Harbor controls already recorded, inspect '+str(directory))
            private=diagnostics.private_destination(directory,binding,check_storage=args.check_storage)
            result=diagnostics.self_check(dest/'payload/task.tar',private,binding,check_storage=args.check_storage)
        else:
            result=diagnostics.controls(dest/'payload/task.tar',directory,binding)
        print(json.dumps(result,indent=2))
        return
    if action=='run':
        from workspace import trial,docker_admission as guard
        try:
            official_run(line,version,binding)
        except guard.TrialCapacityHold:
            wait_trial(line,version,binding,action)
            raise
    print(json.dumps(binding,indent=2),flush=True)
    if action in ('run','resume-controls','check-final','check-review'):
        from workspace import trial
        if action=='resume-controls':
            official_run(line,version,binding,resume_controls=True)
        result=trial.audit(line,version,binding)
        if action=='check-review':
            result=trial.check_draft(line,version,result)
        else:
            print(review_note(result),file=sys.stderr,flush=True)
        print(json.dumps(result,indent=2))


if __name__=='__main__':
    try:
        main()
    except Exception as exc:
        print(type(exc).__name__+':',exc,file=sys.stderr)
        sys.exit(1)
