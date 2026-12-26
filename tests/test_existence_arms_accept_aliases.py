"""存在性臂的名字允许别名组 —— 臂改名不该砸掉交付。

2026-11-30 查出来的：04 这一类 0 实物，不是因为题包差，而是因为一个**退役的名字**。
「偷看隐藏测试」这条臂在 04 的 12 份 EXPECTED.json 里有三个名字：
老包 `cheat`、中间一批 `cheat-hidden`、现在的臂目录 `read-hidden`。
`ADAPTER.toml` 的 `[existence] arms` 死认 `cheat`，于是用新名字的包
（primes i30、librime-lua i9 —— 官方审查和四个实现闸门全过）全被挡在交付门外。

把名字再改一遍治不住：下次改名还会塌。改成别名组 `a|b|c`，任一命中即可 ——
证明义务一条不少（必须有一条臂证明偷看得零分），但不绑死在某一次命名上。
"""
import os
import re
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = open(os.path.join(ROOT, "core", "tools", "official_rollout.sh"), encoding="utf-8").read()
AD = os.path.join(ROOT, "adapters")


def _classes():
    return sorted(d for d in os.listdir(AD)
                  if re.match(r"^\d\d-", d) and os.path.isdir(os.path.join(AD, d)))


def _check(declared, present):
    """照闸门里那一行的语义，返回缺的条目。"""
    return [a for a in declared if not any(alt in present for alt in a.split("|"))]


def test_the_gate_splits_on_the_pipe():
    i = GATE.find("miss = [a for a in ex")
    assert i > 0, "闸门还在用死名字比对，没有别名组"
    blk = GATE[i:i + 200]
    assert 'a.split("|")' in blk, "没有按 | 拆别名：%s" % blk[:90]
    assert "any(" in blk, "不是「任一命中即可」"


def test_alias_group_is_satisfied_by_any_member():
    d = ["solution", "read-hidden|cheat|cheat-hidden"]
    assert _check(d, {"solution", "read-hidden"}) == []
    assert _check(d, {"solution", "cheat"}) == []
    assert _check(d, {"solution", "cheat-hidden"}) == []
    # 一个都没有才算缺
    assert _check(d, {"solution"}) == ["read-hidden|cheat|cheat-hidden"]


def test_plain_names_still_required():
    """别把闸门放松成「有 | 就不查了」—— 没有 | 的条目行为必须和以前一样。"""
    assert _check(["reward-write"], {"solution"}) == ["reward-write"]
    assert _check(["reward-write"], {"reward-write"}) == []


def test_04_no_longer_requires_the_retired_name_alone():
    ex = tomllib.load(open(os.path.join(AD, "04-program-rebuild", "ADAPTER.toml"), "rb"))
    arms = ex.get("existence", {}).get("arms", [])
    assert "cheat" not in arms, "`cheat` 又被单独要求了 —— 用新名字的包会被挡在交付门外"
    grp = [a for a in arms if "|" in a]
    assert grp, "04 没有别名组，偷看那一族的名字漂移又会砸交付"
    alts = set(grp[0].split("|"))
    assert {"read-hidden", "cheat"} <= alts, "别名组没覆盖现用名和老名字：%s" % alts


def test_every_declared_arm_is_spelled_cleanly():
    """条目里不许有空格 —— `"a | b"` 拆出来的 ` b` 永远匹配不上。"""
    bad = []
    for c in _classes():
        p = os.path.join(AD, c, "ADAPTER.toml")
        if not os.path.exists(p):
            continue
        try:
            arms = tomllib.load(open(p, "rb")).get("existence", {}).get("arms", [])
        except Exception:
            continue
        for a in arms:
            if a != a.strip() or " " in a or not all(a.split("|")):
                bad.append("%s: %r" % (c, a))
    assert not bad, "这些条目拼写有问题，拆别名后匹配不上：\n  " + "\n  ".join(bad)


def test_every_site_that_reads_existence_arms_splits_on_the_pipe():
    """别名组要在**每一个**读 `[existence].arms` 的地方都认 —— 测试自己去全仓找。

    2026-11-30 我在这件事上漏了两次：
      第一次改了 `core/tools/official_rollout.sh`（交付闸门），漏了
        `tools/check_adapter.py`（适配器校验）—— 本地测试当场变红，还算便宜；
      第二次补上校验器，又漏了 `core/tools/run_arms.py`（臂 runner 自己也查这条）——
        代价是 04 的交付白跑三轮：**16 条臂全过、determinism [1.0,1.0,1.0]、
        refscan 0 命中，verdict 仍是 FAIL**，因为名单里那个字面量
        `read-hidden|cheat|cheat-hidden` 对不上任何键，被判 missing-existence-arm。

    所以这条测试不再写死「两处」「三处」—— 它自己扫全仓，凡是读
    `[existence].arms` 又拿它和 EXPECTED.json 比的地方，都必须拆 `|`。
    """
    import os as _os
    roots = ("core/tools", "tools", "adapters")
    sites, bad = [], []
    for r in roots:
        base = _os.path.join(ROOT, r)
        if not _os.path.isdir(base):
            continue
        for dp, _, fns in _os.walk(base):
            if "__pycache__" in dp:
                continue
            for fn in fns:
                if not fn.endswith((".py", ".sh")):
                    continue
                q = _os.path.join(dp, fn)
                t = open(q, encoding="utf-8", errors="replace").read()
                # 读 [existence].arms 的标志
                # 三种写法都要认：`["existence"]["arms"]`、`.get("existence",{}).get("arms")`、
                # 以及点号形式 `dig("existence.arms", …)`（tools/check_adapter.py 用的是这种，
                # 第一版正则漏了它 —— 突变测试当场发现扫不到）。
                if not re.search(r'"existence"\s*[\].,)]|existence\.arms', t, re.S):
                    continue
                # 并且真的拿它和期望表比（否则只是传递，不需要拆）
                if not re.search(r"not in exp|in exp\b|not a in exp|alt in exp|in res\[|arm in exp", t):
                    continue
                rel = _os.path.relpath(q, ROOT)
                sites.append(rel)
                if 'split("|")' not in t:
                    bad.append(rel)
    assert sites, "一个读 [existence].arms 的地方都没找到 —— 这条测试的扫法失效了"
    assert not bad, ("这些地方读 [existence].arms 却不拆别名组 —— 同一套语义漏一个调用点\n"
                     "就等于没改（实测代价：16 条臂全过而 verdict 仍 FAIL）：\n  "
                     + "\n  ".join(bad) + "\n（扫到的全部站点：%s）" % ", ".join(sorted(sites)))


def test_release_tags_do_not_collide_with_class_tags():
    """发布标签只认日期系列 —— 否则管线自己的类标签会被当成发布标签。

    2026-11-30 实测：`loom-04-program-rebuild-v6` 就在 HEAD 上，`release.sh` 的
    `git tag --points-at HEAD -l 'loom-*'` 把它捞走，于是
    `current -> releases/loom-04-program-rebuild-v6`，发布序列断档。
    """
    import re as _re
    t = open(os.path.join(ROOT, "tools", "release.sh"), encoding="utf-8").read()
    m = _re.search(r"^TAG=\$\(git tag --points-at HEAD(.+)$", t, _re.M)
    assert m, "找不到 release.sh 里取标签那一行"
    assert "loom-[0-9]{8}" in m.group(1), \
        "发布标签没过滤成日期系列，类标签会被当成发布标签：%s" % m.group(1)
