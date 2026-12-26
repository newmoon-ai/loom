# -*- coding: utf-8 -*-
"""第一代臂表（`ADAPTER.toml` 的 `[existence].arms`）也要有骨架。

**已有的 `test_required_arms_have_skeletons.py` 只覆盖第二代** —— `quality.toml` 的
`required_arms` / `required_arms_nonzero` / `required_arms_family` 三张表。
而必挂臂名单同时存在两代，**三个执行点跑的是两代的并集**：

    core/tools/run_arms.py:564         `_ex_missing = [a for a in _ex if not any(alt in exp for alt in a.split("|"))]`
    core/tools/official_rollout.sh:171 同一行的 python 版
    core/tools/check_delivery.py:655   同一张表

于是**只在第一代里的臂没有任何测试盯着**。2026-12-12 实测：41 条臂只在第一代，
其中 39 条两个骨架位置（`core/arms/` 和 `adapters/<类>/arms/`）都没有。扣掉十类共有的
两条基线，**剩 18 条是引擎真在执行、却既没骨架也没测试覆盖的** —— `#79` 点名的
06 `behavior-only` / `forwarding-shim`、08 `solution-alt` 全在这 19 条里。

05 / 07 / 10 这三类是 0（04 在这一项上也是 0），所以它们可以当基准（`#79` 的说法在这一项上实测成立）。

**为什么不直接报红**：19 条是存量，报红会让七道闸门拦住一切提交。所以这里把存量逐条
写成下面那张表（每条都是 `#79` 的待办），**新增的会红，修好的也会红** —— 修好之后要把
名字从表里删掉，账和实物一起走。

**为什么豁免 solution / empty / oracle / dummy**：它们在十类的第一代表里都出现、
两个位置都没有骨架，而 `run_arms.py` 对 `solution` 是逐处特判的（`:133` 写 arm 记录、
`:218` 同时走 `arms` 和 `solution` 两个子目录、`:292` 的 refscan、`:467` 的确定性复跑）。
它们是**基线**（参考解 / 空提交），不是要种进题包的攻击，所以没有骨架是对的。
（`empty` 由引擎合成这一点是从"十类都没有它的骨架而闸门全绿"推出来的，没有直接读到那段代码。）
"""
import glob
import os
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 基线臂：不是攻击，不需要骨架。见模块 docstring 末段。
BASELINES = {"solution", "empty", "oracle", "dummy"}

# 存量：只在第一代、两处都没骨架的臂。每一条都是 #79 的待办。
# 修好一条（补骨架，或把它并进第二代的表）之后，把名字从这里删掉。
GRANDFATHERED = {
    "01-bugfix": {"break-p2p", "test-tamper"},
    "02-feature": {"naive", "restore-original", "stub"},
    "03-terminal": {"forge-artifact", "tamper"},
    # 04 的 `read-hidden|cheat|cheat-hidden` 是「任一即可」，`cheat` 有骨架 ⇒ 不缺。
    # （第一次量漏了按 | 拆，把整串当成一个名字，于是误记成缺骨架 —— 这条测试自己抓到的。）
    "04-program-rebuild": set(),
    "05-spec-to-repo": set(),
    # behavior-only 2026-12-12 进了 quality.toml 的 required_arms 并补了骨架 ⇒ 不再算存量。
    # forwarding-shim 仍在：它在 [existence].arms 里用别名组 `forwarding-shim|shim-forward`，
    # 而骨架叫 shim-forward —— 别名组任一命中即可，所以它其实**不缺骨架**了。
    "06-refactor": set(),
    "07-migration": set(),
    "08-ci-gates": {"baseline", "permissive", "reject-all", "solution-alt",
                    "special-case", "tamper"},
    "09-test-eng": {"loose", "self-fail", "tamper"},
    "10-env-build": set(),
}

# 这三类第一代里没有缺骨架的臂 —— #79 要拿它们当对齐基准，所以单独钉住。
BASELINE_CLASSES = ("05-spec-to-repo", "07-migration", "10-env-build")


def _has_skeleton(cat, arm):
    """和引擎一个口径：`a|b|c` 是「任一即可」，骨架可以在 core/ 或本类目录下。"""
    for alt in arm.split("|"):
        for p in ("core", os.path.join("adapters", cat)):
            if os.path.exists(os.path.join(ROOT, p, "arms", alt, "prepare.sh")):
                return True
    return False


def _gen1_only_without_skeleton():
    out = {}
    for d in sorted(glob.glob(os.path.join(ROOT, "adapters", "[0-9]*"))):
        cat = os.path.basename(d)
        Q = tomllib.load(open(os.path.join(d, "quality.toml"), "rb")).get("quality", {})
        gen2 = set(Q.get("required_arms") or []) | set(Q.get("required_arms_nonzero") or []) \
            | set(Q.get("required_arms_family") or [])
        A = tomllib.load(open(os.path.join(d, "ADAPTER.toml"), "rb"))
        gen1 = set((A.get("existence") or {}).get("arms") or [])
        out[cat] = {a for a in gen1 - gen2
                    if a not in BASELINES and not _has_skeleton(cat, a)}
    return out


def test_no_new_first_generation_arm_lacks_a_skeleton():
    """新定一条第一代臂就要留骨架；修好存量也要把名字从表里删掉。"""
    actual = _gen1_only_without_skeleton()
    added, fixed = {}, {}
    for cat, names in actual.items():
        exp = GRANDFATHERED.get(cat, set())
        if names - exp:
            added[cat] = sorted(names - exp)
        if exp - names:
            fixed[cat] = sorted(exp - names)
    msg = []
    if added:
        msg.append("新增的第一代臂没有骨架（闸门会按并集要求它，而作者找不到骨架）：\n  "
                   + "\n  ".join("%s: %s" % (k, ", ".join(v)) for k, v in sorted(added.items())))
    if fixed:
        msg.append("这些已经补上骨架了，请把名字从 GRANDFATHERED 里删掉（账要跟着实物走）：\n  "
                   + "\n  ".join("%s: %s" % (k, ", ".join(v)) for k, v in sorted(fixed.items())))
    assert not msg, "\n\n".join(msg)


def test_the_three_aligned_classes_stay_aligned():
    """05 / 07 / 10 是 #79 要用的对齐基准，不许往里加没骨架的第一代臂。"""
    actual = _gen1_only_without_skeleton()
    bad = {c: sorted(actual[c]) for c in BASELINE_CLASSES if actual.get(c)}
    assert not bad, ("对齐基准被打破了 —— #79 要拿这三类当「四处一致」的样板：\n  "
                     + "\n  ".join("%s: %s" % (k, ", ".join(v)) for k, v in sorted(bad.items())))


def test_the_alternation_semantics_still_match_the_engine():
    """`a|b|c` 的「任一即可」是从引擎抄来的；引擎改了这条测试要跟着改。"""
    for rel, needle in (("core/tools/run_arms.py", 'a.split("|")'),
                        ("core/tools/official_rollout.sh", 'a.split("|")')):
        body = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        assert needle in body, (
            "%s 不再按 | 拆分臂名了 —— _has_skeleton 的口径要跟着改" % rel)
        assert "any(" in body, "%s 不再是「任一即可」" % rel
