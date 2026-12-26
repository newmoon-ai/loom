# -*- coding: utf-8 -*-
"""探针解析出来的每一组事实都必须真的写进输出 —— 「解析了」不等于「发出去了」。

2026-12-13 的实账：给 `probe_material.sh` 加了五组新采集（依赖缓存、声明依赖数、
检查器三类可得性、本地流水线驱动），容器那头是对的 —— 手工在一张 Ruby 镜像里跑同一段
得到 `CACHE ruby_src 38` 和 `DEPS declared 0`（后者还和独立审查量到的
「这个仓声明 0 条运行期依赖」一致）。

但在 **11 张真镜像**上跑完整探针，三组字段**一个都没出现在 jsonl 里**：
解析进了局部变量，然后再也没写进 `rec`。

为什么已有的测试没拦住：那 10 条守卫测的是**消费侧**（判据函数吃合成的 dict），
**没有一条测生产侧真的把键写出来**。于是「单测全绿」和「这条链通了」是两件事，
而我把前者当成了后者。

这条测试把那个缺口堵上：**凡是解析器会填的变量，都要在写记录的那一段出现**。
它是静态检查，但它正好咬住「采集到输出之间断了」这一种断法 —— 而那一种，
语法检查和消费侧单测都看不见。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = os.path.join(ROOT, "tools", "probe_material.sh")


def _py_block():
    """取出探针里那段内嵌的 python（解析 + 写记录都在里面）。"""
    s = open(PROBE, encoding="utf-8").read()
    i = s.index("python3 - <<'PY'")
    j = s.index("\nPY", i)
    return s[i:j]


def test_the_embedded_python_block_is_findable():
    b = _py_block()
    assert "rec = {" in b, "找不到写记录那一段 —— 探针结构变了，这条测试要跟着改"
    assert "json.dump" in b or "f.write" in b, "找不到输出动作"


def test_every_parsed_group_is_also_written_out():
    """解析器填的每个容器变量，都要在 `rec` 那一段被写出去。

    判法：解析分支里出现的赋值目标（`cache[...]`、`checkers.setdefault(...)`、
    `declared = ...` 之类），其变量名必须在 `rec = {` 之后的文本里出现。
    """
    b = _py_block()
    k = b.index("rec = {")
    parse_part, write_part = b[:k], b[k:]

    # 解析段里被填充的容器/标量变量
    filled = set()
    for m in re.finditer(r"^\s*([a-z_][a-z0-9_]*)\[[^\]]+\]\s*=", parse_part, re.M):
        filled.add(m.group(1))
    for m in re.finditer(r"^\s*([a-z_][a-z0-9_]*)\.setdefault\(", parse_part, re.M):
        filled.add(m.group(1))
    for m in re.finditer(r"^\s*([a-z_][a-z0-9_]*)\s*=\s*max\(", parse_part, re.M):
        filled.add(m.group(1))
    # 这几个是循环/临时量，不是要发出去的事实
    filled -= {"kinds", "p", "ln", "ev", "t", "sub", "m", "raw", "nbad", "nev"}

    assert filled, "一个被填充的变量都没识别出来 —— 这条测试在空转"
    missing = sorted(v for v in filled if v not in write_part)
    assert not missing, (
        "这些事实被解析了但**从没写进输出**：%s\n"
        "2026-12-13 实测过这个断法：五组新采集里有三组这样丢掉了，"
        "而语法检查和消费侧单测全绿、11 张真镜像上零产出。\n"
        "在 `rec = {` 之后把它们写进去（并且**只在量到时才写键** —— "
        "缺键让路由器走 UNKNOWN，写空值会被读成「量到了，是零」）。" % (missing,))


def test_the_check_can_actually_fail():
    """反例自检：造一段「解析了没写出去」的代码，上面那条必须报。

    一条永远不会报的检查比没有检查更坏 —— 它会训练人忽略它。
    """
    fake = ("for x in y:\n"
            "    cache['go_src'] = 1\n"
            "rec = {\n    'repo': repo,\n}\n")
    k = fake.index("rec = {")
    parse_part, write_part = fake[:k], fake[k:]
    filled = {m.group(1) for m in re.finditer(r"^\s*([a-z_][a-z0-9_]*)\[[^\]]+\]\s*=",
                                              parse_part, re.M)}
    assert filled == {"cache"}
    assert "cache" not in write_part, "反例构造错了，它没有体现「没写出去」"


def test_new_keys_are_written_conditionally_not_as_empty_values():
    """新键要带条件写，不能无条件写成空值。

    `"cache": cache` 这种无条件写法会把「这台没缓存可查」变成「缓存里是空的」，
    而路由那侧对前者该报 UNKNOWN、对后者会报 REJECT。两者差别是一次误拒。
    """
    b = _py_block()
    w = b[b.index("rec = {"):]
    for key in ("cache", "checkers", "declared"):
        assert ('rec["%s"]' % key) in w, "%s 没有以条件赋值的形式写出去" % key
        assert ('"%s": %s' % (key, key)) not in w, (
            "%s 被无条件写进 rec 字面量了 —— 量不到会变成「量到是空」" % key)
