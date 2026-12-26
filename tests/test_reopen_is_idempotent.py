"""`reopen.sh` 在「输入已存在」时要补做另一半，不能整体拒绝 —— 否则线被楔死。

`reopen.sh` 自己的说明写着
「reopening is exactly two moves: rename the marker and drop in/i<N+1>.txt」。
而它原先在输入已存在时整体 `exit 3`。后果是**线被楔死**：

  * 审计方拼好了 `in/i<N+1>.txt`（第二个动作已完成）；
  * `READY` 标记还在（第一个动作没做）；
  * `loomd.step()` 见到 `READY` + `audited=READY` 就直接返回 None，那份输入永远不跑；
  * 想重开又被「输入已存在」挡住。

实测两条线这么停住：`09/prettier__prettier`、`10/torrent-file-editor`，
都是 READY 但交付挂在官方的 `score-channel`（`tests/` 少一行清进程），
需要再跑一轮去补那一行 —— 而那一轮永远起不来。

一个动作做过了，就把另一个做完。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _codeonly import code_only

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SH = open(os.path.join(ROOT, "core", "tools", "reopen.sh"), encoding="utf-8").read()


def test_it_no_longer_refuses_outright():
    code = code_only(SH)
    assert "exit 3" not in code, "输入已存在时还在整体拒绝 —— 线会被楔死"


def test_it_renames_the_marker_when_the_input_is_already_there():
    i = SH.find('if [ -e "$IN" ]; then')
    assert i > 0, "没有「输入已存在」这一支"
    blk = SH[i:i + 900]
    assert 'mv "$L/READY"' in blk, "这一支没有挪开 READY 标记（重开的另一半）"
    assert "exit 0" in blk, "这一支没有正常退出"


def test_it_says_when_nothing_needs_doing():
    """输入在、标记也不在 ⇒ 这条线本来就该被派发，要说清楚而不是假装做了事。"""
    i = SH.find('if [ -e "$IN" ]; then')
    blk = SH[i:i + 900]
    assert "不需要重开" in blk, "没有「本来就该被派发」这一支的说明"


def test_the_two_moves_are_still_documented():
    assert "two moves" in SH, "开头那句「正好两个动作」的说明没了 —— 这个修法的依据就是它"
