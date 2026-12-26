# -*- coding: utf-8 -*-
"""线根 READY 的「是不是作者自己写的」要问历史，不要问当前 STATE（issue #162）。

背景实测：`campaign/.said` 34 行里 **31 行**是 `-rootready` 这一个误报（91%），
真实协调请求只有 3 条。机制是谓词读**当前** `STATE`：

* 审计方签线根 `READY` 时，`STATE` 含 `audited=READY` ⇒ 正确路由到 harbor；
* harbor 跑完 `STATE` 被整行覆盖成 `HDONE h1 harbor=OK` ⇒ `audited=` 这个词消失；
* 同一个**合法**文件于是被判成作者伪造、挪走，并留下 `READY-selfwritten-*`
  这个指控作者的文件名。

6 条线的 mtime 全部对得上（`READY` 的 mtime == 审计签字时刻，改名时刻落在 harbor
完成之后），而且它**只在成功的线上响**。

这一组按真实调用形状测 —— 造一个 `$P` 夹具、真的 import `loomd.py`、真的调
`step(L)`，然后看盘上发生了什么。不测我自己写的那个 glob 表达式：
测谓词等于把被测物换成我的复述。
"""

import importlib.util
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
LOOMD = os.path.join(REPO, "core", "tools", "loomd.py")


def _mk(root, lid, state, root_ready=True, audited_marker=None):
    """造一条线。`audited_marker` 给 'i2' 就写 review/i2-READY。"""
    L = os.path.join(root, "lines", lid)
    os.makedirs(os.path.join(L, "review"), exist_ok=True)
    os.makedirs(os.path.join(L, "rounds"), exist_ok=True)
    with open(os.path.join(L, "STATE"), "w", encoding="utf-8") as f:
        f.write(state + "\n")
    for n, v in (("ROUND", "1"), ("IROUND", "2")):
        with open(os.path.join(L, n), "w", encoding="utf-8") as f:
            f.write(v + "\n")
    if root_ready:
        with open(os.path.join(L, "READY"), "w", encoding="utf-8") as f:
            f.write("ok\n")
    if audited_marker:
        with open(os.path.join(L, "review", "%s-READY" % audited_marker), "w",
                  encoding="utf-8") as f:
            f.write("ok\n")
    return L


def _load(root):
    """按 loomd 真实的启动要求装它：`P` 是必需的环境变量。"""
    os.environ["P"] = root
    os.environ.setdefault("CODE", os.path.join(REPO, "core"))
    spec = importlib.util.spec_from_file_location("_loomd_%d" % len(sys.modules), LOOMD)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def _said(root):
    p = os.path.join(root, ".said")
    if not os.path.exists(p):
        return []
    return [x.strip() for x in open(p, encoding="utf-8") if x.strip()]


def _selfwritten(L):
    return [x for x in os.listdir(L) if x.startswith("READY-selfwritten-")]


def test_a_delivered_line_keeps_its_ready_and_stays_quiet(tmp_path):
    """审计判过 READY、harbor 已完成的线：不许改名、不许喊。

    这是那 31 条误报的形状 —— STATE 里已经没有 `audited=` 了。
    """
    root = str(tmp_path / "campaign")
    L = _mk(root, "09-4", "HDONE h1 harbor=OK 2026-12-13 19:35:31",
            root_ready=True, audited_marker="i1")
    mod = _load(root)
    mod.step(L)
    assert os.path.exists(os.path.join(L, "READY")), "合法的审计签字文件被挪走了"
    assert not _selfwritten(L), "留下了指控作者伪造的 READY-selfwritten-* 文件"
    assert not [x for x in _said(root) if "rootready" in x], "喊了假的 COORD-NEEDED"


def test_a_line_never_audited_is_still_caught(tmp_path):
    """从未被审计判过 READY 的线：照旧挪开 + 喊。

    这是这段代码本来要防的东西（2026-11-28 那条被静默停住 76 分钟的线），
    修 #162 不能把它一起关掉。
    """
    root = str(tmp_path / "campaign")
    L = _mk(root, "05-9", "IDONE i5 check=PASS pkg=PASS arms=PASS",
            root_ready=True, audited_marker=None)
    mod = _load(root)
    mod.step(L)
    assert not os.path.exists(os.path.join(L, "READY")), "作者自写的 READY 没被挪开"
    assert _selfwritten(L), "应当留下 READY-selfwritten-* 作为痕迹"
    assert [x for x in _said(root) if "rootready" in x], "应当喊一次真的 COORD-NEEDED"


def test_mid_harbor_line_still_routes_to_harbor(tmp_path):
    """STATE 里还有 `audited=READY` 的线：走原来那条路，守卫不该改变它。"""
    root = str(tmp_path / "campaign")
    L = _mk(root, "10-2", "IDONE i3 audited=READY rc=0 2026-12-13 14:41:00",
            root_ready=True, audited_marker="i3")
    mod = _load(root)
    mod.step(L)
    assert os.path.exists(os.path.join(L, "READY"))
    assert not _selfwritten(L)
    assert not [x for x in _said(root) if "rootready" in x]


def test_the_guard_reads_history_not_the_current_state_line(tmp_path):
    """同一条线，只把 STATE 从 audited= 改成 HDONE，行为必须不变。

    这一条是 #162 的核心：判「作者是不是自己写的」要问历史。
    两种 STATE 下结果相同，才说明谓词真的不依赖当前那一行。
    """
    outcomes = []
    for state in ("IDONE i2 audited=READY rc=0 2026-12-13 14:33:00",
                  "HDONE h1 harbor=OK 2026-12-13 18:03:55"):
        root = str(tmp_path / ("c-%d" % len(outcomes)))
        L = _mk(root, "09", state, root_ready=True, audited_marker="i2")
        mod = _load(root)
        mod.step(L)
        outcomes.append((os.path.exists(os.path.join(L, "READY")),
                         bool(_selfwritten(L)),
                         bool([x for x in _said(root) if "rootready" in x])))
    assert outcomes[0] == outcomes[1], (
        "STATE 一变行为就变 —— 谓词还在读当前那一行：%r" % (outcomes,))
    assert outcomes[0] == (True, False, False)
