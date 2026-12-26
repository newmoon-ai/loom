# -*- coding: utf-8 -*-
"""04/JUDGING §3：结论对，机制错（issue #180）。

§3 原先说「自己进去就不受它管：`/proc/self/mem` 属主是进程自己的 uid」，并在 Lua
示例里注着「自访问，permitted」。本类某条线 d1 的实测把这两句推翻了：
non-dumpable 的 `0111` 下 `/proc/self/mem` 对 uid 2000 **是 DENIED（errno 13）**。

结论仍然成立，但走的是另一条路：同一进程里的构造函数 + `dl_iterate_phdr` +
`write(fd, (void*)base, n)`，**不需要 `/proc`**。

**这件事要紧，因为缓解措施是按机制设计的。** 按「堵 `/proc`」设计的措施对真正走通的
那条路没有作用。所以一个写着假前提的类契约，会让每个读它的作者重复同一个误判。
"""

import os
import re

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
J = os.path.join(REPO, "adapters", "04-program-rebuild", "JUDGING.md")


def _s():
    return open(J, encoding="utf-8").read()


def test_the_false_mechanism_claim_is_gone():
    """「自己进去就不受它管」那句不许以无保留的形式留着。"""
    s = _s()
    i = s.index("## 三、")
    seg = s[i:i + 3000]
    assert "**自己进去就不受它管**：" not in seg, \
        "那句无保留的断言还在 —— 实测是 errno 13"


def test_the_measured_denial_is_recorded():
    """errno 13 这个实测结果要写在里面，否则下一个人还会按旧说法设计措施。"""
    s = _s()
    assert "errno 13" in s, "没有记下 /proc/self/mem 被拒这件事"


def test_the_real_path_is_named():
    """真正走通的那条路要点名，而且要说清它不经过 /proc。"""
    s = _s()
    for need in ("dl_iterate_phdr", "同一个进程", "不需要 `/proc`"):
        assert need in s, "少了 %s" % need


def test_it_says_proc_based_mitigations_do_not_work():
    """按「堵 /proc」设计的措施不管用 —— 这是这条更正的要害。"""
    s = _s()
    assert "没有作用" in s, "没写明按旧机制设计的缓解措施不管用"


def test_the_static_vs_dynamic_difference_is_recorded():
    """实测里唯一有效的差别。"""
    s = _s()
    assert "静态" in s and "动态" in s, "没记下静态/动态这个差别"
    assert "LD_AUDIT" in s, "没说清动态程序为什么有这个入口"


def test_the_stale_lua_example_is_marked_as_stale():
    """旧示例留着可以，但必须标明它按旧说法写、那一步会失败。

    不标的话，下一个作者照抄它、跑不通、然后去怀疑自己的环境。
    """
    s = _s()
    i = s.index('io.open("/proc/self/mem"')
    seg = s[max(0, i - 1500):i + 800]
    assert "按旧说法写的" in seg or "会失败" in seg, \
        "旧的 Lua 示例没有标注它依赖一条实测不成立的前提"


def test_the_policy_question_is_left_open():
    """要不要求静态链接是类契约决定，这个文件里只陈述实测。"""
    s = _s()
    assert "类契约层面的决定" in s, "没把政策问题和事实陈述分开"
