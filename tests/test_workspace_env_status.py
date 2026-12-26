from pathlib import Path
import json
import subprocess as sp
import sys
import pytest


@pytest.mark.parametrize('bad',[False,True])
def test_role_status_is_fixed_booleans_only(tmp_path,bad):
    author=Path(__file__).resolve().parents[1]/'tools/p19_author.py'
    command=[sys.executable,'-IB',str(author),'env-status']
    if bad:command.append('EXTRA_PRIVATE_FIELD')
    value='DO_NOT_ECHO_TEST_DATA'
    env=dict(LINE_DIR=value,DOCKER_HOST='',LOOM_BATCH=value,EXTRA_PRIVATE_FIELD=value)
    p=sp.run(command,cwd=tmp_path,env=env,stdout=sp.PIPE,stderr=sp.PIPE,timeout=10,text=True)
    assert value not in p.stdout+p.stderr and 'EXTRA_PRIVATE_FIELD' not in p.stdout+p.stderr
    if bad:
        assert p.returncode==2 and not p.stdout
    else:
        assert p.returncode==0 and not p.stderr
        data=json.loads(p.stdout)
        assert set(data)=={'LINE_DIR','LOOM_CORE','LOOM_ROOT','LOOM_BATCH','LOOM_ADAPTER',
                           'LOOM_PY','DOCKER_HOST','TMPDIR'}
        assert all(type(v) is bool for v in data.values())
        assert {k for k,v in data.items() if v}=={'LINE_DIR','LOOM_BATCH'}
    assert not list(tmp_path.iterdir())
