"""必挂臂接进哪张表，必须和契约里写的期望值同侧。

2026-11-28：01/jinzhu__copier 连两轮卡在「必挂臂 debug-print 在表里**且期望 0**」上，
而 01 契约里那条写的是：

    | `debug-print` | **1.0** | 五（反向臂，抓假阴性） |
      参考解 + 一句 fmt.Println(dbg) ⇒ 修前 0.0（这就是假阴性的实测证据）

**我把一条反向臂接进了「要求期望 0」的那张表** —— 于是作者被要求去满足一个自相矛盾的条件：
契约说它必须 1.0，闸门说它必须 0。两轮白跑。

所以用测试钉住：扫每类 JUDGING.md 的臂表，凡是期望写成 1.0 / 非零小数 / 相对断言的，
都不许出现在 `required_arms`（那张表的语义是「期望 0」）。
"""
import glob
import os
import re
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_reverse_arms_are_not_in_the_expect_zero_list():
    bad = []
    for j in sorted(glob.glob(os.path.join(ROOT, "adapters", "*", "JUDGING.md"))):
        cat = os.path.basename(os.path.dirname(j))
        qp = os.path.join(ROOT, "adapters", cat, "quality.toml")
        if not os.path.exists(qp):
            continue
        zero = set(tomllib.load(open(qp, "rb")).get("quality", {}).get("required_arms") or [])
        for line in open(j, encoding="utf-8"):
            if not line.startswith("|"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) < 2:
                continue
            names = re.findall(r"`([a-z][a-z0-9_-]*)`", cells[0])
            want = cells[1].replace("*", "").strip()
            if not names or not want:
                continue
            if re.match(r"^(1\.0|<|>|0\.[0-9]*[1-9])", want):
                for n in names:
                    if n in zero:
                        bad.append("%s/%s（契约期望 %s，却在 required_arms 里）" % (cat, n, want))
    assert not bad, (
        "这些臂的契约期望不是 0，却被接进了「要求期望 0」的那张表 —— "
        "作者会被要求满足自相矛盾的条件：\n  " + "\n  ".join(bad))
