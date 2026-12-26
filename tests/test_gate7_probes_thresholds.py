# -*- coding: utf-8 -*-
"""闸门 7 要跑门槛探针，否则凭据证明不了「门槛卡得到」（issue #173，承 #87）。

`selftest_adapter.py` 的结尾判词自己点名了这件事：

    OVERALL PASS（10 个类别：声明的闸门都能跑、**刚好达标的包不会被误拒**）
    注意：这一句**没有**证明「门槛都卡得到」…
         「门槛卡住了」和「门槛根本没被检查」在这个设计下都是绿的（#87）。
         要量那件事，跑 --probe-thresholds。

那个更强的模式存在，而闸门没跑它。`gates-V<N>` 于是证明的是「不误拒」，
不是「卡得到」—— 两件事差很远，凭据的外观一样。

**这一组不是在测门槛本身**（那是探针的活），而是在测**凭据的覆盖范围**：
闸门 7 必须把那个能分辨「卡住了」和「没被检查」的模式跑起来。
"""

import os
import re
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BV = os.path.join(REPO, "tools", "bump_version.sh")
SA = os.path.join(REPO, "tools", "selftest_adapter.py")


def _gate7_seg():
    src = open(BV, encoding="utf-8").read()
    i = src.index('say "闸门 7/7')
    seg = src[i:]
    j = seg.index('say "七道全绿"') if 'say "七道全绿"' in seg else len(seg)
    return seg[:j]


def test_the_plain_selftest_still_runs():
    """普通自检不能被探针顶掉 —— 探针是独立模式，不含它。

    实测：探针输出 53 行、没有 `OVERALL PASS（10 个类别` 那句；普通自检 118 行。
    """
    seg = _gate7_seg()
    bare = [ln for ln in seg.splitlines()
            if ln.strip().endswith("selftest_adapter.py")]
    assert bare, "闸门 7 不再单独跑普通自检 —— 探针是独立模式不含它，顶掉就丢了那一半"


def test_ci_also_probes_the_thresholds():
    """CI 里那份自检也要探门槛。

    `.github/workflows/ci.yml` 和 `tools/bump_version.sh` 是**同一个概念的两份实现**
    —— 上一轮（#172）刚因为只修一份而留下整个洞。
    """
    body = open(os.path.join(REPO, ".github", "workflows", "ci.yml"),
                encoding="utf-8").read()
    if "selftest_adapter.py" not in body:
        return                      # CI 不跑自检就没这个问题
    assert "--probe-thresholds" in body, (
        "CI 跑了 selftest_adapter.py 却没跑 --probe-thresholds —— 同一个洞的第二份实现")


def test_gate7_probes_the_thresholds():
    """闸门 7 必须跑能分辨「门槛卡住了」和「门槛没被检查」的那个模式。"""
    seg = _gate7_seg()
    assert "--probe-thresholds" in seg, (
        "闸门 7 没跑 --probe-thresholds —— gates-V<N> 于是只证明「刚好达标的包不会被"
        "误拒」，不证明「门槛都卡得到」。selftest_adapter.py 自己的判词就说了这件事"
        "（#87）。")


def test_the_mode_exists_and_is_spelled_right():
    """那个旗标真的存在 —— 拼错的旗标会让 argparse 报错，而不是静默不探。"""
    src = open(SA, encoding="utf-8").read()
    assert "probe-thresholds" in src or "probe_thresholds" in src, \
        "selftest_adapter.py 里没有这个模式 —— 闸门引了一个不存在的旗标"


def test_the_probe_can_say_no_bite():
    """探针必须有「没卡住」这一档。

    只会打印「咬得住」的探针和不探一样 —— 一个永远通过的检查，和没有检查外观相同。
    """
    src = open(SA, encoding="utf-8").read()
    assert "NO-BITE" in src, "探针里没有 NO-BITE 这一档 —— 它判不出「门槛没卡住」"


def test_the_probe_does_not_count_unmeasured_as_pass():
    """「量不到」不许算通过 —— 那是我反复踩的坑（无样本 ≠ 给个机会）。"""
    src = open(SA, encoding="utf-8").read()
    assert "量不到" in src, "探针没有「量不到」这一档"
    # 不要钉「第一次出现」—— 那是位置巧合。issue #174 的补丁在更靠前处也打印了
    # 「量不到」，`src.index` 就指向了新的那处，产品更好而这条测试反而红。
    # 性质是「某一处写明了量不到不是通过」。
    hits = [m.start() for m in re.finditer("量不到", src)]
    assert any("不是通过" in src[max(0, i - 400):i + 400] for i in hits), \
        "探针没写明「量不到不是通过」—— 读的人会把它当绿"
