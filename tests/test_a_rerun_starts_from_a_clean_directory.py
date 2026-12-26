"""重跑一条臂必须从空目录开始 —— 判分只看「有没有 reward.txt」，上一遍留下的会被当成这一遍的分。

2026-11-30：闸门链被停掉重跑，复用同一个 --out；09/git__git 的 i6 审计在同一条臂目录里看到
reward.txt=1 与 invalid.json={"invalid_reason":"image_missing"} 并存。
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "core", "tools"))


def test_one_arm_does_not_see_the_previous_reward(tmp_path, monkeypatch):
    import run_arms
    out = tmp_path / "out"
    stale = out / "empty" / "verifier" / "logs" / "verifier"
    stale.mkdir(parents=True)
    (stale / "reward.txt").write_text("1\n")
    seen = {}

    class R:
        returncode, stdout, stderr = 1, "", "boom"
    # 起容器就失败：这一遍什么都没产出
    monkeypatch.setattr(run_arms, "sh", lambda *a, **k: R())
    r = run_arms.one_arm(str(tmp_path), {"cpus": 1, "mem": 1, "image": "x", "ws": "/w", "artifacts": []}, "empty", str(out), "t")
    seen["left"] = os.path.exists(str(stale / "reward.txt"))
    assert r[1] is False
    assert not seen["left"], "上一遍的 reward.txt 还在，会被当成这一遍的分"


def test_verify_clears_previous_results_before_doing_anything():
    src = open(os.path.join(ROOT, "core", "tools", "verify.sh"), encoding="utf-8").read()
    i = src.index('rm -rf "$OUT/logs"')
    assert i < src.index("ensure_image.sh"), "要在任何可能提前退出的步骤之前清"
    assert re.search(r'rm -rf "\$OUT/logs" "\$OUT/invalid\.json"', src)
