"""V2 distribution is derived after signature. A v2 artifact can never authorize a solver attempt."""
import datetime
import os
import sys
from pathlib import Path
import tempfile

from . import consumer,isolation,package,receipts,receiver,runner
from . import release_archive as arc,release_docs as docs,release_image as images
from .package import need,sha,read,save


def build_docs(folder,pkg,source,iid,controls):
    digests={r:sha(folder/r) for r in arc.CONTENT}
    card=docs.card(folder,pkg,source,iid,digests,controls)
    docs_by_name={'task.json':arc.encoding(card),'README.md':docs.manual(card).encode(),
                  'SHA256SUMS':arc.checksums(digests).encode('ascii')}
    for name,value in docs_by_name.items():
        with (folder/name).open('xb') as f:f.write(value)
        digests[name]=sha(folder/name)
    return card,digests


def validate(folder,tmp,*,scan=True):
    """No Docker calls. Validate metadata, all eight files, the rollout and the inverse transformation."""
    files=arc.layout(folder)
    card=read(folder/'task.json')
    need(card['schema']==arc.FORMAT and (folder/'SHA256SUMS').read_bytes()==arc.checksums(files).encode(),
         'unsupported schema or checksum mismatch')
    ref=card['docker_image']
    iid=card['docker_image_id']
    source,pkg=arc.restore(folder,ref,tmp)
    from . import fixtures
    fixtures.check(folder)
    expected=docs.card(folder,pkg,source,iid,files,card['controls'])
    need(arc.encoding(expected)==(folder/'task.json').read_bytes() and
         docs.manual(expected).encode()==(folder/'README.md').read_bytes(),'incorrect task card or instructions')
    if scan:images.scan(folder/'image.tar.gz',ref,iid)
    return dict(task=folder.name,files=files,source=source,card=card),pkg


def assess(folder,pkg,proof,source,card,*,build=None,controls=None):
    """Replay the same submission, oracle and no-op against one chosen image. Never call a model."""
    ref=card['docker_image']
    iid=card['docker_image_id']
    verify=read(folder/arc.RUN/'verify.json')
    if build is None:
        image=images.load_image(folder/'image.tar.gz',ref,iid,card['image_sha256'],proof,
                                package.git_proof(pkg/'environment/workspace'))
        mode='docker-load'
    else:
        need(build['task']==source['task'] and build['archive_sha256']==card['task_sha256'] and
             build['git']==package.git_proof(pkg/'environment/workspace') and build['no_cache'] and
             build['loaded'] and build['started'],'wrong v2 build')
        image=build
        isolation.probe(build['image'],proof/'isolated.json',observation='observation_sha256' in build['git'])
        mode='force-build'
    man,tree=runner.unpack_workspace(folder/arc.RUN/'submission.tar.gz',proof/'answer',runner.PERMITTED,
                                     source['task'],source['archive'])
    need(man['task_checksum']==verify['task_checksum'] and man['trial']==source['trial'] and
         tree=={'/workspace':verify['workspace_sha256']},'signed answer changed')
    answer={'dir':proof/'answer/files/0','hash':tree['/workspace']}
    def report(arm,result):
        print(folder.name,mode,arm,result['passed'],'/',result['tests'],file=sys.stderr,flush=True)
        if arm!='submission':
            need(docs.score(result)==card['controls'][arm],'wrong documented control')
        if controls is not None:
            need(result['test_results']==controls[arm]['test_results'],'changed receiver case results')
    observations=receiver.replay_controls(pkg,image['image'],proof,answer,report)
    receiver.check_results(observations,verify,image)
    return dict(mode=mode,image=image,isolated=sha(proof/'isolated.json'),
                arms={k:dict(**docs.score(v),evidence=sha(proof/k/'observed.json')) for k,v in observations.items()})


def new_proof(proof,folder):
    need(proof.resolve()==proof and not proof.is_relative_to(folder) and
         not os.path.lexists(proof),'use an unused evidence directory outside the delivery')
    proof.mkdir(parents=True,mode=0o700)


def exercise(folder,proof,*,builder=None,offline=True,roundtrip=False):
    new_proof(proof,folder)
    # Only the persistent observations belong under proof. The inverse projection is disposable.
    with tempfile.TemporaryDirectory() as td:
        summary,pkg=validate(folder,Path(td),scan=builder is not None)
        card=summary['card']
        build=None
        if builder is not None:
            build=builder(folder/'task.tar',proof/'build',offline,roundtrip=roundtrip,image_ref=card['docker_image'])
        result=assess(folder,pkg,proof,summary['source'],card,build=build)
        need(arc.layout(folder)==summary['files'],'files changed during replay')
    save(proof/'delivery.json',dict(**summary,**result))
    return dict(task=folder.name,files=summary['files'],**result)


_RECEIVER_FILES=(
    'match.json',
    *('build/'+name for name in ('receiver.json','id','meta.json','build.log','save.log','load.log')),
    *(arm+'/'+name for arm in receipts.ARMS for name in
      ('observed.json','docker.steps.jsonl','verifier/reward.txt','verifier/ctrf.json','verifier/verifier.log')),
)


def _receiver_index(root):
    """Only copy original observations. Never import an answer tree, link, key, or runnable file."""
    need(root.resolve()==root and root.is_dir(),'expected private receiver directory')
    result={}
    for rel in _RECEIVER_FILES:
        path=root/rel
        need(path.resolve()==path and path.is_file() and path.stat().st_nlink==1,
             'unsafe receiver evidence')
        result[rel]=sha(path)
    for arm in receipts.ARMS:
        need(not os.path.lexists(root/arm/'verifier/invalid.json'),'invalid receiver observation')
        data=read(root/arm/'observed.json')
        need(not set(data).intersection(('workspace_layer','private_transfer','storage_fixture','signable',
             'workspace_import','workspace_readback','sealed_inputs')),'expected direct receiver evidence')
    return result


def _snapshot_receiver(original,proof,pin):
    from shutil import copyfile
    index=_receiver_index(original)
    need(index['match.json']==pin,'different pinned receiver')
    dst=proof/'verified-receiver'
    dst.mkdir(mode=0o700)
    for rel in _RECEIVER_FILES:
        f=dst/rel
        f.parent.mkdir(parents=True,exist_ok=True)
        copyfile(original/rel,f)
    need(_receiver_index(dst)==index==_receiver_index(original),'receiver changed during transfer')
    return package.digest(index)


def _verified_observations(folder,pkg,proof,source,card,image,pin,index):
    """Resolve the actual three-container run from its own immutable journal, never a second run."""
    from . import toolchains
    root=proof/'verified-receiver'
    before=_receiver_index(root)
    need(before['match.json']==pin and package.digest(before)==index,'changed receiver proof')
    lang=toolchains.selected(pkg)
    status=read(folder/arc.RUN/'verify.json')
    identity=dict(task=folder.name,files=source['files'],toolchain=lang,
                  base=toolchains.settings(lang)['pin'],git=package.git_proof(pkg/'environment/workspace'))
    checked=receipts.confirm(root,identity,status,require_load=True)
    need(checked['receipt']==pin and checked['roundtrip'] and
         checked['image']==image['image']==card['docker_image_id'] and image['tag']==card['docker_image'] and
         source['task']=='terminal-bench/'+folder.name and
         card['signed_task_sha256']==source['archive']==identity['files']['task.tar']==status['archive_sha256']
         and all(sha(folder/f)==identity['files'][f] for f in arc.ROLLOUT),
         'receiver proof does not match the delivered image, task or answer')
    arms=read(root/'match.json')['arms']
    obs={arm:read(root/arm/'observed.json') for arm in receipts.ARMS}
    need(all(docs.score(obs[k])==card['controls'][k] for k in ('oracle','nop'))
         and _receiver_index(root)==before,'receiver measurements changed')
    return arms,obs


def _reuse_controls(folder,pkg,proof,source,card,original,pin):
    # project + restore already verified both canonical archives and the signed quartet.
    # Load and inspect the actual tagged archive, including its layers, tree and isolation.
    index=_snapshot_receiver(original,proof,pin)
    image=images.load_image(folder/'image.tar.gz',card['docker_image'],card['docker_image_id'],
                            card['image_sha256'],proof,package.git_proof(pkg/'environment/workspace'))
    arms,_=_verified_observations(folder,pkg,proof,source,card,image,pin,index)
    return dict(mode='docker-load',image=image,isolated=sha(proof/'isolated.json'),arms=arms,
                controls_from=dict(method='verified-receiver-v1',match=pin,index=index))


def export(src,out,receipt,proof,*,existing_image=None):
    """Release a directly verified source. Complete all checks before the atomic rename."""
    need(out.name==src.name and out.resolve()==out and not os.path.lexists(out)
         and not out.is_relative_to(src) and not out.is_relative_to(receipt)
         and not proof.is_relative_to(out) and not proof.is_relative_to(receipt),
         'new delivery path required outside signed inputs')
    new_proof(proof,src)
    checked=receipts.recheck(src/'task.tar',receipt,require_load=True)
    pin=os.environ.get('LOOM_P19_VERIFIED_RECEIVER_SHA256')
    if pin is not None:
        need(existing_image is None and len(pin)==64 and pin==checked['receipt']
             and checked['roundtrip'] is True,'expected a pinned independent roundtrip')
    iid=checked['image']
    old={arm:read(receipt/arm/'observed.json') for arm in receipts.ARMS}
    controls={a:docs.score(old[a]) for a in ('nop','oracle')}
    out.parent.mkdir(parents=True,exist_ok=True)
    # Only the published files require a same-filesystem staging directory.
    # Respect TMPDIR for the two disposable extractions and their canonical copies.
    with tempfile.TemporaryDirectory(dir=out.parent) as temp, tempfile.TemporaryDirectory() as work:
        staging=Path(temp)/'out'/out.name
        ref,source,pkg=arc.project(src,staging,Path(work)/'repack',iid)
        dest=staging/'image.tar.gz'
        if existing_image is None:
            images.export_image(dest,ref,iid,proof)
        else:
            import shutil
            need(sha(existing_image) and images.installed(ref)==iid,'different local trusted image')
            shutil.copyfile(existing_image,dest)
            need(sha(existing_image)==sha(dest),'image copy changed')
        card,digests=build_docs(staging,pkg,source,iid,controls)
        summary,restored=validate(staging,Path(work)/'audit',scan=False)
        need(summary['source']==source and summary['card']==card and summary['files']==digests,
             'published and verified data differ')
        if pin is None:
            result=assess(staging,restored,proof,source,card,controls=old)
        else:
            result=_reuse_controls(staging,restored,proof,source,card,receipt,pin)
        need(arc.layout(staging)==digests and checked==receipts.recheck(src/'task.tar',receipt,require_load=True),
             'delivery or signed source changed during final checks')
        record=dict(**summary,**result,receipt=checked['receipt'],
                    at=datetime.datetime.now().astimezone().isoformat(timespec='seconds'))
        save(proof/'delivery.json',record)
        need(not os.path.lexists(out),'output already exists')
        staging.rename(out)
    return record


def recheck(folder,proof,*,scan=True):
    record=read(proof/'delivery.json')
    with tempfile.TemporaryDirectory() as td:
        summary,pkg=validate(folder,Path(td),scan=scan)
        need(all(arc.encoding(record[k])==arc.encoding(summary[k]) for k in summary),'release files changed')
        image=record['image']
        card=summary['card']
        isolated=read(proof/'isolated.json')
        need(sha(proof/'isolated.json')==record['isolated'] and isolated['image']==image['image'] and
             isolated['interfaces']==['lo'] and isolated['network']=='none' and
             isolated['privileged'] is False and isolated['user']=='2000:2000' and
             not isolated['mounts'],'incorrect runtime proof')
        if record['mode']=='docker-load':
            need(image['image']==card['docker_image_id'] and image['tag']==card['docker_image'] and
                 image['load']==sha(proof/'load.log') and image['isolation']==record['isolated'],
                 'incorrect loaded image binding')
        else:
            need(record['mode']=='force-build' and read(proof/'build/receiver.json')==image and
                 image['archive_sha256']==card['task_sha256'],'incorrect rebuild proof')
        if 'controls_from' in record:
            link=record['controls_from']
            need(record['mode']=='docker-load' and set(link)=={'method','match','index'} and
                 link['method']=='verified-receiver-v1' and link['match']==record['receipt']
                 and not any(os.path.lexists(proof/arm) for arm in receipts.ARMS),
                 'ambiguous control provenance')
            arms,obs=_verified_observations(folder,pkg,proof,summary['source'],card,image,link['match'],link['index'])
            need(arc.encoding(arms)==arc.encoding(record['arms']),'different receiver summary')
        else:
            need(not os.path.lexists(proof/'verified-receiver'),'missing control provenance')
            obs={arm:receipts.observation(proof/arm,arm,record['arms'][arm],card['judge'],
                                          verified_pkg=pkg) for arm in receipts.ARMS}
        receiver.check_results(obs,read(folder/arc.RUN/'verify.json'),image)
        need(all(docs.score(obs[k])==card['controls'][k] for k in ('oracle','nop')),'control evidence changed')
    return summary
