"""作者的角色提示词改了也要重发 —— 不能只在第一轮发一次。

2026-11-30 查出来的缺口：作者那一侧的角色提示词原先**每个会话只发一次**：
  * 候选作者 —— `new_line.sh` 开线时写进 `in/d1.txt`；
  * 实现作者 —— `compose_round.py` 的 `stage == "i" and k == 0` 分支，只在 `i1.txt`。
复核方和审计方早有 `prompt_delta.sh` 解决这件事（内容变了就重发），作者侧当初只补了半截 ——
`prompt_delta.sh` 的文件头里就写着「实现作者：每轮拿 STANDING，但从不拿本类的 JUDGING」。

实测后果：`loom-20261129-13` 把「全量臂你一次都不用跑」写进 `prompts/base/implement-author.md`，
而当时 16 条在飞的线多在 i4–i12，**角色提示词全是旧的**。它们收到的是矛盾的两份 ——
角色提示词说「收尾跑一次全量臂」，`docs/FIXED.md` 说「别跑，引擎跑」。
（FIXED.md 在哈希包里，所以纠正确实送到了；但两份指令并存本身就是个洞。）

修法是放进**同一个哈希包**，不是再加第四套机制。这里钉四件：
进了包、按阶段取对的那一份、i1 不再重复发一遍、以及哈希包仍然是「变了才重发」。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = open(os.path.join(ROOT, "core", "tools", "compose_round.py"), encoding="utf-8").read()


def test_the_role_prompt_joins_the_hashed_bundle():
    i = BODY.find("_role_rel = ")
    assert i > 0, "角色提示词没有进哈希包"
    blk = BODY[i:i + 900]
    assert "STANDING = " in blk, "读了却没拼进 STANDING（哈希算的是 STANDING）"
    # 必须在算哈希**之前**拼进去，否则改了也不会触发重发
    i_sha = BODY.find("_sha = ")
    assert i_sha > i, "角色提示词拼在算哈希之后 —— 改了不会触发重发"


def test_the_stage_picks_the_right_prompt():
    i = BODY.find("_role_rel = ")
    blk = BODY[i:i + 300]
    assert "implement_author" in blk and "candidate_author" in blk, \
        "没有按阶段分别取实现作者 / 候选作者那一份：%s" % blk[:120]
    assert 'stage == "i"' in blk, "没有按 stage 分支"


def test_i1_no_longer_sends_it_twice():
    """i1 原先显式 read 一遍；现在哈希包已经带了，不能再发第二遍。"""
    i = BODY.find('elif stage == "i" and k == 0:')
    assert i > 0
    blk = BODY[i:i + 1600]
    assert 'read(os.path.join(A, ad("prompts.implement_author")))' not in blk, \
        "i1 分支还在显式读角色提示词 —— 同一轮会发两遍（约 20 KB）"
    assert "你这个角色的提示词" in blk, "i1 分支没有留下指针，作者不知道它在哪"


def test_the_bundle_is_still_resend_on_change_only():
    """别把「变了才重发」改坏了 —— 否则每轮又回到重发 100+ KB。"""
    m = re.search(r"^_same = (.+)$", BODY, re.M)
    assert m, "找不到 _same"
    assert "_SHAF" in m.group(1) and "_sha" in m.group(1), \
        "_same 不再从盘上的哈希比出来：%s" % m.group(1)
    assert "一字未变" in BODY, "没变那一支的指针文案没了"
    assert "规则有更新" in BODY, "变了那一支的提示文案没了"
