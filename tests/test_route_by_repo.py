# -*- coding: utf-8 -*-
"""`--by-repo`：同一个上游仓的多个阶段镜像合成一行。

实测 2026-12-14：`loom-src/b2-29e8b8f1c3e88084-lodash__lodash-fh8-1:v1` 和
`loom-task/b2-29e8b8f1c3e88084-lodash__lodash-fh8-1:run` 的工作区文件表
**只差一项 `./node_modules`** —— 后者是装好依赖的同一份原料，不是成品题包。
路由器按带 `b2-<hash>-` 的 repo 字段分键，于是 89 个键只对应 57 个上游仓，
报出来的「多少个仓」偏大，而装好依赖的那版在 offline-build-cache 上更有利。
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "tools"))
import route_material as R


def test_it_strips_the_stage_prefix_and_suffix():
    assert R.upstream_repo("b2-29e8b8f1c3e88084-lodash__lodash-fh8-1") == "lodash__lodash"
    assert R.upstream_repo("b2-413eeee7ef872fb9-cberner__redb-fh8-1") == "cberner__redb"


def test_a_name_it_cannot_parse_is_left_alone():
    """猜不出来就原样返回 —— 把两个不同的仓并成一行比分开列更糟。"""
    for k in ("prometheus-client-golang", "some__thing", "b2-xyz"):
        assert R.upstream_repo(k) == k


def test_variants_merge_and_the_best_verdict_wins():
    out = {
        "b2-aaaaaaaaaaaaaaaa-x__y-fh8-1": {"06": {"verdict": "REJECT", "rows": []}},
        "b2-aaaaaaaaaaaaaaaa-x__y-fh8-2": {"06": {"verdict": "TRY", "rows": []}},
    }
    m = R.collapse_by_repo(out, ["06"])
    assert list(m) == ["x__y"], m
    assert m["x__y"]["06"]["verdict"] == "TRY"


def test_unmeasured_outranks_a_sibling_reject():
    """**量不到既不是通过也不是不合格。**

    一个兄弟镜像探失败时，不能拿另一个的 REJECT 去坐实「这个仓不行」——
    没量到的那张可能正好是能用的。
    """
    out = {
        "b2-bbbbbbbbbbbbbbbb-p__q-fh8-1": {"06": {"verdict": "REJECT", "rows": []}},
        "b2-bbbbbbbbbbbbbbbb-p__q-fh8-2": {"06": {"verdict": "UNPROBED", "rows": []}},
    }
    m = R.collapse_by_repo(out, ["06"])
    assert m["p__q"]["06"]["verdict"] == "UNPROBED"


def test_it_records_which_image_gave_the_winning_verdict():
    """否则「这个仓能用」是一句无法回查的话。"""
    out = {
        "b2-cccccccccccccccc-u__v-fh8-1": {"01": {"verdict": "TRY", "rows": []}},
    }
    m = R.collapse_by_repo(out, ["01"])
    assert m["u__v"]["01"]["best_from"] == "b2-cccccccccccccccc-u__v-fh8-1"


def test_the_summary_unit_follows_what_it_counts():
    """汇总行在 --by-repo 下数的是上游仓，标签就不能写「个镜像」。

    数对、标签错，读的人按标签理解 —— 这个仓反复付过代价的形状。
    """
    src = open(os.path.join(REPO, "tools", "route_material.py"), encoding="utf-8").read()
    assert '_unit = "个上游仓" if a.by_repo else "个镜像"' in src, "汇总行的单位是写死的"
    assert "合计 %d 个镜像 × %d 类" not in src, "还有一处写死「个镜像」的汇总行"
