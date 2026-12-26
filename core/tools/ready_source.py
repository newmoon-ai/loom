"""Offline admission guard. The batch controller and publisher additionally check routed READY and receipts."""
import re,sys,json,hashlib
from pathlib import Path
import os
def trusted_root(name):
    value=os.environ.get(name)
    if not value:
        raise ValueError("unset trusted source")
    path=Path(value)
    if not path.is_absolute() or path!=path.resolve(strict=True) or not path.is_dir():
        raise ValueError("invalid root")
    return path
def load(p):
    if p.resolve()!=p or not p.is_file():raise ValueError(p.name)
    return json.loads(p.read_bytes())
def eligible(l,rid,lane):
    if l.resolve()!=l: return 'NO:LINK'
    try:
        m=load(l/'intake.json')
        if m.get('upstream_status')!='READY':return 'NO:QA' if m.get('upstream_status')=='qa' else 'NO:INTAKE'
        if not (l.parent.name=='lines' and l.parents[1].name==lane[:2] and l.parents[2].name=='lanes' and l.parents[3].name=='production' and l.parents[4].name=='go'):return 'NO:LANE'
        if not re.fullmatch(r'[a-zA-Z0-9._-]+__[a-zA-Z0-9._-]+',rid) or '..' in rid:return 'NO:REPO'
        if m['pipeline']!=lane or not re.fullmatch(r'(?:0[1-9]|10)-[a-z-]+',lane):return 'NO:PIPELINE'
        if not re.fullmatch('docker/'+re.escape(rid)+r'_V\d+_\d{8}',m['docker']):return 'NO:ORIGIN'
        for key in ('archive_sha256','handbook_sha256','origin_sha256'):
            if not re.fullmatch('[a-f0-9]{64}',m[key]):return 'NO:DIGEST'
        for key in ('manifest_digest','config_digest'):
            if not re.fullmatch('sha256:[a-f0-9]{64}',m[key]):return 'NO:DIGEST'
        PUBLIC=trusted_root("LOOM_RELEASE_ROOT")
        INBOX=trusted_root("LOOM_READY_INBOX")
        q,=(PUBLIC/m['docker']).glob('*/task.json')
        d=load(q)
        if q.parent!=PUBLIC/d['task'] or q.parent.joinpath('withdrawn.json').exists():return 'NO:WITHDRAWN'
        if not (d['docker']==m['docker'] and d['repo_id']==rid and d['purpose']=='preview' and d['state']=='READY' and hashlib.sha256(q.read_bytes()).hexdigest()==m['origin_sha256']):return 'NO:ORIGIN'
        if any(m[k]!=d[k] for k in ('manifest_digest','config_digest')):return 'NO:IMAGE'
        if m['archive_sha256']!=d['files']['image.tar.gz']['sha256'] or m['handbook_sha256']!=d['files']['HANDBOOK.md']['sha256']:return 'NO:ASSETS'
        key=Path(m['docker']).name+'.json'
        ready=load(INBOX/key)
        routed=load(INBOX.parent/'routed'/key)
        if not (ready['docker']==routed['docker']==d['docker'] and ready['id']==routed['image']==m['config_digest'] and ready['repo']==rid and ready.get('manifest_digest',m['manifest_digest'])==m['manifest_digest']):return 'NO:TICKET'
        if lane not in routed['queued'] or routed['routes'][lane] not in ('TRY','OK'):return 'NO:ROUTE'
        return 'YES'
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError,RuntimeError):return 'NO:UNVERIFIED'
def display(path):
    l=Path(path).absolute()
    try:
        val=eligible(l,(l/'REPO_ID').read_text().strip(),load(l/'intake.json')['pipeline'])
    except (OSError,ValueError,TypeError,KeyError):return 'NO:INTAKE'
    if (l/'STOP').exists():return 'NO:STOP'
    if val!='YES':return val
    if (l/'PUBLISH-HOLD').exists():return 'NO:HOLD'
    if (l/'BUCKET-READY').exists():return 'PUBLISHED'
    return 'YES' if (l/'DELIVERED').is_file() else 'PENDING:TASK'
if __name__=='__main__':
    s=eligible(Path(sys.argv[1]),sys.argv[2],sys.argv[3])
    print(s)
    sys.exit(0 if s=='YES' else 4)
