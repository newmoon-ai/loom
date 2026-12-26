"""Bound scratch allocations without changing the model or Docker runtime."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux host limits")
src = Path(__file__).resolve().parents[1] / "core/tools/p19_role_relay.py"
spec = importlib.util.spec_from_file_location("role_budget", src)
relay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(relay)


@pytest.mark.parametrize("role,batch,claimed", [
    ("author", "example", "author"), ("reviewer", "P19-checkpoint", "author"),
    ("solver", "P19-checkpoint", "solver"), ("reviewer", "P19-checkpoint", ""),
])
def test_unrelated_process_unchanged(monkeypatch, role, batch, claimed):
    import resource
    monkeypatch.setattr(resource, "getrlimit", lambda key: pytest.fail("unrelated role"))
    assert relay.bound_host_data(role, {"LOOM_BATCH": batch, "LOOM_P19_ROLE": claimed}) is None


@pytest.mark.parametrize("role", ["author", "reviewer"])
@pytest.mark.parametrize("soft,hard,want", [
    (-1,-1,16), (32,-1,16), (24,32,16), (8,12,8), (16,20,16), (0,10,0),
])
def test_never_raise_the_limit_or_change_the_hard_limit(monkeypatch, role, soft, hard, want):
    import resource
    limit = lambda n: resource.RLIM_INFINITY if n == -1 else n * 1024**3
    writes = []
    monkeypatch.setattr(resource, "getrlimit", lambda key: (limit(soft),limit(hard)))
    monkeypatch.setattr(resource, "setrlimit", lambda key, value: writes.append((key,value)))
    result = relay.bound_host_data(role, {"LOOM_BATCH": "P19-checkpoint", "LOOM_P19_ROLE": role})
    assert result == limit(want)
    expected = [(resource.RLIMIT_DATA, (limit(want),limit(hard)))] if soft != want else []
    assert writes == expected


def test_wrapper_exec_and_isolated_probe(tmp_path):
    import resource
    before = resource.getrlimit(resource.RLIMIT_DATA)
    env = {"LOOM_BATCH": "P19-checkpoint", "LOOM_P19_ROLE": "reviewer", "PATH": os.defpath}
    line = tmp_path / "lines/demo"
    line.mkdir(parents=True)
    # Use a small inherited ceiling for this child only. A second allocation
    # fails locally and the launcher remains usable. No multi-GB allocation.
    child = """
import resource
import subprocess, sys
k = resource.RLIMIT_DATA
soft,hard = resource.getrlimit(k)
assert 0 <= soft <= 16*1024**3
resource.setrlimit(k,(min(soft,96*1024**2),hard))
subprocess.run([sys.executable,'-IB','-c', '''
try:
    buf = bytearray(112*1024**2)
except MemoryError:
    print("limited")
else:
    raise AssertionError("missing inherited ceiling")
'''], check=True)
print("parent-ok")
"""
    p = subprocess.run([sys.executable, "-IB", str(src), str(line), "reviewer",
                        sys.executable, "-IB", "-c", child], env=env, timeout=15,
                       capture_output=True, text=True, check=True)
    assert p.stdout.splitlines() == ["limited","parent-ok"]
    assert "host_data_limit_bytes=" in p.stderr and "role_transport=original" in p.stderr
    assert resource.getrlimit(resource.RLIMIT_DATA) == before
