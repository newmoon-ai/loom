# -*- coding: utf-8 -*-
"""判零条件必须在题面里找得到原句（`JUDGING.md:263`，issue #167）。

规则早就写着，而**没有任何闸门查它**。实测代价：线 `08-3` 的判据有 7 个全局判零
分支（`C00_submission_tree_dirty` …），而 70 行题面里
`clean|dirty|untracked|working tree|git status` **零命中**。两次盲测各跑 70 分钟，
17 个样本里 15 个被 `C00` 清零 —— 解题者被一条题面没说的要求判了 0，流水线记成
「可能不公平」，烧掉一个 `harbor=FAIL`。

**不是规则缺失，是规则存在且无人执行。**

这一组把 `check_delivery.py` 里那段检查**从源码切出来跑**（不复述它的逻辑），
绑上它用到的名字（`P` / `inst` / `ok` / `note`）。
"""

import json
import os
import re

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CD = os.path.join(REPO, "core", "tools", "check_delivery.py")

BRANCHES = ("C00_submission_tree_dirty", "C01_target_set_missing", "C02_sample_mismatch")


def _block():
    src = open(CD, encoding="utf-8").read()
    m = re.search(r'(# ---- 判零条件必须在题面里找得到原句.*?\n)\nprint\(\)', src, re.S)
    assert m, "check_delivery.py 里找不到那段检查 —— 形状变了"
    return m.group(1)


def _run(tmp_path, judge_branches, decl=None, inst_text="题面正文"):
    """造一个最小题包跑那段检查，返回 (失败条目, 告警条目)。"""
    P = tmp_path / "pkg"
    (P / "tests").mkdir(parents=True)
    if judge_branches is not None:
        (P / "tests" / "checks.py").write_text(
            "\n".join("if %s: return 0" % b for b in judge_branches), encoding="utf-8")
    if decl is not None:
        (P / "tests" / "zero-conditions.json").write_text(
            json.dumps(decl, ensure_ascii=False), encoding="utf-8")

    bad, warn = [], []
    ns = {
        "os": os, "re": re, "json": json,
        "P": str(P), "inst": inst_text,
        "ok": lambda cond, msg: None if cond else bad.append(msg),
        "note": lambda cond, msg: None if cond else warn.append(msg),
    }
    exec(compile(_block(), "<zero>", "exec"), ns)
    return bad, warn


def test_no_declaration_warns_and_lists_the_branches(tmp_path):
    """这是 08-3 的形状：判据有分支、没有声明 ⇒ WARN，并把分支名列出来。"""
    bad, warn = _run(tmp_path, BRANCHES)
    assert bad == [], "不该是硬失败 —— 现存 35 道交付的包都没有这个文件"
    assert len(warn) == 1, warn
    assert "C00_submission_tree_dirty" in warn[0], warn[0]
    assert "题面里找得到原句" in warn[0], "没有指向 JUDGING 那条规则"


def test_a_complete_declaration_passes(tmp_path):
    """声明齐全、quote 逐字在题面里 ⇒ 不报任何东西。"""
    inst = "提交前工作树必须干净。目标集必须齐全。样本必须逐条匹配。"
    decl = [{"branch": "C00_submission_tree_dirty", "quote": "提交前工作树必须干净"},
            {"branch": "C01_target_set_missing", "quote": "目标集必须齐全"},
            {"branch": "C02_sample_mismatch", "quote": "样本必须逐条匹配"}]
    bad, warn = _run(tmp_path, BRANCHES, decl=decl, inst_text=inst)
    assert bad == [] and warn == [], (bad, warn)


def test_a_missing_entry_is_a_hard_failure(tmp_path):
    """声明里漏了一个分支 ⇒ FAIL（不是 WARN）—— 作者已经在做这件事了，漏的是真漏。"""
    inst = "提交前工作树必须干净。目标集必须齐全。"
    decl = [{"branch": "C00_submission_tree_dirty", "quote": "提交前工作树必须干净"},
            {"branch": "C01_target_set_missing", "quote": "目标集必须齐全"}]
    bad, _warn = _run(tmp_path, BRANCHES, decl=decl, inst_text=inst)
    assert any("C02_sample_mismatch" in b for b in bad), bad


def test_a_quote_that_is_not_in_the_statement_is_a_hard_failure(tmp_path):
    """声明了却对不上，**比没声明更坏** —— 它看起来像已经核过了。"""
    decl = [{"branch": b, "quote": "题面里根本没有这句话"} for b in BRANCHES]
    bad, _warn = _run(tmp_path, BRANCHES, decl=decl, inst_text="题面正文")
    assert any("逐字出现在 instruction.md" in b for b in bad), bad


def test_an_empty_quote_is_a_hard_failure(tmp_path):
    """空 quote 也算对不上 —— 否则填个空串就能骗过这道闸门。"""
    decl = [{"branch": b, "quote": ""} for b in BRANCHES]
    bad, _warn = _run(tmp_path, BRANCHES, decl=decl, inst_text="题面正文")
    assert any("逐字出现在 instruction.md" in b for b in bad), bad


def test_a_package_without_a_judge_is_silent(tmp_path):
    """没有 tests/checks.py ⇒ 什么都不报（别的类不一定有这个文件）。"""
    bad, warn = _run(tmp_path, None)
    assert bad == [] and warn == []


def test_a_judge_without_global_branches_is_silent(tmp_path):
    """判据里没有 C\\d\\d_ 分支 ⇒ 什么都不报。"""
    bad, warn = _run(tmp_path, ())
    assert bad == [] and warn == []


def test_a_malformed_declaration_is_a_hard_failure(tmp_path):
    """声明不是数组 ⇒ FAIL。坏掉的声明不能被当成「没声明」静静放过。"""
    bad, _warn = _run(tmp_path, BRANCHES, decl={"branch": "C00_x"})
    assert any("要是一个数组" in b for b in bad), bad
