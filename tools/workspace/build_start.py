"""Complete one proven unstarted environment inside the original transaction.

A solver is never started here. A completed command with an explicit initial
BuildKit dispatch error is distinct from a timeout, a partial grade or a bad
answer. Preserve the entire failed directory and bind it to the final record.
"""
import os

from . import diagnostics, docker_admission, harbor, package, prelaunch, runner
from .package import need, read, save, sha


FOLDER = 'unstarted-environment'
MARKER = 'unstarted_environment_sha256'


def current(base, arm):
    return base/('session' if arm == 'eval' else 'jobs')/arm


def detect(base, phase, exc, binding, now):
    if (type(exc) is not ValueError or exc.args != ('expected one completed trial',)
            or phase not in ('nop', 'solver-or-regrade')):
        return None
    if any(os.path.lexists(base/f) for f in (FOLDER, 'recovery', 'interruption.json',
            prelaunch.FOLDER, prelaunch.NOP_FOLDER, prelaunch.PAIR_FOLDER, 'finished.json', 'feedback.json')):
        return None
    event = diagnostics.incident(base, phase, exc, now)
    arm = event.get('first_failure')
    if arm not in (('oracle', 'nop') if phase == 'nop' else ('eval',)):
        return None
    try:
        prelaunch.observed(current(base, arm), event, binding, arm)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        return None
    return event


def decision(base, old, incident, binding, payload, version, answer):
    from . import trial
    event = read(incident)
    arm = event['first_failure']
    checksum = prelaunch.observed(old, event, binding, arm)
    retired, = [p.name for p in (old/'job').glob('pkg__*')]
    start = read(base/'started.json')
    need(version == start['harbor'] == '0.23.0' and
         start['permit']['archive_sha256'] == base.name == binding['archive_sha256']
         == sha(payload/'task.tar'), 'wrong original archive or runtime')
    data = dict(start=sha(base/'started.json'), archive=base.name, action=arm,
                event=package.digest(event), checksum=checksum, retired=retired,
                original=prelaunch.snapshot(old))
    if arm != 'eval':
        other = 'nop' if arm == 'oracle' else 'oracle'
        intact = current(base, other)
        root, result = runner.measurement(intact, binding, other, version)
        need(result['trial'] != retired and result['task_checksum'] == checksum and
             result['valid'] and result['tests'] > 0 and
             (result['passed'] == result['tests'] and result['reward'] == 1 if other == 'oracle'
              else result['passed'] < result['tests'] and result['reward'] == 0),
             'second control is incomplete or invalid')
        if other == 'oracle':
            result = dict(result, oracle_log_sha256=sha(root/'agent/oracle.txt'))
        return dict(data, peer=package.digest(result), retained=prelaunch.snapshot(intact))
    from . import layer_replay, replay_preflight
    work = base/'session'
    meta = runner.verified_capture(work, answer, binding, version)
    ctl = trial.controls(base, binding, version)
    need(ctl == read(base/'controls.json') and ctl['oracle']['task_checksum'] == checksum and
         meta == read(work/'solve.json') and meta['task_checksum'] == checksum and
         (old/'forge_task_agent.py').read_bytes() == layer_replay.plugin().encode(),
         'capture, plugin or controls changed')
    proof = replay_preflight.original(old, work/'solve', meta, answer/'submission.tar.gz',
                                      build_failure=incident)
    return dict(data, capture=sha(work/'solve.json'), controls=sha(base/'controls.json'),
                submitted=proof)


def prepare(line, version, binding, grant, hv, base, phase, exc):
    """Called directly by trial.run during the one live attempt, never on resume."""
    from . import trial
    event = detect(base, phase, exc, binding, trial.now())
    if event is None:
        return None
    arm = event['first_failure']
    pkg, dest = trial.paths(line, version)
    payload = dest/'payload'
    work = base/'session'
    original = current(base, arm)
    saved = base/FOLDER
    prelaunch._layout(payload, ('task.tar',))
    expected = {'started.json', 'jobs'}
    if arm == 'eval':
        expected.update(('controls.json', 'session'))
        prelaunch._layout(work, ('solve', 'solve.json', 'eval', 'captured'))
        prelaunch._layout(work/'captured', ('session.jsonl', 'submission.tar.gz'))
    prelaunch._layout(base, expected)
    prelaunch._layout(base/'jobs', ('oracle', 'nop'))
    need(grant == read(base/'started.json')['permit'] == trial.permit(line, version, binding, active=True)
         and package.verify(pkg, dest, read(line/'intake.json'), line.name) == binding,
         'no longer the same approved operation')
    saved.mkdir(mode=0o700)
    save(saved/'incident.json', event)
    plan = decision(base, original, saved/'incident.json', binding, payload, hv, work/'captured')
    docker_admission.before_trial()
    harbor.engine_ready()
    prelaunch._layout(base, expected | {FOLDER})
    need(sha(payload/'task.tar') == base.name and
         read(saved/'incident.json') == event and sha(base/'started.json') == plan['start']
         and trial.permit(line, version, binding, active=True) == grant
         and prelaunch.snapshot(original) == plan['original'], 'evidence changed before claim')
    save(saved/'decision.json', plan)
    original.rename(saved/'first')
    need(prelaunch.snapshot(saved/'first') == plan['original'] and not os.path.lexists(original),
         'first attempt not preserved')
    print(trial.now(), 'preserved BuildKit start failure before', arm, plan['retired'], flush=True)
    return plan


def completed(base, binding, payload, hv, ctl, meta, expected):
    folder = base/FOLDER
    if expected is None:
        need(not os.path.lexists(folder), 'unexpected environment start history')
        return
    prelaunch._layout(folder, ('first', 'decision.json', 'incident.json'))
    plan = read(folder/'decision.json')
    need(sha(folder/'decision.json') == expected and
         plan == decision(base, folder/'first', folder/'incident.json', binding, payload, hv,
                          payload/'rollout/run-001'), 'unverified environment start history')
    need(all(x['task_checksum'] == plan['checksum'] and x['trial'] != plan['retired']
             for x in (ctl['oracle'], ctl['nop'], meta, meta['eval'])), 'wrong replay or inputs')
    if plan['action'] != 'eval':
        peer = 'oracle' if plan['action'] == 'nop' else 'nop'
        need(package.digest(ctl[peer]) == plan['peer'], 'previously completed control changed')
