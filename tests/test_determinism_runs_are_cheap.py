"""确定性复跑：并行时结果顺序不变、没量到重试一次、不重做参考扫描。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "core", "tools"))


def _run(tmp_path, monkeypatch, jobs, script):
    import run_arms
    pkg = tmp_path / "pkg"
    (pkg / "arms").mkdir(parents=True)
    (pkg / "arms" / "EXPECTED.json").write_text(json.dumps({"solution": 1.0, "empty": 0.0}))
    calls = []

    class R:
        returncode, stdout, stderr = 0, "", ""

    def one(pkg_, p, arm, out, tag, refscan=True):
        name = os.path.basename(out) if os.path.basename(out).startswith("det") else arm
        calls.append((name, refscan))
        return script(name)
    monkeypatch.setattr(run_arms, "sh", lambda *a, **k: R())
    monkeypatch.setattr(run_arms, "read_pkg", lambda q: {"image": "x"})
    monkeypatch.setattr(run_arms, "one_arm", one)
    monkeypatch.setenv("LOOM_ARMS_JOBS", str(jobs))
    monkeypatch.delenv("LOOM_ADAPTER", raising=False)
    monkeypatch.delenv("LOOM_GATE_DOCKER_HOST", raising=False)
    monkeypatch.setattr(sys, "argv", ["run_arms.py", str(pkg), "--out", str(tmp_path / "out"), "--runs", "3"])
    rc = run_arms.main()
    return rc, json.load(open(tmp_path / "out" / "arms.json")), calls


def test_serial_and_parallel_agree(tmp_path, monkeypatch):
    for jobs in (1, 4):
        d = tmp_path / str(jobs)
        d.mkdir()
        rc, res, calls = _run(d, monkeypatch, jobs, lambda n: (0.0 if n == "empty" else 1.0, True, ""))
        assert rc == 0 and res["verdict"] == "PASS"
        assert res["determinism"] == [1.0, 1.0, 1.0]
        assert sorted(n for n, _ in calls) == ["det2", "det3", "empty", "solution"]


def test_replays_do_not_redo_the_reference_scan(tmp_path, monkeypatch):
    _, _, calls = _run(tmp_path, monkeypatch, 4, lambda n: (0.0 if n == "empty" else 1.0, True, ""))
    assert [r for n, r in calls if n.startswith("det")] == [False, False]
    assert [r for n, r in calls if n == "solution"] == [True]


def test_drift_is_still_caught_in_order(tmp_path, monkeypatch):
    rc, res, _ = _run(tmp_path, monkeypatch, 4, lambda n: ({"empty": 0.0, "det3": 0.0}.get(n, 1.0), True, ""))
    assert rc == 1 and res["determinism"] == [1.0, 1.0, 0.0]


def test_an_unmeasured_replay_is_retried_once_then_reported(tmp_path, monkeypatch):
    rc, res, calls = _run(tmp_path, monkeypatch, 4,
                          lambda n: (None, False, "x") if n.startswith("det2") else (0.0 if n == "empty" else 1.0, True, ""))
    assert "det2-retry" in [n for n, _ in calls]
    # 退出码 3 而不是 1：这一场景里唯一的 bad 项是 `determinism-invalid:…`，它在
    # `_NOTMEAS` 里，于是 `_real` 为空 ⇒ 判决 UNDECIDABLE。按 run_arms.py 自己的口径
    # 「全部都是没量到 ⇒ UNDECIDABLE，由协调方补测量后重跑」，这正是要的结果 ——
    # 「复跑没量到」不是「量到了但不符期望」，不该退回作者。
    # 断言判决本身而不是退出码的数字：下次码值再调，这条测试不会误报。
    assert res["verdict"] == "UNDECIDABLE", res["verdict"]
    assert rc == 3 and [d["run"] for d in res["determinism_invalid"]] == [2]
