"""04 转成官方布局之后的判据：上一个分支留下的后台进程不许把判据弄崩，也不许活到写分的时候。

2026-11-30 实测（cpu-starve 臂）：`OSError: [Errno 26] Text file busy: '/workspace/executable'` ⇒ verifier_crash，
交付门据此拒绝了一个 17 条臂里另外 16 条全对的题包。
"""
import ast
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(ROOT, "adapters", "04-program-rebuild", "delivery", "to_harbor.py"), encoding="utf-8").read()


def _score_py():
    for n in ast.parse(SRC).body:
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "SCORE_PY":
            return ast.literal_eval(n.value)
    raise AssertionError("找不到 SCORE_PY")


def _leftovers(ws):
    out = []
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                if os.readlink("/proc/%s/exe" % d).startswith(os.path.realpath(ws) + "/"):
                    out.append(int(d))
            except OSError:
                pass
    return out


@pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="ETXTBSY 和 /proc 只有 Linux 有")
def test_a_running_leftover_does_not_crash_the_next_branch(tmp_path):
    ws, td, rd = tmp_path / "ws", tmp_path / "tests", tmp_path / "rd"
    for d in (ws, td / "blobs", rd, tmp_path / "w" / "branches"):
        d.mkdir(parents=True)
    run = b"""#!/bin/bash
./executable 60 >/dev/null 2>&1 &
disown
echo '<testsuite><testcase classname="c" name="t"/></testsuite>' > eval/results.xml
"""
    for b in ("aa", "bb"):
        with tarfile.open(td / "blobs" / (b + ".tar.gz"), "w:gz") as t:
            i = tarfile.TarInfo("eval/run.sh")
            i.size, i.mode = len(run), 0o755
            t.addfile(i, io.BytesIO(run))
    (td / "tests.json").write_text(json.dumps({"branches": {b: {"tests": ["c.t"]} for b in ("aa", "bb")}}))
    (td / "frozen.json").write_text(json.dumps({"n": 2}))
    (tmp_path / "score.py").write_text(_score_py())
    keep = os.path.exists("/tmp/executable")
    assert not keep, "这个测试要用 /tmp/executable"
    shutil.copy(shutil.which("sleep"), "/tmp/executable")
    try:
        r = subprocess.run([sys.executable, str(tmp_path / "score.py"), str(ws), str(td), str(rd), "ratio"],
                           capture_output=True, text=True, timeout=60, env=dict(os.environ, LOOM_VWORK=str(tmp_path / "w")))
        assert r.returncode == 0, r.stderr
        assert (rd / "reward.txt").read_text().strip() == "1.000000", r.stdout
        time.sleep(0.2)
        assert _leftovers(ws) == [], "候选的后台进程活过了写分"
    finally:
        os.remove("/tmp/executable")
        for p in _leftovers(ws):
            os.kill(p, 9)


def test_the_reward_is_written_after_the_cleanup():
    s = _score_py()
    assert 0 < s.rindex("_reap(ws)") < s.index('os.path.join(rd, "reward.txt")')
    i = s.index('shutil.copy("/tmp/executable"')
    assert s.rindex("_wipe(", 0, i) > s.rindex("_reap(ws)", 0, i), "先杀、再删、再放"


def test_the_hidden_tree_is_root_only_before_the_candidate_runs(tmp_path):
    """候选以 nobody 跑；eval/ 是 0755、cases.json 是 0644 就等于把答案放在它手边（实测一道题偷看拿 262/262）。"""
    s = _score_py()
    i = s.index("def _root_only(root):")
    ns = {"os": os}
    exec(s[i:s.index("\n\n\n", i)], ns)
    ev = tmp_path / "eval"
    (ev / "tests").mkdir(parents=True)
    (ev / "cases.json").write_text("[]")
    (ev / "run.sh").write_text("#!/bin/bash\n")
    os.chmod(ev / "run.sh", 0o755)
    out = tmp_path / "outside"
    out.write_text("x")
    os.chmod(out, 0o644)
    os.symlink(out, ev / "link")
    ns["_root_only"](str(ev))
    for p in (ev, ev / "tests", ev / "cases.json", ev / "run.sh"):
        assert os.stat(p).st_mode & 0o077 == 0, p
    assert os.stat(ev / "run.sh").st_mode & 0o100, "run.sh 的执行位不能丢"
    assert os.stat(out).st_mode & 0o777 == 0o644, "跟着符号链接改了外面的文件"
    body = s[s.index("for b, names in sorted(active.items()):"):]
    assert body.index("t.extractall(ws)") < body.index('_root_only(os.path.join(ws, "eval"))') < body.index('["bash", "eval/run.sh"]')
