"""`network_mode` 留在我们的包格式里，官方交付树里被剥掉 —— 两半都钉住。

2026-11-30 我自己来回翻了一次，代价是 04 两轮白跑：

`loom-20261129-21` 里我把 `network_mode` 从 04 的 `to_harbor.py` 删了，依据是
`tools/official/tb_official.py` 的那段 docstring —— 官方语料 66 道里 0 道声明它，
声明了会让 Harbor 启用需要 `nft_fib_inet` 的 egress sidecar。那个事实没错，结论错了。

两边各管一段，并不冲突：
  * **我们的包格式**：`core/tools/check_delivery.py` 要求声明
    `[verifier.environment].network_mode = "no-network"`（两条检查：「已声明」「判分阶段断网」），
    它记录这道题的**意图**；
  * **官方交付树**：`tb_official.py` 的 `convert()` 生成官方 task.toml 时自己就剥掉这个键
    （实测转换后读出来是 `None`），官方那边看不到它，sidecar 的风险根本不存在。

删掉的后果：primes i32 / i33 两轮 `harbor` 闸门 FAIL(2)，而作者侧 **0 必修** ——
审计方连发两条 COORD-NEEDED 说「这不是作者的问题」。它判得对，是我改错了。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_our_delivery_check_still_requires_it():
    """前提：引擎闸门要求声明。这条前提变了，下面两条就都要重新想。"""
    t = open(os.path.join(ROOT, "core", "tools", "check_delivery.py"), encoding="utf-8").read()
    assert '"判分阶段断网"' in t, "引擎不再要求判分阶段断网了 —— 这条测试的前提变了，回去重读"
    m = re.search(r'for k in \(([^)]*)\):', t)
    assert m and "network_mode" in m.group(1), \
        "引擎不再要求声明 network_mode 了 —— 前提变了"


def test_the_package_template_declares_it():
    t = open(os.path.join(ROOT, "adapters", "04-program-rebuild", "delivery", "to_harbor.py"),
             encoding="utf-8").read()
    n = len(re.findall(r'^network_mode = "no-network"', t, re.M))
    assert n >= 2, ("包格式里没有声明 network_mode（%d 处）—— `harbor` 闸门会 FAIL(2) "
                    "而作者侧 0 必修，等于让线白跑" % n)


def test_the_official_conversion_strips_it():
    """官方那一侧必须是剥掉的 —— 这是「我们声明它」能成立的前提。"""
    t = open(os.path.join(ROOT, "tools", "official", "tb_official.py"), encoding="utf-8").read()
    # 锚到**真正的 TOML 模板**，不是 docstring 里讲这件事的散文 ——
    # 第一次我写 t.find("[environment]")，命中的是 docstring 里的
    # "…[environment] network_mode. Writing the keys makes Harbor…"，于是测试误红。
    i = t.find("\n[environment]\nbuild_timeout_sec")
    assert i > 0, "找不到官方 task.toml 模板里的 [environment] 段"
    blk = t[i:i + 400]
    assert "network_mode" not in blk, \
        "官方 task.toml 模板里出现了 network_mode —— 官方语料 0 道声明它，sidecar 需要 nft_fib_inet"
    # 另一半：`[verifier]` 段也不许有
    j = t.find("\n[verifier]\ntimeout_sec")
    assert j > 0, "找不到官方模板里的 [verifier] 段"
    assert "network_mode" not in t[j:j + 200], "官方模板的 [verifier] 段里出现了 network_mode"


def test_the_reason_is_written_down_next_to_the_code():
    """不写下来我就会再删一次 —— 这一条拦的是我自己。"""
    t = open(os.path.join(ROOT, "adapters", "04-program-rebuild", "delivery", "to_harbor.py"),
             encoding="utf-8").read()
    assert "convert()" in t and "check_delivery.py" in t, \
        "没有在代码旁边写明「我们要、官方剥」这两半，下一次还会删"
