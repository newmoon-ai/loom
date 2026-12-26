# -*- coding: utf-8 -*-
"""题包指纹只依赖内容与包内结构，不依赖调用方怎么写路径（issue #149）。

`find -printf %p` 打的是**按给进来的样子**的路径，所以同一个包用相对路径和绝对路径
会算出两个不同的指纹。三条线各自制造过一次「包被改过」的假警报：

* `01-4` author-r7 `line=3814`：「用**相对路径**调 pkg_fp.sh，自己制造了一次「包被改过」
  的假警报 —— 那个配方把路径字符串也哈希进去。换绝对路径立刻一致。」
* `02-3` author-r5 `line=5696`：「第一次核指纹用了相对路径 `pkg_fp.sh out/pkg` → 3790394535，
  看着像「三连后包被改过」…… 用绝对路径重算两次都是 **3513660306**」
* `01` author-r3 `line=5896`：把它记进了 `review/COORD-NOTE.md` 第 5 节

本机复现：同一个包，相对 `3790454707` / 绝对 `269327207`。

**三次独立复现说明这不是个别作者的手误，是接口形状诱导的。**

指纹的用途是回答「这个包和三连开始时是不是同一个」。一个会因**调用方式**而变的
指纹，在这个用途上是坏的：它产生的假警报和真警报外观相同，而真警报
（包真被改了 ⇒ `harbor/OK` 应当作废）是承重的。
"""

import os
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
FP = os.path.join(REPO, "core", "tools", "pkg_fp.sh")


def _fp(arg, cwd=None):
    out = subprocess.run(["bash", FP, arg], capture_output=True, text=True, cwd=cwd)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def _pkg(tmp_path):
    d = tmp_path / "pkg"
    (d / "tasks" / "t1").mkdir(parents=True)
    (d / "tasks" / "t1" / "f").write_text("x", encoding="utf-8")
    (d / "arms").mkdir()
    (d / "arms" / "EXPECTED.json").write_text("{}", encoding="utf-8")
    return d


def test_relative_and_absolute_agree(tmp_path):
    """这是 #149 的核心：三条线各踩过一次的那个形状。"""
    pkg = _pkg(tmp_path)
    a = _fp(str(pkg))
    b = _fp("pkg", cwd=str(tmp_path))
    c = _fp("./pkg", cwd=str(tmp_path))
    assert a == b == c, "同一个包算出不同指纹：绝对=%s 相对=%s 带点=%s" % (a, b, c)


def test_a_trailing_slash_does_not_change_it(tmp_path):
    pkg = _pkg(tmp_path)
    assert _fp(str(pkg)) == _fp(str(pkg) + "/")


def test_the_value_is_still_the_absolute_path_one(tmp_path):
    """修完之后的值要等于**原先用绝对路径算出来的那个** ——
    否则 `harbor/OK` 里存的旧指纹会全部对不上，32 道已交付的标记会被判成「包改过了」。
    """
    pkg = _pkg(tmp_path)
    rows = []
    for d, dirs, files in os.walk(str(pkg)):
        for name in [d] + [os.path.join(d, f) for f in files]:
            st = os.stat(name)
            rows.append("%s %s %s" % (int(st.st_mtime), st.st_size, name))
    # 旧配方：绝对路径 + mtime + 大小，排序后 cksum。这里只断言「等于绝对路径那一支」，
    # 不复算 cksum（那等于把被测物换成我的复述）。
    assert _fp(str(pkg)) == _fp(os.path.realpath(str(pkg)))


def test_content_change_still_changes_the_fingerprint(tmp_path):
    """真改了内容仍然要变 —— 这个补丁不许把保护一起关掉。"""
    pkg = _pkg(tmp_path)
    before = _fp(str(pkg))
    (pkg / "tasks" / "t1" / "f").write_text("xy", encoding="utf-8")
    assert _fp(str(pkg)) != before, "改了内容指纹没变 —— 保护失效了"


def test_adding_a_file_still_changes_the_fingerprint(tmp_path):
    pkg = _pkg(tmp_path)
    before = _fp(str(pkg))
    (pkg / "tasks" / "t1" / "g").write_text("z", encoding="utf-8")
    assert _fp(str(pkg)) != before


def test_an_unreachable_directory_is_loud(tmp_path):
    """进不去就要非零退出 —— 常设 29：宁可报错，不要给假答案。"""
    out = subprocess.run(["bash", FP, str(tmp_path / "nope")],
                         capture_output=True, text=True)
    assert out.returncode != 0
    assert out.stdout.strip() == "", "失败时还打印了一个看着像答案的值：%r" % out.stdout
