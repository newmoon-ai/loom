"""Station interface for source packages, including disconnected validation and optional replay."""
from pathlib import Path
import tempfile
import json
import re
import os
import subprocess as sp
import tomllib

from . import package,runner,harbor
from .package import need,sha,read,save


def is_workspace(archive):
    import tarfile
    with tarfile.open(archive,'r:*') as tar:
        return any(m.name.removeprefix('./').startswith('pkg/environment/workspace/') or
                   m.name.removeprefix('./')=='pkg/environment/workspace' for m in tar)


def inspect(archive,target=None):
    if target is None:
        with tempfile.TemporaryDirectory() as tmp:
            return inspect(archive,Path(tmp))
    pkg=package.unpack(archive.absolute(),target.absolute())
    return tomllib.loads((pkg/'task.toml').read_text())['task']['name']


def cold(pkg,receipt):
    """For an explicitly connected builder. Use the actual complete context and a public digest."""
    pkg=pkg.absolute()
    inv=package.check(pkg)
    need(not receipt.exists() and not receipt.absolute().is_relative_to(pkg),'private, new receipt required')
    env=dict(os.environ,DOCKER_BUILDKIT='1')
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        stage=tmp/'task.tar'
        digest=package.pack(pkg,stage,inv)
        unpacked=package.unpack(stage,tmp/'unpacked')
        target=unpacked/'environment'
        env['DOCKER_CONFIG']=str(tmp/'docker')
        (tmp/'docker').mkdir()
        binary=Path(os.environ.get('DOCKER_CONFIG',Path.home()/'.docker'))/'cli-plugins/docker-buildx'
        if binary.is_file() and os.access(binary,os.X_OK):
            (tmp/'docker/cli-plugins').mkdir()
            (tmp/'docker/cli-plugins/docker-buildx').symlink_to(binary.resolve())
        sp.run(['docker','build','--pull','--network=none','--no-cache','--progress=plain','--platform','linux/amd64',
                '--iidfile',str(tmp/'id'),str(target)],check=True,env=env)
        iid=(tmp/'id').read_text().strip()
        need(re.fullmatch(r'sha256:[a-f0-9]{64}',iid),'invalid image ID')
        git=package.check_image(iid)
        need(git==package.git_proof(target/'workspace') and inv==package.check(pkg)==package.check(unpacked),
             'corrupted cold-build input')
        data=dict(public_cold_verified=True,archive_sha256=digest,image=iid,git=git,
                  inventory_sha256=package.digest(inv),dockerfile=sha(target/'Dockerfile'))
        save(receipt,data)
    return data


def seal(pkg,archive,receipt):
    pkg=pkg.absolute()
    archive=archive.absolute()
    inv=package.check(pkg)
    data=read(receipt.absolute())
    need(not archive.is_relative_to(pkg) and not archive.exists() and not archive.is_symlink(),'new archive outside pkg required')
    need(data['inventory_sha256']==package.digest(inv) and data['git']==package.git_proof(pkg/'environment/workspace')
         and re.fullmatch(r'sha256:[a-f0-9]{64}',data['image']),'build receipt does not cover this tree')
    archive.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=archive.parent) as tmp:
        temp=Path(tmp)/'task.tar'
        digest=package.pack(pkg,temp,inv)
        need(digest==data['archive_sha256'] and inv==package.check(package.unpack(temp,Path(tmp)/'check')),
             'different archive')
        os.link(temp,archive)
    return sha(archive)


def audit(delivery):
    from p19_emit import file_set
    delivery=delivery.absolute()
    archive=delivery/'task.tar'
    files=file_set(delivery)
    folder=delivery/'rollout/run-001'
    package.check_trace(folder/'session.jsonl')
    with package.readback_directory() as tmp:
        name=inspect(archive,Path(tmp))
        meta=runner.native.validate_all(delivery/'rollout',files['task.tar'],name)['run-001']
        runner.check_input(Path(tmp)/'pkg',folder,meta)
    need(meta['model']==runner.MODEL and meta['effort']==runner.EFFORT and meta['tool_calls']>0 and
         meta['harbor_version']=='0.23.0' and meta['eval']['agent']=='submission','wrong solver')
    runner.compare(meta,meta['eval'])
    cases=meta['test_results']
    passed=meta['passed']
    with package.readback_directory() as tmp:
        manifest,tree=runner.unpack_workspace(folder/'submission.tar.gz',Path(tmp)/'submitted',
                                                        runner.PERMITTED,name,files['task.tar'])
        need(tree=={'/workspace':meta['workspace_sha256']} and manifest['task_checksum']==meta['task_checksum'] and
             manifest['trial']==meta['trial'],'different submission')
        if name.split('/')[-1].startswith('p19-10-'):
            pkg=package.unpack(archive,Path(tmp)/'source-check')
            package.check_source_outputs(pkg,Path(tmp)/'submitted/files/0')
        if name.split('/')[-1].startswith('p19-04-'):
            from . import observer
            pkg=package.unpack(archive,Path(tmp)/'reference-check')
            observer.check_submission(Path(tmp)/'submitted/files/0',sha(pkg/'environment/workspace/executable'))
    return dict(task=name,archive=files['task.tar'],trial=meta['trial'],replay=meta['eval']['trial'],
                reward=meta['reward'],cases=len(cases),passed=passed,files=files)


def replay(archive,submission,private):
    archive=archive.absolute()
    submission=submission.absolute()
    folder=private.absolute()
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    name=inspect(archive)
    binding=dict(task_name=name,archive_sha256=sha(archive))
    _,meta=runner.execute(archive,folder/'eval',binding,harbor.version(),submission=submission)
    if (submission.parent/'verify.json').exists():
        expected=runner.native.validate(submission.parent,binding['archive_sha256'],name)
        runner.compare(expected,meta)
        need(meta['trial']!=expected['eval']['trial'],'old trial was reused')
    return meta
