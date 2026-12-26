"""槽位满（或整类 PAUSE）时，引擎仍然要记账 —— 只是不派活。

2026-11-29（01 与 08 两份独立核查都报了同一条）：主循环原先是
    for L in lines:
        if paused or len(running) >= a.max_agents:
            break
        ...
        nxt = step(L)
`break` 在 `step()` 之前，于是满载时**救判决、补尾巴、改状态、报 COORD-NEEDED 全都不跑**。
实测：08 在 cap 从 10 降到 5 之后，直到在飞轮跌到 ≤4 才恢复记账；01 有两条线因此躺了
15.3 小时，而它们要的只是一次零成本的状态修正。

这个测试钉住两条：step() 不许被容量判断短路；launch 必须受容量与 PAUSE 约束。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = open(os.path.join(ROOT, "core", "tools", "loomd.py"), encoding="utf-8").read()


def _loop():
    m = re.search(r"\n        for L in lines:\n(.*?)\n        time\.sleep", BODY, re.S)
    assert m, "找不到主循环"
    # 注释行要剔掉 —— 第一版没剔，而修复的注释里恰好写着「原先 `break` 在 step() 之前」，
    # 于是测试在**修好的**代码上失败。扫源码的测试最容易栽在自己要找的那个词出现在注释里。
    return "\n".join(x for x in m.group(1).splitlines() if not x.lstrip().startswith("#"))


def test_step_is_not_short_circuited_by_capacity():
    loop = _loop()
    i_step = loop.find("step(L)")
    assert i_step > 0, "主循环里没有 step(L)"
    head = loop[:i_step]
    assert "break" not in head, \
        "容量/PAUSE 判断又跑到 step() 前面了 —— 满载时引擎会停止记账（救判决/补尾巴/报协调）"


def test_launch_is_still_gated_on_capacity_and_pause():
    loop = _loop()
    m = re.search(r"if nxt([^\n]*):", loop)
    assert m, "找不到 `if nxt` 那一支"
    guard = m.group(1)
    assert "paused" in guard and "max_agents" in guard, \
        "派活没有受 PAUSE 与 max_agents 约束：%r" % guard
    assert loop.index("launch(L") > loop.index("if nxt"), "launch 必须在那个守卫里面"


def test_budget_consuming_dispatches_are_gated_on_a_free_slot():
    """满载时**不许**扣重试预算 —— 零成本的记账照跑，会扣预算的派发要跳过。

    2026-11-29 实测 09/vtereshkov__umka-lang：上一版把 step() 从容量判断里解放出来之后，
    `reap()` 在 30 秒里打了两次 REAPED —— 它已经 bump 了计数器并记了事件，而循环因为没槽位
    把派发丢掉了，于是每个 poll 重复一次、两次之后就「补了两次尾巴还在 RUNNING」地报人，
    而它一次都没真跑。扣预算和真派活必须是同一件事。
    """
    assert "_CAN_LAUNCH" in BODY, "没有槽位开关"
    for key in ('bump(L, "reap-', 'bump(L, "verdict-i', 'bump(L, "verdict-d', '".retries"'):
        i = BODY.find(key)
        assert i > 0, "找不到 %s" % key
        # 往前找 600 字符，必须有槽位守卫
        assert "_CAN_LAUNCH" in BODY[max(0, i - 600):i], \
            "%s 这个扣预算的点前面没有槽位守卫 —— 满载时会白扣预算" % key
