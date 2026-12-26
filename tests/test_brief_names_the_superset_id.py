# -*- coding: utf-8 -*-
"""BRIEF 里的超集镜像 id 要从池清单取，取不到就响亮说出来（issue #160）。

实测 **10/10 条线**的 `BRIEF.md` 第 9、10 行逐字相同：

    | 超集镜像归档 | `MISSING`(**归档不在盘上** 压缩) |
    | **超集镜像 id** | `` ← **统一输入就是它**，候选与交付都要对上这个 id

**id 是空的，而同一行断言「统一输入就是它」。**

夹具用 `inventory.json` 的**真实键**（实测：单个 JSON 文档、11 条，键是
`anchor_date / archive_sha256 / eras_covered / eras_total / id / image_uri /
kind / lifecycle_complete / months / repo / repo_url / status`）。
`bytes` / `score` / `perfect` 这三个脚本原先读的键**一个都不存在**。
"""

import json
import os
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
MKBRIEF = os.path.join(REPO, "core", "tools", "make_brief.py")

# 照抄实测的一条（值截短）
ROW = {
    "anchor_date": "2026-05-14",
    "archive_sha256": "sha256:014c4967d376cf70455ae5ed74692d4ec57d6c5077dbfb5cf3c",
    "eras_covered": 62, "eras_total": 62, "months": 24,
    "id": "sha256:c74e97bb9f280967f292d4931c3baf77aa54a2f8022caacde74",
    "image_uri": "loomqa/catchorg__catch2:hist",
    "kind": "superset-history", "lifecycle_complete": False,
    "repo": "catchorg__Catch2",
    "repo_url": "https://github.com/catchorg/Catch2",
    "status": "qa",
}


def _brief(tmp_path, row=None, with_superset=False):
    """按真实调用形状跑 `make_brief.py <repo_id> <line_id>`。"""
    P = tmp_path / "campaign"
    (P / "lines" / "04-5").mkdir(parents=True)
    rows = [dict(row if row is not None else ROW)]
    (P / "inventory.json").write_text(json.dumps(rows), encoding="utf-8")
    if with_superset:
        d = P / "superset" / rows[0]["repo"] / "x" / "images" / "sha256-abc"
        d.mkdir(parents=True)
        (d / "sealed.json").write_text(json.dumps({"config_digest": "sha256:从sealed取的"}),
                                       encoding="utf-8")
    env = dict(os.environ, P=str(P), LOOM_INVENTORY=str(P / "inventory.json"))
    out = subprocess.run(["python3", MKBRIEF, rows[0]["repo"], "04-5"],
                         capture_output=True, text=True, env=env)
    assert out.returncode == 0, out.stderr[-900:]
    return out.stdout


def test_the_id_comes_from_the_pool_manifest(tmp_path):
    """`superset/` 不存在时，id 要从 `inventory.json` 的 `id` 取 —— 这是 10/10 的情形。"""
    body = _brief(tmp_path)
    assert "sha256:c74e97bb9f280967" in body, (
        "BRIEF 里仍然没有超集镜像 id：\n%s" % body[:700])
    assert "按池清单" in body, "没说这个 id 是从哪儿来的"


def test_an_empty_id_is_never_printed_next_to_the_claim(tmp_path):
    """三处都取不到时要**响亮说出来**，不许留一个空格子在「统一输入就是它」旁边。"""
    row = dict(ROW)
    row.pop("id")
    body = _brief(tmp_path, row=row)
    assert "**取不到**" in body, "id 取不到时没有响亮的说明：\n%s" % body[:700]
    assert "不要拿这一行当锚点" in body


def test_sealed_json_still_wins_when_it_exists(tmp_path):
    """有 `sealed.json` 时仍然优先用它 —— 新回落不许抢在前面。"""
    body = _brief(tmp_path, with_superset=True)
    assert "sha256:从sealed取的" in body
    assert "按池清单" not in body, "sealed.json 在的时候不该走池清单那一支"


def test_a_missing_archive_is_not_reported_as_empty_material(tmp_path):
    """「盘上没有归档」和「这个原料是空的」是两件事。

    作者按后者理解过：`04-5.author-r1.txt line=128` 第一步就是去质疑原料。
    """
    body = _brief(tmp_path)
    assert "池清单记着它" in body, "没说清单里记着这个归档：\n%s" % body[:700]
    assert "sha256:014c4967d376cf7" in body, "没给出归档摘要"


def test_the_delivery_window_is_not_dressed_up_as_a_score(tmp_path):
    """交付窗口和分数**不是同一个量** —— 可以一起打，但不许冒充。"""
    body = _brief(tmp_path)
    assert "池清单里没有这一行的分数" in body, "分数那一栏不许假装有分数"
    assert "交付窗口 62/62 纪元" in body, "有窗口数据却没打出来"
    assert "24 个月" in body
