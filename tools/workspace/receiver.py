"""Direct Docker exercise of an exported package, with no station agent or model."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import datetime
import hashlib
import tarfile
import json
import math
import time
import os
import re
import subprocess as sp
import sys
import tempfile
import tomllib

from . import consumer,runner,lanes,package
from .package import need,sha,read,save


def _archive_tree(fp):
    """Match harbor_once.tree_hash without extracting any container paths on the host."""
    fp.seek(0)
    entries={}
    with tarfile.open(fileobj=fp,mode='r:') as archive:
        for member in archive:
            path=Path(member.name)
            need(path.parts[:1]==('workspace',) and str(path)==member.name
                 and not member.linkname and not member.issparse()
                 and '..' not in path.parts,'invalid workspace archive member')
            rel=path.relative_to('workspace')
            need(rel not in entries,'duplicate workspace path')
            if member.isdir():
                need(member.size==0,'nonempty directory record')
                entries[rel]=('dir',0)
            else:
                need(member.type in (tarfile.REGTYPE,tarfile.AREGTYPE) and member.size>=0,
                     'unsupported workspace artifact')
                with archive.extractfile(member) as f:
                    digest=hashlib.file_digest(f,'sha256').hexdigest()
                    need(f.tell()==member.size,'short workspace member')
                entries[rel]=(digest,member.mode & 0o111)
        fp.seek(archive.offset)
        need(fp.read(1024)==b'\0'*1024 and all(not any(b) for b in iter(lambda:fp.read(65536),b'')),
             'invalid workspace archive trailer')
    need(entries.get(Path('.'))==('dir',0),'missing workspace directory')
    h=hashlib.sha256()
    for path in sorted(entries):
        need(entries.get(path.parent)==('dir',0),'incomplete workspace layout')
        h.update(runner.native.line([str(path),*entries[path]]))
    return h.hexdigest()


def docker(argv,*,log,timeout=900,capture=False,stdin=None,transfer=None,workspace_snapshot=None):
    cmd=['docker',*argv]
    started=time.monotonic()
    label=argv[0]
    if label=='exec' and argv[-1] in ('/tests/test.sh','/solution/solve.sh'):
        label=argv[-1]
    if transfer is not None:
        need(label=='exec' and re.fullmatch(r'private-(put|hash)-(workspace|tests)|sealed-(put|hash)-(solution|tests)|restore-put-workspace|restore-layer-clear',transfer),
             'invalid private transport or sealed input')
        label=transfer
    if workspace_snapshot is not None:
        need(len(argv)==3 and label=='cp' and re.fullmatch('[a-f0-9]{64}:/workspace',argv[1])
             and argv[2]=='-' and not capture and stdin is None and transfer is None,
             'invalid workspace snapshot command')
    rc=None
    try:
        with log.open('ab') as f:
            if workspace_snapshot is not None:
                rc=sp.run(cmd,stdin=sp.DEVNULL,stderr=f,stdout=workspace_snapshot,timeout=timeout).returncode
                need(rc==0,'docker cp rc '+str(rc))
                return b''
            item=sp.run(cmd,stdin=sp.DEVNULL if stdin is None else stdin,stderr=f,stdout=sp.PIPE if capture else f,timeout=timeout)
            rc=item.returncode
            if capture:f.write(item.stdout)
            need(rc==0,'docker '+label+' rc '+str(rc))
            return item.stdout if capture else b''
    finally:
        with log.with_suffix('.steps.jsonl').open('a') as out:
            out.write(json.dumps(dict(step=label,exit_code=rc,elapsed=round(time.monotonic()-started,3)))+'\n')


_TRANSFER_LIMIT = 1800
# Client-side cleanup only. Container process grace remains two seconds.
_STOP_LIMIT = 1200


def _launch(proof, run, args, image):
    """Keep local evidence when create succeeds but the detached CLI loses its response."""
    label = 'io.loom.receiver='+os.urandom(16).hex()
    request = proof/'docker.request.json'
    with request.open('x') as out:
        json.dump(dict(label=label, image=image),out)
    command = [*args,'--label',label,image,'sleep','infinity']
    try:
        return docker(command,log=run,capture=True,timeout=_TRANSFER_LIMIT)
    except sp.TimeoutExpired:
        # Never submit the request a second time or infer a container from a partial response.
        try:
            print('容器启动超时，尚未判分。请按本轮标签核实现有容器，勿重复启动。',label,
                  file=sys.stderr,flush=True)
        except (ValueError,OSError):
            pass
        raise


def storage_fixture(proof):
    """Use only the image's initial workspace and an inert, host-created empty file."""
    marker=proof/'empty-mount'
    need(proof.resolve()==proof and ',' not in str(proof) and '"' not in str(proof)
         and all(ord(c)>=32 for c in str(proof)),'unsafe diagnostic path')
    with marker.open('xb'):pass
    marker.chmod(0o444)
    need(marker.resolve()==marker and marker.stat().st_nlink==1 and marker.stat().st_size==0,
         'invalid mount fixture')
    # Copy-up is intentional here: both private control arms start from the image.
    # A real replay still restores the captured tree onto an empty no-copy volume.
    return ['--mount','type=volume,dst=/workspace',
            '--mount','type=bind,src='+str(marker)+',dst=/tmp/p19-readonly-fixture,readonly']


STORAGE_CHECK="""set -eu
mountpoint -q /workspace
mountpoint -q /tmp/p19-readonly-fixture
test -f /tmp/p19-readonly-fixture && test ! -s /tmp/p19-readonly-fixture || exit 1
test "$(stat -c %d /workspace)" != "$(stat -c %d /tmp)"
awk '$5=="/tmp/p19-readonly-fixture" && $6 ~ /(^|,)ro(,|$)/ {n++} END {exit n!=1}' /proc/self/mountinfo
"""


def _timed_judge(execute, arm, seconds):
    """Report one entire invocation to the operator. Never alter verdicts or the timeout."""
    started = time.monotonic()
    try:
        execute(['/tests/test.sh'], timeout=int(seconds)+30)
    finally:
        elapsed = time.monotonic()-started
        extra = ''
        if elapsed >= 0.75 * seconds:
            extra = (' 余量偏小。请在签署前核对整套冷构建，优先精简重复编译，'
                     '保留核心对照和隔离。此提示不改变判分。')
        try:
            print(f'{arm} 整套判分入口实耗 {elapsed:.1f}s，题包时限 {seconds:g}s，'
                  f'剩余 {max(0.0, seconds-elapsed):.1f}s。{extra}',file=sys.stderr,flush=True)
        except (OSError,ValueError):
            # A closed diagnostics pipe must not hide a launch failure.
            pass


def check_in_container(pkg,iid,arm,proof,answer=None,*,check_storage=False,private_example=False):
    need(type(check_storage) is bool and (not check_storage or arm in ("oracle","nop") and answer is None),
         "storage mount check is limited to private controls")
    need(arm in ('oracle','nop','submission') and re.fullmatch(r'sha256:[a-f0-9]{64}',iid),
         'unexpected check or image')
    need(proof.resolve()==proof and not proof.is_relative_to(pkg),'private evidence path required')
    need(type(private_example) is bool,'invalid private flag')
    stream_logs=False
    if private_example:
        from . import private_transfer,private_logs,private_scratch
        need(arm=='submission' and not check_storage and proof.name=='check' and
             answer and answer['dir']==proof.parent/'source','not an isolated private example')
        diagnostic=read(proof.parent/'diagnostic.json')
        need(diagnostic.get('kind')=='private-example' and diagnostic.get('signable') is False
             and diagnostic.get('workspace')==answer['hash'] and diagnostic.get('image')==iid,
             'unbound private example')
        stream_logs=private_logs.enabled()
    from . import receiver_inputs,receiver_restore,receiver_output
    fast=not (private_example or check_storage) and receiver_inputs.enabled(proof,arm)
    streamed=False
    use_stream=fast and receiver_restore.enabled(proof,arm)
    readback=use_stream and receiver_output.enabled(proof,arm)
    inputs={}
    cfg=tomllib.loads((pkg/'task.toml').read_text())
    layer=False
    if readback:
        from . import receiver_layer
        layer=receiver_layer.select(proof,arm,answer,cfg.get('task',{}).get('name'))
    proof.mkdir(mode=0o700)
    from . import observer
    observe=cfg.get('loom',{}).get('category')==observer.CATEGORY
    if arm=='submission' and cfg.get('loom',{}).get('category')=='10-env-build':
        package.check_source_outputs(pkg,answer['dir'])
    if observe and arm=='submission':
        observer.check_submission(answer['dir'],sha(pkg/'environment/workspace/executable'))
    run=proof/'docker.log'
    params=cfg['environment']
    lim=params['memory_mb']
    cpus=params['cpus']
    need(type(cpus) in (float,int) and math.isfinite(cpus) and cpus>0 and
         type(lim) is int and lim>0,'invalid resource declaration')
    for role in ('agent','verifier'):
        seconds=cfg[role]['timeout_sec']
        need(type(seconds) in (int,float) and math.isfinite(seconds) and seconds>0,'bad timeout')
    restore=arm=='submission'
    mount=['--mount','type=volume,dst=/workspace,volume-nocopy'] if restore and not layer else []
    scratch=private_example and private_scratch.eligible(answer['dir'],lim)
    if scratch:mount=private_scratch.MOUNT
    if check_storage:mount=storage_fixture(proof)
    token=_launch(proof,run,['run','--rm','--detach','--network=none','--dns=127.0.0.1','--pull=never',*mount,'--cpus='+str(cpus),
        '--memory='+str(lim)+'m','--pids-limit=1024','--security-opt=no-new-privileges'],iid)
    cid=token.decode().strip()
    need(re.fullmatch('[a-f0-9]{64}',cid),'no new container')
    def execute(argv,who='0:0',timeout=900):
        return docker(['exec','--user',who,'--workdir','/workspace',cid,*argv],log=run,timeout=timeout)
    def copy(src,dest):
        return docker(['cp',str(src),str(dest)],log=run,timeout=_TRANSFER_LIMIT)
    def install(scope):
        if fast:
            inputs[scope]=receiver_inputs.upload(docker,cid,pkg,scope,run,_TRANSFER_LIMIT)
        else:
            copy(pkg/scope,cid+':/'+scope)
    def compare_tree(key):
        if private_example:
            return private_transfer.compare(docker,cid,'workspace',answer['hash'],run,_TRANSFER_LIMIT)
        if streamed and readback:
            return receiver_output.readback(cid,answer,proof,key,run,_TRANSFER_LIMIT)
        # A verifier may lock the submission to 0555. Host-side docker cp extraction
        # can then fail before copying the first child. Keep the tree untouched.
        with package.readback_directory() as tmp, tempfile.TemporaryFile(dir=tmp) as snapshot:
            docker(['cp',cid+':/workspace','-'],log=run,timeout=_TRANSFER_LIMIT,workspace_snapshot=snapshot)
            actual=_archive_tree(snapshot)
            need(actual==answer['hash'],'submitted tree changed at '+key)
            return actual
    checked={}
    try:
        if check_storage:execute(['sh','-ec',STORAGE_CHECK])
        if layer:
            claim=receiver_layer.clear(docker,proof,cid,iid,answer['hash'],_TRANSFER_LIMIT)
        elif restore:
            if scratch:execute(['bash','-ec',private_scratch.CHECK])
            execute(['bash','-ec','mountpoint -q /workspace; test ! -e /tests; test ! -e /solution; entries=$(LC_ALL=C ls -Aq /workspace); test -z "$entries"'])
        else:
            clean=observer.OBSERVING if observe else 'status=$(git status --porcelain --ignored); test -z "$status"'
            execute(['bash','-ec','test $(id -u) = 2000; test -w .; test ! -e /tests; test ! -e /solution; '+clean],'2000:2000')
        if arm=='oracle':
            install('solution')
            execute(['sh','-ec','test -x /solution && test -r /solution/solve.sh && test -x /solution/solve.sh'],
                    '2000:2000')
            execute(['/solution/solve.sh'],'2000:2000',int(cfg['agent']['timeout_sec'])+10)
        elif arm=='submission':
            need(answer and answer['dir'].is_dir(),'missing workspace')
            if private_example:
                private_transfer.upload(docker,cid,answer['dir'],'workspace',run,_TRANSFER_LIMIT)
            else:
                if layer:
                    streamed=receiver_restore.upload(docker,cid,answer,proof,run,_TRANSFER_LIMIT,layer=True)
                    need(streamed is True,'layer restore must complete a checked import')
                elif use_stream:
                    streamed=receiver_restore.upload(docker,cid,answer,proof,run,_TRANSFER_LIMIT)
                if not streamed:
                    copy(str(answer['dir'])+'/.',cid+':/workspace')
            execute(['bash','-ec','chown -R 2000:2000 /workspace; chmod u+rwx /workspace'])
            execute(['bash','-ec','test "$(id -u)" = 2000; test -w /workspace; test ! -e /tests; test ! -e /solution'],'2000:2000')
            checked['before']=compare_tree('before')
        else:need(arm=='nop','invalid arm')
        # Never grade pre-existing logs. A failed launcher cannot be rescued by a stale reward.
        execute(['bash','-ec','test ! -L /logs; test ! -L /logs/verifier; '
                 'for f in /logs/verifier/{reward.txt,reward.json,ctrf.json,verifier.log,invalid.json}; '
                 'do test ! -e "$f" && test ! -L "$f" || exit 70; done'])
        if private_example:
            tests=runner.native.tree_hash(pkg/'tests')
            private_transfer.upload(docker,cid,pkg/'tests','tests',run,_TRANSFER_LIMIT)
            private_transfer.compare(docker,cid,'tests',tests,run,_TRANSFER_LIMIT)
        else:
            install('tests')
        try:
            _timed_judge(execute,arm,cfg['verifier']['timeout_sec'])
        except BaseException:
            # Failed launches still use the complete diagnostic copy, never the fast path.
            copy(cid+':/logs/verifier',proof/'verifier')
            raise
        got_logs=stream_logs and private_logs.collect(cid,proof,_TRANSFER_LIMIT)
        if not got_logs:copy(cid+':/logs/verifier',proof/'verifier')
        if arm=='submission':checked['after']=compare_tree('after')
        v=proof/'verifier'
        kind=lanes.by_name(cfg.get('task',{}).get('name'))
        score=read_score(v,kind)
        grades=runner.checked_cases(proof,score,kind)
        rec=dict(arm=arm,reward=score,workspace=checked,container=cid,image=iid,empty_anonymous_volume=restore and not (scratch or layer),
                 launcher_exit=0,verifier_log=sha(v/'verifier.log'),**grades)
        if layer:rec['workspace_layer']=claim
        if fast:rec['sealed_inputs']=inputs
        if streamed:rec['workspace_import']=answer['hash']
        if streamed and readback:rec['workspace_readback']=receiver_output.VERSION
        if private_example:rec.update(private_transfer='exec-v1',signable=False)
        if scratch:rec['private_storage']=private_scratch.VERSION
        if got_logs:rec['private_logs']=private_logs.VERSION
        if check_storage:rec.update(storage_fixture=True,signable=False)
        save(proof/'observed.json',rec)
        return rec
    finally:
        docker(['stop','-t','2',cid],log=run,timeout=_STOP_LIMIT)


def read_score(folder,kind='binary'):
    reward=folder/'reward.txt'
    log=folder/'verifier.log'
    need(folder.resolve()==folder and not os.path.lexists(folder/'invalid.json') and
         0<reward.stat().st_size<128 and log.stat().st_size>0,'missing or invalid verifier output')
    sha(reward)
    sha(log)
    score=float(reward.read_text())
    need((kind=='binary' and score in (0,1)) or (kind=='ratio' and 0<=score<=1),'invalid reward for category')
    return score


def check_results(observations,expected,build):
    """Use public evidence alone. The real solver can legitimately receive zero."""
    need(set(observations)=={'submission','oracle','nop'},'need all three measurements')
    seen=set()
    for arm,result in observations.items():
        need(result['image']==build['image'] and result['arm']==arm and
             type(result['launcher_exit']) is int and result['launcher_exit']==0,
             'wrong image, procedure or exit status')
        cid=result['container']
        need(re.fullmatch(r'[0-9a-f]{64}',cid) and cid not in seen,'new container per check required')
        seen.add(cid)
        tests=result['test_results']
        cases=[t['name'] for t in tests]
        need(cases and cases==[t['name'] for t in expected['test_results']] and
             len(cases)==len(set(cases)) and all(t['status'] in ('passed','failed') for t in tests),
             'case population changed for '+arm)
        passed=sum(t['status']=='passed' for t in tests)
        need(all(type(result[k]) is int for k in ('tests','passed','failed')) and
             result['tests']==len(tests) and result['passed']==passed and
             result['failed']==len(tests)-passed and type(result['reward']) in (int,float) and
             result['reward']==lanes.expected(lanes.by_name(expected.get('task_name')),passed,len(tests)),'case total or reward changed')
        if arm=='submission':
            digest=expected['workspace_sha256']
            need(result['workspace']==dict(before=digest,after=digest) and
                 all(expected[key]==result[key] for key in ('reward','tests','passed','failed','test_results')),
                 'submission contents or scores differ')
        else:
            need(result['reward']==int(arm=='oracle'),'reference must pass and no-op must fail')


def replay_controls(pkg, image, proof, answer, report):
    """Run each offline check once in a fresh container with its own evidence tree."""
    arms = ('submission', 'oracle', 'nop')
    limit = os.environ.get('LOOM_P19_REPLAY_WORKERS', '1')
    need(limit in ('1', '2', '3'), 'LOOM_P19_REPLAY_WORKERS must be 1, 2 or 3')

    def check(arm):
        return check_in_container(pkg, image, arm, proof / arm, dict(answer))

    def collect(results):
        observations = {}
        for arm, observed in zip(arms, results, strict=True):
            report(arm, observed)
            observations[arm] = observed
        return observations

    if limit == '1':
        return collect(map(check, arms))
    # No model calls or shared writable mounts. Always join all in-flight checks
    # (including container cleanup) before returning a result or raising an error.
    with ThreadPoolExecutor(max_workers=int(limit)) as pool:
        return collect(pool.map(check, arms))


def verify_delivery(archive,proof,build_image,*,offline,roundtrip):
    """Run on a receiver using only the public quartet. No permit, station paths or CLI calls."""
    archive=Path(archive).absolute()
    folder=archive.parent
    proof=Path(proof).absolute()
    need(archive.name=='task.tar' and proof.resolve()==proof and not proof.is_relative_to(folder)
         and not os.path.lexists(proof),'use an unused evidence directory outside the delivery')
    source=consumer.audit(folder)
    need(source['task']=='terminal-bench/'+folder.name,'parent directory must be the delivered task id')
    record_dir=folder/'rollout/run-001'
    expected=read(record_dir/'verify.json')
    submission=record_dir/'submission.tar.gz'
    proof.mkdir(mode=0o700,parents=True)
    build=build_image(archive,proof/'build',offline,roundtrip=roundtrip)
    need(build['task']==source['task'] and build['archive_sha256']==source['archive']
         and build['started'] is True and build['loaded'] is True and build['no_cache'] is True
         and (not roundtrip or build['roundtrip']['image']==build['image']),'receiver build changed')
    pkg=proof/'build/unpacked/pkg'
    info,tree=runner.unpack_workspace(submission,proof/'answer',runner.PERMITTED,
                                             source['task'],source['archive'])
    need(tree=={'/workspace':expected['workspace_sha256']} and
         info['task_checksum']==expected['task_checksum'] and info['trial']==source['trial'],
         'submission differs from recorded trial')
    answer={'dir':proof/'answer/files/0','hash':tree['/workspace']}
    def report(arm,result):
        print(folder.name,arm,result['passed'],'/',result['tests'],file=sys.stderr,flush=True)
    observations=replay_controls(pkg,build['image'],proof,answer,report)
    check_results(observations,expected,build)
    need(source==consumer.audit(folder),'delivery changed during verification')
    summary={a:dict(passed=o['passed'],tests=o['tests'],reward=o['reward'],
                    evidence=sha(proof/a/'observed.json')) for a,o in observations.items()}
    record=dict(task=folder.name,technical=False,archive=source['archive'],files=source['files'],
                submission=sha(submission),built=sha(proof/'build/receiver.json'),arms=summary,
                at=datetime.datetime.now().astimezone().isoformat(timespec='seconds'))
    save(proof/'match.json',record)
    return record
