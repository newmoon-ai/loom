# -*- coding: utf-8 -*-
"""数组展开要用可移植写法 —— `"${arr[@]}"` 在 bash 4.2 的空数组上会炸。

2026-12-13 把仓搬到 一台 CentOS 7 机器（**bash 4.2.46**）跑单测时发现的。
`tests/test_cross_batch_delivery.py` 6 条红，错误是

    core/tools/deliver.sh: line 62: DELIVERY_ROOTS[@]: unbound variable

同一份代码在 平时过闸门那台（**bash 5.2.21**）全绿。原因：`"${arr[@]}"` 在**空数组 + `set -u`** 下，
bash 4.2 判成未绑定变量，4.4+ 不判。而 `DELIVERY_ROOTS=()`（`delivery_artifact.sh`）
初始化出来的正是空数组。

**后果比崩掉更坏**：那条测试期望 `rc=2`，实得 **0** —— 交付闸门内部打了三次
`unbound variable`，却**返回成功**。一个报错却说自己通过的闸门，是这个仓一直在清的那一族。

**可移植写法**是 `${arr[@]+"${arr[@]}"}`：数组空或未设时展开成**零个词**，非空时按元素正确分词。
全树当时有 10 处裸写法、0 处用了可移植写法。

`core/delivery/templates/tests/test.sh` 和 `selftest/minipack/tests/test.sh` 这两处尤其要紧 ——
它们是**随题包发出去**的模板，会在任意任务容器里跑，那里的 bash 可能比 4.2 更老。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 裸写法：`"${X[@]}"` 前面没有 `+`（有 `+` 的是 `${X[@]+"${X[@]}"}` 这种可移植形式）
BARE = re.compile(r'(?<!\+)"\$\{([A-Za-z_][A-Za-z0-9_]*)\[@\]\}"')


def _shell_files():
    out = []
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for f in files:
            if f.endswith(".sh"):
                out.append(os.path.join(base, f))
    return sorted(out)


def test_there_are_shell_files_to_check():
    assert len(_shell_files()) >= 20, "找到的 .sh 太少，这条测试在空转"


def test_no_bare_array_expansion():
    """`"${arr[@]}"` 一律要写成 `${arr[@]+"${arr[@]}"}`。

    bash 4.2（CentOS 7）在空数组上把前者判成未绑定变量；而我们的脚本都带 `set -u`。
    """
    bad = []
    for p in _shell_files():
        body = open(p, encoding="utf-8", errors="replace").read()
        if "set -u" not in body and "set -eu" not in body:
            continue                      # 没开 -u 的脚本不受这条影响
        for i, line in enumerate(body.split("\n"), 1):
            for m in BARE.finditer(line):
                bad.append("%s:%d  %s" % (os.path.relpath(p, ROOT), i, m.group(0)))
    assert not bad, (
        "这些数组展开在 bash 4.2 的空数组上会报 unbound variable：\n  "
        + "\n  ".join(bad)
        + "\n写成 ${X[@]+\"${X[@]}\"} —— 空数组展开成零个词，非空时按元素分词。\n"
          "（2026-12-13 实测：deliver.sh 因此在 bash 4.2 的机器上打三次 unbound variable 却返回 0）")


def test_the_shipped_templates_are_covered():
    """随题包发出去的那两个模板必须在检查范围内 —— 它们跑在别人的容器里。"""
    names = {os.path.relpath(p, ROOT) for p in _shell_files()}
    for want in ("core/delivery/templates/tests/test.sh", "selftest/minipack/tests/test.sh"):
        assert want in names, "%s 不在扫描范围内了 —— 它是随包发出去的模板" % want
