# -*- coding: utf-8 -*-
"""臂骨架要被语法检查，而且不许静默成功。

2026-12-12 实测：第 1 道「语法」扫的 shell glob 是

    core/tools/*.sh  core/delivery/templates/tests/*.sh  selftest/*.sh  adapters/*/*/*.sh

而臂骨架在 `adapters/<类>/arms/<臂>/prepare.sh`（**四层**），`core/arms/<臂>/prepare.sh` 同理 ——
两处都不在那个 glob 里。于是仓里 **117 个臂脚本一个都没被 `bash -n` 过**，
而七道里也没有任何东西**执行**它们（臂闸门归 `NEEDS_DOCKER`、默认跳过；自检写进假包的是
它自己合成的 `prepare.sh`）。那次实测的结果是**语法坏 0 个**，所以这是缺守卫、不是活缺陷。

第二条比第一条要紧：**骨架末尾必须是非零 exit**。它们是刻意不可用的模板
（头部说明 + TODO 步骤 + `exit 2`），作者填完才该成功。一个静默成功的空壳骨架
会让那条臂「通过」而什么都没做 —— 那正是「fallback 别和『没生效』一样」的形状，
而臂的作用恰恰是证明判分不能被不劳而获的提交骗过。
"""
import glob
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _skeletons():
    out = []
    for pat in ("adapters/*/arms/*/*.sh", "core/arms/*/*.sh"):
        out += sorted(glob.glob(os.path.join(ROOT, pat)))
    return out


def test_there_are_skeletons_to_check():
    s = _skeletons()
    assert len(s) >= 50, "只找到 %d 个臂脚本 —— 路径或布局变了，这组测试在空转" % len(s)


def test_gate_one_covers_the_arm_skeletons():
    """两处语法检查都要盖到臂骨架，否则它们又回到「谁也没碰过」。

    **钉行为不钉写法**：原先这里查的是 glob 字面量在不在文件里
    （`if pat not in body`）。换成 `git ls-files -z '*.sh'` 之后覆盖面从
    166/179 变成 179/179 —— 行为更好，而这条测试反而会红。那是钉实现形状
    （issue #172）。所以两种写法都认：
      * 旧的：显式列出 `adapters/*/arms/*/*.sh` 和 `core/arms/*/*.sh`；
      * 新的：`git ls-files -z '*.sh'` 全覆盖，臂骨架自然在内。
    """
    missing = []
    for rel in ("tools/bump_version.sh", ".github/workflows/ci.yml"):
        body = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        if re.search(r"ls-files[^\n]*'\*\.sh'", body):
            continue                      # 全覆盖，臂骨架不可能漏
        for pat in ("adapters/*/arms/*/*.sh", "core/arms/*/*.sh"):
            if pat not in body:
                missing.append("%s 少 %s" % (rel, pat))
    assert not missing, ("第 1 道的语法 glob 不再覆盖臂骨架：\n  " + "\n  ".join(missing)
                         + "\n（adapters/*/*/*.sh 只有三层，盖不到 arms/<臂>/prepare.sh）")


def test_every_skeleton_parses():
    bad = []
    for f in _skeletons():
        r = subprocess.run(["bash", "-n", f], capture_output=True, text=True)
        if r.returncode != 0:
            bad.append("%s\n    %s" % (os.path.relpath(f, ROOT),
                                        (r.stderr or "").strip().splitlines()[:1]))
    assert not bad, "这些臂脚本语法坏了（作者按文案去找、拿到坏的，白花一轮）：\n  " + "\n  ".join(bad)


def test_no_skeleton_can_succeed_while_still_a_template():
    """未填的骨架必须以非零退出 —— 静默成功 = 那条臂「通过」而什么都没做。"""
    bad = []
    for f in _skeletons():
        tail = open(f, encoding="utf-8", errors="replace").read().rstrip().splitlines()[-3:]
        if not any(re.match(r"^exit [1-9]", l.strip()) for l in tail):
            bad.append("%s -> %r" % (os.path.relpath(f, ROOT), tail[-1:] or [""]))
    assert not bad, (
        "这些骨架末尾没有非零 exit —— 空壳跑过去会让那条臂看起来通过：\n  "
        + "\n  ".join(bad)
        + "\n（骨架是刻意不可用的模板：头部说明 + TODO 步骤 + exit 2，作者填完才该成功）")
