"""Read back independent Docker measurements. Neither rebuild nor launch a model."""
from pathlib import Path
import datetime
import json
import os
import re
import tempfile

from . import consumer,package,receiver,runner,toolchains,lanes
from .package import need,read,sha

RUN='rollout/run-001/'
ARMS=('submission','oracle','nop')


def text(path):
    sha(path)
    return path.read_text().strip()


def build_record(path,stamp,identity,require_load):
    data=read(path/'receiver.json')
    image=data['image']
    need(sha(path/'receiver.json')==stamp['built'] and data['task']=='terminal-bench/'+stamp['task']
         and data['archive_sha256']==stamp['archive'] and re.fullmatch(r'sha256:[a-f0-9]{64}',image)
         and image==text(path/'id') and data['metadata']==sha(path/'meta.json')
         and image==read(path/'meta.json')['containerimage.config.digest']
         and data['build']==sha(path/'build.log'),'unbound receiver build')
    need(data['loaded'] is True and data['started'] is True and data['no_cache'] is True
         and type(data['user']) is int and data['user']==2000,'build, load or startup not verified')
    settings=toolchains.settings(identity['toolchain'])
    public=data['public_pull']
    need(type(public) is bool and data['toolchain']==identity['toolchain']
         and data['public_index']==settings['pin']==identity['base']
         and data['base_resolution']==('public-digest' if public else 'verified-cache')
         and data.get('runtime')==toolchains.runtime_proof(settings,public)
         and data['parent_config']==(None if public else settings['config'])
         and data['git']==identity['git'] and type(data['git']['files']) is int,
         'wrong public parent or initial workspace')
    trip=data.get('roundtrip')
    if require_load or 'roundtrip' in data:
        need(isinstance(trip,dict) and trip['image']==image and type(trip['layers']) is int
             and trip['layers']>0 and re.fullmatch('[a-f0-9]{64}',trip['temporary_archive_sha256'])
             and trip['load']==sha(path/'load.log') and trip['save']==sha(path/'save.log')
             and 'Loaded image ID: '+image in text(path/'load.log').splitlines()
             and not any(path.glob('*/image.tar')),'independent save and load not verified')
    return data


def observation(path,arm,pointer,kind='binary',*,verified_pkg=None):
    result=read(path/'observed.json')
    need(sha(path/'observed.json')==pointer['evidence'] and
         all(type(pointer[k])==type(result[k]) and pointer[k]==result[k] for k in ('passed','tests','reward')),
         'arm summary changed')
    steps=[json.loads(line) for line in text(path/'docker.steps.jsonl').splitlines()]
    names=[s['step'] for s in steps]
    need(all(type(s['exit_code']) is int and s['exit_code']==0 for s in steps)
         and names[:1]==['run'] and names[-1:]==['stop'] and names.count('run')==names.count('stop')==1
         and names.count('/tests/test.sh')==1 and names.count('/solution/solve.sh')==int(arm=='oracle')
         and (arm!='oracle' or names.index('/solution/solve.sh')<names.index('/tests/test.sh')),
         'missing, repeated or failed Docker step')
    from . import receiver_inputs,receiver_restore
    receiver_restore.validate(arm,result,names,proof=path)
    receiver_inputs.validate(path,arm,result,names,verified_pkg=verified_pkg)
    verifier=path/'verifier'
    reward=receiver.read_score(verifier,kind)
    raw=runner.checked_cases(path,reward,kind)
    need(reward==result['reward'] and result['verifier_log']==sha(verifier/'verifier.log')
         and result['empty_anonymous_volume'] is (arm=='submission' and 'workspace_layer' not in result)
         and all(value==result[key] for key,value in raw.items()),'raw scores changed')
    return result


def confirm(proof,identity,expected,*,require_load=True,controls=None):
    """Use a verified package identity, score and optionally the private original controls."""
    child=proof/'match.json'
    digest=sha(child)
    stamp=read(child)
    name=identity['task']
    files=identity['files']
    need(stamp['task']==name and stamp['technical'] is False
         and stamp['files']==files and stamp['archive']==files['task.tar']==expected['archive_sha256']
         and stamp['submission']==files[RUN+'submission.tar.gz'] and set(stamp['arms'])==set(ARMS),
         'old version, sample, incomplete arms or changed delivery')
    when=datetime.datetime.fromisoformat(stamp['at'])
    need(when.utcoffset() is not None,'receipt has no timezone')
    build=build_record(proof/'build',stamp,identity,require_load)
    arms={arm:observation(proof/arm,arm,stamp['arms'][arm],lanes.by_name(name)) for arm in ARMS}
    receiver.check_results(arms,expected,build)
    if controls is not None:
        for arm in ('oracle','nop'):
            record=controls[arm]
            need(record['valid'] is True and record['archive_sha256']==stamp['archive']
                 and all(arms[arm][k]==record[k] for k in ('test_results','passed','failed','reward','tests')),
                 'different control measurements for '+arm)
    need(sha(child)==digest,'receipt changed during verification')
    return dict(receipt=digest,at=stamp['at'],image=build['image'],public_pull=build['public_pull'],
                roundtrip='roundtrip' in build,containers=[arms[k]['container'] for k in ARMS])


def recheck(archive,proof,*,require_load):
    """Portable read-only comparison. Treat the actual delivered files as authoritative."""
    archive=Path(archive).absolute()
    folder=archive.parent
    proof=Path(proof).absolute()
    need(archive.name=='task.tar' and proof.resolve()==proof and not proof.is_relative_to(folder),
         'expected an external receipt and the delivered task.tar')
    source=consumer.audit(folder)
    need(source['task']=='terminal-bench/'+folder.name,'different task directory')
    verify=folder/RUN/'verify.json'
    expected=read(verify)
    with tempfile.TemporaryDirectory() as tmp:
        pkg=package.unpack(archive,Path(tmp))
        lang=toolchains.selected(pkg)
        identity=dict(task=folder.name,files=source['files'],toolchain=lang,
                      base=toolchains.settings(lang)['pin'],git=package.git_proof(pkg/'environment/workspace'))
    value=confirm(proof,identity,expected,require_load=require_load)
    from p19_emit import file_set
    need(file_set(folder)==identity['files'],'delivery changed during inspection')
    return value


def qualify(root,series,items):
    """Preserve admissions and all prior failures. Require every current-format match to agree."""
    from p19_emit import file_set
    need(series.resolve()==series and series.is_dir() and not series.is_relative_to(root/'local-results'),
         'private receiver root required')
    owners={}
    for row in items:
        if not row['accepted']:continue
        row.update(exported=True,accepted=False,stage='receiver_pending')
        try:
            name=row['task']
            folder=root/'local-results'/row['adapter']/name
            trial=root/row['path']/'public-trials'/row['archive']
            controls=read(trial/'controls.json')
            answer=read(folder/RUN/'verify.json')
            reports=[]
            for f in sorted(series.glob('*/'+name+'/match.json')):
                stamp=read(f)
                if stamp['archive']!=row['archive']:continue
                # Historical probes without a four-file inventory or step journals are never
                # evidence of a complete run. Retain their identifiers for follow-up.
                if 'files' not in stamp or not any(os.path.lexists(f.parent/a/'docker.steps.jsonl') for a in ARMS):
                    row.setdefault('incomplete_receipts',[]).append(f.parent.parent.name)
                    continue
                audit=confirm(f.parent,row,answer,controls=controls)
                audit['series']=f.parent.parent.name
                reports.append(audit)
            need(file_set(folder)==row['files'],'export changed during inspection')
            for report in reports:
                for cid in report['containers']:
                    if cid in owners:
                        owners[cid].update(stage='receiver_invalid',accepted=False,error='repeated receiver container')
                        raise ValueError('repeated receiver container')
                    owners[cid]=row
            if reports:row.update(accepted=True,stage='delivered',receipts=reports)
        except Exception as exc:
            row.update(accepted=False,stage='receiver_invalid',error=type(exc).__name__+' '+str(exc)[:280])
    return items
