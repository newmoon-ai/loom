"""Opt-in Harbor build tags for isolated controls and bind-only solvers.

Harbor 0.23.0 Docker stops these projects with compose down when delete is
false. Keep the clean build tag, never the running environment. Anonymous-volume
replays always retain normal deletion. An opt-in private layer replay uses
the solver's tag only after checking its own task, answer and environment.
"""
from pathlib import Path
import json
import re
import subprocess as sp

from . import package

POLICY = Path(__file__).resolve().parents[1]/'p19-station-cache.json'
ARMS = {'jobs':['oracle','nop'], 'session':['solve']}


def identity(directory, arm):
    """Match only the station's public-trial layout and an exact task and SHA."""
    folder = directory.parent
    if directory.name != arm or arm not in ARMS.get(folder.name, []):
        return None
    trial = folder.parent
    line = trial.parent.parent
    if (trial.parent.name != 'public-trials' or
            not re.fullmatch('[a-f0-9]{64}', trial.name) or
            not re.fullmatch(r'p19-(?:0[1-9]|10)-[a-z0-9_.-]+', line.name) or
            directory.resolve() != directory):
        return None
    return line.name, trial.name


def eligible(directory, arm, settings):
    if not identity(directory,arm) or not POLICY.is_file():
        return False
    if POLICY.is_symlink() or POLICY.stat().st_mode & 0o022:
        return False
    config=package.read(POLICY)
    if (not isinstance(config,dict) or set(config)!={'version','lanes','arms'} or
            config.get('version')!='image-only-v1' or
            type(config['lanes']) is not list or type(config['arms']) is not list or
            arm not in config['arms'] or directory.parents[3].name[4:6] not in config['lanes']):
        return False
    # Retaining a tag must not leave anonymous volumes on the daemon.
    source=directory/'task/pkg/environment/Dockerfile'
    if re.search(r'(?im)^\s*VOLUME\b',source.read_text()):
        return False
    try:
        volumes=sp.check_output(['docker','image','inspect','--format','{{json .Config.Volumes}}',
                                  settings['config']],text=True,timeout=20,stderr=sp.DEVNULL)
        return json.loads(volumes) in (None,{})
    except (OSError,ValueError,sp.SubprocessError):
        return False


def tag(directory, arm, settings):
    from harbor_once import tree_hash
    record=identity(directory,arm)
    package.need(record is not None,'unexpected station build tag scope')
    path=directory/'task/pkg/environment'
    package.need(path.resolve()==path and path.is_dir(),'missing build context')
    dockerfile=path/'Dockerfile'
    package.need(not re.search(r'(?im)^\s*VOLUME\b',dockerfile.read_text()),'unexpected persistent volume')
    digest=package.digest(['image-only-v1',*record,settings,tree_hash(path)])
    return 'localhost/loom-p19-harbor/ctx:'+digest
