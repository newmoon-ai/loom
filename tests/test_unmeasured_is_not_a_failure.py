# -*- coding: utf-8 -*-
"""臂一条都没量到的时候，判决必须是**不可判定**，不是 FAIL。

2026-12-05 查出来的代价，这是今天最贵的一条：

43 条线审计判了 READY、harbor 三步（官方布局 / 重建镜像重跑全部臂 / 真解一遍）全过、
题包指纹一个字节都没动。其中 **33 条**在交付闸门挂过，挂的全是同一件事。原文：

    src-outside 没量到（image_missing），重试一次
      src-outside 重测 reward=None     还是 MISMATCH
    determinism 3 次: [None] DRIFT
    一次有效的复跑都没有 —— 这不是通过，是没量到
    verdict=FAIL(没量到:solution,没量到:src-outside,…26 条全是 没量到:image_missing)
    OFFICIAL FAIL  臂判 FAIL

闸门在同一份输出里先写「这不是通过，是没量到」，再把 verdict 写成 FAIL。
交付门读到 FAIL ⇒ 退回作者、抹掉 READY ⇒ 作者面对 26 条 image_missing 无事可做 ⇒ 空转。
这是常设规则 29 的正面违反，而且是自己打自己。

口径：**只要有一条是「量到了但不符期望」，FAIL 成立**（那是实打实的证据）；
全部都是没量到 ⇒ UNDECIDABLE，由协调方补测量后重跑，不许动线的状态。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN = open(os.path.join(ROOT, "core", "tools", "run_arms.py"), encoding="utf-8").read()
OFF = open(os.path.join(ROOT, "core", "tools", "official_rollout.sh"), encoding="utf-8").read()
DEL = open(os.path.join(ROOT, "core", "tools", "deliver.sh"), encoding="utf-8").read()
# 这两份是 2026-12-11 补的：此前本文件只看 run_arms.py / official_rollout.sh / deliver.sh，
# 而链路上丢掉第三态的恰好是没被看的那两处（run_arms.py 的打印行走 RUN，已覆盖）。
GATES = open(os.path.join(ROOT, "core", "tools", "run_gates.sh"), encoding="utf-8").read()
BATCH = open(os.path.join(ROOT, "tools", "batch_check.py"), encoding="utf-8").read()


def code_only(text):
    return "\n".join(l.split("  # ")[0] for l in text.split("\n")
                     if not l.strip().startswith("#"))


def test_the_verdict_has_three_states():
    code = code_only(RUN)
    assert '"UNDECIDABLE"' in code, "臂的判决还是两态"
    assert re.search(r'_verdict\s*=\s*"PASS"', code), "没有 PASS 这一支"
    assert re.search(r'_verdict\s*=\s*"FAIL"', code), "没有 FAIL 这一支"


def test_one_real_mismatch_still_fails():
    """放宽的是「没量到」，不是标准：有一条真的不符期望，就还是 FAIL。"""
    code = code_only(RUN)
    i = code.index("_real = ")
    seg = code[i:i + 300]
    assert "elif _real:" in seg or "if _real:" in seg, "没有「有真失败就 FAIL」这一支"
    j = code.index("_verdict = \"FAIL\"")
    assert "_real" in code[max(0, j - 200):j], "FAIL 不是由 _real 决定的"


def test_the_not_measured_prefixes_match_what_is_written():
    """判断前缀必须和写进 bad 的字样对得上，否则这条分支永远不触发。

    写入侧用的是 `("没量到:" if ... else "") + arm`，以及
    determinism / no-arm-ran 那几个固定串。
    """
    code = code_only(RUN)
    i = code.index("_NOTMEAS")
    seg = code[i:i + 300]
    for w in ("没量到:", "determinism-not-measured", "determinism-invalid:", "no-arm-ran"):
        assert w in seg, "_NOTMEAS 里漏了 %s" % w
    # 写入侧确实会产生这些字样
    assert '"没量到:" if' in code, "写入侧的前缀变了"
    assert 'bad.append("no-arm-ran")' in code
    assert '"determinism-not-measured"' in code or "determinism-not-measured" in code


def test_zero_is_not_confused_with_unknown_in_the_official_gate():
    code = code_only(OFF)
    i = code.index('"$ARMS_VERDICT" = "UNDECIDABLE"')
    # 只看这个 if…fi 块内部。窗口开大会读到下一行那条 `|| fail`——那一行是对的
    # （真不符期望时就该 fail），第一版的断言为此误报了一次。
    seg = code[i:code.index("\nfi", i)]
    assert "不可判定" in seg, "官方闸门没把它说成不可判定"
    assert "COORD-NEEDED" in seg, "没有说谁能补这件事"
    assert "fail " not in seg, "不可判定这一支里还是调了 fail()"
    assert "exit 0" in seg, "没有退出，会往下掉进 fail"
    # 必须排在那条 `|| fail` 之前，否则永远到不了
    assert i < code.index('"$ARMS_VERDICT" = "PASS"'), "UNDECIDABLE 这一支排在 fail 之后了"


def test_the_delivery_gate_does_not_reopen_on_undecidable():
    code = code_only(DEL)
    i = code.index("check=UNDECIDABLE")
    seg = code[i:i + 600]
    assert "exit 3" in seg, "不可判定没有走 exit 3（和「没有 check= 行」同一条路）"
    assert "COORD-NEEDED" in seg
    assert "不退回作者" in seg, "没有写明不退回作者"
    # PASS 这一支还在前面，兜底的 *) 还在后面。
    #
    # 2026-12-14：`code.index("    *)")` 原先从**文件开头**找 —— 于是文件里任何
    # 更靠前的 case 只要带个 `*)` 分支，这条就红，而它关心的那个顺序一点没变。
    # 实测：deliver.sh 前面新加了一段 HARBOR_NOTE 的 case，定位器指到 2103，
    # 而 check=UNDECIDABLE 在 3414 ⇒ `assert 3414 < 2103`。
    # 定位器要从 i 往后找，否则它钉的是**文件布局**而不是分支顺序。
    assert code.index("check=PASS*") < i < code.index("    *)", i), "分支顺序不对"


def test_the_printed_verdict_line_carries_the_third_state():
    """判决行必须由 `_verdict` 决定。

    这是本文件注释里那条事故的直接落点：`_verdict` 算对了、`arms.json` 也记对了，
    而**打印行**此前是两态写死的，于是同一份输出先写「这不是通过，是没量到」、
    再写 `verdict=FAIL(…)`。适配器的 `pass_re` 读的是后面这行。
    """
    code = code_only(RUN)
    i = code.index('print("verdict=%s%s"')
    seg = code[max(0, i - 400):i + 200]
    assert "_verdict" in seg, "判决行不是由 _verdict 决定的（又成两态写死了）"
    assert '"PASS" if not bad else "FAIL(' not in code, "判决行还是两态写死的"


def test_the_implement_gate_can_emit_undecidable():
    """`deliver.sh` 的 `check=UNDECIDABLE` 分支必须**到得了**。

    本文件已经有一条测试在守 `deliver.sh` 那条分支（exit 3 / 不退回作者 / 分支顺序），
    但在这条加进来之前，**没有任何生产方会发出 `check=UNDECIDABLE`** ——
    run_gates.sh 的 json 兜底把它过滤成空串。一条被测试守着却到不了的分支，
    比没有分支更坏：测试是绿的，而路是死的。
    """
    code = code_only(GATES)
    assert '"UNDECIDABLE"' in code, "json 兜底不认第三态"
    assert "R=UNDECIDABLE" in code, "没有把 R 置成不可判定"
    assert "OVERALL=UNDECIDABLE" in code, "不可判定没有传到 OVERALL（check= 那一行）"
    # 不许进 fix 循环：那是让作者改东西，而没量到他改不了
    i = code.index('[ "$R" = UNDECIDABLE ] && break')
    j = code.index('[ -z "${FIX:-}" ] && break')
    assert i < j, "不可判定的 break 排在 fix 循环之后了"
    # 真 FAIL 优先：一条实打实的不符期望比「没量到」硬
    k = code.index("OVERALL=UNDECIDABLE")
    assert '[ "$OVERALL" = PASS ]' in code[max(0, k - 200):k + 60], \
        "不可判定会盖掉已经成立的 FAIL"


def test_the_batch_summary_keeps_the_three_states():
    """一批里「没量到」和「真不符期望」的处置完全不同，汇总表不许把它们写成一样。"""
    code = code_only(BATCH)
    assert "UNDECIDABLE" in code, "批量汇总把第三态压成二值了"


def test_arms_json_records_which_is_which():
    """判决之外还要把两类分开记下来，否则下一次又要从文本里猜。"""
    code = code_only(RUN)
    assert '"unmeasured": _unmeasured' in code, "arms.json 没记哪些是没量到"
    assert '"mismatched": _real' in code, "arms.json 没记哪些是真不符期望"
