"""Manual continuation after verified controls and before any solver activity."""
from pathlib import Path
import os
import stat
from . import package, prelaunch
from .package import need,read,sha,save


NAME='continued-before-solve.json'
PAUSED='paused-before-solve'


def paused_incident(base, start):
    """Recognize only a retired hold after controls, before any solve.

    The operator binds this incident to a private, single-use witness. A live
    interruption, an existing solver directory, or a previous claim still
    disqualifies continuation.
    """
    from datetime import datetime
    frozen=base/PAUSED
    need(frozen.is_dir() and frozen.resolve()==frozen and
         {p.name for p in frozen.iterdir()}=={'interruption.json'},
         'invalid archived pause')
    path=frozen/'interruption.json'
    need(path.resolve()==path and path.is_file() and path.stat().st_nlink==1,
         'linked pause incident')
    event=read(path)
    need(event==dict(at=event.get('at'),phase='pre-solve',exception='ValueError') and
         isinstance(event['at'],str) and isinstance(start.get('at'),str),
         'not a pre-solve hold')
    first=datetime.fromisoformat(start['at'])
    end=datetime.fromisoformat(event['at'])
    need(first.tzinfo is not None and end.tzinfo is not None and first<=end,
         'inconsistent interruption time')
    return sha(path)


def authority(line,key):
    from p19_emit import root_for
    return root_for(line)/'acceptance/before-solve'/line.name/key


def registration(line,version,binding,grant):
    """Produce a deterministic record. Only a separate operator can register it."""
    from . import trial
    key=binding['archive_sha256']
    base=line/'public-trials'/key
    if prelaunch.saved_folder(base):
        need(not os.path.lexists(base/PAUSED),'conflicting control incidents')
        return prelaunch.registration(line,version,binding,grant)
    _,dest=trial.paths(line,version)
    n=grant['round']+1
    tag=f'i{n}'
    start=read(base/'started.json')
    need(start['permit']==grant and start['harbor']=='0.23.0' and
         grant['task']==line.name and grant['version']==version and grant['archive_sha256']==key and
         sha(dest/'payload/task.tar')==key,'controls did not use this permit')
    gate=read(line/'gates'/(tag+'-workspace.json'))
    extra={}
    if os.path.lexists(base/PAUSED):
        need(gate==dict(phase='revision',status='FAIL',error='ValueError held trial requires inspection'),
             'different gate on interrupted controls')
        extra['paused_before_solve']=paused_incident(base,start)
    else:
        need(gate['status']=='FAIL' and 'exactly one trial required' in gate['error'],'unrelated interruption')
    return dict(schema='p19-before-first-solve/v1',task=line.name,version=version,archive=key,
                attempt_start=sha(base/'started.json'),controls=sha(base/'controls.json'),
                grant=package.digest(grant),attempt_round=n,next_round=n+1,
                failure=sha(line/'gates'/(tag+'-workspace.json')),
                blocked=sha(line/'review'/(tag+'-BLOCKED')),
                findings=sha(line/'review'/(tag+'-findings.md')),
                report=sha(line/'snap'/tag/(tag+'-report.md')),**extra)


def witness(line,record,*,operator=False):
    """An isolated author can stat, but cannot create or read the operator's seal."""
    folder=authority(line,record['archive'])
    token=folder/(package.digest(record)+'.json')
    meta=token.lstat()
    need(stat.S_ISREG(meta.st_mode) and meta.st_nlink==1 and meta.st_uid==os.getuid() and
         not meta.st_mode&0o022 and meta.st_size>0,'unsafe coordinator record')
    if operator:
        need(read(token)==record and [token]==list(folder.iterdir()),'unbound coordinator record')


def untouched(line,version,binding):
    """Any partial run, live interruption or parallel claim precludes continuation."""
    from . import trial
    _,dest=trial.paths(line,version)
    base=line/'public-trials'/binding['archive_sha256']
    expected={'jobs','started.json','controls.json'}
    folder=prelaunch.saved_folder(base)
    if folder:
        expected.add(folder)
    elif os.path.lexists(base/PAUSED):
        paused_incident(base,read(base/'started.json'))
        expected.add(PAUSED)
    for path,children in [(base,expected),
                          (base/'jobs',{'oracle','nop'}),(dest/'payload',{'task.tar'})]:
        need(path.resolve()==path and {x.name for x in path.iterdir()}==children and
             not any(x.is_symlink() for x in path.iterdir()),'unexpected solver or submission evidence')
    need(not any(os.path.lexists(line/name) for name in ('READY','DELIVERED','PUBLISHED','STOP','PAUSE'))
         and (line/'PUBLISH-HOLD').is_file(),'line no longer eligible')


def claim(line,version,binding,grant,hv):
    from . import trial
    key=binding['archive_sha256']
    base=line/'public-trials'/key
    untouched(line,version,binding)
    record=registration(line,version,binding,grant)
    witness(line,record)
    need(hv==read(base/'started.json')['harbor'] and
         (line/'work/out/VERSION').read_text().strip()==version and
         (line/'STATE').read_text().startswith('RUNNING i'+str(record['next_round'])+' author ') and
         not os.path.lexists(line/'COORD-RULING'),'wrong continuation round')
    ctl=trial.controls(base,binding,hv)
    need(ctl==read(base/'controls.json') and
         trial.permit(line,version,binding,active=True)==grant,'stale controls or permit')
    untouched(line,version,binding)
    need(record==registration(line,version,binding,grant),'control evidence changed')
    save(base/NAME,record)  # O_EXCL. No retries on a partial claim.
    return ctl


def check(line,version,binding,grant,*,operator=False):
    key=binding['archive_sha256']
    base=line/'public-trials'/key
    done=read(base/'finished.json')
    if not any((os.path.lexists(base/NAME),os.path.lexists(base/PAUSED),prelaunch.saved_folder(base),
                'continued_before_solve' in done,
                os.path.lexists(authority(line,key)))):
        return {}
    record=registration(line,version,binding,grant)
    witness(line,record,operator=operator)
    need(read(base/NAME)==record and done.get('continued_before_solve')==sha(base/NAME),
         'invalid continuation binding')
    return dict(continued_before_solve=sha(base/NAME))
