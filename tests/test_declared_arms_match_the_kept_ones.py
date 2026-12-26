# -*- coding: utf-8 -*-
"""「哪些臂算声明过」只能有一套口径 —— `_keep` 那一套。

`run_arms.py` 的 `_keep(v)` 接受三种期望写法：数值、比较式字符串（`'<solution'`）、
带 `reward` 的对象。`exp` 就是用它过滤出来的，`arms = list(exp)` 也是从它来的。

2026-12-12（#78 第 3 条）：`_all_declared` 又按 `not isinstance(exp[k], str)` 过滤了一次，
把比较式期望排除在「声明过」之外。于是 05 的 `mutant = '<solution'`：
`--arms mutant` 被报成 `unknown-arm`（一条合法声明的臂），而正常跑时它**其实在跑**、
只是不进账 —— 打印的条数和实际跑的不一致。

这两条测试把口径钉在一处。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY_SRC = open(os.path.join(ROOT, "core", "tools", "run_arms.py"), encoding="utf-8").read()

try:
    import tomllib
except ImportError:                                  # py<3.11
    import tomli as tomllib


def test_declared_does_not_refilter_what_keep_accepted():
    """`_all_declared` 不许再按类型筛一遍 —— `exp` 已经是 `_keep` 的结果。"""
    m = re.search(r"_all_declared = sorted\(([^\n]*)\)", BODY_SRC)
    assert m, "找不到 _all_declared 的构造"
    expr = m.group(1)
    assert "isinstance" not in expr, (
        "_all_declared 又在按类型过滤了：%s\n"
        "exp 已经被 _keep 过滤过，再筛一遍就会和它矛盾 —— "
        "比较式期望（05 的 mutant = '<solution'）会被报成 unknown-arm（#78）" % expr)


def test_a_comparison_expectation_is_still_a_legal_declaration():
    """`_keep` 必须继续认比较式字符串，否则那种臂根本不会被跑。"""
    i = BODY_SRC.index("def _keep(v):")
    seg = BODY_SRC[i:i + 600]
    assert "(<=|>=|<|>)" in seg, "_keep 不再认比较式的字符串期望了 —— 那种臂会被整条丢掉"


def test_the_real_case_still_exists_in_the_tree():
    """05 的 `mutant = '<solution'` 是这条口径冲突的真实样本，别悄悄删掉它。

    删了之后上面两条测试仍然会过，但这个缺陷就再也没有活样本能复现了。
    """
    d = tomllib.load(open(os.path.join(ROOT, "adapters", "05-spec-to-repo", "ADAPTER.toml"), "rb"))
    exp = (d.get("existence") or {}).get("expect") or {}
    strs = {k: v for k, v in exp.items() if isinstance(v, str)}
    assert strs, (
        "05 的 expect 里不再有比较式的字符串期望了 —— #78 第 3 条的活样本没了。"
        "如果是刻意改的，把这条测试一起改掉并说明。")
    assert any(v.strip().startswith(("<", ">", "<=", ">=")) for v in strs.values()), \
        "有字符串期望但没有一条是比较式：%r" % strs
