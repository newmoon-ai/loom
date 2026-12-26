"""Evidence for a failed Docker build before an isolated control or replay.

A separate station operator may complete proven unstarted controls. No role may
convert a failed test, a solver failure or an incomplete job into a retry.
"""
import os
import re
import stat

from . import diagnostics, package, runner
from .package import need, read, sha

FOLDER = 'prelaunch-oracle'
LEDGER = 'decision.json'
SCHEMA = 'p19-prelaunch-oracle/v1'
NOP_FOLDER = 'prelaunch-nop'
NOP_SCHEMA = 'p19-prelaunch-nop/v1'
PAIR_FOLDER = 'prelaunch-controls'
PAIR_SCHEMA = 'p19-prelaunch-controls/v1'
ARMS = ('oracle', 'nop')


def saved_folder(base):
    present = [name for name in (FOLDER, NOP_FOLDER, PAIR_FOLDER) if os.path.lexists(base/name)]
    need(len(present) <= 1, 'conflicting prelaunch histories')
    return present[0] if present else None


def missing(plan):
    need(plan['schema'] in (SCHEMA, NOP_SCHEMA), 'unknown control plan')
    return 'oracle' if plan['schema'] == SCHEMA else 'nop'


def _layout(directory, names):
    need(directory.is_dir() and directory.resolve() == directory and
         {p.name for p in directory.iterdir()} == set(names) and
         not any(p.is_symlink() for p in directory.iterdir()),
         'unexpected evidence in control recovery')


def snapshot(root):
    """Include byte identities, file types and modes, but not absolute paths."""
    import hashlib
    need(root.resolve() == root and root.is_dir(), 'control evidence path changed')
    h = hashlib.sha256()
    for path in [root, *sorted(root.rglob('*'))]:
        st = path.lstat()
        folder = stat.S_ISDIR(st.st_mode)
        need(st.st_uid == os.getuid() and (folder or
             (stat.S_ISREG(st.st_mode) and st.st_nlink == 1)), 'unsupported control evidence')
        h.update(runner.native.line([str(path.relative_to(root)), st.st_mode,
                                     'dir' if folder else sha(path)]))
    return h.hexdigest()


def failure(directory, incident, binding, arm='oracle'):
    """Reconstruct a historical operator decision, including old Compose logs."""
    return observed(directory, read(incident), binding, arm, legacy_oracle=True)


def observed(directory, record, binding, arm, *, legacy_oracle=False, paired=False):
    """The live path accepts only the initial Bake handshake, before any work."""
    need(arm in ('oracle', 'nop', 'eval'), 'no model restart')
    if paired:
        need(arm in ARMS and not legacy_oracle, 'ambiguous control pair')
    extra = ('submitted', 'forge_task_agent.py') if arm == 'eval' else ()
    _layout(directory, ('job', 'task', 'offline.yaml', 'harbor.log', *extra))
    job = directory/'job'
    roots = list(job.glob('pkg__*'))
    need(len(roots) == 1, 'ambiguous failed trial')
    root = roots[0]
    _layout(job, ('config.json', 'job.log', 'lock.json', 'result.json', root.name))
    _layout(root, ('agent', 'artifacts', 'verifier', 'config.json', 'exception.txt',
                   'lock.json', 'result.json', 'trial.log'))
    for sub in ('agent', 'verifier', 'artifacts/logs/artifacts'):
        _layout(root/sub, ())
    _layout(root/'artifacts', ('manifest.json', 'logs'))
    _layout(root/'artifacts/logs', ('artifacts',))
    manifest = read(root/'artifacts/manifest.json')
    need([(v['source'], v['status']) for v in manifest] ==
         [('/logs/artifacts', 'empty'), ('/workspace', 'failed')], 'unexpected artifacts')
    data = read(root/'result.json')
    summary = read(job/'result.json')
    stats = summary['stats']
    need(summary['finished_at'] and summary['n_total_trials'] == 1 and
         stats['n_completed_trials'] == stats['n_errored_trials'] == 1 and
         all(stats[k] == 0 for k in ('n_running_trials', 'n_pending_trials',
             'n_cancelled_trials', 'n_retries')) and
         all(stats[k] is None for k in ('n_input_tokens','n_output_tokens','n_cache_tokens')),
         'unfinished or retried control job')
    identity = ('submission', 'forge_task_agent:Submission') if arm == 'eval' else (arm, arm)
    need(data['task_name'] == binding['task_name'] and data['trial_name'] == root.name and
         (data['agent_info']['name'], data['config']['agent']['name']) == identity and
         data['agent_info']['model_info'] is None and data['environment_setup']['started_at']
         and data['environment_setup']['finished_at'] and data['finished_at'] and
         all(data[k] is None for k in ('agent_setup', 'agent_execution', 'agent_result',
             'verifier', 'verifier_result')), 'control may already have run')
    err = data['exception_info']
    text = err['exception_message']
    marker = re.search(r'(?m)^NotFound: forwarding Ping: no such job [a-z0-9]{25}\s*$', text)
    # A missing job at the initial Bake handshake can occur in either Compose
    # subcommand. Keep the legacy up error for already registered oracle runs.
    handshake = re.search(
        r'/docker-compose-mounts\.json (?:build|up --detach --wait)\. Return code: 1\. Stdout: '
        r'#1 \[internal\] load local bake definitions\n#1 reading from stdin [0-9.]+kB done\n'
        r'#1 DONE [0-9.]+s\nNotFound: forwarding Ping: no such job [a-z0-9]{25}\n\n\. Stderr: None\. \Z',
        text)
    legacy = legacy_oracle and arm == 'oracle' and 'up --detach --wait. Return code: 1.' in text
    need(err['exception_type'] == 'RuntimeError' and
         text.startswith('Docker compose command failed for environment ') and
         (legacy or handshake) and marker and
         all(marker.group().strip() in (root/k).read_text() for k in ('exception.txt', 'trial.log')),
         'not the prelaunch BuildKit failure')
    phase = 'solver-or-regrade' if arm == 'eval' else 'nop'
    need(record['exception'] == 'ValueError' and record['phase'] == phase and
         record['first_failure'] == ('oracle' if paired else arm) and
         set(record['failures']) == (set(ARMS) if paired else {arm}) and
         record['failures'][arm] == diagnostics.stage_failure(job) ==
         {'exception': 'RuntimeError', 'exception_sha256': sha(root/'result.json')},
         'interruption or failed measurement changed')
    return data['task_checksum']


def _evidence(line, version, binding, grant, n, original, incident):
    """Validate the immutable part both before and after the atomic moves."""
    from . import trial
    key = binding['archive_sha256']
    base = line/'public-trials'/key
    start = read(base/'started.json')
    need(start['permit'] == grant and start['harbor'] == '0.23.0' and
         grant['task'] == line.name and grant['version'] == version and
         grant['archive_sha256'] == key and type(n) is int and n > grant['round'] and
         sha(trial.paths(line, version)[1]/'payload/task.tar') == key,
         'wrong grant or task')
    tag = f'i{n}'
    gate = line/'gates'/(tag+'-workspace.json')
    audit = line/'gates'/(tag+'-audit.json')
    blocked = line/'review'/(tag+'-BLOCKED')
    event = read(incident)
    pair = set(event['failures']) == set(ARMS)
    findings = line/'review'/(tag+'-findings.md')
    report = line/'snap'/tag/(tag+'-report.md')
    need(read(gate) == dict(status='FAIL', phase='revision',
         error='ValueError held trial requires inspection') and
         read(audit)['gate'] == sha(gate), 'missing independent hold')
    files = [gate, audit, blocked, line/'review'/(tag+'-findings.md'),
             line/'review'/(tag+'-request.md'), line/'snap'/tag/(tag+'-report.md'),
             line/'review'/f'i{grant["round"]}-TRIAL',
             line/'gates'/f'i{grant["round"]}-permit.json']
    need(all(f.resolve() == f and f.is_file() and f.stat().st_nlink == 1 for f in files),
         'missing hold evidence')
    note = blocked.read_text()
    if pair:
        review = findings.read_text()
        need(n == grant['round'] + 1 and key in review and 'BLOCKED' in review and
             key in report.read_text() and (not note or ('BLOCKED' in note and key in note)),
             'control pair needs matching independent hold, findings and report')
    else:
        need(key in note and 'BLOCKED' in note, 'missing independent hold')
    arm = event['first_failure']
    need(arm in ('oracle', 'nop') and original.name == arm, 'unexpected missing control')
    if pair:
        need(arm == 'oracle', 'wrong control failure order')
        folder = original.parent
        checksums = {observed(folder/k, event, binding, k, paired=True) for k in ARMS}
        retired = {k:next((folder/k/'job').glob('pkg__*')).name for k in ARMS}
        need(len(checksums) == 1 and len(set(retired.values())) == 2,
             'control input or identity mismatch')
        checksum = next(iter(checksums))
        need(re.fullmatch('[a-f0-9]{64}', checksum), 'invalid original checksum')
        return dict(schema=PAIR_SCHEMA, task=line.name, archive=key, version=version,
                    round=n, start=sha(base/'started.json'), grant=package.digest(grant),
                    blocked={str(f.relative_to(line)):sha(f) for f in files},
                    original={k:snapshot(folder/k) for k in ARMS}, incident=sha(incident),
                    checksum=checksum, retired=retired)
    checksum = failure(original, incident, binding, arm)
    other = 'nop' if arm == 'oracle' else 'oracle'
    intact = base/'jobs'/other
    child, result = runner.measurement(intact, binding, other, start['harbor'])
    if other == 'nop':
        need(result['reward'] == 0 and result['task_checksum'] == checksum and
             result['passed'] < result['tests'], 'missing or mismatched empty control')
        retained = dict(schema=SCHEMA, nop=snapshot(intact), empty=package.digest(result))
    else:
        need(result['reward'] == 1 and result['task_checksum'] == checksum and
             result['passed'] == result['tests'] > 0, 'missing or mismatched oracle')
        full = dict(result, oracle_log_sha256=sha(child/'agent/oracle.txt'))
        retained = dict(schema=NOP_SCHEMA, oracle=snapshot(intact), reference=package.digest(full))
    return dict(**retained, task=line.name, archive=key, version=version,
                round=n, start=sha(base/'started.json'), grant=package.digest(grant),
                blocked={str(f.relative_to(line)):sha(f) for f in files},
                original=snapshot(original), incident=sha(incident))


def inspect(line, version, binding, grant, n):
    """Read-only plan on the original, untouched trial."""
    base = line/'public-trials'/binding['archive_sha256']
    _layout(base, ('started.json', 'jobs', 'interruption.json'))
    _layout(base/'jobs', ('oracle', 'nop'))
    _layout(line/'p19-source'/version/'payload', ('task.tar',))
    arm = read(base/'interruption.json')['first_failure']
    need(arm in ('oracle', 'nop'), 'unexpected interrupted control')
    return _evidence(line, version, binding, grant, n,
                     base/'jobs'/arm, base/'interruption.json')


def registration(line, version, binding, grant):
    base = line/'public-trials'/binding['archive_sha256']
    folder = saved_folder(base)
    need(folder is not None, 'missing prelaunch evidence')
    arm = 'nop' if folder == NOP_FOLDER else 'oracle'
    saved = base/folder
    arms = ARMS if folder == PAIR_FOLDER else (arm,)
    _layout(saved, (*arms, 'interruption.json', LEDGER))
    plan = read(saved/LEDGER)
    need((plan['schema'] == PAIR_SCHEMA) == (folder == PAIR_FOLDER), 'wrong control history')
    n = plan['round']
    need(plan == _evidence(line, version, binding, grant, n,
                           saved/arm, saved/'interruption.json'),
         'original prelaunch evidence changed')
    replacement = ({k:snapshot(base/'jobs'/k) for k in arms} if folder == PAIR_FOLDER
                   else snapshot(base/'jobs'/arm))
    return dict(schema='p19-before-first-solve/v2', task=line.name, version=version,
                archive=plan['archive'], attempt_start=plan['start'], grant=plan['grant'],
                attempt_round=n, next_round=n+1, controls=sha(base/'controls.json'),
                prelaunch=sha(saved/LEDGER), replacement=replacement)
