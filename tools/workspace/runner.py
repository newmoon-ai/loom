"""Station-only execution for a source-only archive. Keep every attempt and never retry a solver."""
from pathlib import Path
import json
import os
import re
import shutil
import subprocess as sp
import tempfile
import tomllib

import harbor_once as native
from . import harbor,package,lanes
from .package import need,sha
from harbor_once import read,save,tree_hash,identity

MODEL='deepseek-v4.1-flash'
# Discovery reports this exact served revision in response messages only.
DISCOVERY_REVISION='deepseek-v4.1-flash-1214-official'
EFFORT='max'
PERMITTED={'/workspace','/logs/artifacts'}
PLUGIN='''from pathlib import Path
import os,json
from harbor.agents.base import BaseAgent
from harbor.agents.installed.claude_code import ClaudeCode


class RecordedClaude(ClaudeCode):
    async def install(self, environment):
        # The installed CLI is a read-only mount. No network installation or fallback.
        await self.exec_as_agent(environment,command=(
            'set -eu; test "$(id -u)" = 2000; test "$PWD" = /workspace; '
            'test -w .; test -w "$HOME"; test ! -e /tests; test ! -e /solution; '
            'test ! -e /var/run/docker.sock; test ! -e /run/docker.sock; test ! -e /rollout; '
            'set -- /sys/class/net/*/ifindex; test "$#" = 1; test "$1" = /sys/class/net/lo/ifindex; '
            'set -- $(grep ^nameserver /etc/resolv.conf); test "$#" = 2; test "$2" = 127.0.0.1; '
            'test -z "$(git remote)"; test "$(git rev-list --all --count)" = 1; '
            'test -x /usr/local/bin/claude; test -S /tmp/loom-dashscope.sock; '
            'test -w /tmp/loom-dashscope.sock; claude --version'
        ))

    def render_instruction(self, instruction):
        actual=super().render_instruction(instruction)
        with Path(os.environ["FORGE_CLI_INPUT"]).open("xb") as f:
            f.write(actual.encode("utf-8"))
        return actual


class Submission(BaseAgent):
    @staticmethod
    def name():
        return 'submission'

    def version(self):
        return '1'

    async def setup(self,environment):
        pass

    async def run(self,instruction,environment,context):
        src=Path(os.environ['FORGE_SUBMISSION'])
        entries=json.loads((src/'manifest.json').read_text())['entries']
        if len(entries)!=1 or entries[0]['source']!='/workspace':
            raise RuntimeError('one workspace artifact required')
        item=src/entries[0]['path']
        if not item.is_dir():
            raise RuntimeError('artifact is not a directory')
        result=await environment.exec(command=(
            'test -d /workspace && mountpoint -q /workspace && '
            'entries=$(LC_ALL=C ls -Aq /workspace) && test -z "$entries"'
        ),user='root')
        if result.return_code:
            raise RuntimeError('submission restore requires a fresh empty workspace volume')
        await environment.upload_dir(source_dir=item,target_dir='/workspace')
        result=await environment.exec(command='chown -R 2000:2000 /workspace && chmod u+rwx /workspace',user='root')
        if result.return_code:
            raise RuntimeError('cannot restore workspace ownership')
        result=await environment.exec(command='test "$(id -u)" = 2000 && test -w /workspace',user='2000:2000')
        if result.return_code:
            raise RuntimeError('replay user cannot access workspace')
'''


def unpack_workspace(path,dest,allowed,name,archive_sha):
    return native.unpack_submission(path,dest,allowed,name,archive_sha,directory_modes=True)


def checked_cases(trial,score,kind='binary'):
    directory=trial/'verifier'
    ctrf=directory/'ctrf.json'
    data=read(ctrf)['results']
    tests=data['tests']
    need(type(tests)==list and tests,'empty measurements')
    seen={}
    for t in tests:
        key=t['name']
        need(isinstance(key,str) and key.strip() and key not in seen and t['status'] in {'passed','failed'},
             'invalid, skipped or duplicate test: '+str(key)[:180])
        seen[key]=t['status']
    passed=sum(s=='passed' for s in seen.values())
    summary=data['summary']
    for k,value in dict(tests=len(tests),passed=passed,failed=len(tests)-passed,skipped=0,pending=0,other=0).items():
        actual=summary.get(k,None if k in ('tests','passed','failed') else 0)
        need(type(actual)==int and actual==value,'CTRF summary mismatch for '+k)
    need(type(score) in (float,int) and score==lanes.expected(kind,passed,len(tests)),'score disagrees with measurements')
    need(not (directory/'invalid.json').exists(),'invalid measurement')
    if (directory/'reward.json').exists():
        reward=read(directory/'reward.json')
        need(reward=={'reward':score} and type(reward['reward']) in (int,float),'conflicting rewards')
    return dict(test_results=[{'name':k,'status':v} for k,v in sorted(seen.items())],
                passed=passed,failed=len(tests)-passed,tests=len(tests),ctrf_sha256=sha(ctrf))


def measurement(home,binding,agent,version):
    trial,meta=native.checked_trial(home/'job',binding['task_name'],agent,binding['archive_sha256'],version)
    result=read(trial/'result.json')
    need(not (trial/'exception.txt').exists(),'Harbor exception')
    need(result.get('agent_info',{}).get('name')==agent,'wrong agent')
    meta.update(checked_cases(trial,meta['reward'],lanes.by_name(binding['task_name'])))
    meta['job_sha256']=sha(home/'job/result.json')
    meta['artifact_manifest_sha256']=sha(trial/'artifacts/manifest.json')
    manifest=native.collected(trial,PERMITTED)
    need(set(manifest)=={'/workspace'} and manifest['/workspace'][0].is_dir(),'only /workspace can be replayed')
    if binding['task_name'].split('/')[-1].startswith('p19-10-'):
        package.check_source_outputs(home/'task/pkg',manifest['/workspace'][0],read(trial/'artifacts/manifest.json'))
    meta['workspace_sha256']=manifest['/workspace'][1]
    return trial,meta


def execute(archive,home,binding,version,submission=None):
    need(sha(archive)==binding['archive_sha256'],'archive drift before trial')
    home.mkdir(mode=0o700,parents=True)
    pkg=package.unpack(archive,home/'task')
    cfg=tomllib.loads((pkg/'task.toml').read_text())
    need(cfg['task']['name']==binding['task_name'],'wrong trial input')
    env=harbor.host_env(solve=submission is None)
    env.update(PYTHONPATH=str(home),PYTHONDONTWRITEBYTECODE='1')
    plugin='forge_task_agent:'+('Submission' if submission else 'RecordedClaude')
    cmd=['harbor','run','-p',str(pkg),'-a',plugin,'--force-build','--jobs-dir',str(home),
         '--job-name','job','-n','1','-k','1','--max-retries','0']
    script=PLUGIN
    layer=False
    if submission is None:
        cmd+=harbor.args(home)
    from contextlib import nullcontext
    from .solver_socket import bridge,POLICY
    with (nullcontext(env) if submission else bridge(env)) as env:
        if submission:
            man,expected=unpack_workspace(submission,home/'submitted',PERMITTED,
                                                 binding['task_name'],binding['archive_sha256'])
            need(set(expected)=={'/workspace'},'unexpected artifact')
            if binding['task_name'].split('/')[-1].startswith('p19-10-'):
                package.check_source_outputs(pkg,home/'submitted/files/0')
            from . import observer
            if observer.enabled(pkg):
                observer.check_submission(home/'submitted/files/0',sha(pkg/'environment/workspace/executable'))
            opts=harbor.args(home,fresh_workspace=True,submission=submission)
            layer='--no-delete' in opts
            if layer:
                from . import layer_replay
                need(version=='0.23.0','unexpected replay runtime')
                script=layer_replay.plugin()
            cmd+=opts
            env['FORGE_SUBMISSION']=str(home/'submitted')
        else:
            env.update(FORGE_CLI_INPUT=str(home/'stdin.txt'),ANTHROPIC_MODEL=MODEL)
            mounts=native.cli_mounts(home,env)
            from .isolation import restricted_launcher
            seconds=cfg['agent']['timeout_sec']
            restricted_launcher(home,mounts,seconds=seconds)
            save(home/'runtime.json',dict(cli_sha256=native.sha(Path(mounts[1]['source'])),agent_limit_sec=seconds,
                 cli_projection=native.MAP_PROJECTION,solver_transport=POLICY,launcher_sha256=sha(home/'launch'),effort=EFFORT,model=MODEL))
            cmd+=['-m',MODEL,'--mounts',json.dumps(mounts)]
        with (home/'forge_task_agent.py').open('x') as out:
            out.write(script)
        if submission is None:
            with (home/'harbor.log').open('xb') as f:
                sp.run(cmd,check=True,env=env,cwd=home,stdout=f,stderr=sp.STDOUT)
        else:
            from . import replay_preflight
            replay_preflight.run(cmd,env,home,submission,archive,binding)
    trial,meta=measurement(home,binding,'submission' if submission else native.AGENT,version)
    if submission:
        need(man['task_checksum']==meta['task_checksum'] and expected['/workspace']==meta['workspace_sha256'],
             'replay changed answer, file modes or checksum')
        if layer:
            from .isolation import review
            review(home,'eval')
            need(sha(submission)==read(home.parent/'solve.json')['submission_sha256'],
                 'answer changed during layer replay')
        meta.update(submission_sha256=sha(submission),source_trial=man['trial'])
    need(sha(archive)==binding['archive_sha256'],'archive drift after trial')
    return trial,meta


def _disconnect_notice(event, message):
    """Only this zero-token local CLI notice is not an actual assistant response."""
    warning='API Error: Connection lost mid-response. The response above may be incomplete.'
    usage=message.get('usage')
    fields=('input_tokens','output_tokens','cache_creation_input_tokens','cache_read_input_tokens')
    return (event.get('is_api_error_message') is True and event.get('error')=='server_error' and
            event.get('api_error')=='connection_failed' and event.get('api_error_params')=={'stream_cut_line':warning} and
            message.get('content')==[{'type':'text','text':warning}] and type(usage) is dict and
            all(type(usage.get(k)) is int and usage[k]==0 for k in fields))


def _solver_identity(session, meta):
    """The author and the reviewer can change models. A scored solution cannot."""
    need(meta.get('model')==MODEL and meta.get('effort')==EFFORT,'wrong solver metadata')
    need(type(meta.get('tool_calls')) is int and meta['tool_calls']>0,'no completed tool calls')
    response_model=None

    def response(name):
        nonlocal response_model
        need(name in (MODEL,DISCOVERY_REVISION),'wrong solver response model')
        need(response_model in (None,name),'mixed solver response models')
        response_model=name

    inputs=starts=replies=finishes=0
    with session.open('rb') as rows:
        for row in rows:
            event=native.loads(row)
            kind=event.get('type')
            if 'model' in event:
                need(event['model']==MODEL,'wrong solver in session')
            if kind=='stdin':
                need(event.get('model')==MODEL,'missing solver input identity')
                inputs+=1
            if kind=='system' and event.get('subtype')=='init':
                need(event.get('model')==MODEL,'wrong solver at init')
                starts+=1
            if kind=='assistant':
                msg=event.get('message')
                need(type(msg) is dict,'missing assistant record')
                if msg.get('model')=='<synthetic>' and _disconnect_notice(event,msg):
                    continue
                response(msg.get('model'))
                replies+=1
            if kind=='stream_event':
                detail=event.get('event')
                need(type(detail) is dict,'invalid solver event')
                if detail.get('type')=='message_start':
                    part=detail.get('message')
                    need(type(part) is dict,'missing streaming model')
                    response(part.get('model'))
            if kind=='result':
                usage=event.get('modelUsage')
                need(type(usage) is dict and set(usage)=={MODEL},'missing or mixed solver usage')
                record=usage[MODEL]
                need(type(record) is dict and record.get('canonicalModel',MODEL)==MODEL,
                     'wrong canonical solver')
                need(type(record.get('outputTokens')) is int and record['outputTokens']>0,'empty solver usage')
                finishes+=1
    need(inputs==starts==finishes==1 and replies>0,'incomplete solver identity')
    return response_model


def check_input(pkg,folder,meta):
    """Match the actual CLI stdin and reported model to the task text read by Harbor."""
    import hashlib
    instruction=package.rendered_instruction(pkg)
    need(instruction and hashlib.sha256(instruction.encode('utf-8')).hexdigest()==meta['input_sha256'],
         'CLI stdin differs from the frozen instruction')
    session=folder/'session.jsonl'
    _solver_identity(session,meta)
    native.safe(session.read_bytes())


def _projection(home):
    # The signed runtime file predates this field on historical releases.
    path=home/'runtime.json'
    if not path.exists():
        return {}
    runtime=read(path)
    if 'cli_projection' not in runtime:
        return dict(redact_ipc=False)
    if runtime['cli_projection']==native.MAP_PROJECTION:
        return dict(redact_ipc=True,redact_mounts=True,redact_maps=True)
    if runtime['cli_projection']==native.MOUNT_PROJECTION:
        return dict(redact_ipc=True,redact_mounts=True,redact_maps=False)
    need(runtime['cli_projection']==native.IPC_PROJECTION,'unknown CLI projection')
    return dict(redact_ipc=True,redact_maps=False)


def observed(folder,trial,meta):
    """Bind the CLI and manifest to the exact raw result, including case outcomes."""
    check_input(trial.parents[1]/'task/pkg',folder,meta)
    # Keep raw trial directories read-only during independent reconstruction.
    with package.readback_directory() as tmp:
        tmp=Path(tmp)
        man,answer=unpack_workspace(folder/'submission.tar.gz',tmp/'submitted',PERMITTED,
                                            meta['task_name'],meta['archive_sha256'])
        need(man['trial']==meta['trial'] and man['task_checksum']==meta['task_checksum'] and
             answer=={'/workspace':meta['workspace_sha256']},'submission is not the measured answer')
        if meta['task_name'].split('/')[-1].startswith('p19-04-'):
            from . import observer
            observer.check_submission(tmp/'submitted/files/0',sha(trial.parents[1]/'task/pkg/environment/workspace/executable'))
        stats=native.export_stream(trial.parents[1]/'stdin.txt',trial/'agent/claude-code.txt',tmp/'trace',meta,**_projection(trial.parents[1]))
        need(sha(tmp/'trace')==sha(folder/'session.jsonl') and all(meta[k]==v for k,v in stats.items()),
             'stream is not the captured trial')
        for p in (tmp/'submitted/files/0').rglob('*'):
            if not p.is_file():continue
            need(p.name not in ('.env','.netrc','id_rsa','id_ed25519') and not package.private_material(p.read_bytes()),
                 'private file or credential in submission')


def validate_counts(data):
    """JSON booleans are distinct from numeric counters, including inside the regrade."""
    for name in ('tests','passed','failed'):
        need(type(data.get(name)) is int and data[name]>=0,'invalid counter '+name)
    rows=data['test_results']
    need(type(rows) is list and rows and len(rows)==data['tests'] and
         all(type(t) is dict and type(t.get('name')) is str and t['name'].strip() and
             t.get('status') in ('passed','failed') for t in rows) and
         len(rows)==len({t['name'] for t in rows}),'invalid case evidence')
    passed=sum(t['status']=='passed' for t in rows)
    need(data['passed']==passed and data['failed']==len(rows)-passed,'inconsistent results')
    score=data['reward']
    grade=data['verifier_result']['rewards']['reward']
    need(data.get('valid') is True and type(score) in (float,int) and type(grade) in (float,int) and
         grade==score==lanes.expected(lanes.by_name(data.get('task_name')),passed,len(rows)),'invalid verdict')


def compare(meta,replay):
    for name in ('tool_calls','output_records'):
        need(type(meta.get(name)) is int and meta[name]>0,'invalid session count '+name)
    validate_counts(meta)
    validate_counts(replay)
    need(meta['trial']!=replay['trial'] and replay['source_trial']==meta['trial'],'independent regrade required')
    for k in ('archive_sha256','task_name','task_checksum','workspace_sha256','submission_sha256',
              'reward','test_results','passed','failed','tests','harbor_version'):
        need(meta[k]==replay[k],'different regrade '+k)


def collect_answer(work,stage,trial,meta):
    raw=trial/'agent/claude-code.txt'
    meta.update(model=MODEL,effort=EFFORT,raw_cli_sha256=sha(raw),runtime_sha256=sha(work/'solve/runtime.json'))
    session=stage/'session.jsonl'
    meta.update(native.export_stream(work/'solve/stdin.txt',raw,session,meta,**_projection(work/'solve')))
    package.check_trace(session)
    submission=stage/'submission.tar.gz'
    native.pack_submission(trial,PERMITTED,meta,submission)
    meta.update(session_sha256=sha(session),submission_sha256=sha(submission))
    observed(stage,trial,meta)


def single(payload,work,binding,version):
    archive=payload/'task.tar'
    need(not (payload/'rollout').exists() and not work.exists(),'attempt already exists; preserve and inspect')
    work.mkdir(parents=True)
    stage=work/'captured'
    stage.mkdir()
    trial,meta=execute(archive,work/'solve',binding,version)
    collect_answer(work,stage,trial,meta)
    return regrade(payload,work,binding,version,meta)


def regrade(payload,work,binding,version,meta):
    """Continue exclusively from an already captured answer. No solver call here."""
    stage=work/'captured'
    archive=payload/'task.tar'
    need(sha(archive)==binding['archive_sha256'] and
         not (payload/'rollout').exists() and not (work/'eval').exists(),'existing evaluation or drift')
    need(sha(stage/'session.jsonl')==meta['session_sha256'] and
         sha(stage/'submission.tar.gz')==meta['submission_sha256'],'captured answer changed')
    save(work/'solve.json',meta)
    return finish_capture(payload,work,binding,version,meta)


def finish_capture(payload,work,binding,version,meta):
    """Regrade an immutable capture without launching a model or replacing its evidence."""
    stage=work/'captured'
    archive=payload/'task.tar'
    need(sha(archive)==binding['archive_sha256'] and not os.path.lexists(payload/'rollout')
         and not os.path.lexists(work/'eval') and read(work/'solve.json')==meta
         and sha(stage/'session.jsonl')==meta['session_sha256']
         and sha(stage/'submission.tar.gz')==meta['submission_sha256'],'existing replay or changed capture')
    _,replay=execute(archive,work/'eval',binding,version,submission=stage/'submission.tar.gz')
    compare(meta,replay)
    meta['eval']=replay
    save(stage/'verify.json',meta)
    native.validate(stage,binding['archive_sha256'],binding['task_name'])
    (payload/'rollout').mkdir()
    stage.rename(payload/'rollout/run-001')
    return meta


def verified_capture(work,folder,binding,version):
    """Reconstruct evidence from a complete, successful, original solver trial."""
    trial,meta=measurement(work/'solve',binding,native.AGENT,version)
    raw=trial/'agent/claude-code.txt'
    runtime=read(work/'solve/runtime.json')
    need(runtime['effort']==EFFORT and runtime['model']==MODEL and
         runtime['launcher_sha256']==sha(work/'solve/launch'),'wrong solver launch')
    meta.update(model=MODEL,effort=EFFORT,raw_cli_sha256=sha(raw),runtime_sha256=sha(work/'solve/runtime.json'))
    meta.update(native.audit_stream(folder/'session.jsonl',meta))
    meta.update(session_sha256=sha(folder/'session.jsonl'),submission_sha256=sha(folder/'submission.tar.gz'))
    observed(folder,trial,meta)
    return meta


def audit(payload,work,binding,version):
    need({p.name for p in payload.iterdir()}=={'task.tar','rollout'} and
         {p.name for p in (payload/'rollout').iterdir()}=={'run-001'},'exactly one trial required')
    archive=payload/'task.tar'
    need(sha(archive)==binding['archive_sha256'],'wrong frozen archive')
    folder=payload/'rollout/run-001'
    need(folder.resolve()==folder and all(p.resolve()==p and p.stat().st_nlink==1 for p in folder.iterdir()),
         'linked payload')
    result=native.validate_all(payload/'rollout',binding['archive_sha256'],binding['task_name'])['run-001']
    meta=verified_capture(work,folder,binding,version)
    need(package.digest(meta)==package.digest(read(work/'solve.json')),'private solution binding differs')
    _,replay=measurement(work/'eval',binding,'submission',version)
    replay.update(source_trial=meta['trial'],submission_sha256=meta['submission_sha256'])
    compare(meta,replay)
    need(package.digest(dict(meta,eval=replay))==package.digest(result),'verify.json does not match the two raw trials')
    return result
