# -*- coding: utf-8 -*-
"""「作者这一轮没写报告」这个标注，实现期和候选期必须都落进状态。

2026-12-12（#84）：`finish_impl.sh` 把闸门摘要解析成 `CK`、按 `HASREP` 给它加上
`-NO_REPORT`，**然后一次都没用过**；而 `finish_cand.sh` 同样的两行是真的写进 `STATE` 的。
于是实现期传 `HASREP` 这第四个参数等于白传 —— 一个「跑完了但没写报告」的实现轮，
在状态里和「跑完了也写了报告」长得一样。

闸门判决本身没丢（状态行一直带着完整的 `check=…`），丢的只是这个标注；
但两个阶段对同一个参数待遇不同，是**算出来没人用的变量**那一类 —— 它让人以为
这件事被记下来了。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMPL = open(os.path.join(ROOT, "core", "tools", "finish_impl.sh"), encoding="utf-8").read()
CAND = open(os.path.join(ROOT, "core", "tools", "finish_cand.sh"), encoding="utf-8").read()
DELIVER = open(os.path.join(ROOT, "core", "tools", "deliver.sh"), encoding="utf-8").read()


def test_both_phases_compute_the_no_report_mark():
    for name, body in (("finish_impl.sh", IMPL), ("finish_cand.sh", CAND)):
        assert "-NO_REPORT" in body, "%s 不再算「没写报告」这个标注了" % name
        assert "HASREP" in body, "%s 不再收 HASREP 这个参数了" % name


def test_the_implement_phase_actually_writes_it():
    """#84 的本体：实现期算出来的 CK 必须真的落进状态，不能算完就扔。"""
    i_ck = IMPL.index("-NO_REPORT")
    state = [l for l in IMPL.split("\n") if '> "$L/STATE"' in l]
    assert state, "finish_impl.sh 不再写 STATE 了"
    used = any("$CK" in l or "GSUM_STATE" in l for l in state)
    assert used, (
        "实现期的 CK 算出来没有进状态行 —— HASREP 这个参数等于白传（#84）。\n"
        "状态行：\n  " + "\n  ".join(state))
    assert i_ck < IMPL.index('> "$L/STATE"'), "CK 算在写状态之后了"


def test_the_mark_does_not_break_the_delivery_gate():
    """`check=PASS-NO_REPORT` 必须仍然匹配交付门的 `check=PASS*`。

    那两处是带尾通配的 glob，所以加后缀是安全的 —— 这条测试把这个前提钉住：
    哪天有人把它改成精确比较，这里会红，而不是让一条「没写报告」的线被静默退回。
    """
    assert "check=PASS*)" in DELIVER, (
        "deliver.sh 不再用 check=PASS* 的带尾通配了 —— check=PASS-NO_REPORT 会不匹配")
    # 顺带：候选期用 ${CK%%-*} 去后缀再比，这个惯例也不许丢
    assert re.search(r"\$\{CK%%-\*\}", CAND), "候选期不再去后缀比较 CK 了"
