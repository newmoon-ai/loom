# -*- coding: utf-8 -*-
"""三道防线，都是 2026-12-05 量出 88 个空转轮之后加的。

那天把 163 条线逐条拆开量，发现 **11 条线连续 ≥2 轮「作者侧必修 0 条」却还在被派作者轮**，
合计 88 轮。每一轮作者都正常启动、正常跑完、什么也改不了。按类：04 占 80 轮
（duckdb 19、grafana 15、torrent-file-editor 13、cpulimit 10、cargo 8、etcd 5、xurl 5…），
03/git 6 轮，10/home-assistant 2 轮。

根因有三层，一层一道防线：

1. **闸门的口径错**：`meta.json` 自报值和重算值比「相等」用的是相对容差。
   04/duckdb 写 0.035、重算 0.034965，差 3.500e-5、阈值 3.497e-5，**差 3.5e-8 判 FAIL**。
   作者写全精度会被读成噪声，写四舍五入就必挂 —— 他没有能改的东西。
2. **引擎没有机械闸**：审计方同时守着「阻断是协调方的 ⇒ 写 COORD-NOTE」和
   「强制闸门 FAIL ⇒ 结论只能是 REVISE」两条规则，打架时选了后者。
   提示词管不住这种打架，引擎必须有一道：**0 条必修 ⇒ 不许派作者轮。**
3. **裁定书没有证据**：到了轮数上限写的 COORD-RULING，把「读到 findings，必修 0 条」
   和「读不到 findings」都打印成「（读不到 review/i*-findings.md）」。
   最该影响裁定的那个确定事实被写成了「不知道」—— 24 份裁定全部不可裁。
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "core", "tools"))
from numagree import agree, written_decimals          # noqa: E402

LOOMD_PATH = os.path.join(ROOT, "core", "tools", "loomd.py")
LOOMD = open(os.path.join(ROOT, "core", "tools", "loomd.py"), encoding="utf-8").read()


# ---------- 第一层：闸门口径 ----------

def test_the_two_real_rounded_values_agree():
    """这两组是实测原文，必须判一致。

    0.035 vs 0.034965 —— 旧口径差 3.5e-8 判 FAIL，空转 19 轮。
    0.0261 vs 0.026144 —— 同一个毛病，空转 15 轮。
    """
    assert agree(0.035, 0.034965, 3), "04/duckdb 的那一组还是判不一致"
    assert agree(0.0261, 0.026144, 4), "04/grafana 的那一组还是判不一致"


def test_the_earlier_two_also_agree():
    """11-29 那次放宽容差要解决的两组，新口径下也必须过（不许修回头路）。"""
    assert agree(0.0407, 0.04065, 4)
    assert agree(0.0229, 0.022901, 4)


def test_a_real_mismatch_still_fails():
    """放宽的是口径不是标准：真报错的数字照样挂。"""
    assert not agree(0.03, 0.05, 2), "0.03 vs 0.05 居然判一致 —— 这就没有检查了"
    assert not agree(0.1, 0.2, 1)
    assert not agree(0.035, 0.0361, 3), "第 3 位就不同了，不该判一致"


def test_it_works_without_being_told_the_decimals():
    """位数读不出来时从 repr 还原，而不是退回那个会撞边界的相对容差。"""
    assert agree(0.035, 0.034965), "没给位数就又挂了 —— 兜底路径还是旧口径"
    assert not agree(0.03, 0.05)


def test_decimals_come_from_the_json_text():
    """位数只能从原文读。float 解析之后 `0.035` 和 `0.0350` 分不开。"""
    assert written_decimals("max_single_function_share",
                            '{"max_single_function_share": 0.035, "n": 7}') == 3
    assert written_decimals("x", '{"x": 0.0261}') == 4
    assert written_decimals("x", '{"x": 12}') == 0
    assert written_decimals("x", '{"y": 0.5}') is None, "键不在却报了位数"


def test_the_rule_lives_in_one_place():
    """口径只许有一处定义 —— 它已经被改错过两次，复制一份就会有第三次。"""
    cd = open(os.path.join(ROOT, "core", "tools", "check_delivery.py"), encoding="utf-8").read()
    assert "from numagree import" in cd, "交付闸门没有用那一处口径"
    body = cd[cd.index("for k, v in nums.items():"):]
    seg = body[:body.index("if a.quality")]
    assert "1e-3" not in seg, "交付闸门里又抄了一份相对容差：\n%s" % seg


# ---------- 第二层：引擎的机械闸 ----------

def _code_only(text):
    """剥掉注释再按字样断言 —— 这个文件的说明里就有 REVISE / BLOCKED 字样。"""
    return "\n".join(l.split("  # ")[0] for l in text.split("\n")
                     if not l.strip().startswith("#"))


def test_the_daemon_reads_the_mustfix_count():
    assert "def author_mustfix(" in LOOMD, "引擎没有读「作者必修几条」的函数"
    i = LOOMD.index("def author_mustfix(")
    seg = LOOMD[i:i + 900]
    assert "findings.md" in seg, "没有去读 findings"
    assert "MUST" in seg and "条" in seg, "没有按「MUST-FIX：N 条」那句话取数"
    assert "return None" in seg, "读不出来时没有返回 None —— 不许把「不知道」当成 0"


def test_revise_with_zero_mustfix_becomes_blocked():
    """这是唯一一道能挡住「两条提示词规则打架」的闸。"""
    code = _code_only(LOOMD)
    m = re.search(r'if v == "REVISE" and author_mustfix\(L, "i%d" % n\) == 0:(.{0,400})',
                  code, re.S)
    assert m, "引擎没有「REVISE 但必修 0 条」这一支"
    assert 'v = "BLOCKED"' in m.group(1), "认出来了却没有改判 BLOCKED"


def test_the_guard_runs_before_the_next_input_is_composed():
    """先改判再拼输入，否则会给一个不会被派出去的轮白拼一份输入。"""
    code = _code_only(LOOMD)
    guard = code.index('if v == "REVISE" and author_mustfix(')
    recompose = code.index('if v == "REVISE" and not os.path.exists(')
    assert guard < recompose, "机械闸排在补拼输入之后了"


def test_zero_is_not_confused_with_unknown():
    """`author_mustfix` 返回 None（读不出来）时不许触发改判。"""
    code = _code_only(LOOMD)
    i = code.index('if v == "REVISE" and author_mustfix(')
    assert "== 0" in code[i:i + 120], "用的不是 `== 0`，None 会被当成 0"


# ---------- 第三层：裁定书要带证据 ----------

def test_the_ruling_says_zero_mustfix_instead_of_unreadable():
    i = LOOMD.index("def _cap_hold(")
    seg = LOOMD[i:i + 5000]
    assert "作者侧必修 0 条" in seg, "裁定书不会说出「作者必修 0 条」这个事实"
    assert "再加额度只会继续空转" in seg, "裁定书没有给出「不要加额度」的建议"


def test_the_ruling_distinguishes_missing_files():
    """读不到文件和读到了但 0 条，必须是两句不同的话。"""
    i = LOOMD.index("def _cap_hold(")
    seg = LOOMD[i:i + 5000]
    assert "都不在" in seg, "没有「findings 不在」这一支"
    code = _code_only(seg)
    assert code.count("ev = ") >= 4, "裁定书的证据只有不到四种情况，分不开确定和不确定"


def test_the_ruling_counts_from_the_mustfix_sentence_not_the_headings():
    """裁定书按「必修 N 条」那句话取数，不按 `## M1` 小标题。

    2026-12-14（issue #158）：这条原先断言 `_cap_hold` 的**源码文本**里有
    `MUST[- ]FIX` 这个正则字面量。那是**钉实现形状**，不是钉行为 ——
    条数解析被收进 `_mustfix_count` 之后它就红了，而行为反而变好了
    （现在还认中文「必修」和 `MUST-FIX = **0**`，四种实测写法全覆盖）。
    改成钉行为：真的喂一句话进去，看它读出几条。
    """
    import importlib.util as _il
    import os as _os
    import sys as _sys
    _os.environ.setdefault("P", "/nonexistent-campaign-for-import-only")
    _spec = _il.spec_from_file_location("_loomd_cap", LOOMD_PATH)
    _m = _il.module_from_spec(_spec)
    _sys.modules[_spec.name] = _m
    _spec.loader.exec_module(_m)
    # 只有小标题、没有那句话 ⇒ 读不出条数（None），不是 0
    assert _m._mustfix_count("### M1 第一条\n### M2 第二条\n") is None
    # 有那句话 ⇒ 读出条数，和小标题数无关
    assert _m._mustfix_count("必修 **0** 条\n### M1 这是上一轮的遗留标题\n") == 0
    assert _m._mustfix_count("MUST-FIX：2 条\n") == 2
