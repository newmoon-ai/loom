"""Pin a progress audit to the installed v2 tasks present at its start."""
from pathlib import Path
import datetime
import stat
import tempfile

from . import release_archive as arc
from .package import need,sha,read


def stamp(path,directory=False):
    st=path.lstat()
    good=(stat.S_ISDIR(st.st_mode) if directory else
          stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_size>0)
    need(good and path.resolve()==path,'unexpected file in delivery scope')
    return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns


def manifest(path):
    names=set(arc.ALL)|{'rollout','rollout/run-001'}
    need(path.resolve()==path and path.is_dir() and
         {p.relative_to(path).as_posix() for p in path.rglob('*')}==names,
         'wrong v2 layout in progress audit')
    return {f:stamp(path/f,f not in arc.ALL) for f in names|{''}}


def markers(root,r):
    line=root/r['path']
    return tuple(stamp(f) for f in (line/'READY',line/'DELIVERED',line/'gates/accepted.json',
                                    root/'acceptance'/r['adapter']/(r['task']+'.json')))


def start(root,folder,records):
    """Only later arrivals may be deferred. Never omit or change an admitted identity."""
    folder=Path(folder).absolute()
    need(folder.resolve()==folder and folder.is_dir(),'ordinary delivery root required')
    started=datetime.datetime.now().astimezone().isoformat()
    tasks={r['task']:r for r in records}
    names={f.name for f in folder.iterdir()}
    need(names and names<=set(tasks),'empty or unknown delivery scope')
    entries={}
    for k in sorted(names):
        p=folder/k
        state=manifest(p)
        key=sha(p/'task.json')
        card=read(p/'task.json')
        need(card.get('schema')==arc.FORMAT and card.get('task_id')==k,'wrong v2 identity')
        entries[k]=dict(archive=card['signed_task_sha256'],card=key,
                        markers=markers(root,tasks[k]),state=state)
    return dict(directory=folder,started=started,entries=entries,identity=stamp(folder,True)[:2])


def check_one(folder,key,item,row):
    """Compare the inverse projection and original quartet; image loading has a separate receipt."""
    from . import release
    path=folder/key
    need(row['accepted'] and row['archive']==item['archive'] and
         row.get('receipts') and sha(path/'task.json')==item['card'],'unverified installed task '+key)
    with tempfile.TemporaryDirectory(prefix='scope-') as tmp:
        result,_=release.validate(path,Path(tmp),scan=False)
    source=result['source']
    need(result['task']==key and source['archive']==row['archive'] and source['files']==row['files'],
         'installed release does not match signed source '+key)
    return dict(task=key,archive=row['archive'],files=result['files'])


def finish(root,scope,rows):
    """An incomplete or replaced installed row invalidates the report, including late withdrawal."""
    folder=scope['directory']
    entries=scope['entries']
    need(len(rows)==len({r['task'] for r in rows}) and
         {r['task'] for r in rows if r['accepted']}==set(entries),'incomplete release scope')
    by={r['task']:r for r in rows}
    checked=[check_one(folder,k,item,by[k]) for k,item in entries.items()]
    for k,item in entries.items():
        row=by[k]
        need(item['state']==manifest(folder/k) and item['markers']==markers(root,row) and
             not (root/'acceptance/qa'/k/(row['archive']+'.json')).exists(),
             'installed task changed during progress audit '+k)
    end={f.name for f in folder.iterdir()}
    need(stamp(folder,True)[:2]==scope['identity'] and set(entries)<=end<=set(by),
         'delivery scope changed during progress audit')
    return dict(mode='installed_at_start',started=scope['started'],tasks=checked,
                arrived_after_start=sorted(end-set(entries)),complete=len(checked)==len(rows))
