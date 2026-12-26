"""Render adapter options only for an isolated P19 checkpoint deployment."""
from pathlib import Path
import re
import tomllib
from .lanes import LANES,judge

ROOT=Path(__file__).resolve().parent

def adapter(text):
    """Keep category, grade and subtypes. Use the same candidate schema in every P19 role."""
    keep=[]
    drop=False
    for line in text.splitlines():
        if line.strip().startswith('['):
            drop=line.strip() in ('[[material.requires]]','[[gates.candidate]]','[[gates.implement]]','[[gates.deliver]]',
                                  '[rollout]','[existence]','[delivery]')
        if not drop and not line.startswith('#'):
            if line.startswith('package ='): line='package = "source"'
            if line.startswith('quota =') and not any('[[subtypes]]' in x for x in keep):line='quota = 24'
            keep.append(line)
    tail='''
[existence]
arms = ["solution", "empty"]
expect = { solution = 1.0, empty = 0.0 }
determinism_runs = 1

[[gates.candidate]]
name = "schema"
cmd = "{py} {core}/tools/check_candidate.py {cand} --quality {adapter}/quality.toml"
pass_re = "^OVERALL PASS"

[[gates.implement]]
name = "workspace"
cmd = "{py} -IB {core}/../tools/workspace_coordinator.py check {line}"
pass_re = "^WORKSPACE PASS"

[delivery]
deliver = "../../tools/p19_emit.py"
layout = "harbor"
ship_image = false
freeze = ["task.tar","rollout/run-001/session.jsonl","rollout/run-001/submission.tar.gz","rollout/run-001/verify.json"]

[rollout]
attempts = 1
runner = "../../tools/p19_author.py"
'''
    result='\n'.join(keep).strip()+'\n'+tail
    doc=tomllib.loads(result)
    if doc['id'] not in LANES or doc['judge']!=judge(doc['id']):
        raise ValueError('wrong category or scoring rule')
    return result

def render(path):
    name=path.name
    policy=(ROOT/'design.md').read_text()
    implementation=(ROOT/'implementation.md').read_text()
    if name not in LANES:raise ValueError('unknown category')
    policy+='\n'+(ROOT/'brief.md').read_text()+'\n'+LANES[name][1]+'\n'
    if name=='04-program-rebuild':policy+='\n'+(ROOT/'observer.md').read_text()
    if name=='01-bugfix':
        policy+='\n'+(ROOT/'incident.md').read_text()
    return {'ADAPTER.toml':adapter((path/'ADAPTER.toml').read_text()),
            'quality.toml':'[quality]\n# No quota on inherited or authored tests.\n',
            'JUDGING.md':policy+'\n'+implementation,
            'CARD.md':'# '+name+'\n\n'+policy,
            'MATERIAL-NOTES.md':policy,
            'CARD-legacy.md':policy,
            'docs/SUPERDOC.md':policy+'\n'+implementation,
            'docs/PROMPTS.md':policy+'\n'+implementation,
            'prompts/candidate/AUTHOR.md':policy,'prompts/candidate/REVIEWER.md':policy,
            'prompts/implement/AUTHOR.md':policy+'\n'+implementation,
            'prompts/implement/AUDITOR.md':policy+'\n'+implementation}


def station_documents():
    """Only for an isolated P19 installation. Preserve generic production templates in the checkout."""
    design=(ROOT/'design.md').read_text()
    implementation=(ROOT/'implementation.md').read_text()
    guide=(ROOT.parent/'p19-readme.md').read_text()
    design+='\n'+(ROOT/'brief.md').read_text()
    full=design+'\n'+implementation+'\n'+(ROOT/'incident.md').read_text()
    return {'docs/FORMAT.md':guide, 'docs/PUBLIC-HARBOR.md':guide, 'docs/STAGES.md':full,
            'docs/MATERIAL.md':design, 'docs/CONVERGENCE.md':design, 'docs/COVERAGE.md':design,
            'prompts/base/STANDING.md':design,
            'prompts/base/candidate-author.md':design, 'prompts/base/candidate-reviewer.md':design,
            'prompts/base/implement-author.md':full,'prompts/base/implement-auditor.md':full}
