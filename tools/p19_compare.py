#!/usr/bin/env python3
"""Compare test inputs and observed cases for an operator's independent review. This tool cannot approve a pair."""
from collections import defaultdict
from pathlib import Path
import argparse
import json
import sys
import tempfile
import tomllib

sys.path.insert(0,str(Path(__file__).resolve().parent))
from workspace import consumer,package
from workspace.package import need,sha,read


def examine(archive):
    archive=archive.absolute()
    digest=sha(archive)
    with tempfile.TemporaryDirectory() as tmp:
        pkg=package.unpack(archive,Path(tmp))
        cfg=tomllib.loads((pkg/'task.toml').read_text())
        files=defaultdict(list)
        for f in sorted((pkg/'tests').rglob('*')):
            if f.is_file():files[sha(f)].append(f.relative_to(pkg/'tests').as_posix())
        row=dict(archive=digest,task=cfg['task']['name'],lane=cfg['loom']['category'],repo=cfg['loom']['repo'],
                 instruction=sha(pkg/'instruction.md'),solution=sha(pkg/'solution/solve.sh'),
                 tests=sum(map(len,files.values())),cases=None)
    if (archive.parent/'rollout/run-001/verify.json').exists():
        audit=consumer.audit(archive.parent)
        need(audit['archive']==digest and audit['task']==row['task'],'different measured package')
        result=read(archive.parent/'rollout/run-001/verify.json')
        row['cases']=sorted(t['name'] for t in result['test_results'])
    need(sha(archive)==digest,'package changed during comparison')
    return row,files


def compare(primary,variant):
    left,a=examine(primary)
    right,b=examine(variant)
    need((left['lane'],left['repo'])==(right['lane'],right['repo']),'different source or lane')
    need(left['archive']!=right['archive'] and left['task']!=right['task'],'same task')
    overlaps=[dict(sha256=h,primary=a[h],variant=b[h]) for h in sorted(a.keys()&b.keys())]
    cases=None if any(r['cases'] is None for r in (left,right)) else sorted(set(left['cases'])&set(right['cases']))
    return dict(primary=left,variant=right,common_inputs=overlaps,common_cases=cases,
                same_instruction=left['instruction']==right['instruction'],same_solution_script=left['solution']==right['solution'],
                requires_independent_review=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('primary',type=Path,help='primary task.tar')
    parser.add_argument('variant',type=Path,help='second task.tar')
    args=parser.parse_args()
    print(json.dumps(compare(args.primary,args.variant),sort_keys=True,ensure_ascii=False,indent=2))
