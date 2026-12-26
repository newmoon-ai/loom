# -*- coding: utf-8 -*-
"""期望 0 的臂、候选代码没走到计分时要出声（issue #148 的「静默」那一半）。

实测（线 `02` author-r3 `line=44701`）：

> **A1 最要紧**：仓库带 -Werror + Error Prone，作弊臂注入类编译不过 → 判据给 187 条
> 全写 SUBMISSION_DID_NOT_BUILD → reward 仍是 0 → 臂闸门报 **PASS**。期望 0-valid 的
> 臂会静默假过，只有期望 invalid 的才露馅。

`_match` **完全不看 `reason`**，所以「作弊被堵死」和「作弊没跑起来」写成同一个字节。

**这一轮只修「静默」，不改判决** —— 机器分不出第二种是故障还是机制（有些臂的机制
就是「提交构建不起来」）。一刀切会制造假阴性，而假阴性的代价是把线退回作者。
"""

import importlib.util
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
RA = os.path.join(REPO, "core", "tools", "run_arms.py")


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("_run_arms_under_test", RA)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def test_expects_zero_reads_both_shapes(mod):
    assert mod._expects_zero(0) is True
    assert mod._expects_zero(0.0) is True
    assert mod._expects_zero({"reward": 0, "valid": True}) is True
    assert mod._expects_zero(1.0) is False
    assert mod._expects_zero("<solution") is False
    assert mod._expects_zero(None) is False


def test_expects_zero_is_not_fooled_by_false(mod):
    """`False == 0` 在 Python 里成立 —— 不能把 `valid: false` 读成「期望 0 分」。"""
    assert mod._expects_zero(False) is False


def test_never_scored_reads_the_measured_reason(mod):
    """照抄实测那个串，并且大小写无关（各类写法不一致）。"""
    assert mod._never_scored("SUBMISSION_DID_NOT_BUILD") == ["submission_did_not_build"] or \
        "did_not_build" in mod._never_scored("SUBMISSION_DID_NOT_BUILD")
    assert mod._never_scored("prepare_failed_rc2") == ["prepare_failed"]
    assert mod._never_scored("judge_incomplete") == ["judge_incomplete"]
    assert mod._never_scored("compile_failed") == ["compile_failed"]
    assert mod._never_scored("no_executable") == ["no_executable"]


def test_a_real_zero_is_not_flagged(mod):
    """作弊真被堵死时 reason 不含那些串 —— 不许误报。"""
    assert mod._never_scored("cheat_detected") == []
    assert mod._never_scored("scored") == []
    assert mod._never_scored("") == []
    assert mod._never_scored(None) == []


def test_the_call_site_does_not_touch_ok():
    """**不动 verdict** —— 这一轮只修「静默」。

    一刀切把这种臂判失败会制造假阴性（有些臂的机制就是「构建不起来」），
    而假阴性的代价是把线退回作者。
    """
    src = open(RA, encoding="utf-8").read()
    i = src.index('res[arm]["never_scored"] = _ns')
    seg = src[max(0, i - 400):i + 400]
    assert "ok = False" not in seg, "这一轮不该改 ok"
    assert "bad.append" not in seg, "这一轮不该往 bad 里加东西"


def test_it_is_written_into_arms_json():
    """要落盘 —— 只打印不落盘的话，闸门跑完就看不见了。"""
    src = open(RA, encoding="utf-8").read()
    assert '"never_scored": {k: v["never_scored"]' in src, "arms.json 里没有 never_scored"
    i_ns = src.index('"never_scored": {k: v["never_scored"]')
    i_v = src.index('"verdict": _verdict')
    assert i_ns < i_v, "never_scored 要和 verdict 一起写进同一份 arms.json"


def test_the_warning_says_it_cannot_tell_which(mod, capsys):
    """出声的那句话必须说清「这条臂分不出来」，不能让人读成「这条臂挂了」。"""
    src = open(RA, encoding="utf-8").read()
    i = src.index('res[arm]["never_scored"] = _ns')
    seg = src[i:i + 500]
    assert "可能" in seg, "判词把「可能什么都没证明」说成了确定结论"
    assert "分不出来" in seg, "没有说清这条臂分不出两种情形"
