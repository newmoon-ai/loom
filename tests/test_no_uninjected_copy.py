# -*- coding: utf-8 -*-
"""01 的 no-uninjected-copy 从 unmeasured 变成可判（scope ①）。

9 条 `unmeasured` 里**唯一**写明了「加个探针字段就能判」的那条：

    01-bugfix  no-uninjected-copy
    why   = 镜像里不许有未注入的同文件副本，否则解题方直接拿副本对比就能定位病灶
    needs = 要给 probe_material.sh 加一个「同内容文件的重复组」字段

另外 8 条各自写着「要实跑」「开线后由作者判断」「静态查不出来」——
那些不该硬做成静态检查（做出来只会是一个永远返回 UNKNOWN 的检查）。

探针实跑对照（在本仓上）：

    基线                      DUPSRC files 187 / groups 0
    造一个同内容副本           DUPSRC files 188 / groups 1
    删掉副本                   DUPSRC files 187 / groups 0
"""

import importlib.util
import os
import re
import sys
import tomllib

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
RM = os.path.join(REPO, "tools", "route_material.py")
PM = os.path.join(REPO, "tools", "probe_material.sh")
A01 = os.path.join(REPO, "adapters", "01-bugfix", "ADAPTER.toml")


@pytest.fixture(scope="module")
def rm():
    spec = importlib.util.spec_from_file_location("_route_material_dup", RM)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def test_duplicates_are_not_a_rejection(rm):
    """有重复组 ⇒ **UNKNOWN，不是 REJECT**（issue #178）。

    实测基准率：11 个超集镜像里 6 个有重复组（55%），分布
    0,0,0,0,0,1,1,1,1,17,100。判 REJECT 会把 01 类的材料池砍掉一半以上 ——
    正是我加这个检查时自己标注的失败模式。

    而且那个判决本来就不成立：「有同内容副本」是真事实，但推不出「这个镜像
    不能用」—— 重复要不要紧取决于作者往**哪个文件**注入病灶，而那在路由阶段
    还不知道。本工具的 REJECT 定义是「量到了**并且不满足**」；这里
    「不满足」推不出来。
    """
    v, why = rm.c_no_uninjected_copy({"dupsrc": {"files": 188, "groups": 1}}, {})
    assert v == "UNKNOWN", (v, why)
    assert "188" in why and "1" in why, "判词没带组数和分母"
    assert "避开" in why, "判词没告诉作者要怎么办（注入时避开这些文件）"
    assert "55%" in why, "判词没带实测基准率 —— 下一个人会重新推导一遍"


def test_no_duplicates_is_ok_but_says_the_base_rate_is_unknown(rm):
    v, why = rm.c_no_uninjected_copy({"dupsrc": {"files": 187, "groups": 0}}, {})
    assert v == "OK", (v, why)
    assert "基准率" in why, "没写明基准率未知 —— 那是这条判词必须带的保留"


def test_zero_files_is_unknown_not_ok(rm):
    """**空集 ≢ 干净。** 一个候选文件都没哈希到时，「没找到重复」什么都不说明。"""
    v, why = rm.c_no_uninjected_copy({"dupsrc": {"files": 0, "groups": 0}}, {})
    assert v == "UNKNOWN", (v, why)


def test_missing_key_is_unknown(rm):
    v, _why = rm.c_no_uninjected_copy({}, {})
    assert v == "UNKNOWN", v


def test_the_probe_emits_both_numbers():
    """分母必须发出来 —— 只发 groups 的话，哈希了 0 个也会被读成「干净」。"""
    s = open(PM, encoding="utf-8").read()
    assert "DUPSRC files" in s, "探针没发分母"
    assert "DUPSRC groups" in s, "探针没发重复组数"


def test_the_probe_block_has_no_single_quote():
    """容器内脚本是单引号包起来的 —— 这一段里不能出现单引号。"""
    s = open(PM, encoding="utf-8").read()
    i = s.index("DUPLIST=$(find")
    j = s.index("DUPSRC groups 0")
    assert "'" not in s[i:j], "重复组那一段里有单引号，会把外层的单引号串截断"


def test_the_probe_does_not_use_awk_positional():
    """不能用 awk 的 $1/$2 —— 内层 shell 会把它当位置参数。"""
    s = open(PM, encoding="utf-8").read()
    i = s.index("DUPLIST=$(find")
    j = s.index("DUPSRC groups 0")
    assert "awk" not in s[i:j], "那一段用了 awk，$1/$2 在内层 shell 里会被当位置参数"


def test_the_check_is_registered_and_nothing_was_lost(rm):
    assert "no_uninjected_copy" in rm.CHECKS
    for k in ("eras_at_least", "version_pinnable_without_git", "native_sources_nonzero",
              "not_jvm_only", "not_fully_vendored", "locks_nonempty"):
        assert k in rm.CHECKS, "注册表少了 %s" % k


def test_01_declares_the_check():
    with open(A01, "rb") as f:
        d = tomllib.load(f)
    reqs = (d.get("material") or {}).get("requires") or []
    hit = [r for r in reqs if r.get("id") == "no-uninjected-copy"]
    assert hit, "01 的 requires 里没有这一条"
    assert hit[0].get("check") == "no_uninjected_copy", hit[0].get("check")
