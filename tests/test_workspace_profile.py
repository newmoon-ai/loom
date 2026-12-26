"""Regression coverage for the opt-in workspace profile. No Docker or model is mocked as a delivered trial."""
from pathlib import Path
import copy
import hashlib
import io
import json
import os
import runpy
import subprocess
import sys
import tarfile
import tomllib

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'core/tools'))
import p19_health as health
import p19_input as intake
from workspace import scaffold,package,trial,profile,runner,consumer,prompt
import p19_emit
import harbor_once

@pytest.fixture
def pkg(tmp_path):
    p=tmp_path/'pkg'
    info=dict(pipeline='01-bugfix',repo='one__demo',dockerfile_sha256='1'*64)
    scaffold.init(p,tmp_path/'p19-01-one__demo',info,'v1')
    work=p/'environment/workspace'
    (work/'file with space').write_text('text')
    (work/'tool').write_text('#!/bin/sh\nexit 1\n')
    (work/'tool').chmod(0o755)
    for name in ('task.toml','instruction.md','LICENSE.md','solution/solve.sh','tests/checks.py'):
        path=p/name
        path.write_text(path.read_text().replace('P19_REPLACE_ME','unit test only'))
    (work.parent/'Dockerfile').write_text(package.recipe(work,'1'*64))
    return p


def test_deterministic_workspace_and_exec(pkg,tmp_path):
    inv=package.check(pkg)
    a=tmp_path/'a.tar'
    b=tmp_path/'b.tar'
    assert package.pack(pkg,a,inv)==package.pack(pkg,b,inv)
    q=package.unpack(a,tmp_path/'out')
    assert set(p.name for p in (q/'environment').iterdir())=={'Dockerfile','workspace'}
    assert package.check(q)==inv
    assert (q/'environment/workspace/tool').stat().st_mode&0o111==0o111
    assert harbor_once.inspect_archive(a)=='terminal-bench/p19-01-one__demo'
    assert package.git_proof(q/'environment/workspace')==package.git_proof(pkg/'environment/workspace')
    with tarfile.open(a) as tar:
        assert all(m.name.split('/')[0]=='pkg' for m in tar)


@pytest.mark.parametrize('bad',[
    'load.sh','pkg/run.sh','environment/load.sh','environment/extra','environment/Dockerfile.verifier',
    'environment/docker-compose.yaml','environment/.dockerignore','environment/workspace/.git/config',
    'environment/workspace/nested/Dockerfile','environment/workspace/sub/compose.yaml','solution/eval.sh',
    'tests/harbor_once.py','tests/.venv/x','environment/image.tar.gz','environment/workspace/.env'])
def test_private_or_legacy_file(pkg,bad):
    f=pkg/bad
    f.parent.mkdir(parents=True,exist_ok=True)
    f.write_text('extra')
    with pytest.raises(ValueError):package.check(pkg)


@pytest.mark.parametrize('operation',['byte','mode','linked','hardlink','recipe','network','empty','credentials','id'])
def test_change_detected(pkg,operation):
    ws=pkg/'environment/workspace'
    tool=ws/'tool'
    if operation=='byte':tool.write_text('changed')
    elif operation=='mode':tool.chmod(0o644)
    elif operation=='linked':(ws/'l').symlink_to('tool')
    elif operation=='hardlink':os.link(tool,ws/'l')
    elif operation=='recipe':(ws.parent/'Dockerfile').write_text('FROM scratch\n')
    elif operation=='network':
        t=pkg/'task.toml'
        t.write_text(t.read_text().replace('[environment]','[environment]\nnetwork_mode="none"'))
    elif operation=='empty':(pkg/'LICENSE.md').write_text('')
    elif operation=='credentials':(pkg/'instruction.md').write_text('s'+'k-'+'a'*35)
    elif operation=='id':
        info=dict(pipeline='02-feature',repo='one__demo',dockerfile_sha256='1'*64)
        with pytest.raises(ValueError):package.check(pkg,info,'p19-01-one__demo')
        return
    with pytest.raises(ValueError):package.check(pkg)


@pytest.mark.parametrize('name,kind',[
    ('pkg/../outside','file'),('/pkg/absolute','file'),('pkg/2','link'),
    ('pkg/2','hard'),('pkg/root','dup'),('run.sh','file'),('pkg//double','file')])
def test_bad_untrusted_archive(tmp_path,name,kind):
    archive=tmp_path/'in.tar'
    with tarfile.open(archive,'w') as t:
        item=tarfile.TarInfo(name)
        if kind in ('link','hard'):
            item.type=tarfile.SYMTYPE if kind=='link' else tarfile.LNKTYPE
            item.linkname='/not-a-target'
        t.addfile(item)
        if kind=='dup':t.addfile(item)
    with pytest.raises(ValueError):package.unpack(archive,tmp_path/'unpack')
    assert not (tmp_path/'outside').exists()


def test_budget_for_new_drafts_does_not_change_frozen_or_authored_limits(pkg):
    path=pkg/'task.toml'
    cfg=tomllib.loads(path.read_text())
    assert cfg['agent']['timeout_sec']==3600
    assert cfg['verifier']['timeout_sec']==3000
    assert cfg['environment']['build_timeout_sec']==1800
    template=path.read_text()
    for limit in (1800,5400):
        before=template.replace('timeout_sec = 3600.0','timeout_sec = '+str(limit)+'.0')
        path.write_text(before)
        scaffold.init(pkg,pkg.parent,dict(pipeline='03-terminal',repo='two__demo',dockerfile_sha256='2'*64),'v2')
        assert path.read_text()==before
        assert tomllib.loads(path.read_text())['agent']['timeout_sec']==limit


@pytest.mark.parametrize('lane',tuple(scaffold.lanes.LANES))
def test_new_agent_limit_by_lane_only_during_first_creation(tmp_path,lane):
    folder=tmp_path/'pkg'
    info=dict(pipeline=lane,repo='one__demo',dockerfile_sha256='1'*64)
    line=tmp_path/('p19-'+lane[:2]+'-one__demo')
    scaffold.init(folder,line,info,'v1')
    path=folder/'task.toml'
    template=path.read_text()
    cfg=tomllib.loads(template)
    ceiling=7200 if lane=='04-program-rebuild' else 3600
    assert cfg['agent']['timeout_sec']==ceiling and cfg['agent']['user']=='2000:2000'
    assert cfg['environment']['build_timeout_sec']==1800
    assert cfg['verifier']['timeout_sec']==3000
    for v in (1800,3600,5400,7200):
        prior=template.replace(f'timeout_sec = {ceiling}.0',f'timeout_sec = {v}.0')
        path.write_text(prior)
        scaffold.init(folder,line,info,'v2')
        assert prior==path.read_text()
        assert tomllib.loads(prior)['agent']['timeout_sec']==v


def test_template_never_replaces_authored_files(pkg):
    path=pkg/'tests/checks.py'
    before=path.read_bytes()
    scaffold.init(pkg,pkg.parent,dict(pipeline='03-terminal',repo='two__demo',dockerfile_sha256='2'*64),'v2')
    assert path.read_bytes()==before


@pytest.mark.parametrize('lane',tuple(intake.LANES.values()))
def test_profile_preserves_design_and_drops_quotas(lane):
    path=ROOT/'adapters'/lane
    docs=profile.render(path)
    config=tomllib.loads(docs['ADAPTER.toml'])
    assert config['id']==lane and config['judge']==('ratio' if lane[:2] in ('04','05') else 'binary')
    assert not config['material'].get('requires')
    for document in ('prompts/candidate/AUTHOR.md','prompts/candidate/REVIEWER.md','prompts/implement/AUTHOR.md','prompts/implement/AUDITOR.md'):
        assert '仅因重大问题退修' in docs[document]
        assert '核心功能缺失仍满分必须修' in docs[document]
        assert '非核心边界漏测' in docs[document] and '允许交付' in docs[document]
    assert not config['delivery']['ship_image']
    assert config['rollout']['attempts']==1
    assert set(config['delivery']['freeze'])==set(p19_emit.FILES)
    assert config['existence']['arms']==['solution','empty']
    assert [g['name'] for g in config['gates']['implement']]==['workspace']
    assert config['gates']['candidate']==[dict(name='schema',pass_re='^OVERALL PASS',
          cmd='{py} {core}/tools/check_candidate.py {cand} --quality {adapter}/quality.toml')]
    assert '{adapter}/gate/check_candidate.py' not in docs['ADAPTER.toml']
    assert all('不再是入场' in docs[k] for k in ('CARD-legacy.md','docs/SUPERDOC.md','docs/PROMPTS.md'))
    assert tomllib.loads(docs['quality.toml'])['quality']=={}
    for k in ('prompts/implement/AUTHOR.md','prompts/implement/AUDITOR.md','JUDGING.md'):
        assert '同名私有方法' in docs[k] and '符合公开要求的不同实现' in docs[k]
        assert '实际绑定' in docs[k] and '一次真实违规' in docs[k]
        assert '完整字节和退出码' in docs[k] and '非法编码、原始零字节' in docs[k]
        assert '不得超出这一保证范围' in docs[k] and '刚好满足要求的实现' in docs[k]
        assert '并列入口' in docs[k] and '输出和副作用' in docs[k]
        assert '类型转换' in docs[k] and '名称、作用域与实际调用' in docs[k]
    assert tomllib.loads(profile.adapter(docs['ADAPTER.toml']))==config


def test_station_review_grades():
    common=profile.station_documents()
    for document in ('docs/MATERIAL.md','docs/CONVERGENCE.md','prompts/base/STANDING.md'):
        assert '仅因重大问题退修' in common[document]
        assert '误扣合格答案' in common[document] and '非核心边界漏测' in common[document]


def test_no_automatic_other_profiles():
    with pytest.raises(ValueError):profile.render(ROOT/'adapters/TEMPLATE')


def test_health_uses_real_completion():
    import datetime
    def rows(statuses):
        for i,k in enumerate(statuses):
            ts=datetime.datetime.fromtimestamp(100+i).isoformat()
            if k=='fail':yield dict(at=ts,failed=i)
            else:
                yield dict(at=ts,response=i,http=200)
                if k=='ok':yield dict(at=ts,done=i,bytes=42)
    assert not health.evaluate(rows(['fail']*8),110)['ok']
    assert not health.evaluate(rows(['header']*6),110)['ok']
    assert health.evaluate(rows(['fail']*6+['ok']*2),110)['ok']
    assert not health.evaluate(rows(['ok']*8),110,after=108)['ok']
    assert not health.evaluate(rows(['ok']*8),240)['ok']


def test_regrade_uses_identical_submitted_bytes():
    first=dict(trial='x',archive_sha256='a',task_name='n',task_checksum='t',workspace_sha256='tree',
               submission_sha256='answer',reward=0,test_results=[{'name':'one','status':'failed'}],
               passed=0,failed=1,tests=1,harbor_version='0.23.0',tool_calls=1,output_records=3,
               valid=True,verifier_result={'rewards':{'reward':0}})
    replay=dict(first,trial='y',source_trial='x')
    runner.compare(first,replay)
    for k in ('task_checksum','trial','workspace_sha256','submission_sha256','test_results','source_trial','reward'):
        with pytest.raises(ValueError):runner.compare(first,dict(replay,**{k:'x' if k=='trial' else 'mismatch'}))


@pytest.mark.parametrize('mutation',['duplicate','skipped','summary','invalid','wrongscore','boolean','none'])
def test_ctrf(tmp_path,mutation):
    v=tmp_path/'verifier'
    v.mkdir()
    tests=[dict(name='one',status='passed'),dict(name='two',status='failed')]
    summary=dict(tests=2,passed=1,failed=1)
    if mutation=='duplicate':tests[1]['name']='one'
    if mutation=='skipped':tests[1]['status']='skipped'
    if mutation=='summary':summary['failed']=0
    if mutation=='boolean':summary['failed']=True
    if mutation=='invalid':(v/'invalid.json').write_text('{}')
    (v/'ctrf.json').write_text(json.dumps(dict(results=dict(tests=tests,summary=summary))))
    if mutation=='none':assert runner.checked_cases(tmp_path,0)['passed']==1
    else:
        with pytest.raises(ValueError):runner.checked_cases(tmp_path,1 if mutation=='wrongscore' else 0)


def test_dual_case_coverage():
    title='All names must be normalized before returning the list.'
    def line(names,status='passed'):
        return 'CASE_REVIEW '+json.dumps(dict(tests=names,status=status,quote=title,reason='specific evidence and observation',
                                                decision='aligned' if status=='passed' else 'model_error'))
    observed={'one':'passed','two':'failed','three':'failed'}
    valid='\n'.join([line(['one']),line(['two'],'failed'),line(['three'],'failed')])
    assert len(trial.case_review(valid,observed,title))==3
    for invalid in [valid+'\n'+line(['one']),line(['one']),valid.replace('normalized','invented'),
                    line(['two','three'],'failed'),valid.replace('model_error','aligned')]:
        with pytest.raises(ValueError):trial.case_review(invalid,observed,title)
    for s in ('PUBLIC_TRIAL old','PUBLIC_TRIAL new\nPUBLIC_TRIAL new','PUBLIC_TRIAL new and text'):
        with pytest.raises(ValueError):trial.signature(s,'PUBLIC_TRIAL','new')


def test_no_stale_outside_payload(tmp_path):
    for name in p19_emit.FILES:
        path=tmp_path/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text('file')
    assert len(p19_emit.file_set(tmp_path))==4
    (tmp_path/'trace.log').write_text('private')
    with pytest.raises(ValueError):p19_emit.file_set(tmp_path)


@pytest.mark.parametrize("lane",sorted(intake.LANES))
@pytest.mark.parametrize("version",["V221","V224","c551503-1k"])
def test_repo2env_verified_artifacts_and_offline_start(lane,version,tmp_path,monkeypatch):
    root=tmp_path/'local/lanes'
    monkeypatch.setattr(intake,'ROOT',root)
    rid='one__repo'
    line=root/lane/'lines'/('p19-'+lane+'-'+rid)
    home=root/lane/'superset'/rid
    line.mkdir(parents=True)
    home.mkdir(parents=True)
    def write(path,data):
        path.write_text(json.dumps(data))
        return intake.sha(path)
    ident=dict(id='sha256:'+'1'*64,repo=rid,batch='unit',commit='2'*40)
    for f in ('Dockerfile','HANDBOOK.md','README.md'):(home/f).write_text('docs')
    parts={f:[4,intake.sha(home/f)] for f in ('Dockerfile','HANDBOOK.md','README.md')}
    parts.update({'image.tar.gz':[10,'3'*64],'build-log.tar.gz':[5,'4'*64]})
    receipt=dict(build_rc=0,revision=ident['commit'],iid=ident['id'],repo=rid,
                 dockerfile_sha256=parts['Dockerfile'][1],receipt_sha256='5'*64,confirmation_sha256='6'*64)
    meta=dict(ident,verified=True,parts=parts,version=version,receipt=receipt)
    if version=='V224':
        receipt['version']=version
        proof=dict(verified=True,state='READBACK_VERIFIED',version=version,release=version,
                   repo=rid,repo_id=rid,iid=ident['id'],revision=ident['commit'],
                   dockerfile_sha256=parts['Dockerfile'][1],readback_sha256='e'*64,
                   files={rid+'/'+k:dict(bytes=v[0],sha256=v[1]) for k,v in parts.items()})
        payload=json.dumps(dict(proof,release={"name":version},uri='private transfer',
            files={k:dict(v,transport='private') for k,v in proof['files'].items()})).encode()
        clean=intake.project_readback(payload)
        import hashlib
        proof["readback_sha256"]=hashlib.sha256(payload).hexdigest()
        assert clean==proof
        meta['readback']=clean
    start=dict(ident,ok=True,offline=True,clean=True,tree='f'*40)
    facts=dict(repo=rid,image=ident['id'],probe_empty=False,probe_rc=0)
    (line/'REPO_ID').write_text(rid)
    (line/'PUBLISH-HOLD').write_text('Local checkpoint. Do not publish.')
    row=dict(repo=rid,pipeline=intake.LANES[lane],upstream_status='checkpoint',publishable=False,
             config_digest=ident['id'],commit=ident['commit'],manifest_kind='repo2env-checkpoint-'+version.lower(),
             upstream_version=version,manifest_digest='sha256:'+write(home/'input.json',meta),
             docker='checkpoints/logs/unit/runs/'+rid+'/checkpoint',archive_sha256='3'*64,
             dockerfile_sha256=parts['Dockerfile'][1],handbook_sha256=parts['HANDBOOK.md'][1],
             readme_sha256=parts['README.md'][1],build_log_sha256='4'*64,
             facts_sha256=write(home/'facts.json',facts),probe_sha256=write(home/'start.json',start))
    def check(value):
        write(line/'intake.json',value)
        assert intake.check(line)==value
    if version=='c551503-1k':
        receipt['version']=version
        src=dict(repo=rid,iid=ident['id'],commit=ident['commit'],hashes=parts,host='unit',
                 checkpoint='7'*64,result='8'*64,manifest='9'*64,loaded=True)
        binding=write(home/'source.json',src)
        meta.update(source_host='unit',source_sha256=src['checkpoint'],result_sha256=src['result'],transfer=binding)
        start['load']=binding
        row.update(probe_sha256=write(home/'start.json',start),manifest_digest='sha256:'+write(home/'input.json',meta))
        with pytest.raises(ValueError):check(row)
        row.update(source_proof_sha256=binding,checkpoint_sha256=src['checkpoint'],
                   result_sha256=src['result'],selection_sha256=src['manifest'])
        with pytest.raises(ValueError):check(dict(row,readback_sha256='1'*64))
        for name in ('checkpoint_sha256','result_sha256','selection_sha256','source_proof_sha256'):
            with pytest.raises(ValueError):check(dict(row,**{name:'a'*64}))
        for change in (dict(repo='other'),dict(iid='stale'),dict(commit='1'*40),dict(loaded=1),
                       dict(host='peer'),dict(hashes={}),dict(checkpoint='0'*64),dict(result=None),
                       dict(manifest='a'*64)):
            altered=write(home/'source.json',dict(src,**change))
            altered_meta=write(home/'input.json',dict(meta,transfer=altered))
            altered_start=write(home/'start.json',dict(start,load=altered))
            with pytest.raises(ValueError):
                check(dict(row,source_proof_sha256=altered,manifest_digest='sha256:'+altered_meta,probe_sha256=altered_start))
        write(home/'source.json',src)
        write(home/'input.json',meta)
        write(home/'start.json',start)
        with pytest.raises(ValueError):
            check(dict(row,manifest_kind='repo2env-checkpoint-v221',upstream_version='V221'))
    if version=='V224':
        with pytest.raises(ValueError):check(row)
        row['readback_sha256']=proof['readback_sha256']
        with pytest.raises(ValueError):check(dict(row,readback_sha256='0'*64))
        files=proof['files']
        image=rid+'/image.tar.gz'
        for change in (None,dict(version='V221'),dict(release='V221'),dict(verified=1),
                       dict(repo_id='other'),dict(state='BUILDING'),dict(iid='stale'),
                       dict(revision='other'),dict(repo='other'),dict(files={}),
                       dict(files={**files,image:dict(files[image],bytes=11)}),
                       dict(files={**files,image:dict(files[image],sha256='9'*64)})):
            updated=None if change is None else dict(proof,**change)
            m=write(home/'input.json',dict(meta,readback=updated))
            with pytest.raises(ValueError):check(dict(row,manifest_digest='sha256:'+m))
        write(home/'input.json',meta)
    check(row)
    other='V224' if version=='V221' else 'V221'
    with pytest.raises(ValueError):check(dict(row,manifest_kind='repo2env-checkpoint-'+other.lower()))
    with pytest.raises(ValueError):check(dict(row,upstream_version=other))
    with pytest.raises(ValueError):check(dict(row,manifest_kind='checkpoint-index',
        upstream_version='V189',docker='checkpoints/review/unit/'+rid))
    for field in ('docker','probe_sha256','facts_sha256','build_log_sha256','readme_sha256',
                  'archive_sha256','manifest_kind','upstream_version'):
        with pytest.raises(ValueError):check(dict(row,**{field:'wrong'}))
    with pytest.raises(ValueError):check(dict(row,manifest_kind='checkpoint-index',docker='checkpoints/review/unit/'+rid))
    for change in (dict(version=other),dict(iid='stale'),dict(build_rc=1),dict(confirmation_sha256='bad'),dict(repo='other')):
        digest=write(home/'input.json',dict(meta,receipt=dict(receipt,**change)))
        with pytest.raises(ValueError):check(dict(row,manifest_digest='sha256:'+digest))
    write(home/'input.json',meta)
    for field in ('clean','offline','ok'):
        d=write(home/'start.json',dict(start,**{field:False}))
        with pytest.raises(ValueError):check(dict(row,probe_sha256=d))
    write(home/'start.json',start)
    for field,value in (('probe_empty',True),('image','stale'),('probe_rc',1),('probe_rc',False)):
        d=write(home/'facts.json',dict(facts,**{field:value}))
        with pytest.raises(ValueError):check(dict(row,facts_sha256=d))
    write(home/'facts.json',facts)
    (home/'README.md').write_text('edit')
    with pytest.raises(ValueError):check(row)


def test_context_manifest(tmp_path,monkeypatch):
    root=tmp_path/'local/lanes'
    monkeypatch.setattr(intake,'ROOT',root)
    rid='one__repo'
    for lane,name in intake.LANES.items():
        line=root/lane/'lines'/('p19-'+lane+'-'+rid)
        home=root/lane/'superset'/rid
        line.mkdir(parents=True)
        home.mkdir(parents=True)
        for f in ('Dockerfile','HANDBOOK.md'):(home/f).write_text('docs')
        ident=dict(id='sha256:'+'1'*64,repo=rid,batch='unit',commit='2'*40)
        parts={f:[4,intake.sha(home/f)] for f in ('Dockerfile','HANDBOOK.md')}
        parts['image.tar.gz']=[9,'3'*64]
        (home/'input.json').write_text(json.dumps(dict(ident,verified=True,parts=parts)))
        (home/'start.json').write_text(json.dumps(dict(ident,ok=True)))
        (line/'REPO_ID').write_text(rid)
        (line/'PUBLISH-HOLD').write_text('Local checkpoint. Do not publish.')
        row=dict(repo=rid,pipeline=name,upstream_status='checkpoint',publishable=False,config_digest=ident['id'],
                 commit=ident['commit'],manifest_digest='sha256:'+intake.sha(home/'input.json'),
                 docker='checkpoints/review/unit/'+rid,archive_sha256='3'*64,
                 dockerfile_sha256=parts['Dockerfile'][1],handbook_sha256=parts['HANDBOOK.md'][1])
        (line/'intake.json').write_text(json.dumps(row))
        assert intake.check(line)==row
        for k in ('pipeline','commit','config_digest','repo','manifest_digest','docker','handbook_sha256','archive_sha256','publishable'):
            (line/'intake.json').write_text(json.dumps(dict(row,**{k:'wrong'})))
            with pytest.raises(ValueError):intake.check(line)
        (line/'intake.json').write_text(json.dumps(row))
        (home/'HANDBOOK.md').write_text('changed')
        with pytest.raises(ValueError):intake.check(line)


def test_pair_diagnostics_find_identical_fixtures_after_rename_and_never_approve(pkg,tmp_path):
    import p19_compare
    path=pkg/'tests/input.py'
    path.write_text('def broken(:\\n    pass\\n')
    on=tmp_path/'one.tar'
    package.pack(pkg,on,package.check(pkg))
    task=pkg/'task.toml'
    task.write_text(task.read_text().replace('one__demo','one__demo-q02'))
    (pkg/'instruction.md').write_text('Check a separate batch.')
    path.rename(path.with_name('error.py'))
    two=tmp_path/'two.tar'
    package.pack(pkg,two,package.check(pkg))
    comparison=p19_compare.compare(on,two)
    assert comparison['requires_independent_review'] and 'decision' not in comparison
    assert comparison['common_cases'] is None and not comparison['same_instruction']
    assert any(r['primary']==['input.py'] and r['variant']==['error.py'] for r in comparison['common_inputs'])
    with pytest.raises(ValueError,match='same task'):
        p19_compare.compare(on,on)
    task.write_text(task.read_text().replace('one/demo','other/demo'))
    three=tmp_path/'three.tar'
    package.pack(pkg,three,package.check(pkg))
    with pytest.raises(ValueError,match='different source'):
        p19_compare.compare(on,three)
