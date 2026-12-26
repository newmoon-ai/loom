"""判据必须能清掉悬空的 `$WS/eval` 符号链接，而不是崩掉。

2026-11-30：`force-invalid` 这条臂故意把 `$WS/eval` 做成**悬空符号链接**，
契约要求判据给出「valid=1 且 reward=0」—— 有效地判 0 分，而不是崩。实测它崩了：

    FileExistsError: [Errno 17] File exists: '/workspace/eval'
    FATAL: score.py rc=1

根因是 `shutil.rmtree(p, ignore_errors=True)`：**rmtree 对符号链接什么都不做**
（只处理目录，遇到 symlink 抛 NotADirectoryError，而 ignore_errors=True 把错也吞了），
于是后面 `extractall` 撞上那个还在的链接。

这是 04 这一类交付路上最后一条挂住的臂 —— 前面 `solution`/`env-hostile`/`norm-abuse`
三条已经靠「参考解摊开」修掉了（4 条挂 → 1 条挂）。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(ROOT, "adapters", "04-program-rebuild", "delivery", "to_harbor.py"),
           encoding="utf-8").read()


def test_the_judge_has_a_wipe_that_handles_symlinks():
    assert "def _wipe(" in SRC, "score.py 模板里没有能清符号链接的 _wipe"
    i = SRC.find("def _wipe(")
    blk = SRC[i:i + 900]
    assert "islink" in blk, "_wipe 不认符号链接 —— rmtree 对 symlink 什么都不做"
    assert "unlink" in blk, "_wipe 认出了符号链接却不删它"


def test_eval_is_cleared_through_wipe_not_rmtree():
    m = re.search(r'^\s*shutil\.rmtree\(os\.path\.join\(ws, "eval"\)', SRC, re.M)
    assert not m, "又回到 shutil.rmtree 清 eval 了 —— 悬空符号链接会让判据崩"
    assert '_wipe(os.path.join(ws, "eval"))' in SRC, "清 eval 没走 _wipe"


def test_the_behaviour_is_actually_right():
    """把 _wipe 抠出来真跑一遍：目录、文件、悬空链接三种都要清掉。"""
    import shutil as _sh
    import tempfile
    ns = {"os": os, "shutil": _sh}
    i = SRC.find("def _wipe(")
    j = SRC.find("\npassed_total", i)
    exec(compile(SRC[i:j], "<wipe>", "exec"), ns)
    wipe = ns["_wipe"]
    d = tempfile.mkdtemp()
    try:
        # 目录
        os.makedirs(os.path.join(d, "a", "sub"))
        wipe(os.path.join(d, "a"))
        assert not os.path.exists(os.path.join(d, "a"))
        # 普通文件
        open(os.path.join(d, "b"), "w").close()
        wipe(os.path.join(d, "b"))
        assert not os.path.exists(os.path.join(d, "b"))
        # 悬空符号链接 —— 这是出事的那一种
        os.symlink(os.path.join(d, "nope"), os.path.join(d, "c"))
        assert os.path.islink(os.path.join(d, "c"))
        wipe(os.path.join(d, "c"))
        assert not os.path.islink(os.path.join(d, "c")), "悬空符号链接没被清掉"
        # 清完之后能在原地建目录（这是 extractall 会做的事）
        os.makedirs(os.path.join(d, "c"))
    finally:
        _sh.rmtree(d, ignore_errors=True)
