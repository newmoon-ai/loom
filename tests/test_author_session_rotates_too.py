"""作者的会话也要能换 —— 此前只有复核方能换，作者空转了 45 轮。

2026-11-30 实测 `09-test-eng/etcd-io__etcd`：作者轮连续
`unrecognized_model` + 2–3 turns 就退出，而引擎每轮照旧 `--resume` 同一个会话 ——
**连续 45 轮空转**，98 轮里 48 次 REVISE、0 次收敛。
那条线的复核方把性质写得很准：「派发/基础设施问题，不是候选产物缺陷」。
**同一个模型名在另外 24 条线上好着**，所以不是模型的问题，是会话的。

引擎里本来就有换会话这条路（`session.reviewer`，复核方连续无判决第 3 次起换），
**作者侧没有** —— 这个不对称就是那 45 轮的代价。

判「会话坏了」的依据是**这一轮一个字都没产出**，而不是退出码：
坏会话 resume 之后的样子就是跑 2–3 步、不写任何文本、退出。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _codeonly import code_only

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(ROOT, "core", "tools", "loomd.py"), encoding="utf-8").read()


def test_there_is_a_no_text_detector():
    assert "def _round_made_no_text(" in SRC, "没有「这一轮零文本输出」的判据"
    i = SRC.index("def _round_made_no_text(")
    blk = SRC[i:i + 1400]
    assert "assistant" in blk, "判据不看 assistant 的文本块"
    assert "return False" in blk, "读不到文件时没有保守返回（宁可不换会话）"


def test_the_author_session_can_be_rotated():
    code = code_only(SRC)
    assert 'os.path.join(L, "session." + _role)' in code, \
        "换会话还是写死某个角色 —— 作者侧换不了"
    i = code.index('os.path.join(L, "session." + _role)')
    blk = code[max(0, i - 700):i + 500]
    assert "_round_made_no_text" in blk, "换会话没以「零文本输出」为条件"
    assert "poisoned" in blk, "旧会话没有留档（应当挪开而不是删）"


def test_the_old_session_is_archived_not_deleted():
    """`run_agent.sh` 的规矩是「永远不要删这些文件」，所以只能挪开。"""
    code = code_only(SRC)
    i = code.find("-poisoned-")
    assert i > 0
    blk = code[max(0, i - 300):i + 200]
    assert "os.rename" in blk, "不是挪开而是别的操作"
    assert "os.remove" not in blk and "unlink" not in blk, "把旧会话删了 —— 规矩是只挪不删"


def test_the_reviewer_path_still_exists():
    """别把原有的复核方换会话改坏了。"""
    assert 'os.path.join(L, "session.reviewer")' in code_only(SRC), \
        "复核方那条换会话的路没了"
