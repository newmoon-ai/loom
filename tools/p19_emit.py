#!/usr/bin/env python3
"""Verify final evidence and copy precisely the four requested files, with no station files."""
from pathlib import Path
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
import re
import shutil
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
import p19_author
from workspace import evidence,package,trial
from workspace.package import need,read,sha,save

D='rollout/run-001/'
FILES=('task.tar',D+'session.jsonl',D+'submission.tar.gz',D+'verify.json')


def file_set(folder):
    need(folder.resolve()==folder and folder.is_dir() and
         {p.relative_to(folder).as_posix() for p in folder.rglob('*')}==set(FILES)|{'rollout','rollout/run-001'},
         'delivery requires only the archive and three files in run-001')
    return {f:sha(folder/f) for f in FILES}


def root_for(line):
    lanes=line.parents[2]
    return (lanes.parent.parent if re.fullmatch(r'wave(?:[2-9]|[1-9][0-9]+)',lanes.parent.name) else lanes.parent).parent


def retire_pair_hold(line,archive):
    """Remove only our projection, after a new export succeeded."""
    flag=line/'PAIR-PAUSE'
    if not os.path.lexists(flag):return
    try:
        original=flag.lstat()
        if flag.resolve()!=flag or not flag.is_file() or original.st_nlink!=1 or original.st_size>4096:return
        x=read(flag)
        if (not isinstance(x,dict) or x.get('task')!=line.name or x.get('archive')!=archive
            or not re.fullmatch('[a-f0-9]{64}',str(x.get('pair')))):return
        record=root_for(line)/'acceptance/pair-history'/line.name/x['pair']/'pause.json'
        if sha(record)!=x.get('history_sha256'):return
        prev=read(record)
        if set(x)!={'task','archive','peer','peer_archive','issue','pair','history_sha256'}:return
        if any(x[k]!=prev[k] for k in x if k!='history_sha256'):return
        if os.path.samestat(original,flag.lstat()):
            flag.unlink()
    except (OSError,ValueError,TypeError,KeyError,RecursionError):
        return


def observed_cases(line,record,citations):
    """Match the reviewer's examples to signed results. Shared generic names are fine."""
    _,where=p19_author.paths(line,record['version'])
    verify=where/'payload'/D/'verify.json'
    need(record['task']==line.name and sha(verify)==record['verify'],'pair measurement changed')
    data=read(verify)
    rows=data['test_results']
    names={r['name'] for r in rows}
    need(data['task_name']=='terminal-bench/'+line.name and data['valid'] is True and
         data['archive_sha256']==record['archive'] and len(rows)==len(names)==record['tests'] and
         isinstance(citations,list) and citations and
         all(isinstance(s,str) and s.strip() and s in names for s in citations),
         'cite observed test names from each signed archive')


def family(line,info):
    suffix=info.get('variant','')
    need(not suffix or (re.fullmatch(r'-q[0-9]{2}',suffix) and line.name.endswith(suffix)),
         'variant name mismatch')
    key=line.name.removesuffix(suffix)
    need(re.fullmatch(r'p19-(?:0[1-9]|10)-[a-z0-9._-]+',key),'invalid primary name')
    return key


@contextmanager
def publication_lock(line,info):
    """Make sibling discovery and the export commit atomic relative to other siblings."""
    root=root_for(line)
    path=root/'acceptance/export-locks'/(family(line,info)+'.lock')
    need(path.resolve()==path,'unsafe lock path')
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        yield


def group_lines(root,info,primary):
    """Include the primary from any batch and every sibling already in the delivery tree."""
    lane=info['pipeline']
    base=root/'local'
    waves=[base]+[p for p in base.glob('wave*') if re.fullmatch(r'wave(?:[2-9]|[1-9][0-9]+)',p.name)]
    dirs=[p/'lanes'/lane[:2]/'lines' for p in waves]
    pattern=primary+'-q[0-9][0-9]'
    members={p.name for p in (root/'local-results'/lane).glob(pattern)}
    members.update(p.stem for p in (root/'acceptance'/lane).glob(pattern+'.json'))
    members.update(p.parent.name for d in dirs for p in d.glob(pattern+'/DELIVERED'))
    group={}
    for name in sorted(members|{primary}):
        possible=[d/name for d in dirs if os.path.lexists(d/name)]
        need(len(possible)==1 and possible[0].is_dir() and possible[0].resolve()==possible[0],
             'expected a unique line for '+name)
        other=possible[0]
        # An unrelated repository can have a name ending in -qNN.
        intake=other/'intake.json'
        if name!=primary:
            manifest=read(intake)
            if not manifest.get('variant') and name=='p19-'+lane[:2]+'-'+manifest['repo'].lower():
                continue
            need(manifest['pipeline']==lane and manifest.get('variant')==name[len(primary):] and
                 'p19-'+lane[:2]+'-'+manifest['repo'].lower()==primary,'sibling intake mismatch')
        group[name]=other
    return group


def compare_reviews(other,info,left,right,data,*,retiring_primary=None):
    need(data['task']==right['task'] and data['peer']==left['task'] and
         data['archive']==right['archive'] and data['peer_archive']==left['archive']!=right['archive']
         and data['decision']=='independent' and
         all(isinstance(data[k],str) and data[k].strip() for k in ('scenario','behavior','tests','reviewer')),
         'pair review does not cover this archive')
    older=left if left['task']==other.name else right
    root=root_for(other)
    out=root/'local-results'/info['pipeline']/other.name
    need(older['task']==other.name and left['adapter']==right['adapter']==info['pipeline'] and
         (other/'DELIVERED').is_file() and not (other/'STOP').exists() and
         evidence.text(other/'DELIVERED')==f'i{older["round"]} {out} {older["archive"]}' and
         sha(out/'task.tar')==older['archive'] and sha(out/D/'verify.json')==older['verify'],
         'signed primary or sibling must be delivered and unchanged')
    if retiring_primary is None:
        trial.check_available(other,older['archive'])
    else:
        # Only pause_pair can audit the record that is being put on hold. Ordinary emission
        # and admission always call check_available. The secondary remains signed, unlisted.
        name,archive,finding_hash=retiring_primary
        finding=trial.review_record(other,older['archive'])
        need(older is left and name==other.name==left['task'] and right['task']==name+'-q02'
             and archive==left['archive'] and sha(finding)==finding_hash,'wrong retirement finding')
        note=read(finding)
        need(note['task']==name and note['archive']==archive,'different peer retirement')


def distinct(line,info,record,*,retiring_primary=None):
    """Check all newly required pairs. Pending variants do not block existing ones."""
    if not info.get('variant'):return True
    root=root_for(line)
    primary=family(line,info)
    registry=root/'acceptance/dedup'
    if not (registry/(line.name+'.json')).exists():return False
    need(record['task']==line.name,'mismatched review subject')
    for name,other in group_lines(root,info,primary).items():
        if name==line.name:
            need(other==line,'ambiguous review subject')
            continue
        lo,hi=sorted([line,other],key=lambda p:p.name)
        suffix='' if name==primary else '+'+lo.name[len(primary)+1:]
        note=registry/(hi.name+suffix+'.json')
        if not note.exists():return False
        previous=read(other/'gates/accepted.json')
        need(previous['task']==other.name,'mismatched review peer')
        data=read(note)
        left,right=(record,previous) if lo==line else (previous,record)
        compare_reviews(other,info,left,right,data,retiring_primary=retiring_primary)
        observed_cases(lo,left,data.get('peer_cases'))
        observed_cases(hi,right,data.get('variant_cases'))
    return True


def emit(line,info,n):
    tag=f'i{n}'
    version=evidence.text(line/'snap'/tag/'VERSION')
    pkg,dest=p19_author.paths(line,version)
    binding=package.verify(pkg,dest,info,line.name)
    record=evidence.final(line,n,version,binding,info)
    from workspace import dataset
    dataset.check(pkg,line,record['archive'],authority=root_for(line))
    if 'commit' in info:
        from workspace import provenance
        provenance.check(pkg,line,info,authority=root_for(line))
    need(read(line/'gates/accepted.json')==record and
         not (line/'STOP').exists() and (line/'PUBLISH-HOLD').is_file(),'unconfirmed line')
    trial.check_available(line,record['archive'])
    with publication_lock(line,info):
        return commit_export(line,info,record,dest,tag)


def commit_export(line,info,record,dest,tag):
    if not distinct(line,info,record):
        return 'PENDING_DEDUP'
    root=root_for(line)
    out=root/'local-results'/info['pipeline']/line.name
    need(out.resolve()==out,'unsafe output path')
    out.parent.mkdir(parents=True,exist_ok=True)
    src=dest/'payload'
    expect=file_set(src)
    package.check_trace(src/D/'session.jsonl')
    need(expect['task.tar']==record['archive'] and expect[D+'verify.json']==record['verify'],'payload changed')
    receipt=root/'acceptance'/info['pipeline']/(line.name+'.json')
    need(receipt.resolve()==receipt,'unsafe receipt')
    receipt.parent.mkdir(parents=True,exist_ok=True)
    with (line/'gates/export.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        need(read(line/'gates/accepted.json')==record and
             not (root/'acceptance/withdrawn'/line.name/record['archive']).exists(),
             'signed version was withdrawn while preparing the export')
        trial.check_available(line,record['archive'])
        if not out.exists():
            with tempfile.TemporaryDirectory(dir=receipt.parent) as tmp:
                stage=Path(tmp)/line.name
                (stage/'rollout/run-001').mkdir(parents=True)
                for rel in FILES:
                    shutil.copyfile(src/rel,stage/rel)
                    (stage/rel).chmod(0o644)
                for rel in ('','rollout','rollout/run-001'):(stage/rel).chmod(0o755)
                need(file_set(stage)==expect==file_set(src),'changed while copying')
                stage.rename(out)
        need(file_set(out)==expect,'different export already exists')
        trial.check_available(line,record['archive'])
        proof=dict(record,files=expect,publishable=False)
        if not receipt.exists():save(receipt,proof)
        need(read(receipt)==proof,'private receipt drift')
        mark=line/'DELIVERED'
        text=f'{tag} {out} {record["archive"]}\n'
        if not mark.exists():
            with mark.open('x') as f:f.write(text)
        need(mark.read_text()==text,'existing export points elsewhere')
        if info.get('variant'):retire_pair_hold(line,record['archive'])
    return 'DELIVERED'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('line',type=Path)
    args=parser.parse_args()
    line,info=p19_author.context(args.line)
    n=int(evidence.text(line/'IROUND'))
    print(emit(line,info,n))


if __name__=='__main__':main()
