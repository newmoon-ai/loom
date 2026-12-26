"""待消费的输入对**所有**状态都算，包括 FAILED —— 否则线会卡在两个工具之间。

2026-11-30：`loomd.py` 的 docstring 写着
「an input file the line has not consumed yet … whoever wrote it … it runs」
和「Checking pending inputs FIRST is what lets the coordinator reopen a line」，
而代码里这条检查只在 `head in ("DONE", "IDONE")` 分支里 —— **说明和代码不一致**。

后果：一条 `RUNNING` 但进程已死、`reap()` 又判不出来的线，`head` 会变成 `FAILED`，
于是永远到不了这条检查；而 `reopen.sh` 又因为「已有未消费的输入」拒绝重开。
线就卡在两者之间，不动也不报 —— 实测两条实现线（容量调度时被杀掉的轮次）这样停了十几小时。

另一半同样重要：**不要**再为 FAILED 补一条「跑 `in/i<n>.txt`」。
轮次被杀时 IROUND 没有推进（STATE 写着 i5 而 IROUND=4），
所以 `in/i<n+1>.txt` 正好是那一轮的输入；补 `in/i<n>.txt` 会让线重跑**上一轮**。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(ROOT, "core", "tools", "loomd.py"), encoding="utf-8").read()


def _step_body():
    i = SRC.index("def step(L)")
    j = SRC.find("\ndef ", i + 10)
    return SRC[i:j if j > 0 else len(SRC)]


def test_failed_lines_also_honour_a_pending_input():
    body = _step_body()
    m = re.search(r'if head in \(([^)]*)\):\s*\n\s*nxt_i = ', body)
    assert m, "找不到待消费输入那条检查"
    heads = m.group(1)
    for h in ('"DONE"', '"IDONE"', '"FAILED"'):
        assert h in heads, "待消费输入的检查漏了 %s —— 这个状态的线会卡死：%s" % (h, heads)


def test_it_runs_the_round_the_state_names_not_the_previous_one():
    """用 `in/i<n+1>.txt`，不是 `in/i<n>.txt`。"""
    body = _step_body()
    assert 'os.path.join(L, "in", "i%d.txt" % (n + 1))' in body, "没有用 n+1"
    # 不许出现「以 n 为轮次的实现输入」这种写法
    bad = re.findall(r'"in", "i%d\.txt" % n\b', body)
    assert not bad, "又去跑 in/i<n>.txt 了 —— 轮次被杀时 IROUND 没推进，这会重跑上一轮"


def test_the_docstring_and_the_code_agree():
    """说明和代码不一致是这个 bug 的根 —— 两边都要能查。"""
    assert "Checking pending inputs FIRST" in SRC, "docstring 里那句话没了"
    body = _step_body()
    i_pend = body.find('nxt_i = ')
    i_retry = body.find('bump(L, "verdict-')
    assert i_pend > 0, "找不到待消费输入检查"
    if i_retry > 0:
        assert i_pend < i_retry, "待消费输入的检查排在重试预算之后 —— 和 docstring 说的 FIRST 不符"
