#!/usr/bin/env python3
"""Rebuild a Harbor task from source or verify an explicitly trusted v2 image. No model is used."""
from pathlib import Path
import argparse
import datetime
import hashlib
import tarfile
import tempfile
import json
import os
import re
import subprocess as sp
import sys
import tomllib
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
from workspace import docker_admission,package,toolchains
from workspace.package import need,sha,save


def resolve(key,offline):
    base=toolchains.settings(key)
    if offline:
        # Bind only the verified parent digests for this invocation. The Dockerfile and its build args are unchanged.
        package.cached(key)
        contexts=['--pull=false']
        for stage in toolchains.stages(base):
            contexts.extend(['--build-context',stage['pin']+'=docker-image://'+stage['alias']])
        return contexts
    return ['--pull']


def inspect_image(ref):
    command=['docker','image','inspect','--format','[{{json .Id}},{{json .Os}},{{json .Architecture}},{{json .RootFS.Layers}}]',ref]
    ident,system,arch,layers=json.loads(sp.check_output(command,text=True,timeout=180))
    need(ident==ref and (system,arch)==('linux','amd64') and layers,'loaded image identity or platform mismatch')
    return layers


def saved_image(path,expected):
    """Only our immediately saved, single, untagged image may be loaded."""
    with tarfile.open(path,'r:') as tar:
        manifest=json.load(tar.extractfile('manifest.json'))
        need(len(manifest)==1 and not manifest[0].get('RepoTags'),'unexpected image tags')
        item=manifest[0]
        config=tar.extractfile(item['Config']).read()
        need('sha256:'+hashlib.sha256(config).hexdigest()==expected,'different saved image')
        layers=json.loads(config)['rootfs']['diff_ids']
        need(layers and len(layers)==len(item['Layers']),'incomplete saved image')
        return layers


def load_roundtrip(image,proof,layers):
    """Use docker image load on an ephemeral tar. Never create or move a tag."""
    with tempfile.TemporaryDirectory(dir=proof) as tmp:
        path=Path(tmp)/'image.tar'
        with (proof/'save.log').open('xb') as f:
            sp.run(['docker','image','save','--output',path,image],stdout=f,stderr=sp.STDOUT,
                   check=True,timeout=1800)
        need(saved_image(path,image)==layers,'saved rootfs mismatch')
        digest=sha(path)
        with (proof/'load.log').open('x+b') as f:
            docker_admission.run(['docker','image','load','--input',path],f,timeout=1800)
        need(image in (proof/'load.log').read_text() and inspect_image(image)==layers,
             'docker load or loaded image identity mismatch')
        return dict(image=image,temporary_archive_sha256=digest,layers=len(layers),
                    load=sha(proof/'load.log'),save=sha(proof/'save.log'))


def reference(archive):
    """An untrusted standalone tar may declare a local tag. We never pull or run it here."""
    with tarfile.open(archive,'r:') as data:
        info=data.getmember('pkg/task.toml')
        need(info.isfile() and 0<info.size<1024**2,'unexpected task configuration')
        return tomllib.loads(data.extractfile(info).read().decode())['environment'].get('docker_image')


_MISSING_JOB = re.compile(
    rb'ERROR: failed to build: NotFound: forwarding Ping: no such job ([a-z0-9]{25})\n')
_REBUILD = b'Offline receiver: missing BuildKit job, same inputs, one new build\n'


def _build(cmd, proof, env, *, local_roundtrip, unchanged):
    """Retry only isolated pre-start BuildKit refusals, never a partial build."""
    with (proof/'build.log').open('x+b') as log:
        expected = b''
        lost = set()
        for wait in (10, 45, None):
            try:
                docker_admission.run(cmd, log, env=env, timeout=3600)
                return
            except sp.CalledProcessError as exc:
                if not local_roundtrip or exc.returncode != 1 or exc.cmd != cmd or wait is None:
                    raise
                log.flush()
                def intact(data):
                    return (os.path.samestat((proof/'build.log').lstat(), os.fstat(log.fileno()))
                            and os.fstat(log.fileno()).st_nlink == 1
                            and not any(os.path.lexists(proof/name) for name in ('id', 'meta.json'))
                            and os.pread(log.fileno(), len(data)+1, 0) == data)

                # Only one exact line per attempt. Require different BuildKit
                # job IDs, the entire prefix and the same verified inputs.
                part = os.pread(log.fileno(), 129, len(expected))
                match = _MISSING_JOB.fullmatch(part)
                if (not match or match[1] in lost or not intact(expected+part)
                        or not unchanged()):
                    raise
                lost.add(match[1])
                expected += part
                time.sleep(wait)
                if not unchanged() or not intact(expected):
                    raise
                log.seek(0, os.SEEK_END)
                log.write(_REBUILD)
                log.flush()
                expected += _REBUILD


def receive(archive,proof,offline,roundtrip=False,*,image_ref=None):
    archive,proof=archive.absolute(),proof.absolute()
    need(proof.resolve()==proof and not proof.exists(),'use a new private evidence directory')
    digest=sha(archive)
    proof.mkdir(parents=True,mode=0o700)
    if image_ref is None:image_ref=reference(archive)
    pkg=package.unpack(archive,proof/'unpacked',image_ref=image_ref)
    before=package.check(pkg,image_ref=image_ref)
    cfg=tomllib.loads((pkg/'task.toml').read_text())
    context=pkg/'environment'
    key=toolchains.selected(pkg)
    base=toolchains.settings(key)
    recipe=(context/'Dockerfile').read_text()
    need(all(stage['pin'] in recipe for stage in toolchains.stages(base)),'missing official index digest')
    resolution=resolve(key,offline)
    cmd=['docker','buildx','build','--progress=plain','--network=none','--no-cache','--load',
         '--platform','linux/amd64','--iidfile',str(proof/'id'),'--metadata-file',str(proof/'meta.json'),
         *resolution,str(context)]
    env=dict(os.environ,DOCKER_BUILDKIT='1',BUILDX_METADATA_PROVENANCE='min')
    def unchanged():
        return (sha(archive)==digest and package.check(pkg,image_ref=image_ref)==before
                and resolve(key,offline)==resolution)

    _build(cmd,proof,env,local_roundtrip=offline and roundtrip,unchanged=unchanged)
    image=(proof/'id').read_text().strip()
    need(re.fullmatch(r'sha256:[a-f0-9]{64}',image),'no image loaded')
    layers=inspect_image(image)
    if offline:
        parent=inspect_image(package.cached(key))
        need(layers[:len(parent)]==parent,'loaded image missing verified parent layers')
    transport=load_roundtrip(image,proof,layers) if roundtrip else None
    git=package.check_image(image)
    need(git==package.git_proof(context/'workspace') and digest==sha(archive) and before==package.check(pkg,image_ref=image_ref),
         'loaded tree or inputs differ')
    receipt=dict(at=datetime.datetime.now().astimezone().isoformat(timespec='seconds'),task=cfg['task']['name'],
                 archive_sha256=digest,toolchain=key,public_index=base['pin'],build=sha(proof/'build.log'),
                 metadata=sha(proof/'meta.json'),parent_config=base['config'] if offline else None,
                 public_pull=not offline,base_resolution='verified-cache' if offline else 'public-digest',
                 no_cache=True,loaded=True,started=True,user=2000,image=image,git=git)
    if 'runtime' in base:receipt['runtime']=toolchains.runtime_proof(base,not offline)
    if transport:receipt['roundtrip']=transport
    save(proof/'receiver.json',receipt)
    return receipt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('--proof',type=Path,required=True)
    parser.add_argument('--verify-delivery',action='store_true',
                        help='check all four original files or all eight release files and run the reference, no-op and recorded submission independently')
    parser.add_argument('--roundtrip',action='store_true',help='also run image save/load via a temporary untagged image tar')
    choice=parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--load-v2',action='store_true',
                        help='load a trusted v2 image and run all three arms, without building')
    choice.add_argument('--offline',action='store_true',help='resolve the public digest to its verified station cache')
    choice.add_argument('--public',action='store_true',help='use the published Dockerfile on a connected builder')
    choice.add_argument('--recheck',action='store_true',
                        help='only inspect an existing three-arm receipt against the delivered files')
    args=parser.parse_args()
    folder=args.archive.absolute().parent
    package_v2=any(os.path.lexists(folder/n) for n in ('task.json','image.tar.gz'))
    if args.load_v2 and (not args.verify_delivery or not package_v2 or args.roundtrip):
        parser.error('--load-v2 requires --verify-delivery and an eight-file directory, without --roundtrip')
    if (args.verify_delivery or args.recheck) and args.archive.name!='task.tar':
        parser.error('expected task.tar')
    if args.recheck:
        if args.verify_delivery:parser.error('--recheck does not start a build or run')
        if package_v2:
            from workspace.release import recheck
            record=recheck(folder,args.proof.absolute())
        else:
            from workspace.receipts import recheck
            record=recheck(args.archive,args.proof,require_load=args.roundtrip)
    elif args.verify_delivery and package_v2:
        from workspace.release import exercise
        record=exercise(folder,args.proof.absolute(),builder=None if args.load_v2 else receive,
                        offline=args.offline,roundtrip=args.roundtrip)
    elif args.verify_delivery:
        from workspace.receiver import verify_delivery
        record=verify_delivery(args.archive,args.proof,receive,offline=args.offline,roundtrip=args.roundtrip)
    else:
        record=receive(args.archive,args.proof,args.offline,args.roundtrip)
    print(json.dumps(record,sort_keys=True))


if __name__=='__main__':main()
