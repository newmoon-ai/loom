"""每一类都必须有交付前闸门，而且它必须是必过的。

为什么用测试钉住：2026-11-28 盘点时发现**十类里只有 04 有 harbor 闸门** ——
其余九类从建库起就没有人沿官方那条路走过一遍。
于是「我们自己的判据满意（审计判 READY）」和「官方那条路走得通」之间一直没有对账，
而真正发布出去的恰恰是后者：转成官方布局、**不带镜像**、由对方从 `environment/Dockerfile` 现场构建。

这是「没量过的东西不许当成已知」的同族问题（常设规则 21/22/27）。
新接一类的时候最容易漏掉的就是这种「只有一类有、看起来像那一类的特殊需求」的闸门，
所以这里把三件事一起钉住：

  1. 每一类（含 TEMPLATE）都声明 `[[gates.deliver]]`；
  2. 里面有一条叫 `official`，且 `required = true` —— 不必过的闸门拦不住任何东西
     （实测来处：`leak` 闸门从建库起 `required = false`，于是 READY 守卫从来没拦住过泄漏，
     直到 2026-11-26 一个已经 READY 的包镜像里留着参考实现的编译缓存）；
  3. 它的 `pass_re` 必须锚定在行首（`^OFFICIAL PASS`）—— 不锚定的话，
     闸门输出里任何一处复述这几个字都会被当成通过。
"""
import glob
import os
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _adapters():
    return sorted(glob.glob(os.path.join(ROOT, "adapters", "*", "ADAPTER.toml")))


def test_every_class_declares_a_required_official_delivery_gate():
    bad = []
    for a in _adapters():
        cat = os.path.basename(os.path.dirname(a))
        gates = tomllib.load(open(a, "rb")).get("gates", {}).get("deliver", [])
        if not gates:
            bad.append("%s: 没有 [[gates.deliver]]" % cat)
            continue
        off = [g for g in gates if g.get("name") == "official"]
        if not off:
            bad.append("%s: gates.deliver 里没有 official（有 %s）"
                       % (cat, ",".join(g.get("name", "?") for g in gates)))
            continue
        g = off[0]
        if not g.get("required", True):
            bad.append("%s: official 闸门 required = false —— 不必过的闸门拦不住任何东西" % cat)
        if g.get("pass_re", "") != "^OFFICIAL PASS":
            bad.append("%s: official 的 pass_re 是 %r，必须是 '^OFFICIAL PASS'（锚定行首）"
                       % (cat, g.get("pass_re", "")))
        cmd = g.get("cmd", "")
        if "official_rollout.sh" not in cmd:
            bad.append("%s: official 的 cmd 没有走共用的 official_rollout.sh：%s" % (cat, cmd[:80]))
    assert not bad, "交付前闸门有问题：\n  " + "\n  ".join(bad)


def test_the_shared_delivery_chain_exists():
    """闸门指向的工具必须真的在。闸门文本指向不存在的路径，我们吃过一次（93 条死骨架指针）。"""
    for rel in ("core/tools/official_rollout.sh", "core/tools/to_official.py",
                "tools/official/tb_official.py", "core/tools/run_arms.py",
                "core/tools/verify.sh", "core/tools/reopen.sh"):
        assert os.path.exists(os.path.join(ROOT, rel)), "交付前闸门依赖的 %s 不在" % rel


def test_deliver_runs_the_gate_before_freezing():
    """`deliver.sh` 是进交付批次的唯一一道门，所以闸门必须钉在它里面，而且在复制之前。"""
    body = open(os.path.join(ROOT, "core", "tools", "deliver.sh")).read()
    assert "run_gates.sh" in body and "deliver" in body, "deliver.sh 没跑交付前闸门"
    i_gate = body.index("run_gates.sh")
    i_copy = body.index("cp -al")
    assert i_gate < i_copy, "deliver.sh 先复制后跑闸门 —— 那样不过也已经进批次了"
    assert "reopen.sh" in body, "deliver.sh 没在闸门没过时把原文退回作者会话"
