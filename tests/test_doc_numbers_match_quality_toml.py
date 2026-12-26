# -*- coding: utf-8 -*-
"""文档里引用门槛赋值时，数字必须和 `quality.toml` 一致。

十类的 `CARD.md` / `JUDGING.md` / `docs/SUPERDOC.md` 里有 **43 处**把门槛写成
`min_xxx = 3` 这样的赋值形式（给作者看的）。那是**同一个数字的第二份拷贝** ——
而这个仓反复为「同一件事写在两处然后漂」付过代价：

  * #79：同一份必挂臂名单住在三张表里，两道闸门各只认一张；
  * 2026-12-12：同一句说反了的话住在 `selftest_adapter.py` 的三处，我改了两处就以为改完；
  * 本会话修过的 07/08 两处：`quality.toml` 里已经有的门槛，文档还写着「由审计判」/「这两行还没加」。

**为什么只认「显式赋值」这一种写法**：先写宽的版本（键名附近出现的任何数字）量过一次，
它立刻把 `min_f2p`（配置 3）匹配到了 `min_f2p_modules = 2` 的文本上 —— **前缀撞车，假阳性**。
一条会假报的检查比没有检查更坏，它会训练人忽略它。所以这里要求：
键名前后是非标识符字符、后面紧跟 ` = ` 再跟数字。实测这个形式配对 43 处、假阳性 0。

散文里以别的方式提到的数字（「至少三条」「≥ 2 个模块」）**不在这条检查范围内** ——
那种写法没法可靠地和门槛对上，硬查就会变成假报机器。
"""
import glob
import os
import re

try:
    import tomllib
except ImportError:                                  # py<3.11
    import tomli as tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = ("CARD.md", "JUDGING.md", os.path.join("docs", "SUPERDOC.md"))
ASSIGN = re.compile(r"(?<![A-Za-z0-9_])((?:min|max)_[a-z0-9_]+)\s*=\s*([0-9]+(?:\.[0-9]+)?)")


def _pairs():
    """(类, 文档, 键, 文档里的值, 配置里的值) —— 只取显式赋值那一种写法。"""
    out = []
    for d in sorted(glob.glob(os.path.join(ROOT, "adapters", "[0-9]*"))):
        cat = os.path.basename(d)
        qp = os.path.join(d, "quality.toml")
        if not os.path.exists(qp):
            continue
        Q = tomllib.load(open(qp, "rb")).get("quality", {}) or {}
        nums = {k: v for k, v in Q.items()
                if (k.startswith("min_") or k.startswith("max_")) and isinstance(v, (int, float))}
        for doc in DOCS:
            p = os.path.join(d, doc)
            if not os.path.exists(p):
                continue
            txt = open(p, encoding="utf-8").read()
            for m in ASSIGN.finditer(txt):
                k = m.group(1)
                if k in nums:
                    out.append((cat, doc, k, m.group(2), nums[k]))
    return out


def test_there_are_quoted_thresholds_to_check():
    n = len(_pairs())
    assert n >= 20, ("只配对上 %d 处门槛赋值 —— 文档写法变了或路径变了，这条测试在空转"
                     "（2026-12-12 实测 43 处）" % n)


def test_quoted_numbers_match_quality_toml():
    """文档引用的门槛值必须和配置一致 —— 两处各写一份，不查就会漂。"""
    bad = ["%s %s：%s 文档写 %s，而 quality.toml 是 %s" % (c, d, k, got, want)
           for c, d, k, got, want in _pairs() if abs(float(got) - float(want)) > 1e-9]
    assert not bad, (
        "文档里的门槛数字和 quality.toml 不一致（改了一处忘了另一处）：\n  "
        + "\n  ".join(bad)
        + "\n（作者读的是文档，闸门读的是配置 —— 漂了就是让作者按错的数字做题）")


def test_the_check_only_accepts_the_unambiguous_form():
    """这条检查刻意只认显式赋值 —— 宽松的写法会前缀撞车假报。

    先写过的宽版本（键名附近任何数字）会把 `min_f2p`（配置 3）匹配到
    `min_f2p_modules = 2` 的文本上。这条测试把「只认显式赋值」钉住，
    免得有人把它放宽成假报机器 —— **一条会假报的检查比没有检查更坏**。
    """
    assert "(?<![A-Za-z0-9_])" in ASSIGN.pattern, "没有要求键名左边是非标识符字符，会前缀撞车"
    assert r"\s*=\s*" in ASSIGN.pattern, "没有要求显式的 ` = `，会把散文里的数字当成赋值"
    # 反例自检：宽松写法会撞车，这里确认我们的形式不会
    sample = "`min_f2p_modules = 2` 的定义是…"
    hits = {m.group(1) for m in ASSIGN.finditer(sample)}
    assert hits == {"min_f2p_modules"}, "形式撞车了，匹配到 %s" % hits
