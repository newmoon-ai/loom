"""按类的「载体」规则必须在，而且只在该拒的时候拒。

为什么用测试钉住：`prescreen.py` 的历史是一次**按错误前提批量 REJECT**
（拿上游套件规模当入场券，对 05 报了 72 个误判、白烧 3 条线 8 小时）。
修正之后它只报「环境有没有被量过」。

2026-11-28 又出现了反方向的事故：一批新超集带的是 259 字节的空壳证据包，
prescreen 无从下手，于是**一天烧掉 4 条线、每条约 5 小时**，结论全是「原料结构性不适合」：

  04/apache__artemis       5117 个 .java、0 个原生源 —— 04 的判据要跑编出来的原生程序，载体不存在
  07/{upgit,aiac,torrent-file-editor}   vendor == lock 图，迁移目标不存在

所以加了按类的载体规则。它和被废掉的那条规则的区别必须保持清楚，这个测试就是钉这条界线：

  * **规模**（上游套件多大）→ 永远不许拒；
  * **载体**（这一类要的东西在不在）→ 必须拒，而且要在开线之前。

并且 04 的那条**只对 04 致命**：同一批 JVM 原料上 06/08/10 都成立，不许顺手连坐。
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("prescreen", os.path.join(ROOT, "tools", "prescreen.py"))
ps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ps)

JVM = {"repo": "apache__artemis", "ext": {"java": 5117, "js": 48}, "native_sources": 0,
       "native_toolchain": [], "jvm_only": True, "fully_vendored": False, "locks": ["pom.xml"]}
# 实测的两个「不许误杀」的样本：
# primes 的 C 只占 4%，但它现在有一条活着的 04 线（oracle 1.0、216 用例通过）；
# cpulimit 只有 13 个 .c —— 纯 C 小程序恰恰是 04 最理想的材料。
PRIMES = {"repo": "plummerssoftwarellc__primes", "ext": {"js": 2067, "ts": 862, "c": 133},
          "native_sources": 133, "fully_vendored": False, "locks": []}
TINY_C = {"repo": "opsengine__cpulimit", "ext": {"c": 13}, "native_sources": 13,
          "fully_vendored": False, "locks": []}
PHP = {"repo": "laravel__framework", "ext": {"php": 18834, "js": 579, "ts": 352},
       "native_sources": 0, "native_toolchain": ["gcc", "g++"], "fully_vendored": False}
RUST_VENDORED = {"repo": "pluveto__upgit", "ext": {"rs": 90}, "native_sources": 90,
                 "native_toolchain": ["gcc"], "jvm_only": False, "fully_vendored": True,
                 "locks": ["Cargo.lock"], "vendor": {"cargo-vendor": 171}}
NATIVE_FINE = {"repo": "apache__iggy", "ext": {"rs": 2243}, "native_sources": 2243,
               "native_toolchain": ["gcc"], "jvm_only": False, "fully_vendored": False,
               "locks": ["Cargo.lock"]}


def test_04_rejects_material_with_no_native_sources():
    v = ps.structural(JVM, "04-program-rebuild")
    assert v and v[0] == "REJECT", v
    assert "原生" in v[1]


def test_jvm_material_is_not_rejected_for_other_classes():
    """只对 04 致命。顺手连坐会把 06/08/10 的可用原料也扔掉。"""
    for cat in ("06-refactor", "08-ci-gates", "10-env-build", "01-bugfix"):
        assert ps.structural(JVM, cat) is None, cat


def test_04_accepts_native_material():
    assert ps.structural(NATIVE_FINE, "04-program-rebuild") is None


def test_04_rejects_php_too():
    """2026-11-28 用户裁定：04 只做 C/C++/Rust/Go。PHP 和 Java 同一个死因 ——
    实测 laravel__framework 有 gcc/g++ **但 0 个原生源**，所以判断只能看源码，不能看工具链。"""
    v = ps.structural(PHP, "04-program-rebuild")
    assert v and v[0] == "REJECT", v


def test_04_does_not_reject_a_working_multilanguage_material():
    """primes 的 C 只占 4%，但它那条 04 线正在产出。按占比硬拒就会误杀它 ——
    这正是本仓历史上那次「按错误前提批量 REJECT」的同族错误。"""
    v = ps.structural(PRIMES, "04-program-rebuild")
    assert v is None or v[0] == "WARN", v


def test_04_does_not_reject_a_small_pure_c_repo():
    """13 个 .c 的纯 C 小程序是 04 最理想的材料，绝不能被绝对数量门槛挡掉。"""
    assert ps.structural(TINY_C, "04-program-rebuild") is None


def test_selection_rule_is_the_stricter_one():
    """选料口径（只挑主语言属四语言的）比闸门严 —— 两个口径不许混。"""
    assert ps.prefer_for_04(TINY_C) is True
    assert ps.prefer_for_04(NATIVE_FINE) is True
    assert ps.prefer_for_04(PRIMES) is False      # 主语言是 JS，能用但不优先
    assert ps.prefer_for_04(JVM) is False
    assert ps.prefer_for_04(PHP) is False


def test_07_only_warns_about_a_fully_vendored_graph():
    """完全 vendored 是强烈怀疑，不是证明（镜像里可能另装了库）—— 所以是 WARN，不是 REJECT。"""
    v = ps.structural(RUST_VENDORED, "07-migration")
    assert v and v[0] == "WARN", v
    assert "第一步" in v[1]


def test_unmeasured_material_says_nothing():
    """没量过 ≠ 不合格。空壳证据包那次的教训是反过来的：没量过时**不许**当成 OK，
    但这个函数的职责只是「有事实时按载体规则说话」，没事实就闭嘴。"""
    assert ps.structural(None, "04-program-rebuild") is None
    assert ps.structural({"probe_empty": True, "native_sources": 0, "ext": {}},
                         "04-program-rebuild") is None


def test_the_probe_that_feeds_these_rules_exists():
    assert os.path.exists(os.path.join(ROOT, "tools", "probe_material.sh"))
