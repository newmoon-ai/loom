"""参考解要摊开进 `/tmp/armpkg/solution/`，不是留着归档 —— 两个 runner 都要。

2026-11-30：臂的 `prepare.sh` 按契约做

    cp -a /tmp/armpkg/solution/. "$W"/
    { echo 'export HOME=/nonexistent-home …'; cat "$W/compile.sh"; } > "$W/compile-hostile.sh"

它预期那个目录里是**文件**。而题包的 `solution/` 装的是 `solve.sh` + `submission.tar.gz`
（参考解打成了 tar）。交付期臂判实测：

    solution     prepare_failed_rc1
    env-hostile  cat: /workspace/compile.sh: No such file or directory
    norm-abuse   sed: can't read /workspace/compile.sh
    force-invalid verifier_crash

四条臂连「该被计分的那一步」都没走到，整个交付卡住 ——
而同一个包在环内的臂门是 16/16 PASS，因为那条路径没走 prepare 拿参考解。
**两个 runner 必须一起修**，否则环里过了交付照样挂。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_shared_runner_unpacks_it():
    t = open(os.path.join(ROOT, "core", "tools", "run_arms.py"), encoding="utf-8").read()
    assert "/tmp/armpkg/solution/submission.tar.gz" in t, \
        "共用 runner 没有解开参考解归档"
    i = t.find("/tmp/armpkg/solution/submission.tar.gz")
    assert "tar -xzf" in t[i - 200:i + 300], "没有真的 tar -xzf 解开"


def test_the_own_runner_unpacks_it_too():
    t = open(os.path.join(ROOT, "adapters", "04-program-rebuild", "arms", "arms.sh"),
             encoding="utf-8").read()
    assert "/tmp/armpkg/solution/submission.tar.gz" in t, \
        "04 自带 runner 没有解开参考解归档"
    assert "tar -xzf" in t, "没有真的解开"


def test_both_keep_the_archive():
    """归档本身要留着 —— 有的臂直接用 tar（norm-abuse 就 sed 它）。"""
    for rel in ("core/tools/run_arms.py",
                "adapters/04-program-rebuild/arms/arms.sh"):
        t = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        i = t.find("/tmp/armpkg/solution/submission.tar.gz")
        assert i > 0
        blk = t[i:i + 400]
        assert not re.search(r"rm -f .*submission\.tar\.gz", blk), \
            "%s 解开之后把归档删了 —— 有的臂要用它" % rel
