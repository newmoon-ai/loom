"""Verify byte-exact legacy review input recovery. Only for a completed same-candidate retry."""
import hashlib
import json
from pathlib import Path
import re


def raw(path):
    if not path.is_file() or path.is_symlink() or path.resolve()!=path or path.stat().st_nlink!=1:
        raise ValueError('unsafe review input proof')
    return path.read_bytes()


def sha(path):
    return hashlib.sha256(raw(path)).hexdigest()


def require(value):
    if not value:
        raise ValueError('unbound prior candidate review')


def verdict_history(line,stage):
    """Match complete records only. Older MSG previews can end mid-character."""
    marker=f' {line.name} VERDICT {stage} '.encode('utf-8')
    parts=raw(line.parents[1]/'EVENTS.log').split(b'\n')
    require(marker not in parts[-1])
    return [record.decode('utf-8') for record in parts[:-1] if marker in record]


def check(line, role, n, original, digest):
    """Match both immutable dispatch bindings and the confirmed absence of a first verdict."""
    line=Path(line)
    require(line.is_absolute() and line.resolve()==line and type(n) is int and n>0 and role=='reviewer')
    require(re.fullmatch(r'review-d[1-9]\d*\.txt',original) and re.fullmatch(r'[0-9a-f]{64}',digest))
    inbox=line/'in'
    base=inbox/f'with-inbox-reviewer-r{n}'
    source=base.with_suffix('.recovered')
    proof=base.with_suffix('.recovery.json')
    data=json.loads(raw(proof))
    stage=Path(original).stem.removeprefix('review-')
    require(data['schema']=='p19-legacy-review/v1' and data['task']==line.name and
            data['reason']=='NOVERDICT' and data['stage']==stage and data['turn']==n and
            sha(source)==digest==data['original_sha256'])
    require(data['intake']==sha(line/'intake.json') and (line/'PUBLISH-HOLD').is_file())
    current=sha(inbox/original)
    require(current==data['replacement_sha256'] and current!=digest)
    sid=raw(line/'session.reviewer').decode().strip()
    require(sid and not re.search(r'\s',sid))
    timeline=[]
    for number,want in ((n,digest),(n+1,current)):
        key=f'reviewer-r{number}'
        message=inbox/f'with-inbox-{key}.txt'
        binding=message.with_suffix('.binding.json')
        meta=line/'rounds'/(key+'.meta')
        stream=meta.with_suffix('.jsonl')
        record=json.loads(raw(binding))
        require(record==dict(original=original,original_sha256=want,prompt_sha256=sha(message),
                             role='reviewer',round=number))
        require(data['dispatches'][key]==dict(binding=sha(binding),prompt=sha(message),
                                               meta=sha(meta),stream=sha(stream)) and stream.stat().st_size>0)
        m=re.fullmatch(r'role=reviewer round=(\d+) rc=0 start=(\S+ \S+) end=(\S+ \S+) session=(\S+) '
                       r'resumed=(\S+) result=success .* prompt=(.+)',raw(meta).decode().strip())
        require(m and int(m[1])==number and m[4]==sid and m[5]==('no' if number==1 else sid)
                and Path(m[6])==message)
        timeline.extend([m[2],m[3]])
    require(timeline==sorted(timeline))
    require(data['event']==timeline[1]+' '+line.name+' VERDICT '+stage+' NOVERDICT rc=0')
    require(verdict_history(line,stage).count(data['event'])==1)
    return sha(proof)


def resolved_candidate(line, stage, n):
    '''A repeated legacy candidate session can contribute only the later decision.'''
    require(isinstance(stage,str) and re.fullmatch(r'd[1-9]\d*',stage) and type(n) is int and n>0)
    line=Path(line)
    name=f'review-{stage}.txt'
    first=line/'in'/f'with-inbox-reviewer-r{n}.binding.json'
    binding=json.loads(raw(first))
    proof=check(line,'reviewer',n,name,binding['original_sha256'])
    require(not (line/'PUBLISHED').exists())
    verdicts=[v for v in ('REVISE','CONVERGED','UNSUITABLE','ABANDON','BLOCKED','READY','TRIAL')
              if (line/'review'/(stage+'-'+v)).exists() or (line/'review'/(stage+'-'+v)).is_symlink()]
    require(len(verdicts)==1 and verdicts[0] in ('REVISE','CONVERGED'))
    raw(line/'review'/(stage+'-'+verdicts[0]))
    suffix=f' {line.name} VERDICT {stage} '
    def event(turn,result):
        meta=raw(line/'rounds'/f'reviewer-r{turn}.meta').decode()
        end=re.search(r' end=(\S+ \S+) session=',meta)
        require(end)
        return end[1]+suffix+result+' rc=0'
    required=[event(n,'NOVERDICT'),event(n+1,verdicts[0])]
    history=verdict_history(line,stage)
    require(history==required and proof==check(line,'reviewer',n,name,binding['original_sha256']))
    return proof
