"""Regrade isolation for a full /workspace submission."""
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import harbor,runner


@pytest.mark.parametrize('fresh',[False,True])
def test_station_volume_is_anonymous_and_only_for_answer_replay(tmp_path,monkeypatch,fresh):
    monkeypatch.setattr(harbor.toolchains,'selected',lambda pkg:'go')
    monkeypatch.setattr(harbor,'cached',lambda key:None)
    flags=harbor.args(tmp_path,**({'fresh_workspace':True} if fresh else {}))
    main=json.loads((tmp_path/'offline.yaml').read_text())['services']['main']
    assert flags==['--extra-docker-compose',str(tmp_path/'offline.yaml')]
    assert main['dns']==['127.0.0.1']
    assert main['network_mode']==main['build']['network']=='none'
    assert main['build']['args']['GO_BASE']==harbor.toolchains.settings('go')['alias']
    if fresh:
        assert main['volumes']==[dict(type='volume',target='/workspace',volume=dict(nocopy=True))]
    else:
        assert 'volumes' not in main


@pytest.mark.parametrize('error_at',[1,2,3,None])
def test_restore_never_uploads_into_existing_workspace(tmp_path,monkeypatch,error_at):
    monkeypatch.setitem(sys.modules,'harbor.agents.base',SimpleNamespace(BaseAgent=object))
    monkeypatch.setitem(sys.modules,'harbor.agents.installed.claude_code',SimpleNamespace(ClaudeCode=object))
    ns={}
    exec(runner.PLUGIN,ns)
    monkeypatch.setenv('FORGE_SUBMISSION',str(tmp_path))
    (tmp_path/'answer').mkdir()
    (tmp_path/'manifest.json').write_text(json.dumps({'entries':[dict(source='/workspace',path='answer')]}))
    calls=[]
    uploaded=[]
    class Environment:
        async def exec(self,*,command,user):
            calls.append((command,user))
            return SimpleNamespace(return_code=int(len(calls)==error_at))
        async def upload_dir(self,*,source_dir,target_dir):
            assert len(calls)==1
            uploaded.append((source_dir,target_dir))
    task=ns['Submission']().run('',Environment(),None)
    if error_at:
        with pytest.raises(RuntimeError):
            asyncio.run(task)
    else:
        asyncio.run(task)
    assert len(calls)==(error_at or 3)
    assert 'mountpoint -q /workspace' in calls[0][0] and 'ls -A' in calls[0][0]
    assert calls[0][1]=='root'
    assert uploaded==([] if error_at==1 else [(tmp_path/'answer','/workspace')])
    if not error_at:
        assert calls[-1][1]=='2000:2000'
