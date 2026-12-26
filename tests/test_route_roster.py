# -*- coding: utf-8 -*-
"""`--roster`：把判决倒置成派单。

工具叫「路由」，但在这之前它只输出**按仓列出它能试哪几类**，要回答
「03 能吃哪些仓」得把 90 个块自己倒置一遍 —— 几百个仓时不可用。

更要紧的是派单需要的是**能 docker run 的那个引用**：拿着仓名开不了线。
"""

import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "tools"))
import route_material as R

SRC = open(os.path.join(REPO, "tools", "route_material.py"), encoding="utf-8").read()


def test_the_flag_exists():
    assert '"--roster"' in SRC, "没有 --roster"


def test_the_roster_carries_the_image_not_just_the_repo_name():
    """拿着仓名开不了线 —— 派单要带 docker run 得上的那个引用。"""
    out = {"b2-aaaaaaaaaaaaaaaa-x__y-fh8-1": {"03": {"verdict": "TRY", "rows": []}}}
    facts = {"b2-aaaaaaaaaaaaaaaa-x__y-fh8-1": {"image": "loom-src/b2-aaaaaaaaaaaaaaaa-x__y-fh8-1:v1"}}
    m = R.collapse_by_repo(out, ["03"], facts)
    assert m["x__y"]["03"]["best_image"] == "loom-src/b2-aaaaaaaaaaaaaaaa-x__y-fh8-1:v1"
    assert '"image": d.get("best_image")' in SRC, "派单没有把镜像打出来"


def test_unprobed_is_not_dispatchable():
    """**量不到既不是通过也不是不合格。**

    把 UNPROBED 放进派单，等于拿一张没量到的镜像去开线。
    """
    m = re.search(r'if d\["verdict"\] in \(([^)]*)\)', SRC)
    assert m, "找不到判定可派的那一行 —— 这条测试的尺子失效了，先修尺子"
    allowed = set(re.findall(r'"([A-Z]+)"', m.group(1)))
    assert allowed == {"TRY", "OK"}, "可派集合变了：%s" % sorted(allowed)
    assert "UNPROBED" not in allowed


def test_it_says_try_is_not_ok():
    """派单末尾要重申 TRY 不是 OK —— 读派单的人最容易把它当放行。"""
    i = SRC.index('"--roster"')
    seg = SRC[i:i + 4000]
    assert "TRY 不是 OK" in seg, "派单没有重申 TRY 不是 OK"


def test_json_mode_emits_per_class_lists():
    assert "json.dumps(roster" in SRC, "--roster --json 不出机器可读的派单"


def test_a_record_without_an_image_is_called_out():
    """没有 image 字段要明说，不要打印一个空串让人以为是镜像名。"""
    assert "<这条记录没有 image 字段>" in SRC, "缺 image 时静默打空"
