"""Operator-only completion of unstarted controls before the first solver.

Call inspect first. The caller must supply its pinned evidence under the
workspace lock. A reserved authorization is never reused, even on failure.
This module cannot run a solver or export a delivery.
"""
import os
import re
from pathlib import Path

from workspace import docker_admission, harbor, package, prelaunch, presolve, trial
from workspace.package import need, read, save, sha


def _idle(line, version, n):
    tag = f'i{n}'
    need((line/'STATE').read_text().startswith(f'IDONE {tag} audited=BLOCKED rc=0 ') and
         (line/'IROUND').read_text().strip() == str(n) and
         (line/'work/out/VERSION').read_text().strip() == version and
         (line/'PUBLISH-HOLD').is_file() and (line/'COORD-RULING').is_file() and
         not any(os.path.lexists(line/name) for name in
                 ('READY','PUBLISHED','DELIVERED','PAUSE','STOP',f'in/i{n+1}.txt',
                  f'snap/i{n+1}',f'gates/{tag}-permit.json')),
         'line is not on its original hold')
    sentinel = line/'.running'
    if os.path.lexists(sentinel):
        pid = sentinel.read_text().split()[0]
        need(re.fullmatch(r'[1-9]\d*',pid) and Path('/proc/self').is_dir() and
             not Path('/proc',pid).exists(),'operator found a live claim')


def inspect(line, version, n):
    """Caller supplies an intake-checked line and the original review round."""
    _idle(line, version, n)
    pkg, dest = trial.paths(line, version)
    binding = package.verify(pkg, dest, read(line/'intake.json'), line.name)
    grant = trial.permit(line, version, binding, active=True)
    key = binding['archive_sha256']
    need(not os.path.lexists(presolve.authority(line,key)), 'already reserved')
    plan = prelaunch.inspect(line, version, binding, grant, n)
    return plan, binding, grant


def complete(line, version, n, expected):
    """Do not clear the hold here. The operator must verify the result separately."""
    import fcntl
    with (line/'gates/workspace.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        plan, binding, grant = inspect(line, version, n)
        need(package.digest(plan) == expected, 'operator approval mismatch')
        hv = harbor.version()
        need(hv == '0.23.0', 'different Harbor')
        docker_admission.before_trial()
        harbor.engine_ready()
        need(inspect(line, version, n) == (plan,binding,grant), 'evidence changed before claim')
        key = binding['archive_sha256']
        base = line/'public-trials'/key
        archive = trial.paths(line,version)[1]/'payload/task.tar'
        auth = presolve.authority(line,key)
        pair = plan['schema'] == prelaunch.PAIR_SCHEMA
        if pair:
            arms, folder = prelaunch.ARMS, prelaunch.PAIR_FOLDER
            originals = plan['original']
        else:
            arm = prelaunch.missing(plan)
            arms = (arm,)
            folder = prelaunch.FOLDER if arm == 'oracle' else prelaunch.NOP_FOLDER
            intact = 'nop' if arm == 'oracle' else 'oracle'
            pinned = plan['empty' if arm == 'oracle' else 'reference']
            originals = {arm:plan['original']}
        saved = base/folder
        auth.mkdir(mode=0o700,parents=True,exist_ok=False)
        saved.mkdir(mode=0o700,exist_ok=False)
        save(saved/prelaunch.LEDGER, plan)

        def unchanged():
            _idle(line, version, n)
            need(sha(base/'interruption.json') == plan['incident'] and
                 sha(base/'started.json') == plan['start'] and sha(archive) == key and
                 trial.permit(line,version,binding,active=True) == grant and
                 read(saved/prelaunch.LEDGER) == plan and
                 all(sha(line/f) == h for f,h in plan['blocked'].items()) and
                 not os.path.lexists(base/'session') and not os.path.lexists(archive.parent/'rollout'),
                 'originals changed before control launch')

        unchanged()
        for arm in arms:
            current = base/'jobs'/arm
            need(prelaunch.snapshot(current) == originals[arm], 'original not preserved')
            current.rename(saved/arm)
        # Keep the interruption active until every replacement has been validated.
        for arm in arms:
            unchanged()
            need(all(prelaunch.snapshot(saved/k) == originals[k] for k in arms) and
                 not os.path.lexists(base/'jobs'/arm), 'changed control evidence')
            docker_admission.before_trial()
            harbor.control(archive, base/'jobs'/arm, arm)
        controls = trial.controls(base,binding,hv)
        need(controls['oracle']['passed'] == controls['oracle']['tests'] > 0 and
             controls['nop']['passed'] < controls['nop']['tests'], 'replacement failed')
        if pair:
            trials = {controls[k]['trial'] for k in arms}
            need(len(trials) == 2 and not trials.intersection(plan['retired'].values()) and
                 all(controls[k]['task_checksum'] == plan['checksum'] for k in arms),
                 'replacement identity or input changed')
        else:
            need(package.digest(controls[intact]) == pinned and
                 prelaunch.snapshot(base/'jobs'/intact) == plan[intact], 'retained control changed')
        unchanged()
        need(all(prelaunch.snapshot(saved/k) == originals[k] for k in arms), 'control drift')
        save(base/'controls.json', controls)
        (base/'interruption.json').rename(saved/'interruption.json')
        presolve.untouched(line, version, binding)
        record = presolve.registration(line, version, binding, grant)
        need(record['prelaunch'] == sha(saved/prelaunch.LEDGER) and
             read(saved/prelaunch.LEDGER) == plan and
             controls == trial.controls(base, binding, hv), 'inconsistent repair')
        save(auth/(package.digest(record)+'.json'), record)
        presolve.witness(line, record, operator=True)
        return record
