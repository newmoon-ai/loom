#!/usr/bin/env python3
"""Stage a new station engine with all ten workspace adapters. Never start, publish or update a running engine."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess as sp
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace import profile
from workspace.package import need,sha,save

LANES=tuple(profile.LANES)


def git(*args):
    return sp.check_output(['git','-C',str(ROOT),*args])


def tracked():
    # Keep operating docs in the station. README media belongs to the repository.
    paths = ['core', 'tools', 'docs', 'prompts', 'LICENSE', 'NOTICE',
             *('adapters/' + a for a in LANES), ':(exclude,glob)docs/media/**']
    return [Path(os.fsdecode(f)) for f in git('ls-files', '-z', '--', *paths).split(b'\0') if f]


def stage(dest):
    raw=dest.absolute()
    need(not raw.is_symlink(),'provide a new engine directory outside the source checkout')
    dest=raw.resolve()
    need(not dest.exists() and not dest.is_relative_to(ROOT),
         'provide a new engine directory outside the source checkout')
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        folder=Path(tmp)/'engine'
        folder.mkdir()
        sources={}
        for rel in tracked():
            src=ROOT/rel
            dst=folder/rel
            need(src.resolve()==src and src.is_file(),'unavailable tracked source '+str(rel))
            dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(src,dst)
            dst.chmod(0o755 if src.stat().st_mode & 0o111 else 0o644)
            sources[rel.as_posix()]=sha(dst)
        for key in ('tools/workspace/observer.md','tools/workspace/observer.py','tools/workspace/lanes.py','tools/workspace/lanes.json','tools/workspace/brief.md',
                    'tools/workspace/isolation.py','tools/workspace/release.py','tools/workspace/release_docs.py',
                    'tools/workspace/release_archive.py','tools/workspace/release_image.py','tools/workspace/release_batch.py','tools/p19_delivery.py','tools/p19_author.py','tools/p19_resume.py','tools/p19_emit.py','tools/p19_compare.py','tools/p19_audit.py','tools/p19_receive.py','tools/p19_withdraw.py','tools/workspace_coordinator.py',
                    'core/tools/p19_history.py','core/tools/transport_check.py','core/tools/p19_scratch.py','core/tools/p19_input.py','core/tools/p19_health.py','tools/workspace/design.md',
                    'tools/workspace/implementation.md','tools/workspace/incident.md','tools/workspace/incident.py',
                    'tools/workspace/provenance.py','tools/workspace/template/tests/test.sh',
                    'tools/workspace/scaffold.py','tools/workspace/foreground.py','tools/workspace/input_waits.py','tools/workspace/fixture_tree.py','tools/workspace/fixture_seal.py','tools/workspace/template/tests/judge.py','tools/workspace/diagnostics.py','tools/workspace/review_hints.py',
                    'tools/workspace/implementation_overlap.py',
                    'tools/workspace/notices.py','tools/workspace/source_groups.py','tools/workspace/score_history.py','tools/workspace/dataset.py','tools/workspace/harbor.py','tools/workspace/runner.py','tools/workspace/trial.py','tools/workspace/evidence.py',
                    'tools/workspace/package.py','tools/workspace/prompt.py','tools/workspace/directions.json','tools/workspace/consumer.py','tools/workspace/receiver.py','tools/workspace/receipts.py','tools/workspace/revision.py',
                    'tools/workspace/toolchains.py','tools/p19-extra-bases.json','tools/p19-go-base.json'):
            need(key in sources,'untracked or missing profile input '+key)
        for adapter in LANES:
            path=folder/'adapters'/adapter
            for name,text in profile.render(path).items():
                f=path/name
                f.parent.mkdir(parents=True,exist_ok=True)
                f.write_text(text)
        for name,text in profile.station_documents().items():
            f=folder/name
            f.parent.mkdir(parents=True,exist_ok=True)
            f.write_text(text)
        files={p.relative_to(folder).as_posix():dict(sha256=sha(p),mode=stat.S_IMODE(p.stat().st_mode))
               for p in sorted(folder.rglob('*')) if p.is_file()}
        digest=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
        record=dict(profile='P19-checkpoint',parent=git('rev-parse','HEAD').decode().strip(),
                    inputs=sources,engine=digest,files=files)
        save(folder/'p19-station.json',record)
        (folder/'VERSION').write_text('P19-'+digest[:16]+'\n')
        need(not dest.exists(),'destination was taken')
        folder.rename(dest)
    return digest


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('engine',type=Path,help='e.g. /campaign/engine, sibling of local/')
    print(stage(parser.parse_args().engine))
