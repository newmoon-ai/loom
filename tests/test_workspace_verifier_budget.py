from pathlib import Path
import subprocess as sp
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import receiver


@pytest.mark.parametrize('seconds,took,warn,remain',[
    (3000,56.0,False,'2944.0'),
    (3000,2249.0,False,'751.0'),
    (3000,2250.0,True,'750.0'),
    (3000,2956.39,True,'43.6'),
    (3000.2,3012.1,True,'0.0'),
])
def test_full_entry_uses_declared_limit_not_docker_grace(monkeypatch,capsys,seconds,took,warn,remain):
    times=iter([10,10+took])
    monkeypatch.setattr(receiver.time,'monotonic',lambda:next(times))
    calls=[]
    def execute(argv,*,timeout):
        calls.append((argv,timeout))
    receiver._timed_judge(execute,'submission',seconds)
    assert calls==[(['/tests/test.sh'],3030)]
    stream=capsys.readouterr()
    assert not stream.out
    assert ('余量偏小' in stream.err)==warn
    assert 'submission' in stream.err and f'剩余 {remain}s' in stream.err


@pytest.mark.parametrize('closed',[False,True])
def test_timeout_is_not_masked_by_budget_diagnostics(monkeypatch,capsys,closed):
    exc=sp.TimeoutExpired(['private'],3030)
    def execute(argv,*,timeout):
        raise exc
    times=iter([0,3030.1])
    monkeypatch.setattr(receiver.time,'monotonic',lambda:next(times))
    if closed:
        class Closed:
            def write(self,*_):raise BrokenPipeError
        monkeypatch.setattr(receiver.sys,'stderr',Closed())
    with pytest.raises(sp.TimeoutExpired) as caught:
        receiver._timed_judge(execute,'oracle',3000)
    assert caught.value is exc
    if not closed:
        stream=capsys.readouterr()
        assert '余量偏小' in stream.err and 'private' not in stream.err and not stream.out
