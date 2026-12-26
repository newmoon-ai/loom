"""Exercise the actual template's process check without launching a task or verifier."""
from pathlib import Path
import ast
import subprocess as sp
from types import SimpleNamespace
import pytest


def judge_state(table):
    p=Path(__file__).resolve().parents[1]/'tools/workspace/template/tests/judge.py'
    module=ast.parse(p.read_text())
    module.body=[node for node in module.body if isinstance(node,ast.FunctionDef)
                 and node.name in ('live_agent_processes','verify_cleanup')]
    def ps(cmd,**options):
        assert cmd==['/usr/bin/ps','-e','-o','euid=,stat='] and options['check'] and options['timeout']==10
        result=next(table)
        if isinstance(result,Exception):raise result
        return SimpleNamespace(stdout=result)
    env={'subprocess':SimpleNamespace(run=ps),'time':SimpleNamespace(sleep=lambda _:None)}
    exec(compile(module,str(p),'exec'),env)
    env['verify_cleanup']()


def test_exited_non_reaped_children_do_not_count_as_running():
    judge_state(iter(['0 Ss\n0 R\n2000 Zs\n2000 Z\n2020 R\n']))
    judge_state(iter(['0 Ss\n2000 D\n','0 Ss\n2000 Z\n']))


@pytest.mark.parametrize('state',['R','D','S','Sl','T','t','I'])
def test_running_and_stopped_processes_invalidate(state):
    with pytest.raises(RuntimeError,match='cleanup'):
        judge_state(iter([f'0 Ss\n2000 {state}\n']*10))


@pytest.mark.parametrize('out',['','2000 Z\n','0 Ss\n2000\n','0 Ss\nBAD Z\n',
                                sp.TimeoutExpired(['ps'],10),sp.CalledProcessError(1,['ps'])])
def test_bad_probes_are_invalid(out):
    with pytest.raises((ValueError,RuntimeError,sp.SubprocessError)):
        judge_state(iter([out]))
