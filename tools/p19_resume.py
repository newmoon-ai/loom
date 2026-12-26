#!/usr/bin/env python3
"""Operator-only recovery of a completed solve interrupted during export.

This command cannot start a real model. It only accepts a known completed Harbor
result and either an intact capture or a pinned interrupted export.
"""
from pathlib import Path
import argparse
import hashlib
import os
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import p19_author
import p19_emit
from workspace import harbor,package,runner,trial
from workspace.package import need,read,sha,save


def _rebuild(work,stage,binding,harbor_version,fresh,prefix,cli):
    """Export a completed original trial, without running any agent or evaluator."""
    need(stage.resolve()==stage and {p.name for p in stage.iterdir()}=={'session.jsonl'} and
         (stage/'session.jsonl').stat().st_nlink==1 and
         sha(stage/'session.jsonl')==prefix,'not a single pinned partial export')
    original,meta=runner.measurement(work/'solve',binding,runner.native.AGENT,harbor_version)
    raw=original/'agent/claude-code.txt'
    need(sha(raw)==cli and fresh.resolve()==fresh,'different raw trace')
    fresh.mkdir(mode=0o700)
    runner.collect_answer(work,fresh,original,meta)
    before,after=stage/'session.jsonl',fresh/'session.jsonl'
    if package.storage_material(before.read_bytes()):
        need(runner._projection(work/'solve').get('redact_mounts') is True,'wrong mount projection')
        info=runner.native.checked_mount_export(before,after)
        reason='reviewed-mount'
    else:
        info=runner.native.checked_export_prefix(before,after)
        reason='reviewed-label'
    need(sha(raw)==meta['raw_cli_sha256']==cli and sha(stage/'session.jsonl')==prefix and
         runner.verified_capture(work,fresh,binding,harbor_version)==meta,'changed during reconstruction')
    return meta,dict(reason=reason,prefix_sha256=prefix,raw_cli_sha256=cli,**info)


def inspected(line,info,version,archive,interruption,*,rebuild=None,discovery=False):
    need(not (discovery and rebuild is not None),'Discovery requires original complete files')
    pkg,dest=p19_author.paths(line,version)
    binding=package.verify(pkg,dest,info,line.name)
    need(binding['archive_sha256']==archive,'wrong frozen archive')
    grant=trial.permit(line,version,binding,active=True)
    home=line/'public-trials'/archive
    need(home.resolve()==home and sha(home/'interruption.json')==interruption,'wrong interruption')
    start=read(home/'started.json')
    stop=read(home/'interruption.json')
    need(start['permit']==grant and start['harbor']=='0.23.0' and
         stop['phase']=='solver-or-regrade' and stop['exception']=='ValueError','different incident')
    need((line/'PUBLISH-HOLD').is_file() and not (line/'READY').exists() and
         (line/'work/out/VERSION').read_text().strip()==version,'line or version changed')
    payload=dest/'payload'
    work=home/'session'
    stage=work/'captured'
    need(all(not os.path.lexists(p) for p in (work/'eval',work/'solve.json',payload/'rollout',
         home/'feedback.json',home/'finished.json',home/'recovery')),'already attempted, inspect evidence')
    ctl=trial.controls(home,binding,start['harbor'])
    need(ctl==read(home/'controls.json'),'controls no longer match')
    if rebuild is not None:
        meta,extra=_rebuild(work,stage,binding,start['harbor'],*rebuild)
    else:
        extra={}
        need({p.name for p in stage.iterdir()}=={'session.jsonl','submission.tar.gz'} and
             all(p.resolve()==p and p.stat().st_nlink==1 and p.is_file() for p in stage.iterdir()),
             'expected the original two complete capture files')
        meta=runner.verified_capture(work,stage,binding,start['harbor'])
        if discovery:
            from workspace.evidence import discovery_capture
            extra=discovery_capture(work,stage,meta,stop)
        else:
            raw=(pkg/'instruction.md').read_text()
            actual=package.rendered_instruction(pkg)
            need(actual!=raw and 'harbor-canary' in raw[:len(raw)-len(actual)].lower() and
                 (work/'solve/stdin.txt').read_bytes()==actual.encode() and
                 hashlib.sha256(actual.encode()).hexdigest()==meta['input_sha256'],'not a canary mismatch')
    need(meta['task_checksum']==ctl['oracle']['task_checksum'] and
         [e['name'] for e in meta['test_results']]==[e['name'] for e in ctl['oracle']['test_results']],
         'wrong task or tests')
    return home,payload,binding,ctl,meta,extra


def resume(line,info,version,archive,interruption,*,prefix=None,cli=None,inspect_only=False,discovery=False):
    need((prefix is None)==(cli is None),'pin both the raw log and partial export')
    work=line/'public-trials'/archive/'session'
    need(len(archive)==64 and all(c in 'abcdef0123456789' for c in archive) and
         work.resolve()==work and work.is_dir(),'wrong session')
    with tempfile.TemporaryDirectory(dir=None if inspect_only or prefix is None else work) as scratch:
        rebuild=None if prefix is None else (Path(scratch).resolve()/'rebuilt',prefix,cli)
        proof=inspected(line,info,version,archive,interruption,rebuild=rebuild,discovery=discovery)
        if inspect_only:
            print('Checked existing trial',proof[4]['trial'],proof[5].get('reason','harbor-canary'))
            return
        _finish(line,version,archive,interruption,proof,rebuild)


def _finish(line,version,archive,interruption,proof,rebuild):
    home,payload,binding,ctl,meta,extra=proof
    # This directory is owned by the operator and outside the author's filesystem scope.
    root=p19_emit.root_for(line)
    approval=root/'acceptance'/'recovery'/line.name/(archive+'.json')
    note=dict(task=line.name,archive=archive,version=version,interruption=interruption,
              trial=meta['trial'],session=meta['session_sha256'],submission=meta['submission_sha256'],
              reason='harbor-canary',permit=sha(home/'started.json'))
    note.update(extra)
    need(approval.resolve()==approval and not approval.exists(),'existing recovery receipt')
    need(harbor.version()=='0.23.0','different Harbor version')
    need(sha(home/'interruption.json')==interruption and
         (line/'work/out/VERSION').read_text().strip()==version and
         trial.permit(line,version,binding,active=True)==read(home/'started.json')['permit'] and
         not any(os.path.lexists(p) for p in (home/'session/eval',home/'session/solve.json',
                                               payload/'rollout',home/'finished.json',line/'READY')),
         'trial state changed')
    approval.parent.mkdir(parents=True,exist_ok=True)
    save(approval,note)
    recovery=home/'recovery'
    recovery.mkdir()
    save(recovery/'intent.json',note)
    if rebuild is not None:
        fresh,prefix,cli=rebuild
        stage=home/'session/captured'
        need({x.name for x in stage.iterdir()}=={'session.jsonl'} and
             sha(stage/'session.jsonl')==prefix,'partial export changed')
        stage.rename(recovery/'partial')
        fresh.rename(stage)
        need(runner.verified_capture(home/'session',stage,binding,'0.23.0')==meta,
             'restored answer does not match')
    print('Regrading the existing answer',meta['trial'],flush=True)
    meta=runner.regrade(payload,home/'session',binding,'0.23.0',meta)
    need(runner.audit(payload,home/'session',binding,'0.23.0')==meta,'regrade audit mismatch')
    result=trial.feedback(line,version,binding,home,ctl,meta)
    need(sha(home/'interruption.json')==interruption and read(approval)==note,'incident changed')
    save(home/'feedback.json',result)
    (home/'interruption.json').rename(recovery/'interruption.json')
    save(home/'finished.json',dict(at=trial.now(),feedback_sha256=sha(home/'feedback.json'),
                                   recovery_sha256=sha(approval)))
    need(result==trial.audit(line,version,binding),'final audit failed')
    print('Independently verified',result['passed'],'/',result['tests'],result['replay'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--line',type=Path,required=True)
    parser.add_argument('--version',required=True)
    parser.add_argument('--archive',required=True)
    parser.add_argument('--interruption',required=True)
    parser.add_argument('--prefix-sha256')
    parser.add_argument('--raw-cli-sha256')
    parser.add_argument('--discovery-response',action='store_true',
                        help='Check a complete original capture with an exact Discovery response revision')
    parser.add_argument('--inspect-only',action='store_true')
    args=parser.parse_args()
    line,info=p19_author.context(args.line)
    resume(line,info,args.version,args.archive,args.interruption,prefix=args.prefix_sha256,
           cli=args.raw_cli_sha256,inspect_only=args.inspect_only,discovery=args.discovery_response)
