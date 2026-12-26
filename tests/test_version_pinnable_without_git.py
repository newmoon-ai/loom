# -*- coding: utf-8 -*-
"""05 的 version-pinnable-without-git 从 unmeasured 变成可判（scope ①）。

十类的 `[material].requires` 共 23 条声明，其中 10 条仍是 `check = "unmeasured"`
（tomllib 权威清点）。这一条最接近「纯镜像事实」：

    05-spec-to-repo  version-pinnable-without-git
    why = 判分工作区没有 .git，所以用 setuptools_scm / hatch-vcs 那套取不到版本号

判法三态，**不把「没看到」说成「没问题」**。
"""

import importlib.util
import os
import sys
import tomllib

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
RM = os.path.join(REPO, "tools", "route_material.py")
A05 = os.path.join(REPO, "adapters", "05-spec-to-repo", "ADAPTER.toml")


@pytest.fixture(scope="module")
def rm():
    spec = importlib.util.spec_from_file_location("_route_material_under_test", RM)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def test_git_derived_version_is_rejected(rm):
    """有 setuptools_scm 那类 ⇒ REJECT，并点名文件。"""
    v, why = rm.c_version_pinnable_without_git(
        {"versionsrc": {"git-derived": ["pyproject.toml"]}}, {})
    assert v == "REJECT", (v, why)
    assert "pyproject.toml" in why, why
    assert ".git" in why, "判词没说清为什么（判分工作区没有 .git）"


def test_a_static_version_is_ok(rm):
    v, why = rm.c_version_pinnable_without_git(
        {"versionsrc": {"static": ["setup.cfg"]}}, {})
    assert v == "OK", (v, why)
    assert "setup.cfg" in why, why


def test_no_packaging_file_is_unknown_not_ok(rm):
    """探针没报这个键 ⇒ UNKNOWN。

    键不在是这个仓自己定的「没量到」信号（`probe_material.sh` 里写着：
    只在量到时才写键，写成空 dict / 0 会被读成「量到了，而…」）。
    """
    v, _why = rm.c_version_pinnable_without_git({}, {})
    assert v == "UNKNOWN", v


def test_an_unreadable_version_is_unknown_not_ok(rm):
    """有包装文件但既无 scm 标记也无静态版本号 ⇒ UNKNOWN，**不是 OK**。

    版本可能来自别的动态途径 —— 看不出来不等于没问题。
    """
    v, why = rm.c_version_pinnable_without_git(
        {"versionsrc": {"unknown": ["setup.py"]}}, {})
    assert v == "UNKNOWN", (v, why)
    assert "setup.py" in why, why


def test_git_derived_wins_over_static(rm):
    """同时有 static 和 git-derived 时按 REJECT 算 —— 坏的那个决定结果。"""
    v, _why = rm.c_version_pinnable_without_git(
        {"versionsrc": {"static": ["setup.cfg"], "git-derived": ["pyproject.toml"]}}, {})
    assert v == "REJECT", v


def test_the_check_is_registered(rm):
    """注册表里要有它，否则 ADAPTER.toml 指过去是个空指针。"""
    assert "version_pinnable_without_git" in rm.CHECKS


def test_the_registry_did_not_lose_anything(rm):
    """注册表条目只增不减。

    这条是实打实付过代价的：加这个检查时我的补丁锚点吃掉了
    `"eras_at_least": c_eras_at_least,` 那一行，而 `ast.parse` 照样通过 ——
    **语法检查对删掉的注册项是瞎的**，是条目数对照把它抓出来的。
    """
    for k in ("eras_at_least", "native_sources_nonzero", "not_jvm_only",
              "not_fully_vendored", "locks_nonempty"):
        assert k in rm.CHECKS, "注册表少了 %s" % k


def test_05_declares_the_check():
    """05 的声明要指到这个检查，不再是 unmeasured。"""
    with open(A05, "rb") as f:
        d = tomllib.load(f)
    reqs = (d.get("material") or {}).get("requires") or []
    hit = [r for r in reqs if r.get("id") == "version-pinnable-without-git"]
    assert hit, "05 的 requires 里没有这一条"
    assert hit[0].get("check") == "version_pinnable_without_git", hit[0].get("check")
