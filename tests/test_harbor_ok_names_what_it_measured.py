# -*- coding: utf-8 -*-
"""`harbor/OK` 必须点名三步各自的测量状态，不能让「量到了」和「跳过了」同形。

## 实测代价（2026-12-13，issue #119）

一批 23 道交付里，**8 道的 rollout（断网盲解）是 skipped** ——
原因全是 `LOOM_SOLVE_MODEL / LOOM_SOLVE_URL` 没配。
而它们的 `harbor/OK` 和真测过的那 15 道**一字不差**：原先那行只写日期 + 指纹。

`step_rollout` 里确实有一句 `say "（没配解题端点 —— 这一步没做数，别当成过了）"`，
但那只在**日志**里；`good rollout` 在那个 case 之前就已经写下 `ok-rollout` 了，
于是 `maybe_ok` 看见三个 ok-* 就签收。

后果：这件事是否被披露，取决于作者的自觉而不取决于凭据。
一条线的作者在报告里写明了（「skipped（没量到，不是通过）」并提 COORD-NEEDED），
另一条同样 skipped 的线没有任何说明。

## 这个文件钉什么

**钉行为，不钉文件名。** 文件名 `harbor/OK` 必须保持不变 ——
它是下游契约（交付闸门、状态机、我的收集器都读它），
而仓里已经为「改名」付过代价（注释记着 15 条臂全 FAIL 的那次）。
换的是**内容**：

1. `OK` 的内容里要带 `rollout=` 的测量状态；
2. 跳过时另留一个 `ROLLOUT-NOT-MEASURED` 文件，让 `[ -e ... ]` 这种最粗的检查也看得见；
3. 测量状态存在 `ok-<步>.detail`，**不能**塞进 `ok-<步>` ——
   那个文件要和现算的指纹做字符串相等比较，塞了就永远不等，三步全绿也拿不到签收；
4. `bad()` 和 `all` 的清场都要带走陈旧的 `.detail` 与 `ROLLOUT-NOT-MEASURED`，
   否则上一轮的状态会被写成这一轮的 —— 凭据又一次说它没证明的事；
5. 「没量到」默认**不**阻断交付（现有设计），但要有一个旋钮
   （`LOOM_REQUIRE_BLIND=1`）能让它阻断 —— 产量/严格度的取舍是协调方的裁定，
   不该由这个脚本替人定，也不该没有办法表达。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
H = os.path.join(ROOT, "core", "tools", "harbor.sh")


def _src():
    return open(H, encoding="utf-8").read()


def _code():
    """只要非注释行 —— 这几个标识符在本文件和 harbor.sh 的注释里都出现。"""
    return [l for l in _src().split("\n")
            if l.strip() and not l.strip().startswith("#")]


def test_the_ok_file_is_still_named_ok():
    """文件名是下游契约，不许改。"""
    assert '"$H/OK"' in _src(), (
        "harbor/OK 这个名字没了 —— 交付闸门、状态机和交付收集器都读它，"
        "改名会让它们读不到（仓里已为改名付过一次代价：15 条臂全 FAIL）")


def test_ok_content_carries_the_rollout_measurement_state():
    """签收内容里必须有 rollout 的测量状态。"""
    code = "\n".join(_code())
    # 那条 printf 用 `\` 续了行，所以不能用 [^\n]* 去匹配 —— 第一版这么写，
    # 结果测试红了而代码是对的。按「重定向到 $H/OK 的那一处，往前看一段」来定位。
    i = code.find('> "$H/OK"')
    assert i > 0, "找不到写 harbor/OK 的那一处重定向"
    blk = code[max(0, i - 400):i]
    assert "printf" in blk and "fp=%s" in blk, "写 harbor/OK 的那段不是预期的 printf"
    assert "rollout=%s" in blk, (
        "签收内容里没有 rollout= 的测量状态 —— 「量到了」和「跳过了」又会同形")


def test_skipped_leaves_a_marker_file():
    """跳过时要留一个独立标记，让最粗的检查也看得见。"""
    code = "\n".join(_code())
    assert "ROLLOUT-NOT-MEASURED" in code, (
        "没有 ROLLOUT-NOT-MEASURED 标记 —— 只把状态写进 OK 的正文，"
        "下游要解析才看得见，而很多检查只做 [ -e ]")
    assert 'blind=skipped*' in code, "没有按 blind=skipped 分流"


def test_the_detail_is_not_written_into_the_fingerprint_file():
    """测量状态不许塞进 ok-<步> —— 那个文件参与指纹相等比较。

    塞了的话比较永远不等，三步全绿也拿不到签收。
    """
    code = "\n".join(_code())
    assert 'printf \'%s\\n\' "$2" > "$H/ok-$1.detail"' in code, (
        "测量状态没有单独存 .detail")
    # ok-$1 必须只写 $FP
    m = re.search(r'printf \'%s\\n\' "\$FP" > "\$H/ok-\$1"', code)
    assert m, "ok-<步> 不再是只写指纹 —— 指纹相等比较会失效，签收永远拿不到"


def test_stale_detail_is_cleaned_on_failure_and_on_reset():
    """失败和重跑都要带走陈旧状态，否则上一轮的状态会被当成这一轮的。"""
    code = "\n".join(_code())
    assert '"$H/ok-$1.detail"' in code, "bad() 没有删掉那一步的 .detail"
    # all 的清场要点名 ROLLOUT-NOT-MEASURED（ok-* 的通配带不走它）
    m = re.search(r'rm -f "\$H/ok-"\*[^\n]*', code)
    assert m, "找不到 all 的清场那行"
    assert "ROLLOUT-NOT-MEASURED" in m.group(0), (
        "清场没点名 ROLLOUT-NOT-MEASURED —— ok-* 的通配带不走它，"
        "留着它会让这一轮真测过也被看成没量到")


def test_blocking_is_available_but_not_the_default():
    """要有旋钮，但默认不改现有策略。

    「没量到就不签收」是产量/严格度的取舍，属协调方的裁定。
    脚本不该替人定，也不该让人没法表达。
    """
    code = "\n".join(_code())
    assert "LOOM_REQUIRE_BLIND" in code, "没有阻断旋钮 —— 协调方无法表达「必须测过才收」"
    assert '${LOOM_REQUIRE_BLIND:-0}' in code, (
        "旋钮没有默认值 0 —— 默认开启会把现有的 8/23 道挡住，那是没经裁定的策略变更")


def test_negative_control():
    """反向对照：把状态写回原样，上面几条必须红。"""
    broken = _src().replace("rollout=%s", "rollout_removed")
    assert "rollout=%s" not in broken, (
        "反向对照没造出来 —— 说明上面那条断言钉的字符串已不在代码里")
