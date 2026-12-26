"""Station-only Harbor options. Never copy these overlays or launcher into the payload."""
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
from . import toolchains
from .package import cached,need,unpack,sha

def host_env(solve=False):
    allow='PATH LANG LC_ALL HOME TMPDIR USER LOGNAME DOCKER_HOST DOCKER_CONFIG DOCKER_BUILDKIT BUILDKIT_PROGRESS VIRTUAL_ENV'
    env={k:os.environ[k] for k in allow.split() if k in os.environ}
    env.update(HARBOR_TELEMETRY='0',LITELLM_LOCAL_MODEL_COST_MAP='True',PYTHONDONTWRITEBYTECODE='1',DOCKER_BUILDKIT='1')
    if solve:
        from .solver_socket import MARKER
        env.update({k:os.environ[k] for k in ('LOOM_CLI','LOOM_SOLVE_SOCKET')})
        env.update(ANTHROPIC_BASE_URL=os.environ['LOOM_SOLVE_URL'],ANTHROPIC_API_KEY=MARKER,
                   CLAUDE_CODE_EFFORT_LEVEL='max',CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1',
                   DISABLE_AUTOUPDATER='1',DISABLE_TELEMETRY='1')
    return env

def engine_ready():
    """Probe only local engine metadata, before spending a new measurement permit."""
    import sys
    import time
    env = host_env()
    # Harbor performs its own 10s startup check. Leave time for scheduling jitter.
    for attempt in range(1, 5):
        try:
            result = sp.run(['docker', 'info'], env=env, stdin=sp.DEVNULL,
                            stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=8)
        except sp.TimeoutExpired:
            reason = 'timeout'
        else:
            if result.returncode == 0:
                return
            reason = 'exit=%d' % result.returncode
        print('P19 docker info preflight %s probe=%d/4 before trial' %
              (reason, attempt), file=sys.stderr, flush=True)
        if attempt < 4:
            time.sleep(2**attempt)
    raise RuntimeError('Docker preflight did not pass. No trial was started. Check the local engine.')


def version():
    value=sp.check_output(['harbor','--version'],text=True,env=host_env(),timeout=30).strip()
    need(value=='0.23.0','expected Harbor 0.23.0, got '+value[:100])
    return value

def args(directory,*,fresh_workspace=False,submission=None):
    key=toolchains.selected(directory/'task/pkg')
    selected=toolchains.settings(key)
    cached(key)
    overlay=directory/'offline.yaml'
    main={'network_mode':'none','dns':['127.0.0.1'],'build':{'args':toolchains.build_args(selected),'network':'none'}}
    from . import station_image
    retain=not fresh_workspace and station_image.eligible(directory,directory.name,selected)
    if retain:
        main['image']=station_image.tag(directory,directory.name,selected)
    if submission is not None:
        from . import layer_replay
        need(fresh_workspace, 'submission without isolated workspace')
        image=layer_replay.select(directory,submission,selected)
        if image is not None:
            main['image']=image
            retain=True
    if fresh_workspace and not retain:
        # Only replay supplies the entire tree. A private, anonymous no-copy volume
        # avoids deleting thousands of lower-layer files before restoring the answer.
        main['volumes']=[{'type':'volume','target':'/workspace','volume':{'nocopy':True}}]
    with overlay.open('x') as out:
        json.dump({'services':{'main':main}},out)
    return ['--extra-docker-compose',str(overlay)]+(['--no-delete'] if retain else [])

def control(archive,root,agent):
    """Run only a built-in non-model control in a dedicated directory."""
    need(agent in ('oracle','nop'),'expected a built-in control')
    root.mkdir(parents=True,mode=0o700)
    original=sha(archive)
    pkg=unpack(archive,root/'task')
    cmd=['harbor','run','-p',str(pkg),'-a',agent,'--force-build','--jobs-dir',str(root),
         '--job-name','job','-n','1','-k','1','--max-retries','0',*args(root)]
    with (root/'harbor.log').open('xb') as out:
        sp.run(cmd,env=host_env(),cwd=root,stdout=out,stderr=sp.STDOUT,check=True)
    need(sha(archive)==original,'control archive changed')
    return root/'job'
