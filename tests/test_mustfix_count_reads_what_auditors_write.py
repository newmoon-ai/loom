# -*- coding: utf-8 -*-
"""loomd 要读得到审计方实际写的「必修条数」（issue #158）。

旧正则 `MUST[- ]FIX[：:]?\\s*\\**\\s*(\\d+)\\s*条` 对 2026-12-13 那一批线**一次都没命中**。
后果：那道**专门为了止住 88 个空转轮**而加的机械闸

    if v == "REVISE" and author_mustfix(L, "i%d" % n) == 0: v = "BLOCKED"

从不触发 —— `author_mustfix` 返回 `None`，而 `None == 0` 为假。

这一组的夹具**全部照抄实测原文**，不是我编的形状。每条都带坐标。
"""

import importlib.util
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
LOOMD = os.path.join(REPO, "core", "tools", "loomd.py")


@pytest.fixture(scope="module")
def mod():
    os.environ.setdefault("P", "/nonexistent-campaign-for-import-only")
    os.environ.setdefault("CODE", os.path.join(REPO, "core"))
    spec = importlib.util.spec_from_file_location("_loomd_mustfix", LOOMD)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


# 四种实测形状，每条 (坐标, 原文, 期望条数)
MEASURED = [
    ("03-4/review/d5-findings.md:7",
     "VERDICT: REVISE\n\nMUST-FIX **1** 条，SHOULD-FIX **3** 条。\n", 1),
    ("04/review/i2-findings.md:16",
     "VERDICT: BLOCKED\n\n必修 **0** 条;阻断全部在协调方侧，作者侧没有可改的东西。\n", 0),
    ("04-4/review/i2-findings.md:10",
     "VERDICT: BLOCKED\n\n必修 0 条**；阻断**全部**在协调方侧。\n", 0),
    ("04-3/review/i1-findings.md:5",
     "VERDICT: BLOCKED\n\n作者侧 MUST-FIX = **0**\n阻断：programbench 缺件。\n", 0),
]


@pytest.mark.parametrize("coord,body,want", MEASURED,
                         ids=[c for c, _b, _w in MEASURED])
def test_the_four_measured_shapes_are_read(mod, coord, body, want):
    got = mod._mustfix_count(body)
    assert got == want, "%s 这种写法还是读不出来（得到 %r）" % (coord, got)


def test_an_id_reference_is_not_read_as_a_count(mod):
    """`MUST-FIX 1 已修` 里的 1 是**编号**，不是「1 条」。

    把编号读成条数比读不到更坏：读不到是 None（可识别），
    读错是一个**看起来正常的数**，而那道机械闸会拿它判 BLOCKED。
    """
    assert mod._mustfix_count("VERDICT: REVISE\n\nMUST-FIX 1 已修，MUST-FIX 2 待修。\n") is None
    assert mod._mustfix_count("必修 3 的证据见下。\n") is None


def test_unreadable_stays_none_not_zero(mod):
    """读不到必须是 None，不能是 0。

    None = 「量不到」，0 = 「审计方明说零条」。那道机械闸判的是 0，
    所以这个区分是承重的 —— 把量不到当成 0 会让它误判 BLOCKED。
    """
    assert mod._mustfix_count("VERDICT: REVISE\n\n见下面逐条。\n") is None
    assert mod._mustfix_count("") is None


def test_a_machine_readable_field_wins_over_prose(mod):
    """`MUSTFIX_COUNT=N` 优先 —— 审计提示词以后直接发这个就不用再猜措辞。"""
    body = "MUSTFIX_COUNT=2\n\n必修 **0** 条（这句措辞和字段不一致时以字段为准）\n"
    assert mod._mustfix_count(body) == 2


def test_the_subheading_regex_reads_MF_prefixes(mod):
    """审计方写的是 `### MF-1（d5）` / `### MF-i1-1` —— `MF` 不是 `M\\d`。

    03-4 的裁定书第 4 行就是这个落空的产物：
    `（读到了 3 份 findings，但里面既没有 M* 小标题、也没有「MUST-FIX：N 条」那句话）`
    而 d4/d5/d6 每份都有 `### MF-1`。
    """
    body = ("### MF-1（d5）· 比较器须比整条输出流\n正文\n"
            "### MF-i1-1 · 掩码豁免集与形状分类同源\n正文\n"
            "### M2 旧写法也要继续认\n正文\n")
    hits = mod._MUSTFIX_HEAD.findall(body)
    assert len(hits) == 3, "漏了：%r" % (hits,)
    assert hits[0].startswith("MF-1")
    assert hits[1].startswith("MF-i1-1")
    assert hits[2].startswith("M2")


def test_author_mustfix_reads_a_real_findings_file(mod, tmp_path):
    """按真实调用形状跑一遍 `author_mustfix(L, tag)` —— 它读的是盘上的文件。"""
    L = tmp_path / "lines" / "04-4"
    (L / "review").mkdir(parents=True)
    (L / "review" / "i2-findings.md").write_text(
        "VERDICT: BLOCKED\n\n必修 0 条**；阻断**全部**在协调方侧。\n", encoding="utf-8")
    assert mod.author_mustfix(str(L), "i2") == 0, "真实文件路径这条链没通"
    # 文件不在时仍要是 None（OSError 那一支）
    assert mod.author_mustfix(str(L), "i9") is None
