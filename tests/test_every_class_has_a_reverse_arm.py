"""每一类都必须要求至少一条反向臂（期望非 0 的那种）。

2026-11-28：盘点已验收的四道题包时发现 02 那道**一条反向臂都没有**，
追下去根子在契约自己 —— 02 的必挂臂表九条全是期望 0。
再盘一遍发现 01/07/09 也一样。

只有攻击臂、没有反向臂的类，等于只防「不该得分的拿到分」，
**完全不防「该得分的被判零」** —— 而后者会静默污染整个 benchmark：
02 契约第一节那条已确认的假阴性（题面写「随你怎么组织」、判据却钉文件布局，
实测 `107 passed` 却 `reward=0`）就这么躺了几轮没人守。

所以用测试钉住：新接一类、或改某类的必挂臂表时，都不许把反向臂漏掉。
"""
import glob
import os
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_every_class_requires_a_reverse_arm():
    missing = []
    for q in sorted(glob.glob(os.path.join(ROOT, "adapters", "*", "quality.toml"))):
        cat = os.path.basename(os.path.dirname(q))
        if cat == "TEMPLATE":
            continue
        Q = tomllib.load(open(q, "rb")).get("quality", {})
        if not (Q.get("required_arms_nonzero") or Q.get("required_arms_family")):
            missing.append(cat)
    assert not missing, (
        "这些类的必挂臂表全是期望 0，没有任何反向臂 —— "
        "它们只防「不该得分的拿到分」，不防「该得分的被判零」：\n  "
        + "\n  ".join(missing))
