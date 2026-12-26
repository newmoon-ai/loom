# -*- coding: utf-8 -*-
"""号占没占：问不到 ≠ 没被占（issue #179）。

`bump_version.sh` 的占用检查原先是：

    [ -n "$(git ls-remote --tags origin "refs/tags/${CAND}" 2>/dev/null)" ]

**空输出在「这个号没被占」和「问不到远端」时是同一个样子。** 出网不稳的机器上，
查询失败 ⇒ 输出空 ⇒ 判成「没被占」⇒ 可能把远端已占的号再铸一次。代价写在同一个
文件里：「远端留下一个指向错提交的凭据，并且让后续打号跳过七道验证」。

同一个坑我自己踩了一整场：每轮用 `git ls-remote … | wc -l` 核凭据，报过四次
「半铸」「标待推」，而事后权威清点显示那四个全都早就在远端。
"""

import os
import re
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BV = os.path.join(REPO, "tools", "bump_version.sh")


def _seg():
    s = open(BV, encoding="utf-8").read()
    i = s.index('_rem=$(git ls-remote')
    return s[max(0, i - 600):i + 900]


def test_the_exit_code_is_captured_separately():
    """退出码要和输出分开看，而且**紧接着**取 —— 中间插命令就取错了。"""
    s = open(BV, encoding="utf-8").read()
    i = s.index('_rem=$(git ls-remote')
    rest = s[i:i + 300].splitlines()
    nxt = [ln.strip() for ln in rest[1:] if ln.strip()][0]
    assert nxt == "_lsrc=$?", "取退出码之前插了别的命令：%r" % nxt


def test_a_failed_query_stops_instead_of_assuming_free():
    """问不到就停 —— 不许当成「没被占」继续铸。"""
    seg = _seg()
    i = seg.index('_lsrc=$?')
    tail = seg[i:i + 600]
    assert "die" in tail, "问不到的时候没有停下来"
    assert "不能当成没被占" in tail, "判词没说清为什么要停"


def test_the_old_conflating_form_is_gone():
    """旧写法（把 ls-remote 直接塞进 `[ -n … ]`）不许再出现在占用检查里。"""
    s = open(BV, encoding="utf-8").read()
    assert '[ -n "$(git ls-remote' not in s, \
        "还有把查询塞进 [ -n … ] 的写法 —— 问不到会被读成没被占"


def test_a_nonempty_answer_still_skips_the_number():
    """真的被占了 ⇒ 换下一个号，这条行为不能丢。"""
    seg = _seg()
    assert '[ -n "$_rem" ]' in seg, "没有「输出非空 ⇒ 被占」这一支"
    i = seg.index('[ -n "$_rem" ]')
    assert "continue" in seg[i:i + 300], "被占之后没有继续换号"


def test_the_script_still_parses():
    r = subprocess.run(("bash", "-n", BV), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
