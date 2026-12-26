#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""numagree.py —— 「自报的数字和重算出来的一致吗」这一条的唯一口径。

单独成一个模块，因为它被踩过两次，而且两次都是**口径错，不是数值错**：

* 11-29：容差从绝对 `1e-6` 放宽到相对 `1e-3`。起因是两个包被单独卡在四舍五入上
  （0.0407 vs 0.04065、0.0229 vs 0.022901，后者差值正好 1.0e-6 卡在边界）。
* 12-05：同一个毛病在新边界上重演。04/duckdb 写 `0.035`、重算 `0.034965`，
  差 3.500e-5、阈值 3.497e-5 —— **差 3.5e-8 判 FAIL**；04/grafana 写 `0.0261`、
  重算 `0.026144` 同样挂。两条线分别空转 **19 轮和 15 轮**，而审计方每一轮都正确地写
  「作者侧必修 0 条」：作者确实没有能改的东西 —— 写全精度会被读成噪声，
  写四舍五入就必挂。

任何相对容差都会在某个位数上再撞一次边界。正确的口径是问**他报的是不是真值**：
按他自己写的位数四舍五入之后相等，就是一致。门槛（`min_x` / `max_x`）用的是重算值，
不是自报值，所以这里放宽不会放过坏题。
"""
import re

__all__ = ["written_decimals", "agree"]


def written_decimals(key, src):
    """作者在 JSON 原文里把这个键写到了几位小数。读不出来返回 None。

    必须看原文：`0.035` 和 `0.03500000000000001` 解析成 float 之后分不开，
    而这个检查问的恰恰是「他写了几位」。
    """
    if not src:
        return None
    m = re.search(r'"%s"\s*:\s*(-?[0-9][0-9]*(?:\.[0-9]+)?)(?![0-9eE.])'
                  % re.escape(str(key)), src)
    if not m:
        return None
    t = m.group(1)
    return len(t.split(".")[1]) if "." in t else 0


def agree(meta_val, recount, decimals=None):
    """自报值和重算值算不算一致。

    decimals 给了就按那个位数比；没给就从 `repr(meta_val)` 还原他写的位数
    （json 解析出来的 float，repr 基本就是原文那几位）。两条都拿不到位数时，
    退回旧的相对 1e-3 —— 那是兜底，不是口径。
    """
    mv, rv = float(meta_val), float(recount)
    if mv == rv:
        return True
    if decimals is None:
        t = repr(mv)
        if "." in t and "e" not in t and "E" not in t:
            decimals = len(t.split(".")[1])
    if decimals is not None:
        # 判据是「**差不超过半个末位单位**」—— 这就是「正确四舍五入」的定义。
        #
        # 第一版写的是 `round(rv, decimals) == round(mv, decimals)`，被自己的测试抓了回归：
        # `agree(0.0407, 0.04065, 4)` 判不一致。两个原因叠在一起 ——
        # Python 的 round() 在中点用银行家进位（取偶），而 0.04065 的 float 表示还略小于
        # 十进制的 0.04065，于是 round 到 0.0406，和作者写的 0.0407 对不上。
        # 作者是对的：0.04065 四舍五入到 4 位就是 0.0407。
        # 「半个末位单位」没有中点歧义，1e-9 的相对松量只是给 float 表示留余地。
        half = 0.5 * (10.0 ** -decimals)
        return abs(mv - rv) <= half * (1.0 + 1e-9)
    return abs(mv - rv) <= max(1e-6, 1e-3 * abs(rv))
