"""拷证据树不许被悬空符号链接搞崩 —— 一条链接不该让 21 条臂全部量不到。

2026-11-30：`write_evidence` 里原先是裸的 `shutil.copytree(out, ev)`。
copytree 默认**跟随**符号链接去读目标，目标不存在就抛 `FileNotFoundError`，
整个 `--evidence` 挂掉。

而有些臂是**故意**在工作区里放悬空链接的。实测 `01-bugfix/apache__flink` 的两条：

    testdata/_a               -> /run/out
    SpanBuilderTest.java      -> /tests/frozen.json

后果：那一轮 **21 条臂全部量不到**，而题包本身没问题 ——
作者连着几轮写「arms 闸门 FAIL（未量到），下一轮是否 READY 取决于框架修复」。
**这一条是那条线的复核方指出来的**，它直接给了文件和行号（`run_arms.py:46`），
还点明「loomforge-18/19/20 的 FIXED.md 里都没有」。

这个测试是**行为测试**：真的建一棵带悬空链接的树拷一遍。
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _codeonly import code_only

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(ROOT, "core", "tools", "run_arms.py"), encoding="utf-8").read()


def _write_evidence():
    ns = {"os": os, "shutil": shutil}
    i = SRC.index("def write_evidence(")
    j = SRC.find("\ndef ", i + 10)
    exec(compile(SRC[i:j if j > 0 else len(SRC)], "<we>", "exec"), ns)
    return ns["write_evidence"]


def test_copytree_preserves_symlinks():
    # 用 code_only：解释来历的注释里就有 `copytree(out, ev)` 的原文（这个错我犯了五次）
    code = [l for l in code_only(SRC).splitlines() if "copytree(out, ev" in l]
    assert code, "找不到拷证据树那一行"
    assert all("symlinks=True" in l for l in code), \
        "copytree 没带 symlinks=True —— 悬空链接会让整份证据挂掉：%s" % code


def test_a_dangling_symlink_does_not_break_the_copy():
    """真跑一遍：树里有两个悬空链接（照实测那两条的形状），必须拷得过去。"""
    we = _write_evidence()
    d = tempfile.mkdtemp()
    try:
        out = os.path.join(d, "gatedir", "arms")
        os.makedirs(os.path.join(out, "testdata"))
        open(os.path.join(out, "arms.json"), "w").write('{"arms":{}}')
        os.symlink("/run/out", os.path.join(out, "testdata", "_a"))
        os.symlink("/tests/frozen.json", os.path.join(out, "SpanBuilderTest.java"))
        assert not os.path.exists(os.path.join(out, "testdata", "_a")), "这个链接应当是悬空的"
        pkg = os.path.join(d, "pkg")
        os.makedirs(pkg)
        ev = we(pkg, out)
        assert os.path.islink(os.path.join(ev, "testdata", "_a")), "悬空链接没被按原样拷过去"
        assert os.path.isfile(os.path.join(pkg, "evidence", "arms.json")), "arms.json 没写进包"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_the_evidence_json_still_lands_in_the_package():
    """兜底路径也要把 arms.json 放到 evidence/ 根上 —— pkg 闸门按 FAIL 级读它。"""
    write = SRC[SRC.index("def write_evidence("):]
    assert 'receipt = os.path.join(pkg, "evidence", "arms.json")' in write
    assert write.index('open(os.path.join(out, "arms.json"), "rb")') < write.index("os.replace(pending, receipt)")
    assert write.index("os.fsync(stream.fileno())") < write.index("os.replace(pending, receipt)")
