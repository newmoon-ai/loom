"""因为**我们自己的环境**没量到的臂重试一次；判据自己的问题不重试（重试只会把它藏起来）。

2026-11-30：01/flink 的 i5 一次起容器失败（/tmp 写满）让整轮判 FAIL；01/wasmtime 两条臂因为臂名带大写、
判据镜像标签非法，被记成 image_missing。记录里留的错误是 docker 永远的最后一行，真正的原因丢了。
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "core", "tools"))


def _measure(monkeypatch, results):
    import run_arms
    it = iter(results)
    calls = []

    def one(*a, **k):
        calls.append(a)
        return next(it)
    monkeypatch.setattr(run_arms, "one_arm", one)
    monkeypatch.setenv("LOOM_ARM_RETRY_WAIT", "0")
    return run_arms.measure("pkg", {}, "a", "out", "t"), len(calls)


def test_infra_failures_get_one_more_try(monkeypatch):
    for why in ("image_missing", "container_start_failed:x", "runner_error:OSError"):
        got, n = _measure(monkeypatch, [(None, False, why), (0.0, True, "")])
        assert got == (0.0, True, "") and n == 2, why


def test_only_one_more(monkeypatch):
    got, n = _measure(monkeypatch, [(None, False, "image_missing")] * 2)
    assert got[1] is False and n == 2


def test_judge_failures_are_not_retried(monkeypatch):
    for why in ("verifier_crash", "missing_reward", "verifier_timeout", "judge_probe_failure", "prepare_failed_rc1"):
        _, n = _measure(monkeypatch, [(None, False, why)])
        assert n == 1, why


def test_the_useful_docker_line_is_kept(tmp_path, monkeypatch):
    import run_arms

    class R:
        returncode = 125
        stdout = ""
        stderr = ("docker: Error response from daemon: failed to create temp dir: no space left on device\n\n"
                  "Run 'docker run --help' for more information\n")

    class Ok(R):
        returncode = 0
    monkeypatch.setattr(run_arms, "sh", lambda *a, **k: Ok() if "inspect" in a else R())
    r = run_arms.one_arm(str(tmp_path), {"cpus": 1, "mem": 1, "image": "x", "ws": "/w", "artifacts": []}, "a", str(tmp_path / "o"), "t")
    assert "no_space_left_on_device" in r[2], r


def test_verifier_tags_are_always_legal():
    src = open(os.path.join(ROOT, "core", "tools", "verify.sh"), encoding="utf-8").read()
    lines = [x for x in src.splitlines() if x.startswith("TAG=")]
    for t in ("wasmtime-5d71c0-partial-fix-A", "x-_.", "A_b.C", "run-1-sysv_spoof_oracle"):
        sh = "PKG=/x/pkg; TAG='%s'\n%s\nprintf %%s \"$TAG\"" % (t, "\n".join(x for x in lines if "printf" in x))
        out = subprocess.run(["bash", "-c", sh], capture_output=True, text=True).stdout
        assert re.fullmatch(r"[a-z0-9]+(?:[._-]+[a-z0-9]+)*", out), (t, out)
