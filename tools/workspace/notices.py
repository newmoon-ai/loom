"""Independent, read-only accounting of upstream notices across a dataset revision."""
from pathlib import PurePosixPath
import hashlib
import re
import tarfile
from .package import need,read,sha,digest
from . import dataset

NOTICE = re.compile(r'(?i)^(?:licen[sc]es?|notice[s]?|copyright|copying|unlicense|patents|authors|'
                    r'third[-_ ]?party(?:[-_ ]?(?:notice|licen[sc]e)s?)?)(?:$|[-._ ])')
PACKAGE = re.compile(r'(?i)(?:\.tar(?:\.(?:gz|bz2|xz|zst))?|\.t(?:gz|xz)|\.crate|\.whl|\.zip|\.jar|\.gem)$')
TAG = re.compile(rb'(?m)\bSPDX-License-Identifier:[ \t]*([^\r\n]{1,512})')


def classify(name):
    """Include license collections whose members may be named after dependencies."""
    p=PurePosixPath(name)
    if name=='LICENSE.md':
        return 'task'
    if NOTICE.match(p.name) or any(t.lower() in ('licenses','licences','notices') for t in p.parts[:-1]):
        return 'notice'
    if PACKAGE.search(p.name):
        return 'bundle'
    return ''


def inventory(archive,expected,*,note=None):
    need(sha(archive)==expected,'source archive mismatch')
    seen=set()
    notices,bundles,spdx={},{},{}
    header=None
    with tarfile.open(archive,'r|') as stream:
        for member in stream:
            path=PurePosixPath(member.name)
            need(str(path)==member.name and path.parts and path.parts[0]=='pkg' and '..' not in path.parts
                 and (member.isdir() or member.isfile()) and member.name not in seen,'unexpected source member')
            seen.add(member.name)
            if member.isdir():
                continue
            need(len(path.parts)>=2,'expected a package document')
            name=path.relative_to('pkg').as_posix()
            kind=classify(name)
            with stream.extractfile(member) as f:
                # Archives are already sealed by the package validator. Never extract nested content.
                if kind=='bundle':
                    bundles[name]=hashlib.file_digest(f,'sha256').hexdigest()
                    continue
                need(member.size<=256*1024*1024,'oversized source member')
                raw=f.read()
            if kind=='task':
                header=hashlib.sha256(raw).hexdigest()
                if note is not None:
                    dataset.require_notice(raw.decode('utf-8'),note)
                continue
            if kind=='notice':
                notices[name]=hashlib.sha256(raw).hexdigest()
            if b'SPDX-License-Identifier:' in raw:
                spdx[name]=sorted(hashlib.sha256(v.strip()).hexdigest() for v in TAG.findall(raw))
    need(header and sha(archive)==expected,'missing task license or concurrent archive change')
    return dict(archive=expected,header=header,notices=notices,bundles=bundles,spdx=spdx)


def changes(before,after):
    """Surface same-content relocations but never infer a transfer of rights."""
    result={}
    for category in ('notices','bundles','spdx'):
        a,b=before[category],after[category]
        removed=sorted(a.keys()-b.keys())
        additions=sorted(b.keys()-a.keys())
        changed=sorted(k for k in a.keys()&b.keys() if a[k]!=b[k])
        result[category]=dict(previous=len(a),current=len(b),removed=removed,added=additions,changed=changed,
                              relocated=[dict(previous=n,candidates=[k for k in additions if b[k]==a[n]])
                                         for n in removed if any(b[k]==a[n] for k in additions)])
    return result


def compare(root,row):
    task=row['task']
    line=root/row['path']
    record=root/'acceptance/dataset'/(task+'.json')
    policy=read(record)
    intake=read(line/'intake.json')
    old=policy['prior_archive']
    prior=policy['reference_version']
    fresh=policy.get('schema')=='p19-first-review/v1'
    need(sha(record)==sha(line/'in/dataset-review.json') and task==policy['task']==line.name and
         policy['intake']==sha(line/'intake.json') and policy['source_reviewed'] is True and
         policy['use']=='training' and old!=row['archive'] and
         intake['repo']==row['repo'] and intake['commit']==policy['source_commit'],'different training review')
    current=line/'p19-source'/row['version']
    versions=[(current,row['archive'])]
    if fresh:
        dataset.source(policy,line,row['archive'])
    else:
        need(isinstance(prior,str) and re.fullmatch('v[1-9][0-9]*',prior),'invalid prior version')
        previous=line/'p19-source'/prior
        versions.append((previous,old))
    for src,key in versions:
        seal=read(src/'sealed.json')
        need(seal['task']==task and seal['archive']==key and
             seal['receipt']==sha(src/'build/build.json'),'different sealed version')
    if fresh:
        a=dict(header=None,notices={},bundles={},spdx={})
    else:
        need(read(previous/'build/build.json')['inventory_sha256']==policy['reference_inventory'],
             'mismatched reviewed source inventory')
        a=inventory(previous/'payload/task.tar',old)
        need(a['header']==policy['reviewed_licenses'],'different original attribution')
    addendum_sha256,note=dataset.addendum(line,root)
    b=inventory(current/'payload/task.tar',row['archive'],note=note)
    diff=changes(a,b)
    # A new notice, bundle or SPDX tag is also a reason for a human to look.
    review=any(delta[action] for delta in diff.values() for action in ('added','removed','changed'))
    return dict(task=task,version=row['version'],prior_version=prior,archive=row['archive'],prior_archive=old,
                review_sha256=sha(record),previous_license=a['header'],current_license=b['header'],
                previous_inventory=None if fresh else digest(a),current_inventory=digest(b),changes=diff,
                needs_comparison=fresh or review,prior_record_files=len(policy['preserve']),
                review_is_not_permission=True,addendum_sha256=addendum_sha256)


def build(root,rows):
    return [compare(root,row) for row in rows if row['accepted']]
