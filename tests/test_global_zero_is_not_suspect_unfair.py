# -*- coding: utf-8 -*-
"""全局判零分支命中时不打 `suspect-unfair`（issue #167 第 ③ 条）。

实测线 `08-3`（h4，`harbor=FAIL`）：两次盲测各跑约 70 分钟、239 / 280 次工具调用、
**正常结束**、都判 0，`flag = suspect-unfair`，`reason = None`。

真因在 `ctrf.json` 里（17 个样本）：

    C00 提交树不干净（全局判零分支）    15
    真实不符（期望 reject / 实测 rc=0）   2

原文：`s02: 全局判零分支命中 C00_submission_tree_dirty,C02_sample_mismatch`

`suspect-unfair` 的语义是「解题者正常收尾、**判据量到了**、判 0 ⇒ 可能题不公平」。
全局判零命中时第二个前提不成立 —— 判据在答案之前就清零了，**答案不可观测**。
把它记成「可能不公平」，等于把人力引向翻题面找难度问题（08-3 就是这么白烧的）。
"""

import os
import re
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BLIND = os.path.join(REPO, "core", "tools", "blind_solve.sh")


@pytest.fixture(scope="module")
def fn():
    """把 `_global_zero_branches` 从脚本里抽出来，按它真实的样子跑。"""
    src = open(BLIND, encoding="utf-8").read()
    m = re.search(r"(def _global_zero_branches\(reason\):\n(?:(?:[ \t].*)?\n)*?)\n\n", src)
    assert m, "脚本里找不到 _global_zero_branches —— 形状变了"
    ns = {}
    exec(compile(m.group(1), "<gz>", "exec"), ns)
    return ns["_global_zero_branches"]


def test_it_reads_the_measured_message(fn):
    """照抄 08-3 的实测原文。"""
    got = fn("s02: 全局判零分支命中 C00_submission_tree_dirty,C02_sample_mismatch")
    assert got == ["C00_submission_tree_dirty", "C02_sample_mismatch"], got


def test_several_messages_are_deduped(fn):
    """#152 的回落会把多条 message 拼起来；同一个分支只算一次。"""
    got = fn("s02: 全局判零分支命中 C00_a,C02_b; s03: 全局判零分支命中 C00_a,C02_b")
    assert got == ["C00_a", "C02_b"], got


def test_a_plain_mismatch_is_not_a_global_branch(fn):
    """真答错不算全局判零 —— 那种该继续走 suspect-unfair。"""
    assert fn("s01: 期望 reject，实测 rc=0 timeout=False") == []
    assert fn("sample_mismatch:s09") == []


def test_empty_and_none_are_safe(fn):
    assert fn(None) == []
    assert fn("") == []


def test_the_flag_branch_exists_and_comes_before_suspect_unfair():
    """新分支要排在 `suspect-unfair` 的 `else` **之前** —— 否则永远走不到。"""
    src = open(BLIND, encoding="utf-8").read()
    i_new = src.index('rec["flag"] = "zero-by-global-branch"')
    i_old = src.index('rec["flag"] = "suspect-unfair"')
    assert i_new < i_old, "新分支排在 suspect-unfair 之后了，走不到"


def test_the_why_names_the_branch_and_points_at_the_judging_rule():
    """判词要**点名分支**，并指向 JUDGING 那条（判零条件必须在题面里有原句）。

    一个只说「全局判零」不说哪个分支的判词，和 `reason=None` 一样没用。
    """
    src = open(BLIND, encoding="utf-8").read()
    i = src.index('rec["flag"] = "zero-by-global-branch"')
    seg = src[i:i + 700]
    assert "_global_zero_branches(vreason)" in seg, "判词里没有把分支名取出来"
    assert "题面里有原句" in seg, "没有指向 JUDGING:263 那条规则"
    assert "不是「题不公平」的证据" in seg, "没有说清这个 0 不是公平性证据"


def test_gave_up_still_wins_for_a_low_tool_count():
    """工具调用太少仍然先判 gave-up —— 这个补丁不许改掉那条的优先级。"""
    src = open(BLIND, encoding="utf-8").read()
    i_gave = src.index('rec["flag"] = "gave-up"')
    i_new = src.index('rec["flag"] = "zero-by-global-branch"')
    assert i_gave < i_new, "gave-up 的优先级被这个补丁挪后了"
