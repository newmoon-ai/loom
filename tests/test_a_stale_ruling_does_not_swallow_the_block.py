# -*- coding: utf-8 -*-
"""一条线进入 BLOCKED 总要喊一声，不管裁定书在不在（issue #157）。

`event()` 原先写在 `if not os.path.exists(r):` **里面** —— 一张**另一个问题**的陈旧
裁定书会把后续的 BLOCKED 整个吞掉：裁定书不写、事件不发、线无声停住。

线 03-4 活着演示过：

    03-4/STATE              = IDONE i2 audited=BLOCKED rc=0 2026-12-14 01:22:31
    03-4/COORD-RULING         mtime 2026-12-13 08:11:54   ← 17 小时前那张 d-cap 的
    EVENTS.log:2248  03-4 VERDICT i2 BLOCKED rc=0         ← 只有这一行，没有 COORD-NEEDED

而同一批的 04 五条线（裁定书不存在）都正常发了 COORD-NEEDED。

**一条线停了，而看板上它和「正在跑」长得一样。**
"""

import importlib.util
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
LOOMD = os.path.join(REPO, "core", "tools", "loomd.py")

STALE = "# 要裁定：03-4 的候选轮到顶了（下一轮是 d7，上限 6）\n# …… 处理完请 rm 本文件\n"


def _mk(root, lid, n, ruling=None):
    """造一条停在 `IDONE i<n> audited=BLOCKED` 的线。"""
    L = os.path.join(root, "lines", lid)
    os.makedirs(os.path.join(L, "review"), exist_ok=True)
    os.makedirs(os.path.join(L, "rounds"), exist_ok=True)
    with open(os.path.join(L, "STATE"), "w", encoding="utf-8") as f:
        f.write("IDONE i%d audited=BLOCKED rc=0 2026-12-14 01:22:31\n" % n)
    for name, v in (("ROUND", "7"), ("IROUND", str(n))):
        with open(os.path.join(L, name), "w", encoding="utf-8") as f:
            f.write(v + "\n")
    # 判决标记：`verdict()` 读它
    open(os.path.join(L, "review", "i%d-BLOCKED" % n), "w").close()
    with open(os.path.join(L, "review", "i%d-findings.md" % n), "w", encoding="utf-8") as f:
        f.write("VERDICT: BLOCKED\n\n必修 0 条；阻断全在协调方侧。\n")
    if ruling is not None:
        with open(os.path.join(L, "COORD-RULING"), "w", encoding="utf-8") as f:
            f.write(ruling)
    return L


def _load(root):
    os.environ["P"] = root
    os.environ.setdefault("CODE", os.path.join(REPO, "core"))
    spec = importlib.util.spec_from_file_location("_loomd_%d" % len(sys.modules), LOOMD)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def _events(root):
    p = os.path.join(root, "EVENTS.log")
    if not os.path.exists(p):
        return []
    return [x for x in open(p, encoding="utf-8") if x.strip()]


def _coord_needed(root, lid, n):
    return [x for x in _events(root)
            if "COORD-NEEDED" in x and lid in x and ("i%d BLOCKED" % n) in x]


def test_without_a_ruling_it_writes_one_and_says_so(tmp_path):
    """原有行为：没有裁定书时写一张 + 喊一声。不许被这个补丁改坏。"""
    root = str(tmp_path / "campaign")
    L = _mk(root, "04-2", 1, ruling=None)
    mod = _load(root)
    mod.step(L)
    assert os.path.exists(os.path.join(L, "COORD-RULING")), "没写裁定书"
    assert _coord_needed(root, "04-2", 1), "没发 COORD-NEEDED"


def test_a_stale_ruling_no_longer_swallows_the_event(tmp_path):
    """**这是 #157 的核心**：另一个问题的陈旧裁定书在，事件照样要发。"""
    root = str(tmp_path / "campaign")
    L = _mk(root, "03-4", 2, ruling=STALE)
    mod = _load(root)
    mod.step(L)
    hits = _coord_needed(root, "03-4", 2)
    assert hits, "陈旧裁定书把事件吞了（这正是 03-4 那条线停住却没人知道的原因）"


def test_the_stale_ruling_is_appended_not_overwritten(tmp_path):
    """旧问题还在协调方手上 —— 不覆盖它，但要把新问题追加进去。"""
    root = str(tmp_path / "campaign")
    L = _mk(root, "03-4", 2, ruling=STALE)
    mod = _load(root)
    mod.step(L)
    body = open(os.path.join(L, "COORD-RULING"), encoding="utf-8").read()
    assert "候选轮到顶了" in body, "把协调方正在处理的那个问题覆盖掉了"
    assert "i2 被判 BLOCKED" in body, "新问题没有被追加进裁定书"
    assert "会把后续的 BLOCKED 吞掉" in body, "没说清为什么要 rm 旧的那张"


def test_it_does_not_flood_on_every_poll(tmp_path):
    """连调三次只喊一次 —— 守护每 60 秒轮询一轮，直接用 event() 会刷屏。"""
    root = str(tmp_path / "campaign")
    L = _mk(root, "03-4", 2, ruling=STALE)
    mod = _load(root)
    for _ in range(3):
        mod.step(L)
    assert len(_coord_needed(root, "03-4", 2)) == 1, (
        "喊了 %d 次" % len(_coord_needed(root, "03-4", 2)))


def test_the_append_happens_only_once(tmp_path):
    """追加也只追加一次 —— 否则裁定书会被同一段话灌满。"""
    root = str(tmp_path / "campaign")
    L = _mk(root, "03-4", 2, ruling=STALE)
    mod = _load(root)
    for _ in range(3):
        mod.step(L)
    body = open(os.path.join(L, "COORD-RULING"), encoding="utf-8").read()
    assert body.count("i2 被判 BLOCKED") == 1, "追加了 %d 次" % body.count("i2 被判 BLOCKED")


def test_a_ruling_that_already_covers_this_round_is_left_alone(tmp_path):
    """裁定书里已经有这一轮的 BLOCKED 时，什么都不追加。"""
    root = str(tmp_path / "campaign")
    L = _mk(root, "03-4", 2, ruling="# 要裁定：03-4 的 i2 BLOCKED —— 作者侧必修 0 条\n")
    before = open(os.path.join(L, "COORD-RULING"), encoding="utf-8").read()
    mod = _load(root)
    mod.step(L)
    after = open(os.path.join(L, "COORD-RULING"), encoding="utf-8").read()
    assert before == after, "裁定书已经覆盖了这一轮，不该再动它"
