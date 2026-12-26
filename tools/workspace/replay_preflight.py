"""Identify a closed Harbor Docker preflight before creation of a replay job."""
from pathlib import Path
import json
import os
import subprocess as sp

from . import package
from .package import need, sha


DIAGNOSTIC = b"Docker daemon is not running. Please start Docker and try again.\n"
FILES = {"task", "submitted", "offline.yaml", "forge_task_agent.py", "harbor.log"}


def command(home, *, retained=True):
    return ["harbor", "run", "-p", str(home/"task/pkg"), "-a", "forge_task_agent:Submission",
            "--force-build", "--jobs-dir", str(home), "--job-name", "job",
            "-n", "1", "-k", "1", "--max-retries", "0",
            "--extra-docker-compose", str(home/"offline.yaml")] + (["--no-delete"] if retained else [])


def closed(home):
    log = home/"harbor.log"
    return (home.resolve() == home and home.is_dir()
            and {p.name for p in home.iterdir()} == FILES
            and not log.is_symlink() and log.is_file()
            and log.stat().st_nlink == 1 and log.stat().st_size == len(DIAGNOSTIC)
            and log.read_bytes() == DIAGNOSTIC)


def runtime_context(home, solve, meta):
    """Prove a missing runtime argument check stopped before Harbor was called."""
    from . import station_image, toolchains
    need(home.resolve()==home and home.is_dir() and {p.name for p in home.iterdir()}=={'task','submitted'}
         and solve.resolve()==solve and package.read(solve.parent/'solve.json')==meta,
         'unexpected replay files or different solver')
    need(station_image.identity(solve,'solve')==(meta['task_name'].removeprefix('terminal-bench/'),
                                                  meta['archive_sha256'])
         and meta['task_name'].startswith('terminal-bench/'),'different solver identity')
    base=toolchains.settings(toolchains.selected(solve/'task/pkg'))
    args=toolchains.build_args(base)
    need(set(args)=={'TOOLCHAIN_BASE','RUNTIME_BASE'},'missing pinned runtime')
    expected=dict(image=station_image.tag(solve,'solve',base),network_mode='none',
                  dns=['127.0.0.1'],build=dict(args=args,network='none'))
    config=solve/'offline.yaml'
    need(package.read(config)=={'services':{'main':expected}},'different runtime configuration')
    return sha(config)


def anonymous_replay(home, solve):
    """Prove the two different offline overlays in a fresh-volume regrade."""
    from . import runner, toolchains
    need(home.name=="eval" and home.parent/"solve"==solve and solve.resolve()==solve
         and (home/"forge_task_agent.py").read_bytes()==runner.PLUGIN.encode(),
         "wrong fresh workspace replay")
    selected=toolchains.settings(toolchains.selected(solve/"task/pkg"))
    settings=dict(network_mode="none",dns=["127.0.0.1"],
                  build=dict(args=toolchains.build_args(selected),network="none"))
    # Compare exact generated JSON, including the absence of an image override,
    # bind mounts or additional services. Never normalize a supplied overlay.
    for folder in (solve,home):
        if folder==home:
            settings["volumes"]=[dict(type="volume",target="/workspace",volume=dict(nocopy=True))]
        cfg=folder/"offline.yaml"
        need(cfg.resolve()==cfg and cfg.is_file() and cfg.stat().st_nlink==1 and
             cfg.read_bytes()==json.dumps(dict(services=dict(main=settings))).encode(),
             "different fresh workspace configuration")


def original(home, solve, meta, answer, *, build_failure=None, runtime=False, anonymous=False):
    """Match the unused job inputs to the frozen solver tree and exact capture."""
    from . import runner
    trial = None
    need(not anonymous or (not runtime and build_failure is None),"unexpected replay mode")
    if runtime:
        need(build_failure is None,'conflicting runtime and build failures')
        diagnostic=runtime_context(home, solve, meta)
    elif build_failure is None:
        need(closed(home), "ambiguous replay preflight")
    else:
        from . import prelaunch
        checksum = prelaunch.failure(home, build_failure, meta, 'eval')
        need(checksum == meta['task_checksum'], "different closed replay input")
        trial, = [p.name for p in (home/'job').glob('pkg__*')]
        need(trial != meta['trial'], "solve reused for replay")
    need(all(not p.is_symlink() and (p.is_dir() or p.is_file() and p.stat().st_nlink == 1)
             for p in home.rglob("*")), "linked preflight files")
    if not runtime:
        if anonymous:
            anonymous_replay(home,solve)
        else:
            need((home/"forge_task_agent.py").is_file()
                 and sha(home/"offline.yaml") == sha(solve/"offline.yaml"),"different offline configuration")
        diagnostic=sha(home/"harbor.log")
    need(runner.native.tree_hash(home/"task") == runner.native.tree_hash(solve/"task"),
         "different task or offline configuration")
    need(sha(answer) == meta["submission_sha256"], "changed submitted capture")
    with package.readback_directory() as scratch:
        tmp = Path(scratch)/"submitted"
        manifest, actual = runner.unpack_workspace(answer, tmp, runner.PERMITTED,
                                                   meta["task_name"], meta["archive_sha256"])
        need(manifest["trial"] == meta["trial"] and manifest["task_checksum"] == meta["task_checksum"]
             and actual == {"/workspace": meta["workspace_sha256"]}
             and runner.native.tree_hash(tmp) == runner.native.tree_hash(home/"submitted"),
             "different replay input")
    return dict(tree=runner.native.tree_hash(home), trial=trial, diagnostic=diagnostic)


def may_restart(home, cmd, result, submission):
    # This is never a retry of a model request, a running job, or a partial score.
    if not (submission is not None and home.name=="eval" and result.returncode==1
            and result.cmd==cmd and closed(home)):
        return False
    if cmd==command(home):
        return True
    if cmd!=command(home,retained=False):
        return False
    from . import runner
    plugin=home/"forge_task_agent.py"
    return (plugin.resolve()==plugin and plugin.is_file() and plugin.stat().st_nlink==1
            and plugin.read_bytes()==runner.PLUGIN.encode())


def run(cmd, env, home, submission, archive, binding):
    """Run Harbor once. Handle a closed daemon preflight only, never a job."""
    def launch():
        with (home/"harbor.log").open("xb") as out:
            sp.run(cmd, check=True, env=env, cwd=home, stdout=out, stderr=sp.STDOUT)

    try:
        launch()
    except sp.CalledProcessError as failure:
        if not may_restart(home, cmd, failure, submission):
            raise
        work = home.parent
        if os.path.lexists(work.parent/"recovery") or submission != work/"captured/submission.tar.gz":
            raise
        from . import docker_admission, harbor, layer_replay, runner
        try:
            harbor.engine_ready()
            docker_admission.before_trial()
        except (OSError, ValueError, RuntimeError) as error:
            raise failure from error
        anonymous=cmd==command(home,retained=False)
        plugin=runner.PLUGIN if anonymous else layer_replay.plugin()
        meta = package.read(work/"solve.json")
        need(meta["task_name"] == binding["task_name"]
             and meta["archive_sha256"] == binding["archive_sha256"] == sha(archive)
             and sha(submission.parent/"session.jsonl") == meta["session_sha256"]
             and (home/"forge_task_agent.py").read_bytes() == plugin.encode(),
             "different replay configuration or answer")
        retired = original(home, work/"solve", meta, submission, anonymous=anonymous)
        # Keep the first diagnostic. A second failed start is held for inspection.
        log = home/"harbor.log"
        saved = home/"harbor-preflight.log"
        need(not os.path.lexists(saved) and runner.native.tree_hash(home) == retired["tree"],
             "preflight changed")
        log.rename(saved)
        need(not os.path.lexists(home/"job") and sha(saved) == retired["diagnostic"],
             "a job or different preflight appeared")
        launch()
