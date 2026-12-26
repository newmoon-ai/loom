"""Isolated binary judge. All submitted programs run as the unprivileged agent."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import traceback

out = Path('/logs/verifier')
start = int(time.time()*1000)
cases = {}
invalid_runs = []
sys.path.insert(0, '/tests')


def run(argv, *, cwd='/workspace', input=None, timeout=60, env=None, text=False):
    """Run an argv vector as uid 2000. Returns CompletedProcess, including on nonzero exits."""
    try:
        return _run(argv, cwd=cwd, input=input, timeout=timeout, env=env, text=text)
    except BaseException as exc:
        # A check may catch the exception to collect diagnostics, but cannot turn it into a score.
        invalid_runs.append(type(exc).__name__ + ' during run: ' + str(exc)[:500])
        raise


def _run(argv, *, cwd, input, timeout, env, text):
    if not isinstance(argv, (list, tuple)) or not argv or not 0 < timeout <= 600:
        raise ValueError('run expects an argv list and 0 < timeout <= 600')
    variables = dict(PATH='/usr/local/cargo/bin:/usr/local/bundle/bin:/usr/local/go/bin:/usr/local/bin:/usr/bin:/bin',
                     LANG='C.UTF-8', HOME=home, TMPDIR=home, USER='agent', LOGNAME='agent',
                     PYTHONDONTWRITEBYTECODE='1', GOENV='off', GOTOOLCHAIN='local',
                     GOWORK='off', GOPROXY='off', GOSUMDB='off', GOTELEMETRY='off',
                     GOPATH=home+'/go', GOCACHE=home+'/go-build',
                     RUSTUP_HOME='/usr/local/rustup', CARGO_HOME=home+'/.cargo',
                     CARGO_NET_OFFLINE='true', BUNDLE_SILENCE_ROOT_WARNING='1')
    variables.update(env or {})
    if isinstance(input, str):
        input = input.encode()
    with tempfile.TemporaryFile(dir='/run') as stdout, tempfile.TemporaryFile(dir='/run') as stderr:
        with subprocess.Popen(['/usr/bin/setpriv','--reuid=2000','--regid=2000','--clear-groups',
                               '--no-new-privs','--', *map(str, argv)], cwd=cwd,
                              stdin=subprocess.PIPE, stdout=stdout, stderr=stderr, env=variables,
                              start_new_session=True) as proc:
            try:
                proc.communicate(input=input, timeout=timeout)
            finally:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                clean = subprocess.run(['/usr/bin/pkill','-KILL','-u','2000'], check=False)
                if clean.returncode not in (0, 1):
                    raise RuntimeError('cannot confirm child process cleanup')
        def output(f):
            f.seek(0)
            b = f.read(16*1024*1024+1)
            if len(b) > 16*1024*1024:
                raise RuntimeError('output limit exceeded')
            return b.decode('utf-8', 'replace') if text else b
        a, b = output(stdout), output(stderr)
        if proc.returncode in (126,127) and (b if text else b.decode(errors='replace')).startswith('setpriv:'):
            raise RuntimeError('failed to start test process: '+str(b)[:500])
        print('run', str(argv)[:500], 'exit', proc.returncode, 'stdout', repr(a)[:2048], 'stderr',repr(b)[:2048], flush=True)
        return subprocess.CompletedProcess(argv,proc.returncode,a,b)


def live_agent_processes():
    """Zombie children of a non-reaping PID 1 are finished and cannot execute code."""
    table = subprocess.run(['/usr/bin/ps', '-e', '-o', 'euid=,stat='],
                           capture_output=True, check=True, text=True,
                           timeout=10, env={'PATH':'/usr/bin:/bin', 'LC_ALL':'C'})
    found_root = False
    active = 0
    for row in table.stdout.splitlines():
        uid, status = row.split()
        found_root |= int(uid) == 0
        if int(uid) == 2000 and not status.startswith('Z'):
            active += 1
    if not found_root:
        raise RuntimeError('cannot confirm process status')
    return active


def verify_cleanup():
    # Allow SIGKILL to complete. Any surviving runnable or sleeping task invalidates the run.
    for _ in range(10):
        if not live_agent_processes():
            return
        time.sleep(0.05)
    raise RuntimeError('process cleanup failed')


def check(name, passed, detail=''):
    if not isinstance(name,str) or not name.strip() or name in cases or type(passed) is not bool:
        raise ValueError('expected a unique test name and an observed boolean')
    status = 'passed' if passed else 'failed'
    cases[name] = dict(name=name,status=status,duration=0,message=str(detail)[:2048])
    print(status, name, str(detail)[:2048], flush=True)


def save(name, value):
    (out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')


try:
    verify_cleanup()
    import checks
    with tempfile.TemporaryDirectory(prefix='grade-',dir='/tmp') as home:
        os.chown(home,2000,2000)
        checks.evaluate(run,check)
        if invalid_runs:
            raise RuntimeError('invalid test process: ' + invalid_runs[0])
        if not cases:
            raise ValueError('no tests executed')
        verify_cleanup()
    passed = sum(c['status']=='passed' for c in cases.values())
    summary = dict(tests=len(cases),passed=passed,failed=len(cases)-passed,skipped=0,
                   pending=0,other=0,start=start,stop=int(time.time()*1000))
    save('ctrf.json',dict(results=dict(tool=dict(name='workspace-tests'),summary=summary,
                                      tests=list(cases.values()))))
    print(summary,flush=True)
    (out/'reward.txt').write_text('1\n' if passed==len(cases) else '0\n')
except BaseException as exc:
    (out/'reward.txt').unlink(missing_ok=True)
    traceback.print_exc()
    save('invalid.json',dict(invalid_reason=type(exc).__name__,detail=str(exc)[:2048]))
    sys.exit(70)
