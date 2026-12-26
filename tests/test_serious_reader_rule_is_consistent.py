# -*- coding: utf-8 -*-
"""「认真读者基线」不许既取消又派发（issue #150）。

坐标：composed prompt 里 `line 1128` 写着这条**取消**，而派发那句在同一份文件里出现
**9 处以上**（739/1991/2713/3409/4105/4801/5497/7137/7745），只有 `line 6544` 说不要开。
源头是 `prompts/base/STANDING.md:75` 和 `candidate-author.md:88-96`，
而 `candidate-reviewer.md:24` 早就写着「不要跑了」。

量到的后果：**5 条线的 d1 照着这条已取消的规则产出了材料清单**，并在报告里点名请
评审方盲跑（`01` author-r1 `line=22409`、`01-3` author-r1 `line=24731`）—— 没有人消费它们。
"""

import glob
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

DISPATCH = "认真读者基线由复核方"          # 派发：说复核方会跑
CANCEL = "「认真读者」基线这条已取消"       # 取消


def _all_prompts():
    out = glob.glob(os.path.join(REPO, "prompts", "base", "*.md"))
    out += glob.glob(os.path.join(REPO, "adapters", "*", "prompts", "*", "*.md"))
    return out


def test_there_are_prompts_to_check():
    """先证明被查的集合非空 —— 否则下面几条在拿空集对空集。"""
    assert len(_all_prompts()) > 20, len(_all_prompts())


def test_the_dispatch_sentence_is_gone_everywhere():
    """派发句不许留在任何一份提示词里 —— 渲染产物也算。

    渲染产物是作者真正读到的东西；源头改了而产物没重渲染，作者读到的还是旧的。
    """
    bad = [os.path.relpath(p, REPO) for p in _all_prompts()
           if DISPATCH in open(p, encoding="utf-8").read()]
    assert not bad, ("这些提示词还在派发一条已取消的规则：\n  " + "\n  ".join(bad[:8])
                     + ("\n  …共 %d 个" % len(bad) if len(bad) > 8 else ""))


def test_the_cancellation_is_stated_in_standing_rules():
    """取消要写在常设规则里 —— 它进每一份渲染产物。"""
    s = open(os.path.join(REPO, "prompts", "base", "STANDING.md"), encoding="utf-8").read()
    assert CANCEL in s, "常设规则里没有这条取消"
    i = s.index(CANCEL)
    seg = s[i:i + 600]
    assert "没有人消费" in seg, "没写明产出的清单没人消费（那是这条的实测代价）"
    assert "题面不许把答案送出去" in seg, "没写明保留下来的是哪一条"


def test_the_still_valid_measurement_rule_was_not_deleted():
    """「难度结论必须与测量一致／没测过就写未测量」**不在取消之列**，不许连坐删掉。"""
    s = open(os.path.join(REPO, "prompts", "base", "STANDING.md"), encoding="utf-8").read()
    assert "难度结论必须与测量一致" in s, "把仍然有效的那条一起删了"
    assert "不许用设计论证冒充测量" in s, "同上"


def test_the_lesson_outlives_the_rule():
    """历史来处要留 —— 规则取消了，但「跑基线的人不能是在这件事上有立场的人」仍然成立。

    删掉它等于把 tb4 三条线空转 20–36 轮的代价白付一次。
    """
    s = open(os.path.join(REPO, "prompts", "base", "candidate-author.md"), encoding="utf-8").read()
    assert "不能是在这件事上有立场的人" in s, "把那条比规则活得久的教训删掉了"
    assert "20–36 轮" in s or "20-36 轮" in s, "实测代价的数字没留下"


def test_the_reviewer_side_still_says_do_not_run():
    """复核方那边本来就写对了，不许被这次改动带歪。"""
    s = open(os.path.join(REPO, "prompts", "base", "candidate-reviewer.md"), encoding="utf-8").read()
    assert "基线不要跑了" in s, "复核方那条「不要跑了」没了"
