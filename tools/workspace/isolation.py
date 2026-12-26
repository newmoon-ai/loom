"""Admission checks and non-networking measurements of P19 task isolation."""
from pathlib import Path
import json
import re
import shlex
import subprocess as sp
from .package import need,read,sha,save
from . import toolchains

SOLVER_TARGETS=('/usr/local/bin/claude','/usr/local/bin/loom-claude','/tmp/loom-dashscope.sock')
LOG_TARGETS=('/logs/agent','/logs/artifacts','/logs/verifier')
ANONYMOUS=[{'type':'volume','target':'/workspace','volume':{'nocopy':True}}]
PROBE="""set -eu
test "$(id -u)" = 2000
test "$PWD" = /workspace
test ! -e /tests; test ! -e /solution; test ! -e /var/run/docker.sock
test ! -e /run/docker.sock; test ! -e /rollout; test ! -e /task.tar
test ! -e /workspace/.git/objects/info/alternates
test -z "$(git remote)"; test "$(git rev-list --all --count)" = 1
test -z "$(git status --porcelain --ignored)"
set -- /sys/class/net/*/ifindex
test "$#" = 1; test "$1" = /sys/class/net/lo/ifindex
set -- $(grep ^nameserver /etc/resolv.conf); test "$#" = 2; test "$2" = 127.0.0.1
printf 'lo\\n'
"""


def inspect(cid):
    need(re.fullmatch('[a-f0-9]{64}',cid),'full container ID required')
    fields=['.Image','.HostConfig.NetworkMode','.NetworkSettings.Networks','.HostConfig.Privileged',
            '.HostConfig.CapAdd','.HostConfig.PidMode','.HostConfig.Devices','.Mounts']
    value=sp.check_output(['docker','inspect','--format','['+','.join('{{json '+x+'}}' for x in fields)+']',
                           cid],text=True,timeout=60)
    return json.loads(value)


def topology(record,*,solve=False,harbor=False,replay=False):
    image,net,networks,privileged,cap,pid,devices,mounts=record
    need(net=='none' and set(networks)=={'none'} and not privileged and not cap and not devices and
         pid in (None,''),'expected a non-privileged network-none container')
    by={m['Destination']:m for m in mounts}
    expected=set(LOG_TARGETS if harbor else ())
    if solve:expected.update(SOLVER_TARGETS)
    if replay:expected.add('/workspace')
    need(len(by)==len(mounts) and set(by)==expected,'unexpected mounted paths')
    for dst,m in by.items():
        if dst in SOLVER_TARGETS:
            need(m['RW'] is False and m['Type']=='bind','solver tool mounts must be read only')
        if dst=='/workspace':
            need(m['Type']=='volume' and m['RW'] is True,'fresh replay volume required')
    return dict(image=image,network=net,privileged=False,mounts=sorted(by))


def probe(image,target,*,observation=False):
    """Check the actual Docker configuration and only loopback, without making a network request."""
    need(re.fullmatch('sha256:[a-f0-9]{64}',image),'image ID required')
    user='2000:2000'
    cid=sp.check_output(['docker','run','--rm','--detach','--network=none','--dns=127.0.0.1','--pull=never',
        '--user='+user,'--cpus=1','--memory=1g','--pids-limit=128','--cap-drop=ALL',
        '--security-opt=no-new-privileges',image,'sleep','300'],text=True,timeout=120).strip()
    need(re.fullmatch('[a-f0-9]{64}',cid),'expected isolated container')
    try:
        details=topology(inspect(cid))
        need(details['image']==image,'wrong image at runtime')
        from . import observer
        script=PROBE.replace(observer.CLEAN,observer.OBSERVING) if observation else PROBE
        line=sp.check_output(['docker','exec','--user',user,cid,'sh','-ec',script],text=True,timeout=120)
        need(line=='lo\n','unexpected interfaces')
        data=dict(container=cid,interfaces=['lo'],user=user,**details)
        save(target,data)
        return data
    finally:
        sp.run(['docker','stop','-t','1',cid],check=True,capture_output=True,timeout=120)


def check_mounts(items,home):
    need([m['target'] for m in items]==list(SOLVER_TARGETS) and
         all(set(m)=={'type','target','source','read_only'} and m['type']=='bind'
             and m['read_only'] is True and Path(m['source']).is_absolute() for m in items) and
         items[0]['source']==str(home/'launch') and len({m['source'] for m in items})==3,
         'unexpected formal solver mounts')


def review(home,arm):
    """Verify the exact recorded launch configuration. Never claim these are live observations."""
    need(arm in ('oracle','nop','solve','eval'),'unexpected session')
    job=home/'job'
    configs=list(job.glob('*/config.json'))
    need(len(configs)==1,'need one actual trial configuration')
    env=read(job/'config.json')['environment']
    need(env==read(configs[0])['environment'],'trial parameters differ from job')
    expected={'type':'docker','force_build':True,'extra_docker_compose':[str(home/'offline.yaml')]}
    retain=env.get('delete') is False
    layer=arm=='eval' and retain
    if arm=='eval':
        from . import layer_replay
        marker=home/layer_replay.MARKER
        need(layer or not (marker.exists() or marker.is_symlink()),'unexpected layer replay receipt')
    if retain:
        from . import station_image
        need(layer or station_image.identity(home,arm) is not None,'unexpected image retention')
        expected['delete']=False
    if arm=='solve':
        check_mounts(env['mounts'],home)
        expected['mounts']=env['mounts']
        paths=[Path(m['source']) for m in env['mounts']]
        runtime=read(home/'runtime.json')
        check_session_limit(home,read(configs[0]),runtime)
        need(runtime['launcher_sha256']==sha(paths[0]) and
             paths[0].is_file() and paths[1].name not in ('docker','dockerd') and
             paths[2].name!='docker.sock','unexpected solver launcher')
    need(env==expected,'unexpected runtime configuration')
    settings=toolchains.settings(toolchains.selected(home/'task/pkg'))
    main={'network_mode':'none','build':{'args':toolchains.build_args(settings),'network':'none'}}
    if arm=='eval' and not layer:main['volumes']=ANONYMOUS
    # Existing signed records used network=none without an explicit resolver.
    # Preserve only that exact historical shape and the new loopback-only shape.
    allowed=({'services':{'main':main}},{'services':{'main':dict(main,dns=['127.0.0.1'])}})
    if retain:
        image=layer_replay.validate(home,settings) if layer else station_image.tag(home,arm,settings)
        allowed=({'services':{'main':dict(main,dns=['127.0.0.1'],image=image)}},)
    need(read(home/'offline.yaml') in allowed,'offline overlay changed')
    return dict(job=sha(job/'config.json'),trial=sha(configs[0]),override=sha(home/'offline.yaml'),
                network='none',mounts=[m['target'] for m in env.get('mounts',[])],isolated_replay=arm=='eval')




# This is a fixed tool-level notice. Never modify the task, CLI stdin or raw trace.
PRIVACY_NOTICE = ('This offline session may be shared. Keep diagnostics specific to the task. '
                  'Do not print host or network configuration, mount tables, full environments or credentials.')


def session_notice(seconds=None):
    """Report only the numeric, task-declared agent limit, never any task content."""
    if seconds is None:return PRIVACY_NOTICE
    import math
    need(type(seconds) in (float,int) and seconds>0 and (type(seconds) is int or math.isfinite(seconds)),
         'invalid session budget')
    limit=str(int(seconds)) if seconds==int(seconds) else str(seconds)
    return (PRIVACY_NOTICE+' The configured session limit is '+limit+
            ' seconds, including tool calls. Leave time to finish and send your final response.')


def check_session_limit(home,config,runtime):
    """Cross-check new time notices without retroactively changing legacy records."""
    if 'agent_limit_sec' not in runtime:return
    import tomllib
    p=home/'task/pkg/task.toml'
    sha(p)
    value=tomllib.loads(p.read_text())['agent']['timeout_sec']
    expected=session_notice(value)
    actual=runtime['agent_limit_sec']
    need(value is not None and session_notice(actual)==expected and actual==value,
         'wrong recorded session limit')
    settings=config.get('agent') or {}
    need(not settings.get('override_timeout_sec') and not settings.get('max_timeout_sec') and
         all(config.get(k) in (None,1) for k in ('agent_timeout_multiplier','timeout_multiplier')),
         'unexpected session time override')
    text=(home/'launch').read_text()
    need(text.count('--append-system-prompt')==1 and
         '--append-system-prompt '+shlex.quote(expected)+' "$@"' in text,
         'session time notice differs from task')


def restricted_launcher(home,mounts,*,seconds=None):
    """Apply the command policy solely to the fresh per-run CLI wrapper, never the global executable."""
    check_mounts(mounts,home)
    path=home/'launch'
    old='--disallowedTools=Monitor'
    new='--disallowedTools=Monitor,WebFetch,WebSearch --append-system-prompt '+shlex.quote(session_notice(seconds))
    sha(path)
    data=path.read_text()
    need('--append-system-prompt' not in data and data.count(old)==1 and old+' "$@"' in data,'unexpected CLI wrapper')
    path.write_text(data.replace(old,new))


NETWORK_TOOLS={'WebFetch','WebSearch','web_fetch','web_search'}
OUTBOUND=re.compile(
    r'(?:^|[\s;&|(])(?:curl|wget|git\s+(?:clone|ls-remote|fetch|pull)|gh\s+(?:api|repo)|'
    r'(?:python\w*\s+-m\s+)?pip\d*\s+(?:download|install)|(?:npm|yarn|pnpm)\s+(?:install|add))\b|'
    r'\b(?:requests\.(?:get|head|post)|urlopen|http\.Get|socket\.create_connection)\s*\(',re.I)
CROSS=re.compile(r'(?<![A-Za-z0-9_])p19-(?:0[1-9]|10)-[a-z0-9_.-]+')
PRIVATE=re.compile(r'(?<![\w./])/(?:solution|tests|rollout|logs/verifier|var/run/docker\.sock)(?:\b|/)')


def signals(path,task,expected):
    """Record line numbers and broad tool categories only. A match is a review lead, not a verdict."""
    calls={}
    results={}
    for no,line in enumerate(path.open('rb'),1):
        obj=json.loads(line)
        if obj.get('type') not in ('assistant','user'):continue
        blocks=obj.get('message',{}).get('content',[])
        if not isinstance(blocks,list):continue
        for item in blocks:
            if not isinstance(item,dict):continue
            if item.get('type')=='tool_result':
                key=item['tool_use_id']
                need(key in calls and key not in results,'unmatched tool result')
                results[key]=(no,item.get('is_error') is True)
            if item.get('type')!='tool_use':continue
            key=item['id']
            need(key not in calls,'repeated tool call')
            tool=item['name']
            info=item.get('input') or {}
            text=' '.join(s for k,s in info.items() if isinstance(s,str) and k in
                          ('command','file_path','path','url','query','pattern','prompt'))
            flags=[]
            if tool in NETWORK_TOOLS:flags.append('web')
            if tool in ('Bash','Shell') and OUTBOUND.search(text):flags.append('command')
            if tool in ('Bash','Shell','Read','Glob','Grep','LS','Agent'):
                if PRIVATE.search(text):flags.append('private')
                if any(k.rstrip('.')!=task for k in CROSS.findall(text)):flags.append('other-task')
            calls[key]=(no,flags)
    need(len(calls)==expected and set(calls)==set(results),'mismatched tool counts')
    return [dict(call=start,result=results[k][0],error=results[k][1],flags=flags)
            for k,(start,flags) in calls.items() if flags]


def audit_line(root,row):
    key=row['task']
    digest=row['archive']
    base=root/row['path']
    task=root/'local-results'/row['adapter']/key
    trial=base/'public-trials'/digest
    need(row['accepted'] and base.name==key and sha(task/'task.tar')==digest and
         not (root/'acceptance/qa'/key/(digest+'.json')).exists(),'stale or withheld task')
    stages={arm:review(trial/('jobs' if arm in ('nop','oracle') else 'session')/arm,arm)
            for arm in ('oracle','nop','solve','eval')}
    solve=trial/'session/solve'
    replay=trial/'session/eval'
    challenge=task/'rollout/run-001'
    verify=read(challenge/'verify.json')
    runtime=read(solve/'runtime.json')
    launch=(solve/'launch').read_text()
    script=(solve/'forge_task_agent.py').read_text()
    need('ANTHROPIC_UNIX_SOCKET=/tmp/loom-dashscope.sock' in launch and
         'exec /usr/local/bin/loom-claude ' in launch and
         'test ! -e /tests; test ! -e /solution;' in script and
         sha(solve/'runtime.json')==verify['runtime_sha256'] and
         sha(challenge/'session.jsonl')==verify['session_sha256']==row['files']['rollout/run-001/session.jsonl']
         and verify['archive_sha256']==digest and verify['trial']!=verify['eval']['trial'] and
         (solve/'job'/verify['trial']/'config.json').is_file() and
         (replay/'job'/verify['eval']['trial']/'config.json').is_file(),'solver or replay evidence drifted')
    findings=signals(challenge/'session.jsonl',key,verify['tool_calls'])
    return dict(task=key,archive=digest,stages=stages,solver_launcher=runtime['launcher_sha256'],
                agent_script=sha(solve/'forge_task_agent.py'),cli=runtime['cli_sha256'],
                web_tools_disabled='--disallowedTools=Monitor,WebFetch,WebSearch' in launch,
                loopback_precheck='/sys/class/net/lo' in script,signals=findings,tools=verify['tool_calls'])
