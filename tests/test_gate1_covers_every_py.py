# -*- coding: utf-8 -*-
"""闸门 1「语法」必须覆盖在册的每个 `.py`（issue #171）。

`tools/bump_version.sh` 的闸门 1：

    python3 -m py_compile core/tools/*.py tools/*.py adapters/*/*/*.py 2>/dev/null \\
      || die ...

三个都是**定深** glob。实测覆盖 188 个在册 `.py` 里的 **56** 个，漏 132 个。
其中大部分在 `tests/` 下、由 pytest 收集时会报语法错，**真正没人查过的是 6 个**：

    adapters/04-program-rebuild/grade/templates/cheat/conftest.py
    adapters/04-program-rebuild/grade/templates/cheat/eval_tests_conftest.py
    adapters/04-program-rebuild/grade/templates/cheat/subprocess_shadow.py
    adapters/04-program-rebuild/grade/templates/conftest.py
    adapters/04-program-rebuild/grade/templates/tamper/fix.py
    tools/official/tb_official.py

`tools/*.py` 只覆盖一层，于是 `tools/official/` 整个漏掉 —— 而 `tb_official.py`
今天刚被改过（#156 的 `rmtree(dst)` 守卫）。那五个模板会**随题包发出去**，
`git grep 'import <名>'` 全是 0，没有任何测试 import 它们。

**这一组钉的是覆盖面，不是文件本身是否合法。** 直接测「每个 .py 都能 parse」在
修前修后都是绿的 —— 那样的测试证明不了闸门被修好。所以这里把 glob 从
`bump_version.sh` 里抠出来展开，和 `git ls-files '*.py'` 对账。
"""

import glob as _glob
import os
import re
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BV = os.path.join(REPO, "tools", "bump_version.sh")


def _tracked_py():
    out = subprocess.run(("git", "ls-files", "*.py"), cwd=REPO,
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return sorted(x for x in out.stdout.split() if x)


def _gate1_line():
    """返回 (py_compile 的参数串, 闸门 1 那一段)。

    两种形状都要认：
      * `py_compile <glob…>`        —— 旧写法，参数跟在后面
      * `git ls-files … | xargs -0 python3 -m py_compile`
                                    —— 修好之后的写法，py_compile 在管道**末尾**，
                                       后面什么都没有
    只认第一种的话，修好之后抽取器自己会抛 —— 那是钉写法不是钉行为。
    """
    src = open(BV, encoding="utf-8").read()
    i = src.index('say "闸门 1/7')
    seg = src[i:i + 900]
    seg = seg[:seg.index('say "闸门 2/7')] if 'say "闸门 2/7' in seg else seg
    assert "py_compile" in seg, "闸门 1 里找不到 py_compile —— 形状变了"
    m = re.search(r"py_compile\s+([^\n\\]+)", seg)
    return (m.group(1).strip() if m else ""), seg


def _gate1_covers():
    """把闸门 1 实际会编译的文件集算出来。

    两种形态都认：定深 glob（`tools/*.py`），以及用 `git ls-files` 喂进去的
    命令替换（`$(git ls-files '*.py')`）—— 后者是修好之后的写法。
    """
    args, seg = _gate1_line()
    # `git ls-files '*.py'` 喂进去 ⇒ 覆盖在册的全部。判据取整段，不只取
    # py_compile 后面那串 —— 管道形状里 ls-files 在 py_compile **前面**。
    if "ls-files" in seg and "*.py" in seg:
        return set(_tracked_py())
    got = set()
    for pat in args.split():
        if pat.startswith("2>") or pat.startswith("-"):
            continue
        for f in _glob.glob(os.path.join(REPO, pat)):
            if os.path.isfile(f):
                got.add(os.path.relpath(f, REPO))
    return got


def test_there_are_tracked_py_files():
    """先证明被查的集合非空 —— 否则下面那条在拿空集对空集。"""
    assert len(_tracked_py()) > 50, _tracked_py()[:5]


def test_gate1_covers_every_tracked_py_file():
    """闸门 1 必须覆盖在册的每个 `.py`。

    修之前覆盖 56/188。`tools/*.py` 只有一层，`tools/official/tb_official.py`
    整个漏掉，而它今天刚被改过。
    """
    tracked = set(_tracked_py())
    covered = _gate1_covers()
    missed = sorted(tracked - covered)
    assert not missed, (
        "闸门 1「语法」漏掉 %d 个在册的 .py（共 %d 个），前几个：\n  %s\n"
        "定深 glob 查不到更深的层级。" % (len(missed), len(tracked), "\n  ".join(missed[:8])))


def test_gate1_does_not_swallow_the_error_message():
    """不许 `2>/dev/null` —— py_compile 把语法错写在 stderr 上。

    丢掉 stderr 之后 `die` 只能打一句泛泛的话，而人要的是**哪个文件第几行**。
    py_compile 成功时什么都不打印，所以这个重定向只能藏错误。
    """
    _args, seg = _gate1_line()
    assert "2>/dev/null" not in seg.split("die")[0], (
        "闸门 1 把 py_compile 的 stderr 丢了 —— 语法错的文件名和行号就没了")


def test_gate1_still_dies_on_failure():
    """`|| die` 还在 —— 覆盖面再全，不拦也没用。"""
    _args, seg = _gate1_line()
    assert "die" in seg, "闸门 1 没有 `|| die`，编译失败不会拦住"
