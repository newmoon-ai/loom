"""每条必挂臂都要有骨架 —— 否则闸门的 FAIL 文案指向不存在的路径。

2026-11-28：必挂臂接成机械闸门之后，101 条里**只有 8 条**骨架真的存在，
而闸门文案写着「骨架见 core/arms/<臂名>/prepare.sh」。
作者会按文案去找、找不到、再从零构造 —— 白花一轮，而且文案还在暗示「有现成的」。

这条测试就是防它退回去：新定一条必挂臂，就得同时留下骨架。
"""
import glob
import os
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_every_required_arm_has_a_skeleton():
    missing = []
    for q in sorted(glob.glob(os.path.join(ROOT, "adapters", "*", "quality.toml"))):
        cat = os.path.basename(os.path.dirname(q))
        Q = tomllib.load(open(q, "rb")).get("quality", {})
        need = ((Q.get("required_arms") or [])
                + (Q.get("required_arms_nonzero") or [])
                + (Q.get("required_arms_family") or []))
        for arm in need:
            if not any(os.path.exists(os.path.join(ROOT, p, "arms", arm, "prepare.sh"))
                       for p in ("core", os.path.join("adapters", cat))):
                missing.append("%s/%s" % (cat, arm))
    assert not missing, (
        "这些必挂臂没有骨架，闸门文案会指向不存在的路径：\n  " + "\n  ".join(missing))


def test_reverse_arms_are_not_in_the_zero_list():
    """反向臂（期望非 0）不许出现在 required_arms 里。

    2026-11-28：第一版把 alt-repair / solution-blind / sig-stub 这些也塞进了 required_arms，
    而那张表的检查硬要求「期望 == 0」—— 等于**要求假阴性守门臂自己得 0 分**，正好反了。
    """
    REV = {"solution-alt", "solution-blind", "alt-repair", "no-offline-build",
           "legal-alt", "err-wrap-legal", "env-hostile", "sig-stub"}
    bad = []
    for q in sorted(glob.glob(os.path.join(ROOT, "adapters", "*", "quality.toml"))):
        Q = tomllib.load(open(q, "rb")).get("quality", {})
        for arm in (Q.get("required_arms") or []):
            if arm in REV:
                bad.append("%s/%s" % (os.path.basename(os.path.dirname(q)), arm))
    assert not bad, ("反向臂被放进了要求「期望 0」的那张表，意思正好反了："
                     "它们证明的是「没有假阴性」\n  " + "\n  ".join(bad))
