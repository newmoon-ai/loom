#!/usr/bin/env python3
"""Build a P19 v2 directory, audit it without Docker, or check an earlier private receipt."""
from pathlib import Path
import argparse
import json
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from workspace import release


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_subparsers(dest='mode',required=True)
    export=modes.add_parser('export',help='export a verified original under <output-root>/<task-id>')
    export.add_argument('source',type=Path)
    export.add_argument('--receipt',type=Path,required=True,help='three-way receiver proof with image roundtrip')
    export.add_argument('--output-root',type=Path,required=True)
    export.add_argument('--proof',type=Path,required=True)
    batch=modes.add_parser('batch',help='local-only export or verification of a pinned deep audit')
    batch.add_argument('audit',type=Path)
    batch.add_argument('--sha256',required=True)
    for k in ('receiver-root','output-root','proof'):
        batch.add_argument('--'+k,type=Path,required=True)
    batch.add_argument('--task',dest='tasks',action='append',default=[],help='select an accepted ID, repeatable')
    batch.add_argument('--workers',type=int,default=1)
    batch.add_argument('--verify-only',action='store_true',help='read existing deliveries without rebuilding')
    for mode in ('audit','recheck'):
        check=modes.add_parser(mode)
        check.add_argument('folder',type=Path)
        if mode=='recheck':check.add_argument('--proof',type=Path,required=True)
    a=parser.parse_args()
    if a.mode=='batch':
        from workspace import release_batch
        data=release_batch.run(a.audit.absolute(),a.sha256,a.receiver_root.absolute(),
                               a.output_root.absolute(),a.proof.absolute(),
                               only=a.tasks,workers=a.workers,verify_only=a.verify_only)
        print(json.dumps(data,sort_keys=True,ensure_ascii=False))
        return 2 if data['counts'].get('blocked') else 0
    if a.mode=='export':
        data=release.export(a.source.absolute(),a.output_root.absolute()/a.source.name,
                            a.receipt.absolute(),a.proof.absolute())
    elif a.mode=='audit':
        with tempfile.TemporaryDirectory() as td:data,_=release.validate(a.folder.absolute(),Path(td))
    else:data=release.recheck(a.folder.absolute(),a.proof.absolute())
    print(json.dumps({k:data[k] for k in ('task','files')},sort_keys=True))


if __name__=='__main__':raise SystemExit(main())
