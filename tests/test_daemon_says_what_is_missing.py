"""守护进程缺启动参数时要**说清缺什么**，不要抛裸的 KeyError。

2026-11-30：`loomd.py` 原先是 `P = os.environ["P"]`，少了环境变量就抛
`KeyError: 'P'`。代价是实测出来的：三个类别的守护进程在启动时就这么崩了，
每类 13 条线、合计 **39 条线白停着**，而 `loomd.log` 最后一行是一段 traceback ——
看上去像「某个 Python 报错」，不像「启动参数少了一个」。
三类整小时零轮次启动，是靠对比各类的 LAUNCH 计数才发现的，不是靠日志。

一个会静默停产的守护进程，比一个起不来的守护进程更贵。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(ROOT, "core", "tools", "loomd.py")


def test_missing_P_exits_with_a_readable_message():
    env = {k: v for k, v in os.environ.items() if k != "P"}
    r = subprocess.run([sys.executable, D], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode != 0, "缺 P 居然起来了"
    out = r.stdout + r.stderr
    assert "KeyError" not in out, "还是裸的 KeyError —— 日志里看不出缺什么：\n%s" % out[-400:]
    assert "P" in out and ("车道" in out or "lane" in out), \
        "报错没说 P 是什么：\n%s" % out[-400:]
    assert "env.sh" in out, "报错没给正确的起法"


def test_the_source_checks_before_reading():
    """检查必须在读取**之前**。

    按**行首的赋值语句**定位，不要用 `t.find('P = os.environ["P"]')` ——
    那段字符串也出现在上面解释来历的注释里，第一处命中的是注释，
    于是这条测试会误红（2026-11-30 实测，写完当场踩到）。
    """
    import re
    t = open(D, encoding="utf-8").read()
    i = t.find('if "P" not in os.environ:')
    m = re.search(r'^P = os\.environ\["P"\]', t, re.M)
    assert i > 0, "没有「缺 P 就明确失败」的检查"
    assert m, "找不到行首的 P 赋值"
    assert i < m.start(), "检查写在读取之后 —— 还是会先抛 KeyError"
