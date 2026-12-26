# -*- coding: utf-8 -*-
"""探针要点名「整类零探测」，别让它藏在全局计数里（issue #174，承 #87/#173）。

实测按类拆开（`--probe-thresholds`）：

    04-program-rebuild     共  5  咬住  0  量不到  5   ← 整类零探测
    其余九类                              量不到 0 或 1

全局数是「咬得住 39 / 量不到 7（共 46）」—— 读起来像 85% 探到了，真相是
**九类全探到、一类整个没探到**。04 的六道真闸门全是 NATIVE(3) 或 SKIP-docker(3)，
对它而言「门槛卡住了」和「门槛根本没被检查」仍然同形，正是 #87 的条件。

这一组把那段报告**从源码切出来跑**（不复述它的逻辑），喂合成的 verdicts。
"""

import io
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SA = os.path.join(REPO, "tools", "selftest_adapter.py")


def _block():
    src = open(SA, encoding="utf-8").read()
    m = re.search(r"(    # 按类列出探测覆盖.*?% \"、\".join\(zero\)\)\n.*?% \(len\(bit\), len\(verdicts\)\)\)\n)",
                  src, re.S)
    assert m, "selftest_adapter.py 里找不到那段按类报告 —— 形状变了"
    import textwrap
    return textwrap.dedent(m.group(1))


def _run(verdicts):
    bit = [x for x in verdicts if x[2] == "BITES"]
    buf = io.StringIO()
    old = sys.stdout
    sys.stdout = buf
    try:
        exec(compile(_block(), "<probe>", "exec"),
             {"verdicts": verdicts, "bit": bit, "sorted": sorted, "len": len, "print": print})
    finally:
        sys.stdout = old
    return buf.getvalue()


def test_a_class_with_zero_probed_thresholds_is_named():
    """04 的形状：有门槛、一条都没咬住 ⇒ 必须点名。"""
    v = [("04-program-rebuild", "min_branches", "UNPROBEABLE", "原生闸门"),
         ("04-program-rebuild", "min_active_tests", "UNPROBEABLE", "原生闸门"),
         ("01-bugfix", "min_x", "BITES", "")]
    out = _run(v)
    assert "整类零探测" in out, out
    # 「整类零探测」出现两次：表格行尾的 ← 标记，和下面那行点名的警告。
    # 取 [1] 拿到的是两次之间那一小段（只有换行和 `**`）—— 要取最后一段。
    assert "04-program-rebuild" in out.split("整类零探测")[-1], "没点出是哪一类"


def test_a_fully_probed_set_says_nothing_extra():
    """全都咬住时不该冒出「整类零探测」。"""
    v = [("01-bugfix", "a", "BITES", ""), ("02-feature", "b", "BITES", "")]
    out = _run(v)
    assert "整类零探测" not in out, out


def test_a_class_with_one_bite_is_not_flagged():
    """咬住 1 条就不是「零探测」—— 别把部分覆盖说成零覆盖。"""
    v = [("06-refactor", "a", "BITES", ""), ("06-refactor", "b", "UNPROBEABLE", "撞硬规矩")]
    out = _run(v)
    assert "整类零探测" not in out, out
    assert "06-refactor" in out, "按类的那张表里应该还是有它"


def test_every_class_appears_in_the_per_class_table():
    """按类的表要把每一类都列出来，不只列出问题的那些。"""
    v = [("01-bugfix", "a", "BITES", ""), ("04-program-rebuild", "b", "UNPROBEABLE", "x")]
    out = _run(v)
    for nm in ("01-bugfix", "04-program-rebuild"):
        assert nm in out, (nm, out)


def test_it_warns_against_reading_the_global_ratio_as_fine():
    """要写明别把全局比例读成「基本都量到了」—— 那正是这个补丁要挡的误读。"""
    v = [("04-program-rebuild", "a", "UNPROBEABLE", "x"), ("01-bugfix", "b", "BITES", "")]
    out = _run(v)
    assert "不要把全局" in out, out
    assert "1/2" in out, "没把实际的全局比例填进去"
