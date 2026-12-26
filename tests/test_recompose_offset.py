"""重拼轮次输入的偏移必须对，而且不许产出越号文件。

`compose_round.py <lid> <stage> K` 的口径是「拿上一轮的轮号 K，产出 in/<stage>(K+1).txt」。
所以要重拼 `dN`，必须传 `N-1`。

2026-11-28：我给重试加「输入不在就重拼」时直接传了 N，于是 5 条线的 in/ 里被写出 `d3.txt`
而 ROUND 还是 1 —— **那比原来的 bug 更坏**：引擎会跳过 d2 直接派 d3，等于凭空跳一轮，
而 d2 那一轮的产物永远不会存在。那 5 个文件是手工删掉的。

这个测试钉两件事：
  * 传给 compose_round 的是 `N-1`，不是 N；
  * 重拼之后如果要的文件没出现，而别的号出现了，必须清掉（否则就是跳轮）。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOOMD = open(os.path.join(ROOT, "core", "tools", "loomd.py"), encoding="utf-8").read()
COMPOSE = open(os.path.join(ROOT, "core", "tools", "compose_round.py"), encoding="utf-8").read()


def test_compose_round_still_writes_k_plus_one():
    """前提：compose_round 的偏移没变。它变了，下面那条断言就得跟着改。"""
    assert re.search(r'out = os\.path\.join\(L, "in", "d%d\.txt" % \(k \+ 1\)\)', COMPOSE), \
        "compose_round 的 d 阶段输出路径不再是 d(k+1) —— 重拼那边的偏移要跟着改"
    assert re.search(r'out = os\.path\.join\(L, "in", "i%d\.txt" % \(k \+ 1\)\)', COMPOSE), \
        "compose_round 的 i 阶段输出路径不再是 i(k+1)"


def test_retry_passes_the_previous_round_number():
    i = LOOMD.index("def _prompt")
    seg = LOOMD[i:i + 2600]
    assert "int(stage_round[1:]) - 1" in seg, \
        "重拼没有减 1 —— 会写出越号文件，让引擎跳过一轮"
    assert "str(prev)" in seg, "传给 compose_round 的应当是 prev，不是原轮号"


def test_junk_higher_numbered_inputs_are_cleaned():
    i = LOOMD.index("def _prompt")
    seg = LOOMD[i:i + 2600]
    assert "越号" in seg, "没有清理越号输入的逻辑"
    assert "os.remove(junk)" in seg
    assert "num_j > int(stage_round[1:])" in seg, "清理条件要只针对**号更大**的那些"
