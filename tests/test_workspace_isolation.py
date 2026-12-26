from pathlib import Path
import copy
import json
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import isolation as iso,runner
from workspace.review_hints import public_input_boundaries


def test_preflight_observes_devices_instead_of_kernel_control_files():
    for shell in (iso.PROBE,runner.PLUGIN):
        assert '/sys/class/net/*/ifindex' in shell and '/sys/class/net/lo/ifindex' in shell
        assert 'test "$#" = 1; test "$1"' in shell
        assert 'test ! -e /tests; test ! -e /solution;' in shell
        assert 'grep ^nameserver /etc/resolv.conf' in shell and 'test "$2" = 127.0.0.1' in shell
        assert 'test ! -e /var/run/docker.sock' in shell
        assert 'git rev-list --all --count' in shell


def test_restricted_launcher_is_local_and_single_use(tmp_path):
    path=tmp_path/'launch'
    text='exec /usr/local/bin/loom-claude --disallowedTools=Monitor "$@"\n'
    path.write_text(text)
    mounts=[dict(target=k,source=str(tmp_path/v),type='bind',read_only=True)
            for k,v in zip(iso.SOLVER_TARGETS,['launch','cli','socket'])]
    before=copy.deepcopy(mounts)
    iso.restricted_launcher(tmp_path,mounts)
    assert mounts==before
    import shlex
    argv=shlex.split(path.read_text())
    assert argv==['exec','/usr/local/bin/loom-claude','--disallowedTools=Monitor,WebFetch,WebSearch',
                  '--append-system-prompt',iso.PRIVACY_NOTICE,'$@']
    assert 'mount tables' in iso.PRIVACY_NOTICE and 'credentials' in iso.PRIVACY_NOTICE
    assert path.read_text().endswith(' "$@"\n')
    with pytest.raises(ValueError):iso.restricted_launcher(tmp_path,mounts)
    for m in mounts:
        altered=copy.deepcopy(mounts)
        altered[mounts.index(m)]['read_only']=False
        with pytest.raises(ValueError):iso.check_mounts(altered,tmp_path)
    with pytest.raises(ValueError):iso.check_mounts(mounts+[mounts[-1]],tmp_path)
    with pytest.raises(ValueError):iso.check_mounts(mounts,tmp_path.parent)


def test_container_has_only_expected_mounts():
    base=['sha256:'+'1'*64,'none',{'none':{}},False,None,'',None,[]]
    assert iso.topology(base)['mounts']==[]
    for idx,val in [(1,'bridge'),(2,{'none':{},'host':{}}),(3,True),(4,['NET_ADMIN']),
                    (5,'host'),(6,[{}]),(7,[dict(Destination='/tests',Type='bind',RW=False)])]:
        changed=copy.deepcopy(base)
        changed[idx]=val
        with pytest.raises(ValueError):iso.topology(changed)
    solver=copy.deepcopy(base)
    solver[-1]=[dict(Destination=k,Type='bind',RW=False) for k in iso.SOLVER_TARGETS]
    assert iso.topology(solver,solve=True)['network']=='none'
    solver[-1][-1]['RW']=True
    with pytest.raises(ValueError):iso.topology(solver,solve=True)
    replay=copy.deepcopy(base)
    replay[-1]=[dict(Destination='/workspace',Type='volume',RW=True)]
    assert iso.topology(replay,replay=True)['mounts']==['/workspace']
    replay[-1][0]['Type']='bind'
    with pytest.raises(ValueError):iso.topology(replay,replay=True)


def test_trace_records_no_tool_arguments_or_text(tmp_path):
    f=tmp_path/'session.jsonl'
    task='p19-02-one__demo'
    messages=[]
    for i,(name,field,value) in enumerate([('Bash','command','ls /workspace/tests'),
                                           ('Read','file_path','/tests/private'),
                                           ('WebFetch','url','https://invalid.example/private'),
                                           ('WebSearch','query','sensitive'),
                                           ('Bash','command','curl invalid.example'),
                                           ('Grep','pattern','p19-01-one__demo')]):
        a=dict(type='tool_use',id=str(i),name=name,input={field:value})
        b=dict(type='tool_result',tool_use_id=str(i),is_error=i==4,content='sensitive')
        messages.extend([dict(type=role,message={'content':[item]})
                        for role,item in [('assistant',a),('user',b)]])
    f.write_text(''.join(json.dumps(m)+'\n' for m in messages))
    result=iso.signals(f,task,6)
    assert [r['flags'] for r in result]==[['private'],['web'],['web'],['command'],['other-task']]
    assert result[3]==dict(call=9,result=10,error=True,flags=['command'])
    assert 'sensitive' not in str(result) and 'example' not in str(result)
    with pytest.raises(ValueError):iso.signals(f,task,7)
    f.write_text(f.read_text()+json.dumps(messages[-1])+'\n')
    with pytest.raises(ValueError):iso.signals(f,task,6)


@pytest.mark.parametrize('spec,word',[
    ('Files that cannot be read cause an error.','无权读取'),
    ('Relative to the current directory.','显式选择'),
    ('Run a clean build.','旧产物'),
    ('The input must be valid JSON.','非目标字段'),
    ('Keep the original spelling.','原始字节'),
    ('At most 5 positions may be added per operation.','累计范围'),
    ('A nil message is an error.','空指针'),
    ('Implement http.Flusher.','首个隐式动作'),
    ('A template can include another with a different suffix.','嵌套模板'),
    ('A watch is notified after commit.','无关写入')])
def test_review_prompts_are_advisory_and_grounded_in_named_files(tmp_path,spec,word):
    path=tmp_path/'environment/workspace/PROFILE.md'
    path.parent.mkdir(parents=True)
    path.write_text(spec)
    f=tmp_path/'instruction.md'
    f.write_text('Implement the command.')
    assert not any(word in m for m in public_input_boundaries(tmp_path))
    f.write_text('Implement the command described in PROFILE.md.')
    assert any('仅供复核' in m and 'workspace/PROFILE.md' in m and word in m
               for m in public_input_boundaries(tmp_path))
    assert path.read_text()==spec


@pytest.mark.parametrize('arm',['oracle','nop','eval'])
def test_exact_dns_overlay_and_immutable_prior_records(tmp_path,monkeypatch,arm):
    from workspace import harbor
    monkeypatch.setattr(iso.toolchains,'selected',lambda pkg:'go')
    monkeypatch.setattr(harbor,'cached',lambda key:None)
    flags=harbor.args(tmp_path,fresh_workspace=arm=='eval')
    overlay=tmp_path/'offline.yaml'
    assert flags==['--extra-docker-compose',str(overlay)]
    cfg=json.loads(overlay.read_text())
    main=cfg['services']['main']
    assert main['dns']==['127.0.0.1']
    config=dict(environment=dict(type='docker',force_build=True,extra_docker_compose=[str(overlay)]))
    for sub in ('job','job/trial'):
        directory=tmp_path/sub
        directory.mkdir()
        (directory/'config.json').write_text(json.dumps(config))
    assert iso.review(tmp_path,arm)['network']=='none'
    for value in (None,[],['192.0.2.2'],['127.0.0.1','192.0.2.2'],'127.0.0.1'):
        main['dns']=value
        overlay.write_text(json.dumps(cfg))
        with pytest.raises(ValueError,match='overlay'):iso.review(tmp_path,arm)
    del main['dns']
    overlay.write_text(json.dumps(cfg))
    assert iso.review(tmp_path,arm)['network']=='none'
    main['dns_search']=['example.invalid']
    overlay.write_text(json.dumps(cfg))
    with pytest.raises(ValueError,match='overlay'):iso.review(tmp_path,arm)


@pytest.mark.parametrize('bad',[False,True,'7200',-1,0,float('nan'),float('inf'),{},'$(date)'])
def test_ignore_untrusted_session_budget_text(bad):
    with pytest.raises(ValueError,match='session budget'):
        iso.session_notice(bad)


@pytest.mark.parametrize('seconds,word',[(3600,'3600'),(7200.0,'7200'),(17.25,'17.25')])
def test_time_notice_uses_agent_timeout_only(tmp_path,seconds,word):
    import shlex
    path=tmp_path/'launch'
    text='exec /usr/local/bin/loom-claude --disallowedTools=Monitor "$@"\n'
    path.write_text(text)
    pkg=tmp_path/'task/pkg'
    pkg.mkdir(parents=True)
    spec=pkg/'task.toml'
    spec.write_text('[agent]\ntimeout_sec = '+str(seconds)+'\n[verifier]\ntimeout_sec = 1001\n')
    prompt=pkg/'instruction.md'
    prompt.write_text('The original request.')
    mounts=[dict(target=k,source=str(tmp_path/v),type='bind',read_only=True)
            for k,v in zip(iso.SOLVER_TARGETS,['launch','cli','socket'])]
    iso.check_session_limit(tmp_path,{},dict())
    iso.restricted_launcher(tmp_path,mounts,seconds=seconds)
    argv=shlex.split(path.read_text())
    assert argv==['exec','/usr/local/bin/loom-claude','--disallowedTools=Monitor,WebFetch,WebSearch',
                  '--append-system-prompt',iso.session_notice(seconds),'$@']
    assert word+' seconds' in argv[4] and '1001' not in argv[4] and 'tool calls' in argv[4]
    assert 'original request' not in argv[4] and prompt.read_text()=='The original request.'
    runtime=dict(agent_limit_sec=seconds)
    iso.check_session_limit(tmp_path,{},runtime)
    for conf in ({'agent':{'max_timeout_sec':10}},{'agent':{'override_timeout_sec':1200}},
                 {'agent_timeout_multiplier':0.5},{'timeout_multiplier':2}):
        with pytest.raises(ValueError,match='time override'):
            iso.check_session_limit(tmp_path,conf,runtime)
    with pytest.raises(ValueError,match='wrong recorded'):
        iso.check_session_limit(tmp_path,{},dict(agent_limit_sec=seconds+1))
    path.write_text(path.read_text().replace(word+' seconds','5 seconds'))
    with pytest.raises(ValueError,match='notice differs'):
        iso.check_session_limit(tmp_path,{},runtime)
