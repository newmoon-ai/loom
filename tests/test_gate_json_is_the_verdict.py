"""闸门声明了 `json =` 时，那份 json 才是判决；stdout 只是日志。

2026-11-29 的实际损失（04/p-h-c__phc-winner-argon2 的 i4）：臂闸门把四条臂全跑完，
`gates/i4-arms/arms.json` 里写着 oracle 1.0 / dummy 0.0 / wrapper 0.0 / cheat 0.0、
`"verdict": "PASS"`、`active_tests: 341`；然后进程在打印总结行**之前**被打断，
`i4-arms.txt` 只剩一行 `== arm cheat 11:20:54`。其余三门（harbor/leak/pkg）全绿。
因为 `run_gates.sh` 只拿 stdout grep `pass_re`，这一道实际满绿的题包被记成 FAIL，
收割守护写下 `.harvest-tried` 就放弃了 —— 于是 04 这一类当天看起来是「12 条线零交付」。
同一形状的事故此前已经让 10/vstgui 丢过一次交付（那次是 deliver.sh 读错了行）。

这里钉四件事，其中两件是**不许放过**的方向：
  * stdout 没匹配上、json 说 PASS → 认 PASS（测量完整，只是日志截断）；
  * stdout 匹配上了、json 说 FAIL → 认 FAIL（结构化结果优先，宁可挡住）；
  * 陈旧的 json（上一轮留下的）一律不认 —— 比没有判决更坏；
  * 两种覆盖都要在闸门原文里留下一行，审计方看得见判决是从哪来的。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = open(os.path.join(ROOT, "core", "tools", "run_gates.sh"), encoding="utf-8").read()


def _block():
    i = BODY.find('if [ -n "${JSON:-}" ] && [ -s "$JSON" ] && [ "$(stat')
    assert i > 0, "run_gates.sh 里找不到「json 才是判决」这一段"
    return BODY[i:i + 1800]


def test_the_json_can_rescue_a_truncated_stdout():
    b = _block()
    m = re.search(r'if \[ "\$_jv" = PASS \].*?\n(.*?)\n\s*elif', b, re.S)
    assert m, "没有「json 说 PASS 就判 PASS」这一支"
    assert "R=PASS" in m.group(1), "这一支没有真的把结果改成 PASS"
    assert "$JSON" in m.group(1), "覆盖时没在原文里写明判决来自哪份 json"


def test_the_json_can_also_block_a_misleading_pass():
    b = _block()
    m = re.search(r'elif \[ "\$_jv" = FAIL \].*?\n(.*?)\n\s*fi', b, re.S)
    assert m, "没有「json 说 FAIL 就判 FAIL」这一支 —— 只会救不会挡，是单向的放水"
    assert "R=FAIL" in m.group(1), "这一支没有真的把结果改成 FAIL"


def test_a_stale_json_is_refused():
    """陈旧的 json 必须被拒：它会让上一轮的 PASS 救下这一轮的 FAIL。"""
    b = _block()
    assert "stat -c %Y" in b, "没有看 json 的修改时间"
    assert "-ge" in b and "_t0" in b, "没有和本次闸门的开始时间比 —— 陈旧的 json 会被当成本轮的"
    assert re.search(r"_t0=\$\(date \+%s\)", BODY), "没有记录闸门开始时间"


def test_the_start_time_is_taken_before_the_command_runs():
    """`_t0` 必须在 `eval "$CMD"` **之前**取，否则陈旧判断永远成立。"""
    i_t0 = BODY.find("_t0=$(date +%s)")
    i_cmd = BODY.find('eval "$CMD" 2>&1; } > "$OUT"')
    assert i_t0 > 0 and i_cmd > 0
    assert i_t0 < i_cmd, "_t0 取在命令之后了 —— 陈旧的 json 会通过时间检查"


def test_only_pass_or_fail_are_accepted_from_the_json():
    """json 里的 verdict 只认引擎真有的那几个态，别的（空、None、`FAIL(xxx)`）一律当没有。

    2026-12-11：白名单从 PASS/FAIL 扩成三元组。这条测试原来只断言那个二元字面量，
    而它 docstring 说的理由是**拒垃圾值** —— `UNDECIDABLE` 不是垃圾值，它是
    `run_arms.py` 一直在算、`official_rollout.sh` 和 `deliver.sh` 一直在认的第三态，
    只是此前被这一层过滤掉了（于是 `deliver.sh` 的 `check=UNDECIDABLE*` 分支永远到不了）。
    现在断言的是意图：三个合法态都在，且**垃圾值仍然被拒**。
    """
    b = _block()
    for v in ("PASS", "FAIL", "UNDECIDABLE"):
        assert '"%s"' % v in b, "json 的 verdict 白名单里漏了 %s" % v
    # 仍然是白名单，不是「有值就认」—— 这是这条测试真正守的东西
    assert "else \"\"" in b, "不是白名单了：垃圾值会被当成判决"
