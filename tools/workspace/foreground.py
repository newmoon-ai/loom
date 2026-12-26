"""Select the outer command timeout for a signed, as yet unused P19 trial.

This is a read-only dispatch hint. Trial.run still checks every authorization
and the archive before each measurement. It never uses this hint as a permit.
"""
import os
from pathlib import Path
import re
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from workspace import trial
from workspace.package import read, sha


def _activation(line, prompt, n):
    if prompt == line/'in'/f'i{n+1}.txt':
        return True
    # Infrastructure can block a turn before it ever uses the permit. Require
    # the current coordinator input and an unbroken history of blocked turns.
    match = re.fullmatch(r'i([1-9][0-9]*)\.txt', prompt.name)
    if not match or prompt.parent != line/'in' or not prompt.is_file():
        return False
    current = int(match[1])
    if (current <= n+1 or prompt.resolve() != prompt or not prompt.stat().st_size
            or (line/'IROUND').read_text().strip() != str(current-1)
            or any(os.path.lexists(line/name) for name in
                   ('COORD-RULING', 'STOP', 'PAUSE', 'READY', 'DELIVERED', 'PUBLISHED'))):
        return False
    for turn in range(n+1, current):
        blocked = line/'review'/f'i{turn}-BLOCKED'
        request = line/'review'/f'i{turn}-request.md'
        gate = line/'gates'/f'i{turn}-workspace.json'
        audit = line/'gates'/f'i{turn}-audit.json'
        if any(not p.is_file() or p.resolve() != p or not p.stat().st_size
               for p in (blocked, request, gate, audit)):
            return False
        if read(audit)['gate'] != sha(gate):
            return False
    return True


def _recovery_budget(line, prompt, key, grant):
    """Only raise the outer timeout for an unclaimed, witnessed continuation."""
    from workspace import presolve
    binding = read(line/'gates'/f"i{grant['round']}-workspace.json")['binding']
    if (key != binding['archive_sha256'] or
            trial.permit(line, grant['version'], binding, active=True) != grant):
        return False
    presolve.untouched(line, grant['version'], binding)
    record = presolve.registration(line, grant['version'], binding, grant)
    presolve.witness(line, record)
    return (prompt == line/'in'/f"i{record['next_round']}.txt" and
            prompt.is_file() and prompt.resolve() == prompt and prompt.stat().st_size > 0 and
            (line/'IROUND').read_text().strip() == str(record['attempt_round']) and
            not os.path.lexists(line/'COORD-RULING'))


def select(line,role,prompt,env):
    default=env.get('LOOM_BASH_DEFAULT_MS') or env['BASH_DEFAULT_TIMEOUT_MS']
    if (env.get('LOOM_BATCH')!='P19-checkpoint' or role!='author' or
        env.get('LOOM_BASH_DEFAULT_MS') or not (line/'PUBLISH-HOLD').is_file()):
        return default
    try:
        grant=read(line/'author-trials/permit.json')
        key=grant['archive_sha256']
        n=grant['round']
        if (type(n) is not int or n<1 or not re.fullmatch('[a-f0-9]{64}',key) or
            grant['task']!=line.name or (line/'READY').exists() or
            (line/'work/out/VERSION').read_text().strip()!=grant['version']):
            return default
        if os.path.lexists(line/'public-trials'/key):
            if (not os.path.lexists(line/'public-trials'/key/'controls.json') or
                    not _recovery_budget(line,prompt,key,grant)):
                return default
            return env['BASH_MAX_TIMEOUT_MS']
        if not _activation(line,prompt,n):
            return default
        gate=read(line/'gates'/f'i{n}-workspace.json')
        if (gate['phase']=='initial' and gate['status']=='PASS' and
            gate['binding']['archive_sha256']==key and
            read(line/'gates'/f'i{n}-permit.json')['permit']==grant and
            trial.permit(line,grant['version'],gate['binding'],active=True)==grant):
            return env['BASH_MAX_TIMEOUT_MS']
    except (OSError,ValueError,TypeError,KeyError,IndexError,RuntimeError):
        # A stale or incomplete permit cannot increase the command budget.
        pass
    return default


if __name__=='__main__':
    print(select(Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3]),os.environ))
