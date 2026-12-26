# -*- coding: utf-8 -*-
"""闸门要的证据文件，必须真有人写。

2026-12-05 的代价：04-program-rebuild 的 9 条线各跑到 **i12**（每条 12 个实现轮）还过不去。
三方各自都对，合起来是死循环：
  * `adapters/04-program-rebuild/gate/check_package.py` 把 `evidence/determinism.json`
    当 FAIL 级必需项；
  * `adapters/04-program-rebuild/prompts/implement/AUTHOR.md` 明写「那份证据由引擎写」
    （对的 —— 证据不能由产出方自己造，否则判定变自报）；
  * 而 `core/tools/run_arms.py` 的 write_evidence **只写 arms/ 和 arms.json**，
    从来没写过 determinism.json。

审计每轮都正确地写「作者侧 MUST-FIX：0 条」。这类洞不会被任何一方的提示词改动修好，
只能靠「闸门要的东西和引擎写的东西逐条对账」。这个测试就是那份对账。
"""
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARMS = open(os.path.join(ROOT, "core", "tools", "run_arms.py"), encoding="utf-8").read()


def _required_evidence(cls):
    """从某一类的包闸门里抽出它要求的 evidence/<文件> 清单。"""
    p = os.path.join(ROOT, "adapters", cls, "gate", "check_package.py")
    if not os.path.isfile(p):
        return set()
    t = open(p, encoding="utf-8").read()
    out = set()
    for m in re.finditer(r'for f in \(([^)]*)\):\s*\n\s*ok\(os\.path\.isfile\(os\.path\.join\(pkg, "evidence", f\)\)', t):
        out |= set(re.findall(r'"([^"]+)"', m.group(1)))
    out |= set(re.findall(r'os\.path\.join\(pkg, "evidence", "([^"]+)"\)', t))
    return out


def test_the_engine_writes_the_determinism_evidence():
    assert 'os.path.join(pkg, "evidence", "determinism.json")' in ARMS, \
        "run_arms.py 必须写 evidence/determinism.json（04 的包闸门拿它当必需项）"
    i = ARMS.index('"determinism.json"')
    blk = ARMS[max(0, i - 1500):i + 600]
    assert '_a.get("determinism")' in blk, "用同一次测量的数据，不要另跑一遍"


def test_every_gate_required_evidence_file_has_a_writer():
    """逐类对账：包闸门要求的每一个 evidence/<文件>，引擎或适配器里得有人写它。"""
    writers = ARMS
    for extra in ("leakscan.sh", "ensure_image.sh", "deliver.sh", "run_gates.sh"):
        p = os.path.join(ROOT, "core", "tools", extra)
        if os.path.isfile(p):
            writers += open(p, encoding="utf-8").read()
    for g in sorted(glob.glob(os.path.join(ROOT, "adapters", "*", "gate", "check_package.py"))):
        cls = g.split(os.sep)[-3]
        for f in sorted(_required_evidence(cls)):
            assert f in writers, "%s 的包闸门要 evidence/%s，但没有任何工具写它" % (cls, f)


# ---- 04 的 Harbor 转换：超集 id 的来源要留痕（2026-12-05）----
TOH = open(os.path.join(ROOT, "adapters", "04-program-rebuild", "delivery", "to_harbor.py"),
           encoding="utf-8").read()


def test_the_superset_id_falls_back_to_the_package():
    """池不在这台机器上时，回退到题包自己记的 derived_from。

    2026-12-05：这一类 9 条线各跑到 i12 还过不去，harbor 闸门报
    `derived_from = 超集镜像 id（got None）`，而题包 environment/IMAGE.json 里那个字段**是填好的** ——
    转换器只认超集池，而池在这台机器上不存在（超集镜像从桶里拉，这台机器连不上桶）。
    """
    i = TOH.index("sup_src")
    # 回退现在有三级（池 → 清单 → 包内自报），窗口要够宽（12-05 加了清单那一级）
    blk = TOH[i:i + 4000]
    assert 'os.path.join(pkg, "environment", "IMAGE.json")' in blk, "要回退到题包自己记的那个"
    assert '_d.startswith("sha256:")' in blk, "只接受 sha256: 开头的，别把垃圾写进去"


def test_the_source_of_the_superset_id_is_recorded():
    """回退不是「相信自报」—— 但来源必须留痕，审计要能看出这一份是从哪来的。"""
    assert '"derived_from_source": sup_src' in TOH
    for v in ('"pool"', '"package"', '"arg"'):
        assert v in TOH, "三种来源都要能区分：%s" % v


# ---- 04 的确定性：声明了三年没实现（2026-12-05）----
A04 = open(os.path.join(ROOT, "adapters", "04-program-rebuild", "arms", "arms.sh"),
           encoding="utf-8").read()


def test_class04_actually_measures_determinism():
    """ADAPTER 声明 determinism_runs=3、包闸门要 evidence/determinism.json，
    那就必须真的复跑，不能从主轮的数字复制一份假装测过。

    2026-12-05：这一类的 arms.sh 既不复跑也不写那个文件，于是 pkg 闸门永远 OVERALL FAIL，
    9 条线各跑到 i16；更早 04/p-h-c 那条 i5→i41 空转 37 轮。
    """
    assert "determinism.json" in A04, "arms.sh 必须写 evidence/determinism.json"
    i = A04.index("---- 确定性")
    blk = A04[i:i + 2600]
    assert 'bash "$0" "$PKG" --out' in blk, "复跑要起独立进程、独立 --out，不能复用主轮的数字"
    assert "DRUNS" in blk and "identical" in blk
    assert "比没有证据更坏" in blk, "把「不许伪造证据」的理由写在代码里"


def test_the_determinism_rerun_cannot_recurse():
    """复跑时不带 --evidence —— 否则会无限递归。"""
    i = A04.index('bash "$0" "$PKG" --out')
    line = A04[i:A04.index("\n", i)]
    assert "--evidence" not in line


def test_the_declared_run_count_is_honoured():
    assert "determinism_runs" in open(
        os.path.join(ROOT, "adapters", "04-program-rebuild", "ADAPTER.toml"), encoding="utf-8").read()
    assert "LOOM_DET_RUNS:-3" in A04, "默认按卡里声明的 3 次"


# ---- 判决的第三态（2026-12-05）----
LOOMD = open(os.path.join(ROOT, "core", "tools", "loomd.py"), encoding="utf-8").read()
AUD = open(os.path.join(ROOT, "prompts", "base", "implement-auditor.md"), encoding="utf-8").read()


def test_the_engine_accepts_a_blocked_verdict():
    """作者侧 0 条必修、阻断全在协调方时，要有一个判决态表达它。

    2026-12-05：判决原先只有 READY / REVISE。阻断全是协调方的活时审计只能选 REVISE，
    引擎照旧派作者轮，作者无事可做 —— 04 这一类 9 条线各到 i16，p-h-c 那条 i5→i41 空转 37 轮。
    """
    assert 'verdict(L, "i%d" % n, ("READY", "REVISE", "BLOCKED"))' in LOOMD
    i = LOOMD.index('if v == "BLOCKED"')
    # 窗口要够宽：裁定文本里写了三步解除办法，很长（12-05 加）
    blk = LOOMD[i:i + 3600]
    assert "COORD-RULING" in blk, "BLOCKED 要立刻写裁定请求"
    assert "COORD-NEEDED" in blk, "要落事件，别静默"
    assert "return None" in blk, "不许再派作者轮"


def test_blocked_does_not_just_get_more_budget():
    """裁定请求里要写明「加额度只会继续空转」—— 这是我自己最容易犯的错。"""
    i = LOOMD.index('if v == "BLOCKED"')
    assert "加额度只会继续空转" in LOOMD[i:i + 3600]


def test_the_auditor_is_told_about_the_third_verdict():
    assert "iN-BLOCKED" in AUD and "三选一" in AUD
    i = AUD.index("iN-BLOCKED")
    blk = AUD[i:i + 1200]
    assert "COORD-NOTE" in blk, "判 BLOCKED 必须同时写清阻断是什么"
    assert "i41" in blk or "37 轮" in blk, "把代价写进提示词，否则它只是一条规则"


def test_the_settlement_knows_the_third_verdict():
    """loomd 认 BLOCKED、结算不认，就是半截接线。

    2026-12-05 实测：审计方按 v18 写了 `iN-BLOCKED`，而 settle_verdict.sh 只找 READY/REVISE ⇒
    STATE 落成 `audited=NOVERDICT` ⇒ 触发「无判决」的重试（最多重判 4 次、还会换会话），白跑审计轮。
    """
    sv = open(os.path.join(ROOT, "core", "tools", "settle_verdict.sh"), encoding="utf-8").read()
    assert "for v in READY REVISE BLOCKED" in sv
    i = sv.index("  BLOCKED)")
    blk = sv[i:i + 400]
    assert "compose_round" not in blk, "BLOCKED 不许拼下一轮输入 —— 空要求比没有输入更坏"
    ar = open(os.path.join(ROOT, "core", "tools", "audit_round.sh"), encoding="utf-8").read()
    assert "BLOCKED" in ar, "审计轮的输入里要告诉它有第三个选项"


def test_the_blocked_ruling_spells_out_how_to_resolve_it():
    """解除 BLOCKED 要三步，裁定文本必须写全。

    2026-12-05 我自己只做了第一步（删 COORD-RULING），判决标记还在 ⇒ 守护下一次轮询
    又把裁定请求原样写回来 ⇒ 11 条线一步没动。第三步也有坑：直接调 compose_round.py
    会 `KeyError: 'CODE'`，那个变量是 env.sh 导出的。
    """
    i = LOOMD.index("# 要裁定：%s 的 i%d 被判 BLOCKED")
    blk = LOOMD[i:i + 2600]
    for step in ("rm %s/COORD-RULING", "BLOCKED-resolved", "compose_round.py"):
        assert step in blk, "裁定文本缺这一步：%s" % step
    assert "KeyError" in blk, "要写明直接调 python 会缺 CODE 变量"


def test_the_superset_id_can_come_from_the_inventory():
    """04 的包是 ProgramBench 原生布局，没有 environment/IMAGE.json。

    2026-12-05：我先加的那条回退（读包里的 environment/IMAGE.json）只对少数包生效，
    其余线照旧 `derived_from got None`；原生包的 evidence/image.json 有 14 个字段、
    没有任何来源字段。唯一可验证的来源是清单：image_uri → 本机 inspect → id。
    """
    assert '"inventory"' in TOH and "LOOM_INVENTORY" in TOH
    i = TOH.index("LOOM_INVENTORY")
    blk = TOH[i:i + 1400]
    assert "image_inspect" in blk.replace("image\", \"inspect", "image_inspect") or \
        '"image", "inspect"' in blk, "要真的去 inspect 那个超集镜像"
    assert 'startswith("sha256:")' in blk, "只接受 sha256: 开头的"
    # 顺序：池 → 清单 → 包内自报
    assert TOH.index("a.pool") < TOH.index("LOOM_INVENTORY") < TOH.index('"environment", "IMAGE.json"')


def test_subprocess_is_imported_at_module_level():
    """用了 subprocess 就要在模块级 import —— 文件里另一处 import 在嵌入的脚本字符串里，不算。"""
    import ast
    m = ast.parse(TOH)
    lines = [n.lineno for n in m.body if isinstance(n, ast.Import)
             and any(a.name == "subprocess" for a in n.names)]
    assert lines, "模块级没有 import subprocess"


# ---- 简报要带「时代覆盖」（2026-12-05，我自己踩的）----
MB = open(os.path.join(ROOT, "core", "tools", "make_brief.py"), encoding="utf-8").read()


def test_the_brief_states_the_era_coverage():
    """历史时代覆盖率是「能不能出历史时代的题」的唯一硬指标，必须进简报。

    我自己踩的：在 yuin__goldmark 里 checkout 到两年前的提交、断网 go build 成功，
    于是以为「时代回滚可用」。查镜像标签才发现 eras_total=12 / eras_covered=0 ——
    成功只因为 goldmark **零依赖**，缓存一个时代都没覆盖。
    在覆盖 0 的镜像上出历史时代的题一定踩空。
    """
    assert "era_coverage" in MB and "历史时代覆盖" in MB
    i = MB.index("era_coverage")
    blk = MB[max(0, i - 900):i + 300]
    assert "eras_covered=0" in blk, "把那次教训写在取值旁边，否则它只是一个字段"
    assert "零依赖" in blk


def test_the_brief_prefers_the_in_image_handbook():
    """镜像自带的手册比外部契约更准（它是按这张镜像生成的）。"""
    assert "usage_doc_in_image" in MB and "镜像内手册" in MB
    # 模板占位符和参数个数必须一致，否则运行时才炸
    import re
    i = MB.index('print("""# BRIEF')
    tmpl = MB[i:MB.index('""" %', i)]
    assert len(re.findall(r"%s", tmpl)) == 18
