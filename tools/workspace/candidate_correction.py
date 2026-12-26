"""Bind a reviewed source-ID transcription erratum without replacing a design snapshot."""
import hashlib
import json
from pathlib import Path
import re
import stat

from .package import need,read,sha


# The engine is read-only to both roles. Never discover approvals under the task tree.
APPROVALS=Path(__file__).resolve().parents[1]/'p19-station-candidate-corrections'
MISMATCH='design must identify the approved line and input'


def corrected_bytes(raw,expected):
    """The only permitted change inserts a single missing hex digit into one JSON value."""
    def unique(items):
        need(len(dict(items))==len(items),MISMATCH)
        return dict(items)
    obj=json.loads(raw,object_pairs_hook=unique)
    need(isinstance(obj,dict) and 'superset_id' not in obj and isinstance(obj.get('material'),dict),MISMATCH)
    old=obj['material'].get('superset_id')
    need(isinstance(old,str) and re.fullmatch(r'sha256:[0-9a-f]{63}',old) and
         isinstance(expected,str) and re.fullmatch(r'sha256:[0-9a-f]{64}',expected) and
         any(expected[:i]+expected[i+1:]==old for i in range(7,len(expected))),MISMATCH)
    literal=json.dumps(old).encode()
    need(raw.count(literal)==1,MISMATCH)
    updated=raw.replace(literal,json.dumps(expected).encode())
    obj['material']['superset_id']=expected
    need(json.loads(updated,object_pairs_hook=unique)==obj,MISMATCH)
    return updated


def record(line,info,original,review):
    """Recompute every approval field. This helper neither writes a file nor grants a trial."""
    round_id=original['round']
    need(re.fullmatch(r'd[1-9][0-9]*',round_id) and isinstance(review,str) and
         re.fullmatch(r'i[1-9][0-9]*',review),MISMATCH)
    doc=line/'snap'/round_id/'candidate.json'
    intake=line/'intake.json'
    source=read(intake)
    need(all(k in source and source[k]==info.get(k) for k in ('config_digest','commit','repo')),MISMATCH)
    need(sha(doc)==original['candidate'],MISMATCH)
    raw=doc.read_bytes()
    need(hashlib.sha256(raw).hexdigest()==original['candidate'],MISMATCH)
    updated=corrected_bytes(raw,source['config_digest'])
    digest=hashlib.sha256(updated).hexdigest()
    candidate=json.loads(updated)
    need(candidate.get('commit')==source['commit'] and candidate.get('repo_id')==source['repo'] and
         candidate.get('line_id')==line.name and candidate.get('verdict')=='PROPOSE',MISMATCH)
    folder=line/'review'
    blocked=folder/(review+'-BLOCKED')
    request=folder/(review+'-request.md')
    gate=line/'gates'/(review+'-workspace.json')
    audit=line/'gates'/(review+'-audit.json')
    row=read(gate)
    need(row.get('status')=='FAIL' and row.get('error')=='ValueError '+MISMATCH and
         read(audit).get('gate')==sha(gate),MISMATCH)
    evidence=(
        ('intake',intake),('schema',line/'gates'/(round_id+'-schema.txt')),
        ('failure',gate),('audit',audit),('blocked',blocked),('request',request),
        ('findings',folder/(review+'-findings.md')))
    bindings={key:sha(path) for key,path in evidence}
    text=request.read_text()
    need(line.name in blocked.read_text() and source['config_digest'] in text and digest in text,MISMATCH)
    return dict(schema='p19-candidate-correction/v1',task=line.name,original=original.copy(),
                review=review,bindings=bindings,corrected=digest)


def bind(line,info,original):
    """Only a station-approved record tied to these exact bytes can amend the effective ID."""
    proof=APPROVALS/(original['candidate']+'.json')
    need(proof.resolve()==proof and proof.is_file() and not proof.is_relative_to(line) and
         not proof.stat().st_mode&(stat.S_IWGRP|stat.S_IWOTH),MISMATCH)
    stamp=sha(proof)
    approval=read(proof)
    need(isinstance(approval,dict) and approval==record(line,info,original,approval.get('review'))
         and stamp==sha(proof),MISMATCH)
    return dict(approval=stamp,review=approval['review'],corrected=approval['corrected'])
