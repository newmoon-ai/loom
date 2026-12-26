# -*- coding: utf-8 -*-
"""料源路由的每一条检查，在事实缺失时都不许返回 OK。

`tools/route_material.py` 的全部意义是把一批镜像分成「对这一类明确是废的 / 可以试 / 全部量到并满足」，
而它存在的理由是**别把「看不见」当成「没有」或「通过」**。这个仓已经为那个错误付过多次代价
（issue #20「量不到 ≠ 通过」；2026-12-12 我给十类自检加的那个探测器，第一次跑就把
04 的「原生闸门喂不了假包」报成了「门槛没卡住」）。

2026-12-12 发现这个工具**一条测试都没有** —— 写了、能跑（argparse 接口完整），
但没有任何东西盯着它的三态纪律。这几条补上那一层。

最要紧的是 `test_no_check_passes_on_missing_facts`：它不点名具体某条检查，而是**遍历所有
`c_*` 检查**，喂一个空的事实字典，断言没有一条返回 `OK`。将来有人加一条「默认通过」的检查，
这里会红 —— 而不是让一批没探过的镜像看起来可用。
"""
import importlib.util
import inspect
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load():
    p = os.path.join(ROOT, "tools", "route_material.py")
    spec = importlib.util.spec_from_file_location("route_material", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


RM = _load()
CHECKS = {n: f for n, f in vars(RM).items()
          if n.startswith("c_") and inspect.isfunction(f)}


def test_there_are_checks_to_test():
    assert CHECKS, "route_material.py 里一条 c_* 检查都找不到 —— 这组测试在空转"


def test_no_check_passes_on_missing_facts():
    """**通用不变量**：事实一个都没有的时候，没有一条检查可以说 OK。

    「没探过」必须走 UNKNOWN，而 UNKNOWN 在聚合里只能到 TRY，到不了 OK。
    一条默认通过的检查会让一批根本没探过的镜像看起来可用 —— 那是这个工具要防的事本身。
    """
    bad = []
    for name, fn in sorted(CHECKS.items()):
        try:
            v, _msg = fn({}, {})
        except Exception as e:                      # 抛异常也不算通过，但要报出来
            bad.append("%s 抛了 %s: %s" % (name, type(e).__name__, e))
            continue
        if v == "OK":
            bad.append("%s 在事实全缺的情况下返回了 OK" % name)
    assert not bad, "这些检查把「没探过」当成了通过：\n  " + "\n  ".join(bad)


def test_empty_locks_is_unknown_not_reject():
    """`locks` 为空只能判 UNKNOWN —— 那是**我们探针的缺口**，不是镜像的属性。

    2026-12-11 上游评估实测：`probe_material.sh` 不认 Cargo.toml / package.json /
    pyproject.toml / Gemfile / composer.json / *.csproj / build.gradle.kts 这几种清单。
    所以「locks 为空」读不出「这个镜像真的没有依赖 freeze」。
    补齐那几种识别之后这一条才能升成 REJECT —— 在那之前升了就是误拒。
    """
    v, msg = RM.c_locks_nonempty({"locks": []}, {})
    assert v == "UNKNOWN", "locks 为空被判成了 %s —— 那会按仪器缺口误拒镜像" % v
    assert "探针" in msg, "没说清这是我们探针的缺口，下一个人会把它当成镜像的问题"
    v2, _ = RM.c_locks_nonempty({"locks": ["Cargo.lock"]}, {})
    assert v2 == "OK", "有锁文件却没判 OK"


def test_a_measured_violation_is_a_reject():
    """量到了并且不满足 ⇒ REJECT。三态里这一头也要真的能出来，否则工具只会放水。"""
    v, _ = RM.c_not_fully_vendored({"fully_vendored": True, "locks": ["go.sum"]}, {})
    assert v == "REJECT", "依赖图完全 vendored 却没判 REJECT（07 的迁移目标集按构造为空）"
    v2, _ = RM.c_offline_build_cache({"vendor": {}, "locks": []}, {})
    assert v2 == "REJECT", "既没 vendor 又没锁文件却没判 REJECT —— 离线构建缓存不存在，判不出分"


def test_the_unmeasured_marker_is_always_unknown():
    """显式标成 `unmeasured` 的要求，不管喂什么事实都只能是 UNKNOWN。"""
    for mat in ({}, {"locks": ["go.sum"]}, {"fully_vendored": False, "vendor": {"x": 1}}):
        v, _ = RM.c_unmeasured(mat, {})
        assert v == "UNKNOWN", "unmeasured 的要求被判成了 %s" % v


def test_try_is_documented_as_not_ok():
    """三态的含义必须写在文件里 —— `TRY` 被读成 OK 是这个工具最容易出的误用。"""
    src = open(os.path.join(ROOT, "tools", "route_material.py"), encoding="utf-8").read()
    assert "TRY 不是 OK" in src or "TRY** 不是" in src, \
        "文件里不再写明「TRY 不是 OK」了 —— 那一行是防误读的唯一提示"
    # 钉语义不钉排版：原文是 `UNKNOWN` 带反引号的，按整句字面匹配会被排版变动打到。
    assert "不是 OK 的近义词" in src, "「UNKNOWN 不是 OK 的近义词」那句提示没了"
