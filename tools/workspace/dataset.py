"""Opt-in training-data review. Never edit or remove upstream notices."""
import re
from .package import need,sha,read


DECLARED=re.compile(r'(?i)benchmark\s+data\s+should\s+never\s+appear\s+in\s+training\s+corpora|'
    r'(?:harbor|terminal[- ]bench|loom)[- ]canary(?=\W|$)|do[- ]not[- ]train\b|'
    r'not (?:intended|permitted|licensed) for (?:use in )?(?:training|machine learning)|'
    r'(?:evaluation artifact|benchmark task|evaluation use) only\b|internal benchmark construction')


def conflicts(pkg):
    found=[]
    for path in sorted(pkg.rglob('*')):
        if not path.is_file():continue
        rel=path.relative_to(pkg).as_posix()
        raw=path.read_bytes()
        if b'\x00' in raw[:512]:continue
        if not any(w in raw.lower() for w in (b'train',b'canary',b'machine learning',b'benchmark',b'evaluation')):continue
        for n,s in enumerate(raw.decode('utf-8','replace').splitlines(),1):
            if DECLARED.search(s):
                found.append({'file':rel,'line':n,'sha256':sha(path)})
                break
    return found


def addendum(line,authority=None):
    """Bind later operator correspondence without rewriting the original review."""
    note=line/'in/source-addendum.md'
    policy=line/'in/dataset-review.json'
    present=note.exists() or note.is_symlink()
    if authority is not None:
        record=authority/'acceptance/dataset-addenda'/(line.name+'.json')
        registered=record.exists() or record.is_symlink()
        need(registered==present,'dataset addendum missing at source or authority')
        if registered:
            meta=read(record)
            need(meta['task']==line.name and meta['review_sha256']==sha(policy)
                 and meta['notice_sha256']==sha(note) and isinstance(meta['reviewer'],str)
                 and meta['reviewer'].strip(),'different dataset addendum or review')
    if not present:
        return None,None
    key=sha(note)
    text=note.read_text(encoding='utf-8').strip('\n')
    need(policy.is_file() and text.strip() and '\x00' not in text,'invalid dataset addendum')
    return key,text


def require_notice(text,note):
    if note is not None:
        need('\n'+note+'\n' in '\n'+text.replace('\r\n','\n')+'\n',
             'include the registered in/source-addendum.md intact in LICENSE.md')


def source(policy,line,archive):
    previous=policy['prior_archive']
    need(policy['task']==line.name and policy['use']=='training' and policy['intake']==sha(line/'intake.json'),
         'different source review required')
    if policy.get('schema')=='p19-first-review/v1':
        intake=read(line/'intake.json')
        need(previous is None and policy['reference_version'] is None and
             policy.get('reference_inventory') is None and
             policy['source_commit']==intake['commit'] and
             policy['source_archive_sha256']==intake['archive_sha256'] and
             all(isinstance(policy.get(k),str) and re.fullmatch('[a-f0-9]{64}',policy[k])
                 for k in ('source_archive_sha256','source_policy_sha256','source_origin_sha256','reviewed_licenses')),
             'different initial source evidence')
    else:
        need(isinstance(previous,str) and re.fullmatch('[a-f0-9]{64}',previous) and archive!=previous,
             'different revision and source review required')
    notices=policy['preserve']
    need(isinstance(notices,dict) and policy['source_reviewed'] is True and policy['reviewer'].strip(),
         'review source and dependency notices before issuing a permit')
    return notices


def check(pkg,line,archive=None,*,authority=None):
    """This gate detects unresolved notices. It is not a license grant or a legal opinion."""
    _,note=addendum(line,authority)
    flag=line/'in/dataset-review.json'
    if authority is not None:
        record=authority/'acceptance/dataset'/(line.name+'.json')
        if any(f.exists() or f.is_symlink() for f in (record,flag)):
            need(record.is_file() and flag.is_file() and sha(record)==sha(flag),'dataset authority mismatch')
    if not flag.exists() and not flag.is_symlink():return
    sha(flag)
    policy=read(flag)
    notices=source(policy,line,archive)
    for key,h in notices.items():
        path=pkg/key
        need(path.resolve()==path and path.is_relative_to(pkg) and key.startswith(('environment/workspace/','tests/','solution/'))
             and sha(path)==h,'prior license or attribution changed: '+key)
    license_file=pkg/'LICENSE.md'
    text=license_file.read_text(encoding='utf-8')
    require_notice(text,note)
    intake=read(line/'intake.json')
    need(intake['commit'] in text and intake['repo'].replace('__','/',1).casefold() in text.casefold(),
         'retain source repository and intake commit, separately from any historical starting revision')
    added=policy.get('additional_notices',[])
    need(isinstance(added,list) and all(isinstance(z,str) and z.strip() and z in text for z in added),
         'missing dependency notice')
    conflict=conflicts(pkg)
    need(not conflict,'unresolved usage notice, review provenance; never remove third-party terms: '+str(conflict[:1]))
