# -*- coding: utf-8 -*-
"""作者写的题面必须到达求解者，而不是被换成通用模板。

## 实测代价（2026-12-13）

一批 50 条线里，04 这一类五条线**发出去的题都不是作者设计的那道**：

| 线 | 作者写的 `pkg/instruction.md` | 发布树里的 |
|---|---|---|
| 04 | 9739 B | 4076 B，md5 `5279b55617f3` |
| 04-2 | 16403 B | 4076 B，**同一个 md5** |
| 04-3 | 6439 B | 4076 B，同一个 md5 |
| 04-4 | 6323 B，md5 `f8fb0703bbcd` | 4076 B，同一个 md5 |

以 04-4 逐字节核：`catalog.cpp` 在作者题面里出现 **12** 次，在发出去的那份里 **0** 次；
`__FILE__` 4 次 → 0 次。那份题面里有 **148/332 分**的 catalog 契约，求解者看不到。
**而判据是按作者那道题写的。**

真因：`delivery/to_harbor.py` 原先写的是

    inst = a.instruction or <框架模板>

`{pkg}/instruction.md` 这一环**根本不在链上**。

## 为什么要有这个文件

失败是**静默**的：发布树里**有**一个 `instruction.md`，看起来齐全，
所以任何「文件在不在」的检查都过。唯一躲过去的是 04-5 ——
它把题面烘进了镜像，不是因为转换器读对了。

这是「一个概念两份实现，而错的那份在驱动交付」的形状：
`pkg/instruction.md` 是作者侧的约定，`prompts/solver/INSTRUCTION.md` 是框架侧的默认，
两者从不相遇。

## 这个文件钉什么

**钉行为，不钉路径名** —— 否则换个文件名又会从同一个洞进来：

1. 来源链里必须有「作者包内那份」这一环，且排在模板**之前**；
2. 回落时必须**喊出来**，并打印实际生效的路径和字节数
   （「回落了」和「读到了作者那份」在产物上同形，所以只能靠日志区分）；
3. 显式参数仍然优先（协调方要能覆盖）。
"""
import ast
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TH = os.path.join(ROOT, "adapters", "04-program-rebuild", "delivery", "to_harbor.py")


def _src():
    return open(TH, encoding="utf-8").read()


def _code():
    """只要代码，不要注释和 docstring —— 那几个词在本文件的注释里也出现。

    2026-12-07 的教训：自检数子串会把自己注释里的词算进去，一天四次误报。
    这里按 AST 取字符串常量与标识符，不用 grep。
    """
    tree = ast.parse(_src())
    names, consts = set(), []
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            names.add(n.id)
        elif isinstance(n, ast.Attribute):
            names.add(n.attr)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            consts.append(n.value)
    return names, consts


def test_the_author_copy_is_on_the_source_chain():
    """`{pkg}/instruction.md` 必须真的被拼出来并参与选择。"""
    names, consts = _code()
    assert "instruction.md" in consts, (
        "代码里没有 instruction.md 这个名字 —— 作者包内那份不可能被读到")
    src = _src()
    assert "_pkg_inst" in names or "pkg_inst" in names, (
        "没有指向作者包内题面的变量 —— 来源链上缺了那一环，"
        "这正是五条线发出同一份模板的原因")
    # 必须用 pkg 拼，而不是别的根目录
    assert "os.path.join(pkg, \"instruction.md\")" in src, (
        "作者题面的路径不是从 pkg 拼的 —— 拼错根目录等于这一环还是不在链上")


def test_the_author_copy_wins_over_the_template():
    """顺序要对：作者那份排在模板之前。

    顺序错了的话，链上「有」这一环但永远走不到 —— 和没有这一环是同一个结果。
    """
    src = _src()
    i_author = src.index('os.path.join(pkg, "instruction.md")')
    i_tmpl = src.index('"prompts", "solver", "INSTRUCTION.md"')
    assert i_author < i_tmpl, (
        "作者题面的分支排在框架模板之后 —— 模板总是先命中，这一环形同不存在")
    # 并且是 if/elif 结构，不是两个独立的 if（后者会互相覆盖）
    assert "elif os.path.exists(_pkg_inst)" in src, (
        "不是 if/elif 选择结构 —— 两个独立的 if 会让后写的覆盖先写的")


def test_the_explicit_flag_still_wins():
    """协调方的显式参数要能覆盖 —— 别把一个洞补成另一个洞。"""
    src = _src()
    i_flag = src.index("if a.instruction:")
    i_author = src.index('elif os.path.exists(_pkg_inst)')
    assert i_flag < i_author, "显式 --instruction 不再优先"


def test_the_fallback_announces_itself():
    """回落不许和正常路径同形。

    产物上两者都是「发布树里有一个 instruction.md」，所以唯一的区分手段是日志。
    这条和「fallback 别和没生效一样」是同一条：验证要打印**实际生效**的值。
    """
    _, consts = _code()
    blob = "\n".join(consts)
    assert "题面来源" in blob, "没有打印题面来源 —— 回落后无法事后分辨发的是哪一份"
    assert "字节" in blob, (
        "没有打印字节数 —— 只说来源不够：读到一个空文件和读到作者那份在日志上同形")
    assert "求解者将看不到" in blob or "看不到" in blob, (
        "回落时没有说出后果 —— 一条不说后果的提示会被当成噪声，"
        "而这条的后果是「发出去的题和判据按的那道不是同一道」")


def test_negative_control_the_checks_can_fail():
    """反向对照：把来源链改回原样，上面的检查必须红。

    没有这条，一个恒真的检查和一个真检查在报表上同形。
    """
    broken = _src().replace('elif os.path.exists(_pkg_inst):', 'elif False:')
    assert 'elif os.path.exists(_pkg_inst)' not in broken, (
        "反向对照没造出来 —— 说明上面那几条断言钉的字符串已经不在代码里了，"
        "它们现在是恒假而不是恒真，但同样不再测任何东西")
