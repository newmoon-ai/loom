# -*- coding: utf-8 -*-
"""闸门 1 的 `.sh` 那一半也要覆盖在册的全部（issue #172）。

`gates-V77`（issue #171）修了 `.py` 那一半，`.sh` 这一半留着同一个毛病：六个定深
glob。实测**在册 179 个 `.sh`，覆盖 166，漏 13**，漏的里面有三个会发出去：

    core/delivery/templates/run.sh                                ← 进每一个交付包
    adapters/04-program-rebuild/grade/templates/run.sh            ← 随题包发出去
    adapters/04-program-rebuild/grade/templates/tamper/compile.sh

和 `test_gate1_covers_every_py.py` 一样，这一组钉**覆盖面**不钉脚本是否合法 ——
直接测「每个 .sh 都能 `bash -n`」在修前修后都绿，证明不了闸门被修好。
"""

import glob as _glob
import os
import re
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BV = os.path.join(REPO, "tools", "bump_version.sh")


def _tracked_sh():
    out = subprocess.run(("git", "ls-files", "*.sh"), cwd=REPO,
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return sorted(x for x in out.stdout.split() if x)


def _gate1_seg():
    src = open(BV, encoding="utf-8").read()
    i = src.index('say "闸门 1/7')
    seg = src[i:]
    return seg[:seg.index('say "闸门 2/7')]


def _sh_covered():
    """闸门 1 实际会 `bash -n` 的 `.sh` 集合。

    两种形态都认：`for f in <glob…>` 的旧写法，和 `git ls-files -z '*.sh'` 的新写法。
    """
    seg = _gate1_seg()
    assert "bash -n" in seg, "闸门 1 里找不到 `bash -n` —— shell 语法检查没了"
    if re.search(r"ls-files[^\n]*'\*\.sh'", seg):
        return set(_tracked_sh())
    m = re.search(r"for f in ([^\n;]+); do", seg)
    assert m, "认不出 .sh 那一半的形状"
    got = set()
    for pat in m.group(1).split():
        for f in _glob.glob(os.path.join(REPO, pat)):
            if os.path.isfile(f):
                got.add(os.path.relpath(f, REPO))
    return got


def test_there_are_tracked_sh_files():
    """先证明被查的集合非空 —— 否则是拿空集对空集。"""
    assert len(_tracked_sh()) > 50, _tracked_sh()[:5]


def test_gate1_covers_every_tracked_sh_file():
    """在册的每个 `.sh` 都要被 `bash -n` 过一遍。"""
    tracked = set(_tracked_sh())
    missed = sorted(tracked - _sh_covered())
    assert not missed, (
        "闸门 1 的 shell 语法检查漏掉 %d 个在册 .sh（共 %d 个）：\n  %s"
        % (len(missed), len(tracked), "\n  ".join(missed[:8])))


def test_the_shipped_templates_are_covered():
    """点名那三个会发出去的 —— 它们进交付包，语法错会跟着发出去。"""
    covered = _sh_covered()
    for rel in ("core/delivery/templates/run.sh",
                "adapters/04-program-rebuild/grade/templates/run.sh"):
        if rel in set(_tracked_sh()):
            assert rel in covered, "%s 会进交付包而没被语法检查覆盖" % rel


def test_bash_n_is_fed_one_file_at_a_time():
    """`bash -n f1 f2` 把 f2 当位置参数，只检查 f1 —— 批量喂等于只查第一个。"""
    seg = _gate1_seg()
    m = re.search(r"xargs[^\n]*bash -n", seg)
    if not m:
        return          # 旧的 for 循环写法本来就是一个一个喂的
    assert "-n1" in m.group(0), (
        "`xargs … bash -n` 没有 `-n1`：bash 只会检查每批的第一个文件，其余当成参数")


def test_it_still_dies_on_failure():
    seg = _gate1_seg()
    assert "die" in seg, "shell 语法检查没有 `|| die`，失败不会拦住"
