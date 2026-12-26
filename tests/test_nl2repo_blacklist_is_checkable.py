# -*- coding: utf-8 -*-
"""「不收撞题库」这条要求必须能离线自核（issue #181）。

实测代价：05 的某条线在 i6 被判 BLOCKED，理由是「清单不在盘上，我无法核对」。
审计方搜的是本仓和运行时树，而清单在一个**兄弟仓**里 —— 跑题的机器上没有它。

**一条核不了的硬要求，和没有这条要求外观相同**，但它会把线卡死在等裁定上。
"""

import os
import re

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BL = os.path.join(REPO, "docs", "NL2REPO-BLACKLIST-104.txt")
CARD5 = os.path.join(REPO, "adapters", "05-spec-to-repo", "CARD.md")


def _entries():
    out = []
    for ln in open(BL, encoding="utf-8"):
        ln = ln.rstrip("\n")
        if ln and not ln.startswith("#"):
            out.append(ln)
    return out


def test_the_list_is_in_this_repo():
    """清单必须在本仓 —— 那些机器默认不出网，兄弟仓不在盘上就等于没有。"""
    assert os.path.exists(BL), "docs/NL2REPO-BLACKLIST-104.txt 不在"


def test_it_has_exactly_104_entries():
    n = len(_entries())
    assert n == 104, "条目数 %d，不是 104（名字里写着 104，数对不上就是另一份东西）" % n


def test_every_entry_has_a_repo_and_a_slug():
    """格式 `github_full_name <TAB> task_slug` —— 少一半就没法按仓名比对。"""
    bad = [e for e in _entries() if "\t" not in e or "/" not in e.split("\t")[0]]
    assert not bad, "这些条目不是 `owner/repo <TAB> slug`：%s" % bad[:3]


def test_it_carries_its_provenance():
    """来处要留 —— 不然下次没人知道这份是哪来的、什么时候提的。"""
    head = open(BL, encoding="utf-8").read(2000)
    assert "来源" in head, "没写来处"
    assert re.search(r"20\d\d-\d\d-\d\d", head), "没写提取日期"


def test_the_card_points_at_the_in_repo_list():
    """CARD 的那条要求必须点名清单在哪，否则作者只能去问人。"""
    s = open(CARD5, encoding="utf-8").read()
    assert "docs/NL2REPO-BLACKLIST-104.txt" in s, "05 的 CARD 没指向本仓清单"


def test_the_card_says_why_it_must_be_offline_checkable():
    """教训要留在要求旁边 —— 这条曾经把一条线卡死在等裁定上。"""
    s = open(CARD5, encoding="utf-8").read()
    i = s.index("docs/NL2REPO-BLACKLIST-104.txt")
    seg = s[max(0, i - 400):i + 600]
    assert "离线自核" in seg, "没写明这条要求必须能离线自核"
    assert "不是作者的缺陷" in seg, "没写明清单缺失不是作者的缺陷"
