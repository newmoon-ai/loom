# -*- coding: utf-8 -*-
"""08 的本地流水线驱动判得了，而且判词不越界（主 loop ①）。

事实 2026-12-13 就在采了（`probe_material.sh:105-118` 吐 `DRIVER file <f>` 和
`DRIVER needs_network <files>`，`rec["drivers"]` 也写出去了），而 `route_material.py` 里
**`drivers` 零命中** —— 10 个判据函数没有一个读它。08 的 requires 因此一直写着
`check = "unmeasured"`，`needs` 停在「要给探针加这个字段」。

**字段早加了，缺的是消费者。一个采到却没人消费的事实，和一个没采到的事实，
外观完全相同。**

判据的边界照探针自己的注释划 —— 它明写「只上报有哪些驱动文件和配方里有没有
联网命令，离线跑不跑得动要实跑才知道」，并给了两个实测反例：nunit 的
`dotnet build nunit.slnx` 离线失败却**不命中**那组 grep；gin 的 Makefile 有 lint 目标
但它会 `go get -u`。所以这条只判「有没有驱动」。
"""

import importlib.util
import os
import sys
import tomllib

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
RM = os.path.join(REPO, "tools", "route_material.py")
A08 = os.path.join(REPO, "adapters", "08-ci-gates", "ADAPTER.toml")


@pytest.fixture(scope="module")
def check():
    spec = importlib.util.spec_from_file_location("_rm_under_test", RM)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    assert "local_pipeline_driver" in m.CHECKS, "判据没注册进 CHECKS"
    return m.CHECKS["local_pipeline_driver"]


def test_no_driver_at_all_is_rejected(check):
    v, why = check({"drivers": {"file": [], "needs_network": []}}, {})
    assert v == "REJECT"
    assert "一个本地流水线驱动都没有" in why


def test_a_driver_is_accepted(check):
    v, why = check({"drivers": {"file": ["Makefile", "tox.ini"]}}, {})
    assert v == "OK"
    assert "Makefile" in why


def test_the_ok_does_not_claim_offline_runnability(check):
    """这条 OK **不许**被读成「这个仓的流水线离线没问题」。

    探针只看文件在不在和配方里有没有联网命令。实测反例：nunit 的
    `dotnet build nunit.slnx` 离线失败却不命中那组 grep。
    """
    _v, why = check({"drivers": {"file": ["Makefile"]}}, {})
    assert "不说「离线跑得动」" in why, "判词没有划清边界：%s" % why
    assert "实跑" in why


def test_all_drivers_needing_network_is_rejected(check):
    """驱动全都要联网 ⇒ REJECT —— 闸门必须离线跑。"""
    v, why = check({"drivers": {"file": ["Makefile", "Justfile"],
                                "needs_network": ["Makefile,Justfile"]}}, {})
    assert v == "REJECT"
    assert "全都要联网" in why


def test_some_drivers_needing_network_is_still_ok_but_says_so(check):
    """只有一部分要联网 ⇒ 还能用，但要在理由里点名是哪些。"""
    v, why = check({"drivers": {"file": ["Makefile", "tox.ini"],
                                "needs_network": ["Makefile"]}}, {})
    assert v == "OK"
    assert "Makefile" in why and "要联网" in why


def test_a_missing_drivers_key_is_unknown_not_reject(check):
    """探针没采到 ⇒ UNKNOWN。「量不到」不是「不合格」。"""
    v, why = check({}, {})
    assert v == "UNKNOWN"
    assert "探针没采到" in why


def test_the_08_declaration_is_no_longer_unmeasured():
    """08 的 `local-pipeline-driver` 要真的指向这个判据。

    权威计数走 TOML 解析，**不 grep 子串** —— `grep -c 'check = "unmeasured"'` 会把
    注释里提到这个串的行也数进去（本轮实测：那个 grep 报 3，TOML 解析是 1）。
    """
    d = tomllib.load(open(A08, "rb"))
    reqs = (d.get("material") or {}).get("requires") or []
    byid = {r.get("id"): r.get("check") for r in reqs}
    assert byid.get("local-pipeline-driver") == "local_pipeline_driver", byid
    assert sum(1 for v in byid.values() if v == "unmeasured") == 1, (
        "08 的 unmeasured 条数变了：%s" % byid)


def test_every_declared_check_name_exists_in_the_registry():
    """每个类声明的 check 名字都要在 CHECKS 里 —— 声明一个不存在的判据
    和声明 `unmeasured` 外观相同（路由器会走 UNKNOWN），但前者是笔误。"""
    import glob
    spec = importlib.util.spec_from_file_location("_rm_names", RM)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    known = set(m.CHECKS) | set(getattr(m, "U_CHECKS", {}))
    for f in sorted(glob.glob(os.path.join(REPO, "adapters", "*", "ADAPTER.toml"))):
        if os.path.basename(os.path.dirname(f)) == "TEMPLATE":
            continue
        d = tomllib.load(open(f, "rb"))
        for r in (d.get("material") or {}).get("requires") or []:
            assert r.get("check") in known, (
                "%s 的 %s 声明了不存在的判据 %r" % (f, r.get("id"), r.get("check")))
