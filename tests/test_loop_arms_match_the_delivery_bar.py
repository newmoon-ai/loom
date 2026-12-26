"""环里的臂门必须和交付闸门同一把尺 —— 否则线会收敛到交付会拒的包上。

2026-11-30 查出来的，04 整类 0 实物的根因：

  实现期闸门  i33-arms.json   4 条臂    PASS   （i28–i33 **连续六轮**都 PASS）
  交付期闸门  全量重跑        16 条臂   FAIL   `read-hidden = 0.903`

04 自带的 `arms/arms.sh` 里写死 `ARMS=${*:-oracle dummy wrapper cheat}`，而
`ADAPTER.toml` 调它时**不传臂名** —— 于是环里永远只跑那四条退役名字的臂
（包里的 EXPECTED.json 用的是 `solution`/`empty`/`read-hidden` 这套新名字），
判决里的 `want` 也是同一个写死的四条字典，完全不看 EXPECTED.json。

后果不是「漏了几条臂」，是**作者六轮都收到「臂门过了」，而这道题偷看隐藏测试能拿 90 分**。
环里的反馈弱于交付的标准，线必然收敛到交付会拒的包上 —— 跑多久都出不来实物。

这里钉四件：名单来自 EXPECTED.json、期望值来自 EXPECTED.json、
跑漏声明的臂算 FAIL（别让「少跑几条」变成通过的捷径）、退回口径必须标明。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AD = os.path.join(ROOT, "adapters")
SH = open(os.path.join(AD, "04-program-rebuild", "arms", "arms.sh"), encoding="utf-8").read()


def test_the_arm_list_is_not_hardcoded_any_more():
    assert "ARMS=${*:-oracle dummy wrapper cheat}" not in SH, \
        "臂名单又写死成退役的四条了 —— 环里的臂门会比交付弱"
    i = SH.find("ARMS=$(")
    assert i > 0, "默认臂名单不是从文件取的"
    assert "EXPECTED.json" in SH[i:i + 600], "默认臂名单不是从 EXPECTED.json 取的"


def test_the_expectations_come_from_expected_json():
    i = SH.find("res[\"expect_source\"]")
    assert i > 0, "判决里没有记「期望值从哪来」"
    blk = SH[max(0, i - 400):i + 200]
    assert "json.load(open(expj))" in blk, "期望值不是从 EXPECTED.json 读的：%s" % blk[-160:]


def test_missing_declared_arms_fail():
    """少跑几条不能变成通过的捷径。"""
    assert "_missing" in SH and "arms_missing" in SH, "没有「跑漏了声明的臂」这一判"
    m = re.search(r'res\["verdict"\] = (.+)', SH)
    assert m, "找不到判决行"
    assert "_missing" in m.group(1), "判决没把「跑漏」算进去：%s" % m.group(1)


def test_the_fallback_says_it_is_a_fallback():
    """老包读不到 EXPECTED.json 时退回四条 —— 但必须标明，不能静默地弱下来。"""
    assert '"fallback-4"' in SH, "退回口径没有标记"
    assert "这比交付的标准弱" in SH, "退回时没有告诉人这比交付弱"


def test_no_other_class_hardcodes_its_arm_list():
    """其余九类走共用的 run_arms.py（它本来就读 EXPECTED.json）。

    哪一类将来也自带 runner，必须同样以 EXPECTED.json 为准 —— 这里拦住复发。
    """
    bad = []
    for c in sorted(os.listdir(AD)):
        if not re.match(r"^\d\d-", c):
            continue
        for dp, _, fns in os.walk(os.path.join(AD, c, "arms")):
            for fn in fns:
                if not fn.endswith(".sh"):
                    continue
                q = os.path.join(dp, fn)
                t = open(q, encoding="utf-8", errors="replace").read()
                # 自带 runner 的标志：它自己算 verdict
                if 'verdict' not in t:
                    continue
                if "EXPECTED.json" not in t:
                    bad.append(os.path.relpath(q, AD))
    assert not bad, ("这些自带 runner 自己算 verdict 却不读 EXPECTED.json —— "
                     "环里的臂门会比交付弱：\n  " + "\n  ".join(bad))
