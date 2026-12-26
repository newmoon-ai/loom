# -*- coding: utf-8 -*-
"""盲测记录要带上零分的原因，并点名它来自哪里（issue #152）。

实测三次 08-5 盲测的 `verifier_reason` 全是 `null`，而区分信息在
`verifier/logs/verifier/ctrf.json` 的 `message` 里：

    harbor-08-5-153945  3972 s / 124 tools  sample_mismatch:s09                 → 16/17
    harbor-08-5-194412  4434 s / 207 tools  sample_mismatch:s10                 → 16/17
    harbor-08-5-212331  4676 s / 222 tools  sample_mismatch:p01,…,p05           → 12/17

被当成「题过难」的那次 0 分，解题者**只差一个样本**。在流水线里 `16/17` 和 `0/17`
完全同形 —— 都是 `reward=0.0`、都被打上 `suspect-unfair`。

这一组做两件事：

1. 把 `blind_solve.sh` 内嵌的那段 Python **抽出来 `ast.parse`** —— `bash -n` 查不出
   内嵌 Python 的语法错，而这个脚本的主体就是那段 Python。
2. 把 `_ctrf_messages` 抽出来按真实 CTRF 形状跑，并守住「空结果要能和真的没有
   message 区分开」这条。
"""

import ast
import os
import re

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BLIND = os.path.join(REPO, "core", "tools", "blind_solve.sh")


def _py_blocks(src):
    """把 shell 里的 `python3 ... <<'XX'` 这类 heredoc 块抽出来。"""
    blocks = []
    for m in re.finditer(r"<<'([A-Za-z_][A-Za-z0-9_]*)'\n(.*?)\n\1\n", src, re.S):
        blocks.append((m.group(1), m.group(2)))
    return blocks


def test_the_embedded_python_parses():
    """内嵌 Python 的语法要单独验 —— `bash -n` 对它是盲的。"""
    src = open(BLIND, encoding="utf-8").read()
    blocks = _py_blocks(src)
    assert blocks, "一个 heredoc 块都没抽到 —— 抽取方式和脚本形状对不上"
    parsed = 0
    for name, body in blocks:
        if "import json" not in body and "json.load" not in body:
            continue          # 不是那段 Python
        ast.parse(body)       # 语法错在这里抛
        parsed += 1
    assert parsed >= 1, "没找到那段读 json 的 Python 块"


@pytest.fixture(scope="module")
def ctrf_fn():
    """把 `_ctrf_messages` 从脚本里抽出来，按它真实的样子跑。"""
    src = open(BLIND, encoding="utf-8").read()
    m = re.search(r"(def _ctrf_messages\(obj, _out=None\):\n(?:(?:[ \t].*)?\n)*?)\n\n", src)
    assert m, "脚本里找不到 _ctrf_messages —— 形状变了"
    ns = {}
    exec(compile(m.group(1), "<ctrf>", "exec"), ns)
    return ns["_ctrf_messages"]


def test_it_finds_the_real_sample_mismatch_message(ctrf_fn):
    """照抄实测形状：message 在 results.tests[] 里。"""
    doc = {"results": {"tool": {"name": "verifier"},
                       "summary": {"tests": 17, "passed": 16, "failed": 1},
                       "tests": [{"name": "s09", "status": "failed",
                                  "message": "sample_mismatch:s09"},
                                 {"name": "s10", "status": "passed", "message": ""}]}}
    assert ctrf_fn(doc) == ["sample_mismatch:s09"]


def test_it_does_not_guess_the_nesting(ctrf_fn):
    """message 摆在别的层级也要找到 —— 不同产出器位置不一样。

    猜错层级会得到空列表，而**空列表和「报告里真的没有 message」外观相同** ——
    那正是这个补丁要修的那类毛病，修它的时候不能再犯一次。
    """
    assert ctrf_fn({"message": "顶层"}) == ["顶层"]
    assert ctrf_fn([{"a": {"b": [{"message": "深层"}]}}]) == ["深层"]
    assert ctrf_fn({"results": {"tests": [{"message": "sample_mismatch:p01,p02"}]}}) \
        == ["sample_mismatch:p01,p02"]


def test_empty_and_blank_messages_are_dropped(ctrf_fn):
    """空串、纯空白、非字符串都不算 —— 否则回落会产出一个空的 reason，
    而那和「没有 reason」长得一样。"""
    assert ctrf_fn({"message": ""}) == []
    assert ctrf_fn({"message": "   "}) == []
    assert ctrf_fn({"message": 0}) == []
    assert ctrf_fn({"message": None}) == []
    assert ctrf_fn({}) == []
    assert ctrf_fn([]) == []


def test_the_record_names_where_the_reason_came_from():
    """记录里要有 `verifier_reason_source` —— 一个不说自己来自哪里的 reason，
    和一个真 reason 外观相同。"""
    src = open(BLIND, encoding="utf-8").read()
    assert '"verifier_reason_source": vsource' in src, "记录里没有来源字段"
    assert 'vsource = "verifier.log"' in src, "verifier.log 这一支没记来源"
    assert 'vsource = "ctrf.json"' in src, "ctrf.json 这一支没记来源"


def test_the_flag_logic_is_untouched():
    """这个补丁不许改任何判语 —— 它只搬信息，不改判决。"""
    src = open(BLIND, encoding="utf-8").read()
    for flag in ("suspect-unfair", "gave-up", "capped-short-budget", "not-measured",
                 "agent-died"):
        assert '"%s"' % flag in src, "判语 %s 不见了" % flag
