"""Separate verified upstream identity, authored workspace, and runtime.

The archived workspace, not a checkout of the upstream commit, is the starter.
Old archives can still be audited. New P19 admissions must supply this metadata.
"""
import json
from pathlib import Path
import re
import tomllib

from . import toolchains
from .package import need,read,sha,rendered_instruction

from .lanes import LANES
CATEGORIES={k:k[:2] for k in LANES}
KINDS={'upstream','subset','reimplementation'}
REQUIRED={'upstream_commit','upstream_language','language','provenance','toolchain','instance_id'}
OPTIONAL={'workspace_name','language_basis'}
MARKERS=(REQUIRED|OPTIONAL)-{'toolchain','language'}
C_FAMILY={'c','cpp'}
PLACEHOLDER='P19_REPLACE_ME'


def upstream_tool(line,info):
    """Use only the verified checkpoint. Compiler hints cannot distinguish C and C++."""
    path=line.parents[1]/'superset'/info['repo']/'input.json'
    if 'manifest_digest' not in info:
        return None
    need(info['manifest_digest']=='sha256:'+sha(path),'changed language source')
    meta=read(path)
    need(meta['repo']==info['repo'] and meta['commit']==info['commit'] and meta['verified'] is True,
         'wrong language source')
    tools={item.split(':')[0].strip().lower() for item in str(meta.get('tool','')).split(',')}
    # Require the verified language label. A Node, JVM or .NET binary alone is ambiguous.
    candidates=tools & (set(toolchains.SOURCES)|{'cc','gcc','g++','c++'})
    if len(candidates)!=1:return None
    key=candidates.pop()
    return 'cc' if key in {'gcc','cc','g++','c++'} else key


def identifier(pipeline,repo,variant,language,kind,workspace_name=None):
    """Use a stable local name without dropping the upstream coordinates."""
    need(pipeline in CATEGORIES and re.fullmatch(r'[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+',repo)
         and all(p not in ('.','..') for p in repo.split('/')) and
         re.fullmatch(r'(?:-q[0-9]{2})?',variant),'invalid source identity')
    need(kind in KINDS,'provenance must be upstream, subset or reimplementation')
    if workspace_name is not None:
        need(type(workspace_name) is str and re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,80}',workspace_name)
             and '__' not in workspace_name,'use a stable lowercase local workspace_name')
    if kind=='reimplementation':
        need(workspace_name,'reimplementation requires workspace_name')
        base='loom-'+language+'__'+workspace_name
    else:
        base=repo.replace('/','__').lower()
    return base+'-p19-'+CATEGORIES[pipeline]+variant


def defaults(line,info):
    """Start in the source language when known, leaving ambiguous fields for review."""
    if 'commit' not in info:return ''
    hint=upstream_tool(line,info)
    lang=hint if hint in toolchains.SOURCES else PLACEHOLDER
    base='go' if hint=='cc' else lang  # The verified Go base also ships GCC and G++.
    identity=identifier(info['pipeline'],info['repo'].replace('__','/',1),info.get('variant',''),lang,'upstream')
    values=dict(upstream_commit=info['commit'],upstream_language=lang,language=lang,
                provenance='upstream',instance_id=identity,toolchain=base)
    return ''.join(k+' = '+json.dumps(v)+'\n' for k,v in values.items())


def introduction(pkg):
    body=rendered_instruction(pkg)
    # Headings and blank lines are not the opening paragraph.
    for block in re.split(r'\n\s*\n',body):
        lines=[s.strip() for s in block.splitlines() if s.strip() and not s.strip().startswith('#')]
        if lines:return ' '.join(lines)
    return ''


def mentions(text,language):
    token={'cpp':r'(?:C\+\+|cpp)','c':r'C(?!\+\+)','go':r'(?:go|golang)',
           'python':r'python(?: ?3(?:\.\d+)*)?'}.get(language,re.escape(language))
    return bool(re.search(r'(?<![A-Za-z0-9_])'+token+r'(?![A-Za-z0-9_])',text,re.I))


def fields(pkg,*,info=None,required=True):
    cfg=tomllib.loads((pkg/'task.toml').read_text(encoding='utf-8'))
    meta=cfg['loom']
    if not required and not MARKERS.intersection(meta):return None
    missing=REQUIRED-set(meta)
    need(not missing,'[loom] missing provenance fields: '+', '.join(sorted(missing)))
    need(all(type(meta[k]) is str and meta[k].strip() and meta[k]!=PLACEHOLDER
             for k in (REQUIRED|OPTIONAL|{'category','repo'}) & set(meta)),'incomplete source metadata')
    source=meta['upstream_commit'];lang=meta['language'];original=meta['upstream_language']
    kind=meta['provenance'];repo=meta['repo'];lane=meta['category']
    need(re.fullmatch('[a-f0-9]{40}',source) and meta.get('commit',source)==source,
         'use the full upstream_commit and resolve any conflicting commit')
    need(all(re.fullmatch('[a-z][a-z0-9-]{0,29}',q) and q not in ('unknown','auto','none','cc','golang','py','rb','rs')
             for q in (lang,original)),'use lowercase primary languages, e.g. python, rust, go, ruby, c, cpp')
    basis=meta.get('language_basis','workspace')
    need(basis in ('workspace','reference'),'language_basis must be workspace or reference')
    need(lang==original or kind=='reimplementation','cross-language work must be labeled reimplementation')
    need(meta['toolchain'] in toolchains.SOURCES,'explicit verified toolchain required')
    if lang in ('rust','ruby','go','java','php','javascript','csharp') and basis=='workspace':
        need(meta['toolchain']==lang,'the selected base must contain the workspace compiler or runtime')
    if info is not None:
        need(info['commit']==source and repo==info['repo'].replace('__','/',1) and info['pipeline']==lane,
             'source identity does not match the checkpoint')
        variant=info.get('variant','')
    else:
        m=re.search(r'-q[0-9]{2}$',cfg['task']['name'])
        variant=m.group() if m else ''
    expected=identifier(lane,repo,variant,lang,kind,meta.get('workspace_name'))
    need(meta['instance_id']==expected,'expected [loom].instance_id = '+json.dumps(expected))
    if kind=='reimplementation':
        paragraph=introduction(pkg)
        need(mentions(paragraph,lang) and mentions(paragraph,original) and
             re.search(r'\b(?:re-?implement(?:s|ed|ing|ation)?|rewrite|rewritten|port(?:ed)?)\b',paragraph,re.I),
             'state the reimplementation, actual language and upstream language in the opening paragraph')
    return {k:meta[k] for k in sorted((REQUIRED|OPTIONAL|{'repo'})&set(meta))}


def review_copy(line,authority):
    """A first reviewed sample remains the anchor across subsequent revisions."""
    flag=line/'in/origin-review.json'
    proof=authority/'acceptance/origin'/(line.name+'.json')
    if not any(f.exists() or f.is_symlink() for f in (flag,proof)):
        return False
    need(all(f.resolve()==f and f.is_file() and f.stat().st_nlink==1 for f in (flag,proof))
         and sha(flag)==sha(proof),'origin review source changed. Operator review required. '
         'Leave the reference version and all files in in/ untouched.')
    return True


def check(pkg,line,info,*,authority=None,required=True):
    """An independent, optional origin review binds the human classifications to intake."""
    flag=line/'in/origin-review.json'
    present=review_copy(line,authority) if authority is not None else flag.exists() or flag.is_symlink()
    actual=fields(pkg,info=info,required=required or present)
    if actual is None:return
    if present:
        sha(flag)
        review=read(flag)
        need(review['task']==line.name and review['intake']==sha(line/'intake.json') and
             review['reviewer'].strip() and review['evidence'].strip(),'origin review identity mismatch')
        need(actual==dict(review['fields'],repo=info['repo'].replace('__','/',1)),
             'the authored source description differs from in/origin-review.json, request review if facts differ')
    return actual


def index(records):
    """A machine-readable split key separate from immutable run and archive identifiers."""
    result=[];seen=set()
    for r in records:
        if not r['accepted']:continue
        origin=r.get('origin')
        need(origin and origin['instance_id'] not in seen,'missing or duplicate instance_id: '+r['task'])
        seen.add(origin['instance_id'])
        result.append(dict(task_id=r['task'],version=r['version'],archive_sha256=r['archive'],
                           starter_commit=r['git']['commit'],category=r['adapter'],**origin))
    return sorted(result,key=lambda r:r['instance_id'])
