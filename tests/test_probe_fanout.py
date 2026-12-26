# -*- coding: utf-8 -*-
"""`probe_fanout.sh`：分片并发跑探针，事实必须和串行逐条一致。

实测 2026-12-14（11 张 superset）：串行 54 秒 → 并发 8 **14 秒**，
11 个镜像 × 11 个字段逐条相同，`probe_rc` 也相同。

为什么是新文件而不是改 `probe_material.sh`：那个脚本是现在所有路由判决的唯一量具，
记录构造在一段内嵌 python 里，并行化要把 150 行循环体改成函数。
**量具坏了的代价比慢一点大得多**，所以在驱动层分片。
"""

import os
import re

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
FAN = os.path.join(REPO, "tools", "probe_fanout.sh")
PROBE = os.path.join(REPO, "tools", "probe_material.sh")


def _src():
    return open(FAN, encoding="utf-8").read()


def test_it_exists_and_is_executable_shell():
    assert os.path.exists(FAN), "tools/probe_fanout.sh 不在"
    assert _src().startswith("#!/bin/bash"), "不是 bash 脚本"


def test_it_proves_the_shards_are_a_partition_before_running():
    """分片必须不重不漏，**跑之前**先验证。

    否则「少探了几张」和「那几张本来就不在」外观相同 —— 这个仓反复付过代价的形状。
    """
    s = _src()
    assert "分片不是划分" in s, "没有验证分片是个划分"
    i = s.index("分片不是划分")
    head = s[:i]
    assert "shard." in head and "sort -u" in head, "划分验证没有真的去数"


def test_image_names_are_escaped_before_becoming_a_regex():
    """镜像名要逐字转义 —— 不转义 `.` 会匹配任意字符，一片可能吃掉别片的镜像，

    而合并后的总数仍然对得上，看不出来。"""
    s = _src()
    assert re.search(r"sed 's/\[\]\.\[", s), "分片正则没有转义镜像名"
    assert '"^($re)\\$"' in s or "^($re)" in s, "分片正则没有锚定"


def test_it_checks_the_record_count_against_the_image_count():
    """记录数对不上就要红，并且要把各片的日志尾部打出来 —— 否则无从查起。"""
    s = _src()
    assert "记录数对不上" in s, "没有核对记录数"
    assert "exit 3" in s, "记录数对不上却不以非 0 退出"


def test_it_does_not_touch_the_measuring_instrument():
    """扇出工具不许改写 probe_material.sh。"""
    s = _src()
    for bad in (">" + " \"$PROBE\"", "sed -i", "tee \"$PROBE\""):
        assert bad not in s, "扇出工具在改量具：%s" % bad
    assert os.path.exists(PROBE), "量具不在了"


def test_an_empty_match_is_called_out_not_silently_accepted():
    """一张都没匹配到要明说 —— 空结果和「真的没有」同形。"""
    s = _src()
    assert "空结果和「真的没有」同形" in s, "没有把空匹配和真的没有区分开"


def test_shards_are_round_robin_not_contiguous():
    """轮转分片：慢镜像在列表里往往挨着，按块切会让一片扛下全部慢的。"""
    s = _src()
    assert "% JOBS" in s, "不是轮转分片"
