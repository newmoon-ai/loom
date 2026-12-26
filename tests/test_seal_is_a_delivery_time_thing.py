"""实现期不要求封印，交付期要求 —— 这条口径不许走回头路。

2026-11-29：取消每轮封印（实测 546 次工具调用、约 20% 作者工时，而且封完就过期：
11 轮里 8 轮带「重跑三闸门并重新封印」）。于是 check_delivery.py 的 SHA256SUMS 从 ok 降为 note。
但**交付**那一端必须还在封：deliver.sh 冻结前自己生成一次，那一份才是
「发出去的东西就是判过的东西」的凭据。两端一起丢掉就等于没有封印了。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))    # 原先还有一个 else 分支，写着某台机器上的个人路径；
                                                                      # 它只在 __file__ 里没有 "tests" 时才生效，也就是永远不生效（2026-12-07）
CD = open(os.path.join(ROOT, "core", "tools", "check_delivery.py"), encoding="utf-8").read()
DL = open(os.path.join(ROOT, "core", "tools", "deliver.sh"), encoding="utf-8").read()


def test_implement_stage_does_not_block_on_the_seal():
    m = re.search(r"^sp = os\.path\.join\(P, \"SHA256SUMS\"\)\n(?:#.*\n)*if (\w+)\(", CD, re.M)
    assert m, "找不到 SHA256SUMS 的检查"
    assert m.group(1) == "note", "实现期又把封印变成硬门了（%s）" % m.group(1)


def test_note_can_be_used_as_a_condition():
    # note() 必须返回条件，否则 `if note(...)` 永远为假，下面三条一致性检查静默跳过
    m = re.search(r"def note\(cond, msg\):(.+?)\n\ndef ", CD, re.S)
    assert m and "return" in m.group(1), "note() 不返回条件 —— `if note(...)` 会永远跳过里面的检查"


def test_delivery_still_seals():
    assert re.search(r"sha256sum > SHA256SUMS", DL), "deliver.sh 不再生成封印了 —— 两端都丢就等于没有封印"


def test_the_engine_does_not_seal_for_the_author_before_the_gate():
    rg = open(os.path.join(ROOT, "core", "tools", "run_gates.sh"), encoding="utf-8").read()
    assert "SHA256SUMS" not in rg, \
        "run_gates.sh 替作者封印了 —— 那会让「内容和封印一致」这三条检查变成同义反复"
