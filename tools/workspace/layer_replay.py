"""Station-only answer restoration in a fresh container's private layer.

Always force-build and remove the container. Only the build tag (shared with
the same task's solver) survives. A missing policy keeps the old volume path.
"""
from pathlib import Path
import os
import re
import shlex
import stat

from harbor_once import tree_hash
from . import private_scratch, station_image, toolchains
from .package import need, read, sha

POLICY = Path(__file__).resolve().parents[1] / 'p19-station-regrade.json'
VERSION = 'container-layer-v1'
MARKER = 'layer-ready.json'

# This command runs *only* via the Harbor agent's container exec. Do not follow
# links, traverse another mount, or copy over any residual starter files.
CLEAR = r"""
set -eu
test -f /.dockerenv
test "$(id -u)" = 0
test -d /workspace
test ! -L /workspace
test "$(readlink -f /workspace)" = /workspace
test "$(stat -c %d /workspace)" = "$(stat -c %d /)"
awk '$5=="/" { roots++ } $5=="/workspace" || index($5,"/workspace/")==1 { submount++ }
END {exit (roots!=1 || submount)}' /proc/self/mountinfo
find -P /workspace -xdev -depth -mindepth 1 -delete
entries=$(LC_ALL=C ls -Aq /workspace)
test -z "$entries"
"""


def private_file(path, limit):
    s = path.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_uid == os.geteuid()
         and stat.S_IMODE(s.st_mode) == 0o600 and 0 < s.st_size <= limit
         and path.resolve() == path, 'invalid private replay file')


def enabled(lane):
    if not os.path.lexists(POLICY):
        return False
    private_file(POLICY, 512)
    data = read(POLICY)
    need(type(data) is dict and set(data) == {'version', 'lanes'}
         and data['version'] == VERSION and type(data['lanes']) is list
         and all(type(x) is str and re.fullmatch('0[1-9]|10', x) for x in data['lanes'])
         and len(set(data['lanes'])) == len(data['lanes']), 'invalid layer replay policy')
    return lane in data['lanes']


def identity(home):
    if home.name == 'eval' and home.resolve() == home:
        return station_image.identity(home.parent / 'solve', 'solve')


def image(home, settings):
    """Check durable bindings independently of the current rollout policy."""
    record = identity(home)
    need(record is not None, 'unexpected image retention')
    task, archive = record
    solve = home.parent / 'solve'
    original = read(home.parent / 'solve.json')
    submitted = home / 'submitted'
    manifest = read(submitted / 'manifest.json')
    need(original['archive_sha256'] == archive
         and original['task_name'] == 'terminal-bench/' + task
         and original['harbor_version'] == '0.23.0'
         and all(manifest[k] == original[k] for k in
                 ('trial', 'archive_sha256', 'task_name', 'task_checksum'))
         and manifest['entries'] == [dict(source='/workspace', path='files/0',
                                          tree_sha256=original['workspace_sha256'])],
         'replay manifest differs from solver')
    answer = submitted / 'files/0'
    context = home / 'task/pkg/environment'
    need(context.resolve() == context and answer.resolve() == answer and answer.is_dir()
         and tree_hash(answer) == original['workspace_sha256']
         and tree_hash(context) == tree_hash(solve / 'task/pkg/environment'),
         'replay inputs changed')
    tag = station_image.tag(solve, 'solve', settings)
    build = {'args': toolchains.build_args(settings), 'network': 'none'}
    expected = dict(network_mode='none', dns=['127.0.0.1'], build=build, image=tag)
    need(read(solve / 'offline.yaml') == {'services': {'main': expected}},
         'replay requires matching isolated solver context')
    return tag


def select(home, submission, settings):
    """Only opt in for a small, unaltered capture of this same solver trial."""
    record = identity(home)
    if not record or not enabled(record[0][4:6]):
        return None
    solve = home.parent / 'solve'
    if (not station_image.eligible(solve, 'solve', settings)
            or 'image' not in read(solve / 'offline.yaml')['services']['main']
            or not private_scratch.within_limit(home / 'task/pkg/environment/workspace')
            or not private_scratch.within_limit(home / 'submitted/files/0')):
        return None
    need(submission == home.parent / 'captured/submission.tar.gz'
         and submission.resolve() == submission
         and sha(submission) == read(home.parent / 'solve.json')['submission_sha256'],
         'replay requires the original submission')
    return image(home, settings)


# The plugin writes this receipt only after the mount and emptiness checks.
# It runs in the trusted Harbor client, outside the restored workspace.
RECEIPT = """
        import hashlib
        home = src.parent
        paths = ('forge_task_agent.py', 'offline.yaml', 'submitted/manifest.json', '../solve.json')
        hashes = {p: hashlib.sha256((home/p).read_bytes()).hexdigest() for p in paths}
        with (home/'layer-ready.json').open('x') as out:
            os.fchmod(out.fileno(), 0o600)
            json.dump(dict(version='container-layer-v1', files=hashes), out)
"""


def plugin():
    from .runner import PLUGIN
    # Keep one implementation of the actual upload and ownership checks. Only
    # substitute the empty-root precondition, never alter RecordedClaude.
    source = PLUGIN[PLUGIN.index('class Submission(BaseAgent):'):]
    first = source.index('        result=await environment.exec(')
    last = source.index('        await environment.upload_dir(', first)
    prefix = 'from pathlib import Path\nimport os,json\nfrom harbor.agents.base import BaseAgent\n'
    command = 'bash -ec ' + shlex.quote(CLEAR)
    return (prefix + source[:first]
            + f"        result=await environment.exec(command={command!r},user='root')\n"
            + "        if result.return_code:\n"
            + "            raise RuntimeError('private workspace precheck failed')\n"
            + RECEIPT + source[last:])


def validate(home, settings):
    need(identity(home) is not None and os.path.lexists(home / MARKER),
         'unexpected image retention')
    private_file(home / MARKER, 1024)
    paths = ('forge_task_agent.py', 'offline.yaml', 'submitted/manifest.json', '../solve.json')
    hashes = {p: sha(home / p) for p in paths[:-1]}
    hashes['../solve.json'] = sha(home.parent / 'solve.json')
    need(read(home / MARKER) == dict(version=VERSION, files=hashes)
         and (home / 'forge_task_agent.py').read_bytes() == plugin().encode(),
         'altered replay receipt')
    return image(home, settings)
