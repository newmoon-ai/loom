# -*- coding: utf-8 -*-
"""两条新原料判据要用**实测到的真实形状**验，不是用我编的形状验。

2026-12-13 一批 50 条线跑下来，07 类五条**四条判废**，死因全是同一条结构性事实，
而每条烧了 9.5–14 分钟、约 3.7 美元去证明一件开线前一条命令就能量到的事。
08 类则相反：SUPERDOC 原来的 `command -v` 判法方向是**假阴性**，会误杀能用的仓。

所以这里的夹具值全部取自那批线的实测数字（见每条测试的注释），
而不是我顺手编的 —— 夹具形状要从真实产物取，这个仓为此付过账。

三态纪律在这里尤其要紧：
  * 能决定性拒的就拒（那正是省下 4 条线的地方）；
  * **证不出来的一律 UNKNOWN，不许报 PASS** —— 真正的判据是集合差
    「离线有源码的发行版 − 锚点 lock 图」> 0，而探针给的是两个**计数**，
    计数证明不了集合差。拿计数报 PASS 就是把相关性当规则发出去。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import route_material as rm  # noqa: E402


# ------------------------------------------------------------------ target-set-nonempty

def test_zero_declared_runtime_deps_is_a_decisive_reject():
    """rake 实测：gemspec **0 条** add_runtime_dependency ⇒ 目标集合必然为空。

    作者原话："runtime_deps=[] — confirmed: rake declares ZERO runtime dependencies.
    **This is the decisive structural fact.**" 这条线为此跑了约 12 分钟。
    """
    v, why = rm.c_offline_target_set({"declared": 0, "cache": {"ruby_src": 40}}, {})
    assert v == "REJECT", "声明 0 条运行期依赖还放行 —— 这就是那 4 条线白跑的原因：%s" % why
    assert "0 条" in why


def test_no_cached_source_is_a_decisive_reject():
    """离线缓存里 0 个带源码的发行版 ⇒ 没有可迁移过去的东西。"""
    v, why = rm.c_offline_target_set({"declared": 26, "cache": {"go_src": 0, "go_modonly": 18}}, {})
    assert v == "REJECT", why
    assert "源码" in why


def test_counts_alone_never_claim_pass():
    """zap 实测：缓存里 8 个带源码的、声明 26 条 —— 看着像有目标，**实际是空集**。

    作者原话："**All 8 are already in the lock graph.** Cache − lock = ∅"。
    所以计数非零时只能报 UNKNOWN：计数证不出集合差。
    """
    v, why = rm.c_offline_target_set({"declared": 26, "cache": {"go_src": 8, "go_modonly": 18}}, {})
    assert v == "UNKNOWN", ("计数非零就报了 %s —— 但 zap 实测正是「8 个全在 lock 图里、"
                            "差集为空」。拿计数报通过就是把相关性当规则。" % v)
    assert "集合差" in why
    assert "18" in why, "没把「只有清单没有源码」的条目数说出来"


def test_missing_fields_are_unknown_not_zero():
    """探针没采到就 UNKNOWN —— 缺键当 0 会把「这台没缓存可查」读成「缓存里没有目标」。"""
    v, why = rm.c_offline_target_set({}, {})
    assert v == "UNKNOWN" and "别把缺键当成 0" in why


# ------------------------------------------------------------------ checker-available

def test_checker_in_offline_cache_counts_as_available():
    """rake 实测：rubocop **不在 PATH**，但在镜像自带的 gem 缓存里，85 条真违规。

    按 `command -v` 判会把这个仓判废 —— 方向是假阴性。
    """
    mat = {"checkers": {"path": [], "cached": ["rubocop"]}, "tools": ["ruby"]}
    v, why = rm.c_checker_available(mat, {})
    assert v == "OK", "离线缓存里装得上也算有 —— 不然会误杀 rake 这种仓：%s" % why
    assert "离线缓存" in why


def test_repo_scripts_plus_werror_compiler_counts_as_available():
    """Catch2 实测：clang-tidy / cppcheck / clang-format **全没有**，但 g++ -Werror
    加仓库自带的 checkLicense.py 等脚本就是真值引擎，该线最终 PROPOSE。"""
    mat = {"checkers": {"path": [], "cached": [], "repo_scripts": [3]}, "tools": ["g++", "cmake"]}
    v, why = rm.c_checker_available(mat, {})
    assert v == "OK", why
    assert "检查脚本" in why or "-Werror" in why


def test_four_dead_ends_is_a_reject():
    """四条路都没有才拒。httpx 实测：检查器全无，而且真实违规也是 0。"""
    mat = {"checkers": {"path": [], "cached": [], "repo_scripts": []}, "tools": ["python3", "pip"]}
    v, why = rm.c_checker_available(mat, {})
    assert v == "REJECT" and "四条路" in why


def test_checker_check_does_not_claim_the_debt_count():
    """这条只判「有没有真值引擎」，不替「违规数够不够」表态。

    httpx 实测两样都为 0：检查器没有、真实违规也是 0（F401 的 25 个命中全是
    `from __future__ import annotations` 这种假阳性）。两件事混成一条就会误判。
    """
    mat = {"checkers": {"path": ["ruff"], "cached": []}, "tools": ["python3"]}
    v, why = rm.c_checker_available(mat, {})
    assert v == "OK"
    assert "实测" in why, "没说明违规数仍未判 —— 读者会以为这条把债务也查了"


def test_missing_checker_field_is_unknown():
    v, why = rm.c_checker_available({"tools": []}, {})
    assert v == "UNKNOWN" and "command -v" in why


# ------------------------------------------------------------------ 注册与声明

def test_both_checks_are_registered_and_declared():
    """判据注册了、而且真的被某一类声明引用 —— 否则它只是死代码。

    这个仓刚踩过「无人驱动的函数」：复核对没人调的代码是盲的。
    """
    assert "offline_target_set" in rm.CHECKS
    assert "checker_available" in rm.CHECKS
    import glob
    try:
        import tomllib
    except ImportError:
        import tomli as tomllib
    used = set()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for p in glob.glob(os.path.join(root, "adapters", "*", "ADAPTER.toml")):
        t = tomllib.load(open(p, "rb"))
        for r in ((t.get("material") or {}).get("requires") or []):
            used.add(r.get("check"))
    for name in ("offline_target_set", "checker_available"):
        assert name in used, "%s 注册了但没有任何一类声明用它 —— 死代码" % name
