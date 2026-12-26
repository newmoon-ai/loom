"""Pin each external language stage independently of the Python verifier."""
import json
from pathlib import Path
import sys
import tomllib

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_receive
from workspace import harbor,package,provenance,receipts,runtime_overlay,scaffold,toolchains

RUNTIMES=['javascript','php','java','csharp']


def example(root,key):
    pkg=root/'task/pkg'
    info=dict(pipeline='03-terminal',repo='one__demo',dockerfile_sha256='1'*64)
    scaffold.init(pkg,root/'p19-03-one__demo',info,'v1')
    f=pkg/'task.toml'
    f.write_text(f.read_text().replace('P19_REPLACE_ME','a').replace('[loom]',f'[loom]\ntoolchain = "{key}"'))
    for g in ('instruction.md','LICENSE.md','solution/solve.sh','tests/checks.py'):
        t=pkg/g
        t.write_text(t.read_text().replace('P19_REPLACE_ME','fixture'))
    ws=pkg/'environment/workspace'
    (ws/'source').write_text('editable starter')
    (ws.parent/'Dockerfile').write_text(package.recipe(ws,'1'*64,key))
    return pkg


@pytest.mark.parametrize('key',RUNTIMES)
def test_two_parents_one_sealed_workspace(key,tmp_path,monkeypatch):
    pkg=example(tmp_path,key)
    package.check(pkg)
    cfg=toolchains.settings(key)
    runtime=cfg['runtime']
    df=pkg/'environment/Dockerfile'
    text=df.read_text()
    assert cfg['pin']==toolchains.settings('python')['pin']!=runtime['pin']
    assert cfg['config']!=runtime['config']
    assert 'FROM $RUNTIME_BASE AS runtime\nFROM $TOOLCHAIN_BASE AS solver' in text
    assert text.count('COPY workspace/ /workspace/')==1
    assert text.index('COPY --from=runtime')<text.index('COPY workspace/')
    assert all(x.startswith('RUN --network=none ') for x in text.splitlines() if x.startswith('RUN '))
    assert 'p19-public/' not in text and 'network=host' not in text
    cache={}
    for b in (cfg,runtime):
        assert '@sha256:' in b['pin'] and len(b['config'])==71
        assert 'ARG '+b['arg']+'='+b['pin'] in text
        assert b['alias'] not in text
        cache[b['alias']]=b['config']
    monkeypatch.setattr(package.sp,'check_output',lambda cmd,text:cache[cmd[-1]])
    assert package.cached(key)==cfg['config']
    assert p19_receive.resolve(key,True)==[
        '--pull=false','--build-context',cfg['pin']+'=docker-image://'+cfg['alias'],
        '--build-context',runtime['pin']+'=docker-image://'+runtime['alias']]
    assert p19_receive.resolve(key,False)==['--pull']
    assert toolchains.cli_args(cfg)==[
        '--build-arg','TOOLCHAIN_BASE='+cfg['alias'],'--build-arg','RUNTIME_BASE='+runtime['alias']]
    harbor.args(tmp_path)
    svc=json.loads((tmp_path/'offline.yaml').read_text())['services']['main']
    assert svc['build']==dict(network='none',args={'TOOLCHAIN_BASE':cfg['alias'],'RUNTIME_BASE':runtime['alias']})
    cache[runtime['alias']]=cfg['config']
    with pytest.raises(ValueError,match='wrong verified base'):
        p19_receive.resolve(key,True)
    df.write_text(text.replace(runtime['pin'],cfg['pin']))
    with pytest.raises(ValueError):package.check(pkg)


@pytest.mark.parametrize('key',RUNTIMES)
@pytest.mark.parametrize('public',[True,False])
def test_second_stage_must_be_in_receipt(tmp_path,key,public):
    cfg=toolchains.settings(key)
    stage=cfg['runtime']
    runtime=dict(index=stage['pin'],config=None if public else stage['config'])
    assert toolchains.runtime_proof(cfg,public)==runtime
    sha=package.sha
    image='sha256:'+'1'*64
    (tmp_path/'id').write_text(image)
    (tmp_path/'build.log').write_text('build')
    package.save(tmp_path/'meta.json',{'containerimage.config.digest':image})
    identity=dict(git=dict(files=2),toolchain=key,base=cfg['pin'])
    receipt=dict(git=identity['git'],toolchain=key,public_index=cfg['pin'],task='terminal-bench/demo',
                 image=image,metadata=sha(tmp_path/'meta.json'),build=sha(tmp_path/'build.log'),
                 archive_sha256='0'*64,loaded=True,started=True,no_cache=True,user=2000,public_pull=public,
                 base_resolution='public-digest' if public else 'verified-cache',
                 parent_config=None if public else cfg['config'])
    def validate(**extra):
        f=tmp_path/'receiver.json'
        f.write_text(json.dumps({**receipt,**extra}))
        stamp=dict(task='demo',built=sha(f),archive=receipt['archive_sha256'])
        return receipts.build_record(tmp_path,stamp,identity,False)
    assert validate(runtime=runtime)['runtime']==runtime
    with pytest.raises(ValueError):validate()
    with pytest.raises(ValueError):validate(runtime=dict(runtime,index=cfg['pin']))
    with pytest.raises(ValueError):validate(runtime=dict(runtime,config=cfg['config']))


@pytest.mark.parametrize('key',RUNTIMES)
def test_native_tool_hint(tmp_path,key):
    line=tmp_path/'lines'/'fixture'
    source=tmp_path/'superset'/'one__demo'/'input.json'
    source.parent.mkdir(parents=True)
    package.save(source,dict(repo='one__demo',commit='a'*40,tool=key+':local',verified=True))
    info=dict(repo='one__demo',commit='a'*40,pipeline='03-terminal',manifest_digest='sha256:'+package.sha(source))
    values=tomllib.loads(provenance.defaults(line,info))
    assert values['toolchain']==values['language']==values['upstream_language']==key


@pytest.mark.parametrize('key',['python','ruby','go','rust'])
def test_single_parent_recipes_have_no_runtime(key):
    b=toolchains.settings(key)
    assert toolchains.stages(b)==[b]
    assert toolchains.runtime_proof(b) is None
    assert toolchains.build_args(b)=={b['arg']:b['alias']}
    assert runtime_overlay.source(b)==runtime_overlay.install(key)==''
