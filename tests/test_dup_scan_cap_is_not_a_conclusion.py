# -*- coding: utf-8 -*-
"""撞上文件上限时，「没找到重复」不许报成 OK（issue #178）。

实测：11 张超集镜像里**两张**的 `files` 恰好 5000 —— 那是 `head -5000` 的上限：

    apache__artemis          files=5000  groups=100   ← 100 是**下界**
    apache__iceberg-python   files=5000  groups=0     ← 「前 5000 个里没有」

后者是真缺陷：**从截断的扫描里得出的「没有重复」，被当成完整结论报成 OK。**

截断的不对称性：找到重复 ⇒ 重复确实存在（判词不变）；没找到 ⇒ 只证明「前 N 个里
没有」⇒ **不能说 OK**。
"""

import importlib.util
import io
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
RM = os.path.join(REPO, "tools", "route_material.py")
PM = os.path.join(REPO, "tools", "probe_material.sh")


@pytest.fixture(scope="module")
def rm():
    spec = importlib.util.spec_from_file_location("_route_material_cap", RM)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def test_capped_with_no_groups_is_unknown_not_ok(rm):
    """这是 apache__iceberg-python 的形状。"""
    v, why = rm.c_no_uninjected_copy(
        {"dupsrc": {"files": 5000, "groups": 0, "capped": 1}}, {})
    assert v == "UNKNOWN", (v, why)
    assert "下界" in why, "判词没说清这是下界不是结论"
    assert "LOOM_DUP_MAX" in why, "没给出加大上限的办法"


def test_uncapped_with_no_groups_is_ok(rm):
    v, why = rm.c_no_uninjected_copy(
        {"dupsrc": {"files": 1663, "groups": 0, "capped": 0}}, {})
    assert v == "OK", (v, why)
    assert "扫全了" in why, "没说清这次是扫全了的"


def test_capped_with_groups_still_reports_them(rm):
    """这是 apache__artemis 的形状：撞上限但**找到了**重复 —— 那个发现是真的。

    截断只会造假阴性。样本里找到的重复确实存在，所以这一支的判词不该变。
    """
    v, why = rm.c_no_uninjected_copy(
        {"dupsrc": {"files": 5000, "groups": 100, "capped": 1}}, {})
    assert v == "UNKNOWN", (v, why)
    assert "100" in why, "找到的组数没报出来"
    assert "避开" in why, "没告诉作者要怎么办"


def test_the_cap_is_tunable_and_defaults_to_5000():
    s = io.open(PM, encoding="utf-8").read()
    assert "LOOM_DUP_MAX:-5000" in s, "上限不可调，或者默认值被改了"


def test_the_cap_is_detected_before_truncating():
    """**先数再截断** —— 事后拿 `files == 5000` 去猜，在「恰好 5000 个文件」的镜像上会误判。"""
    s = io.open(PM, encoding="utf-8").read()
    i = s.index("DUPMAX=${LOOM_DUP_MAX")
    seg = s[i:i + 400]
    assert 'DUPN=$(echo "$DUPLIST" | grep -c .)' in seg, "没有先数行数"
    assert seg.index("DUPN=") < seg.index("head -n"), "先截断了再数 —— 顺序反了"


def test_both_paths_really_work(tmp_path):
    """**行为验**：抽出那一段真跑，默认不撞上限、LOOM_DUP_MAX=5 撞上限。"""
    s = io.open(PM, encoding="utf-8").read()
    i = s.index("DUPLIST=$(find")
    j = s.index("DUPSRC groups 0")
    j = s.index("\nfi\n", j) + 4
    blk = tmp_path / "d.sh"
    blk.write_text(s[i:j], encoding="utf-8")
    for f in range(8):
        (tmp_path / ("f%d.py" % f)).write_text("x" * 2000, encoding="utf-8")

    def run(env_extra):
        env = dict(os.environ)
        env.update(env_extra)
        return subprocess.run(("sh", str(blk)), cwd=str(tmp_path),
                              capture_output=True, text=True, env=env).stdout

    assert "DUPSRC capped 0" in run({}), run({})
    assert "DUPSRC capped 1" in run({"LOOM_DUP_MAX": "3"}), run({"LOOM_DUP_MAX": "3"})
