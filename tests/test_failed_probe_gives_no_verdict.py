# -*- coding: utf-8 -*-
"""探针没跑成的时候，没有一条检查可以给出判决。

实测 2026-12-14：`LOOM_PROBE_TIMEOUT=90` 下 5 张镜像里 4 张 `probe_rc=124`，
记录里是 `ext={} locks=[] vendor={} fully_vendored=False`。**没有一个是测量。**
而路由那侧会把 `ext={}` 读成「一个源文件都没有」而 REJECT、
把 `fully_vendored=False` 读成「不是完全 vendored」而 OK ——
**一次失败的探测同时制造误拒和误过**，两个方向都看不出来。
"""

import json
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "tools"))
import route_material as R

# 一条超时记录，照 2026-12-14 实测的形状（置 None 之后应有的样子）
TIMED_OUT = {
    "repo": "x", "image": "x:v1", "workspace": "/workspace",
    "ext": None, "tools": None, "locks": None, "vendor": None,
    "compose": None, "gpumark": None, "native_sources": None,
    "native_toolchain": None, "jvm_only": None, "fully_vendored": None,
    "probe_empty": True, "probe_rc": 124,
}


def _universal_verdicts(mat):
    out = {}
    for req in R.UNIVERSAL:
        fn = R.U_CHECKS.get(req["check"])
        if fn is None:          # unmeasured
            continue
        out[req["id"]] = fn(mat, req)[0]
    return out


def test_there_are_universal_checks_to_run():
    """先证明这把尺子量得到东西。"""
    v = _universal_verdicts(TIMED_OUT)
    assert len(v) >= 2, "通用检查一条都没跑到：%s" % v


def test_a_timed_out_probe_yields_no_verdict_at_all():
    """超时记录上不许出现 OK 或 REJECT —— 只能 UNKNOWN。"""
    v = _universal_verdicts(TIMED_OUT)
    bad = {k: x for k, x in v.items() if x != "UNKNOWN"}
    assert not bad, ("探针超时却给出了判决（误拒或误过）：%s" % bad)


def test_the_probe_blanks_derived_facts_when_it_fails():
    """修在源头：探针自己要把派生事实置 None。"""
    src = open(os.path.join(REPO, "tools", "probe_material.sh"), encoding="utf-8").read()
    assert 'if rec["probe_empty"] or rec["probe_rc"] != 0:' in src, (
        "探针没有在失败时置空派生事实 —— 失败会被读成测量")
    i = src.index('if rec["probe_empty"] or rec["probe_rc"] != 0:')
    seg = src[i:i + 400]
    for k in ("ext", "vendor", "fully_vendored", "locks"):
        assert '"%s"' % k in seg, "置空清单漏了 %s" % k


def test_the_keys_stay_present_rather_than_being_deleted():
    """置 None 而不是删键 —— u_any_source_nonzero 的守卫判的是 `is None`。"""
    src = open(os.path.join(REPO, "tools", "route_material.py"), encoding="utf-8").read()
    assert 'mat.get("ext") is None' in src, (
        "那道守卫改了形状 —— 置 None 的修法要跟着改")
