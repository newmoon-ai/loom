# -*- coding: utf-8 -*-
"""convert() 在删 dst 之前先校验 src（issue #156）。

原先的顺序是 resolve → `rmtree(dst)` → `mkdir(dst)` → 才用到 `src.iterdir()`。
配上派发处「其它字面量都当 src」，`tb_official.py convert <src> <dst>` 这种**完全自然**的
写法就会把 `convert` 当成源、把**真包**当成 dst 删掉。

已经毁过一个：线 03-4 的 i2 输入包与冻结副本 ——
`03-4/review/i2-findings.md:10-12` 原文：

> 本轮输入包 `work/out/pkg/` 与冻结副本 `snap/i2/pkg/` **被审计方本人误毁成空目录**
> ……本机无任何副本可恢复

实测：`work/out/pkg` 文件数 **0**（mtime 12-14 01:14）、`snap/i2/pkg` **1**、`snap/i1` 还有 **664**。

**这不是手滑，是接口形状**：子命令名会被当成源路径，而删除发生在任何校验之前。
"""

import importlib.util
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
TB = os.path.join(REPO, "tools", "official", "tb_official.py")


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("_tb_official_under_test", TB)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def _pkg(tmp_path, name="pkg", n=664):
    """造一个「真包」：n 个文件，像 snap/i1 那样。"""
    d = tmp_path / name
    (d / "tasks" / "t1").mkdir(parents=True)
    for i in range(n):
        (d / "tasks" / "t1" / ("f%03d.txt" % i)).write_text("x", encoding="utf-8")
    return d


def _count(d):
    return sum(len(fs) for _r, _ds, fs in os.walk(str(d)))


def test_the_real_accident_no_longer_destroys_the_package(mod, tmp_path):
    """**复现 03-4 那次事故**：`convert("convert", <真包>)` 不许删掉真包。"""
    pkg = _pkg(tmp_path)
    before = _count(pkg)
    assert before == 664, before
    with pytest.raises(SystemExit) as ei:
        mod.convert("convert", str(pkg))
    assert "源不存在" in str(ei.value)
    assert _count(pkg) == before, "真包被删了 %d → %d" % (before, _count(pkg))


def test_a_file_as_src_is_refused_before_anything_is_deleted(mod, tmp_path):
    """src 是文件不是目录时也要在删之前拒绝。"""
    f = tmp_path / "notadir"
    f.write_text("x", encoding="utf-8")
    pkg = _pkg(tmp_path, "dst", 12)
    with pytest.raises(SystemExit) as ei:
        mod.convert(str(f), str(pkg))
    assert "不是目录" in str(ei.value)
    assert _count(pkg) == 12, "dst 被删了"


def test_src_equal_to_dst_is_refused(mod, tmp_path):
    """源和目标同一个路径 —— 那会把源删掉。"""
    pkg = _pkg(tmp_path, "same", 20)
    with pytest.raises(SystemExit) as ei:
        mod.convert(str(pkg), str(pkg))
    assert "同一个路径" in str(ei.value)
    assert _count(pkg) == 20, "源被自己删了"


def test_the_cli_refuses_an_unknown_subcommand(tmp_path):
    """命令行层面也要拒绝，并把已知子命令列出来。"""
    pkg = _pkg(tmp_path, "cli", 8)
    out = subprocess.run([sys.executable, TB, "convert", str(pkg), str(tmp_path / "out")],
                         capture_output=True, text=True)
    assert out.returncode != 0, "未知子命令居然成功了"
    msg = out.stdout + out.stderr
    assert "不认识的参数" in msg or "源不存在" in msg, msg[-400:]
    assert _count(pkg) == 8, "真包被删了"


def test_a_legitimate_conversion_still_works(mod, tmp_path):
    """正常的两路径调用不许被这个补丁挡住。"""
    src = _pkg(tmp_path, "src", 3)
    dst = tmp_path / "official"
    # convert 可能因为缺别的结构而失败，但**不该**是被 src 校验挡住的
    try:
        mod.convert(str(src), str(dst))
    except SystemExit as e:
        for bad in ("源不存在", "不是目录", "同一个路径"):
            assert bad not in str(e), "正常调用被 src 校验挡住了：%s" % e
    except Exception:
        pass          # 结构不全导致的其它失败不在这条的范围内
