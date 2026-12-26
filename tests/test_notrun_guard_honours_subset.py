"""not-run 守卫要和「这次打算跑什么」对账，不是和 EXPECTED.json 的全量对账。

2026-11-28（02/nakabonne__pbgopy 的审计报的，量得很准）：
交付前闸门当时有意只跑子集（存在性臂 + 期望非零的臂，那一类 6 条），
而 `run_arms.py` 按 **全量 21 条**算 `_declared`，于是另外 15 条被记 `not_run`
⇒ `verdict=FAIL(not-run:…)`。同一个包全量跑是 PASS、`not_run=[]`。
**所以那不是包的问题**：是「有意跑子集」和「守卫按全量对账」互相矛盾 ——
任何声明臂数多于子集的包都会在交付门被卡死。

两处都改了：
  * 守卫按**请求的那一组**对账（给了 `--arms` 时），并额外挡住「--arms 里有 EXPECTED 不认识的臂」；
  * 交付门第 4 步默认**跑全套** —— 冻结前的最后一道防线上省时间是错的权衡。

守卫本身必须留着：它防的是 02/alexellis__derek i9 那种
「对象形态的期望值被过滤成空集 ⇒ 零条臂跑 ⇒ 空集 vacuously PASS」。

这里只能做静态检查：`run_arms.py` 要起容器判分，单测环境没有 docker。
所以钉的是「这条口径没被改回去」—— 那正是现实中会发生的回归形态。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RA = os.path.join(ROOT, "core", "tools", "run_arms.py")
OFF = os.path.join(ROOT, "core", "tools", "official_rollout.sh")


def _body(p):
    return open(p, encoding="utf-8").read()


def test_guard_uses_the_requested_set_when_arms_given():
    b = _body(RA)
    m = re.search(r"^\s*_declared = (.+)$", b, re.M)
    assert m, "run_arms.py 里找不到 _declared 的赋值"
    expr = m.group(1)
    assert "a.arms" in expr and "set(arms)" in expr, (
        "_declared 没有按请求的那一组算：%s\n"
        "（按全量对账会让任何声明臂数多于子集的包被 not-run 卡死）" % expr)
    assert "_all_declared" in b, "全量那一份也要留着，用于打印和 arms.json"


def test_guard_still_catches_the_empty_set():
    """空集 vacuous PASS 是这条守卫的本职，不许在修子集口径时一起弄丢。"""
    b = _body(RA)
    assert "no-arm-ran" in b
    assert "一条臂都没跑起来" in b


def test_guard_rejects_unknown_requested_arms():
    assert "unknown-arm:" in _body(RA), "--arms 里写了 EXPECTED.json 不认识的臂，也要挡"


def test_delivery_gate_runs_all_arms_by_default():
    b = _body(OFF)
    assert "${ARMS:+--arms" in b, "交付门应当在没给 --arms 时**不传** --arms（即跑全套）"
    assert "全量 $NARMS 条" in b, "交付门要把「这次跑了全量多少条」打出来"
