"""闸门可以用单独的 docker daemon；agent 的轮次不许被带过去。

2026-11-30：一个和别的战役共用的 daemon 攒了 14,055 个镜像，每次删容器都同步触发全量回收，
九条线的闸门 15 分钟出不了一条臂。换一个干净的 daemon，起容器从 100–270 秒降到 4.7 秒。
"""
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = os.path.join(ROOT, "core", "tools", "env.sh")


def _docker_host(tmp_path, *, in_gate, gate_host):
    (tmp_path / "loom.env").write_text(
        "LOOM_DOCKER_HOST=unix:///a.sock\n" + ("LOOM_GATE_DOCKER_HOST=unix:///g.sock\n" if gate_host else ""))
    env = {"PATH": os.environ["PATH"], "LOOM_ROOT": str(tmp_path), "LOOM_ADAPTER": "x", "HOME": str(tmp_path)}
    if in_gate:
        env["LOOM_IN_GATE"] = "1"
    r = subprocess.run(["bash", "-c", '. "%s"; printf %%s "$DOCKER_HOST"' % ENV], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_gate_context_uses_the_gate_daemon(tmp_path):
    assert _docker_host(tmp_path, in_gate=True, gate_host=True) == "unix:///g.sock"


def test_rounds_stay_on_the_lane_daemon(tmp_path):
    assert _docker_host(tmp_path, in_gate=False, gate_host=True) == "unix:///a.sock"


def test_nothing_changes_when_it_is_not_configured(tmp_path):
    assert _docker_host(tmp_path, in_gate=True, gate_host=False) == "unix:///a.sock"


def test_both_gate_entrances_set_the_flag_before_sourcing_env():
    for f in ("run_gates.sh", "deliver.sh"):
        src = open(os.path.join(ROOT, "core", "tools", f), encoding="utf-8").read()
        assert src.index("export LOOM_IN_GATE=1") < src.index("env.sh\""), f


def test_an_agent_started_from_a_gate_goes_back_to_the_lane_daemon():
    src = open(os.path.join(ROOT, "core", "tools", "run_gates.sh"), encoding="utf-8").read()
    for ln in src.splitlines():
        if "run_agent.sh" in ln and not ln.lstrip().startswith("#") and "导出" not in ln:
            assert "env -u LOOM_IN_GATE" in ln, ln


def test_self_checks_prefer_the_gate_daemon_and_fall_back():
    """作者在轮内自跑判分也优先用闸门 daemon；装不进镜像就退回车道 daemon，不许直接失败。"""
    v = open(os.path.join(ROOT, "core", "tools", "verify.sh"), encoding="utf-8").read()
    i = v.index("LOOM_IN_GATE=1 bash \"$CODE/tools/ensure_image.sh\"")
    assert v[:i].rstrip().endswith("&&") and "fi\nENS=$(" in v[i:i + 400], "要是条件判断，失败了继续往下走"
    r = open(os.path.join(ROOT, "core", "tools", "run_arms.py"), encoding="utf-8").read()
    i = r.index('gate = os.environ.get("LOOM_GATE_DOCKER_HOST"')
    assert "returncode == 0" in r[i:i + 420] and "return" not in r[i:r.index("os.environ.update(LOOM_IN_GATE", i)].replace("returncode", "")
