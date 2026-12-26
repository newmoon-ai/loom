"""一轮只跑一遍全量臂：引擎那一遍把证据也写了，作者不再自己跑一遍。

实测（2026-11-29）：
  * 10/tamasfe__aide-smoke 的 i8 轮，1.9 小时墙钟里工具占 50%，其中
    2006.6s + 982.6s + 248.5s = **54 分钟是三次跑臂**；
  * 10/steinbergmedia__vstgui 整条线 58.7 小时、30 轮，工具 17.5 小时，
    单笔最慢 5517 秒（92 分钟）也是跑臂。

两遍是**设计导致**的，不是 agent 不听话：
  * 闸门：`run_arms.py {pkg} --out {gatedir}/{tag}-arms` → 结果进 `gates/`；
  * 作者：`run_arms.py <pkg>`（不带 `--out`）→ 结果进 `pkg/evidence/arms`。
作者那一遍删不掉，因为闸门顺序是 `pkg → arms`，而有些类的 `pkg` 闸门以 FAIL 级要求
`evidence/arms.json`。09/bb-qq__r8152 的 i8 轨迹里还有一行手工
`cp evidence/arms/arms.json evidence/arms.json`。

修法：臂门加 `--evidence` 并**提到 `pkg` 门之前**。留下的那一遍是引擎的独立进程，
所以没有违反「判定不许自报」（docs/FIXED.md、memory: loom-verdict-not-selfreport）。

这里钉三样：顺序、`--evidence` 真的传了、以及镜像证据的行为（真调函数，不扫形状）。
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADIR = os.path.join(ROOT, "adapters")
sys.path.insert(0, os.path.join(ROOT, "core", "tools"))


def _implement_gates(toml_text):
    """按出现顺序返回 [[gates.implement]] 各块的 (name, cmd)。"""
    out = []
    for m in re.finditer(r"\[\[gates\.implement\]\]", toml_text):
        s = m.start()
        nxt = re.search(r"\n(?=\[\[|\[[a-z_]+\])", toml_text[s:])
        e = s + (nxt.start() + 1 if nxt else len(toml_text) - s)
        blk = toml_text[s:e]
        nm = re.search(r'name\s*=\s*"([^"]+)"', blk)
        cmd = re.search(r'cmd\s*=\s*"([^"]*)"', blk)
        out.append((nm.group(1) if nm else "?", cmd.group(1) if cmd else ""))
    return out


def _adapters():
    for ad in sorted(os.listdir(ADIR)):
        f = os.path.join(ADIR, ad, "ADAPTER.toml")
        if os.path.isfile(f):
            yield ad, open(f, encoding="utf-8").read()


def test_arms_gate_runs_before_the_pkg_gate():
    """顺序反了，`pkg` 门就读不到证据，作者又得自己跑一遍全量 —— 两遍就回来了。"""
    checked = 0
    for ad, t in _adapters():
        g = _implement_gates(t)
        names = [n for n, _ in g]
        if "arms" not in names or "pkg" not in names:
            continue
        checked += 1
        assert names.index("arms") < names.index("pkg"), \
            "%s 的臂门在 pkg 门之后（%s）—— pkg 门会读不到 evidence/arms.json" % (ad, names)
    assert checked >= 10, "只核到 %d 个适配器，十类应该都有臂门和 pkg 门" % checked


def test_every_arms_gate_asks_for_the_evidence():
    """没有 `--evidence`，引擎那一遍的结果就只落在 gates/，包里还是空的。"""
    for ad, t in _adapters():
        for name, cmd in _implement_gates(t):
            if name != "arms":
                continue
            assert "--evidence" in cmd, "%s 的臂门没传 --evidence：%s" % (ad, cmd)


def test_authors_are_not_told_to_run_the_full_sweep():
    """提示词里不许再出现「自己跑一遍全量臂」的**调用**。

    判法按调用本身看，不看周围的话 —— 第一版按「这行里有没有『不用跑』『由引擎』」豁免，
    结果把
        `python3 $CODE/tools/run_arms.py work/out/pkg`（**全量你一次都不用跑**）
    这种自相矛盾的行放过去了（突变测试里它没被抓到）。一行写着「不用跑」却同时摆着一条
    全量命令，agent 会照着命令做。所以只认：每一处 `run_arms.py <包路径>` 都必须带
    `--arms`（单条调试）；只提名字不给参数的句子不算调用。
    """
    bad = []
    for rel in ("prompts/base/STANDING.md", "prompts/base/implement-author.md"):
        for i, ln in enumerate(open(os.path.join(ROOT, rel), encoding="utf-8"), 1):
            for seg in ln.split("run_arms.py")[1:]:
                # 这一处调用到哪结束：反引号 / 中文括号 / 行尾
                call = re.split(r"[`（）()]", seg)[0]
                words = [w for w in call.split() if w]
                if not words or words[0].startswith("-"):
                    continue  # 只提名字，或者只在讲某个开关
                if "--arms" in call or "--evidence" in call:
                    continue
                bad.append("%s:%d run_arms.py%s" % (rel, i, call[:70]))
    assert not bad, "提示词里还在让作者跑全量臂：\n  " + "\n  ".join(bad)


def test_write_evidence_mirrors_this_run_and_drops_the_last_one(tmp_path):
    """真调 `write_evidence`：这一轮的证据必须完整、且不含上一轮的残留。"""
    import run_arms

    pkg = tmp_path / "pkg"
    (pkg / "evidence" / "arms").mkdir(parents=True)
    # 上一轮留下的残留：审计会拿着它对账，必须被清掉
    (pkg / "evidence" / "arms" / "stale-arm.log").write_text("上一轮的", encoding="utf-8")
    (pkg / "evidence" / "arms.json").write_text('{"verdict": "FAIL"}', encoding="utf-8")

    out = tmp_path / "gates" / "i9-arms"
    (out / "solution").mkdir(parents=True)
    (out / "solution" / "run.log").write_text("这一轮的", encoding="utf-8")
    (out / "arms.json").write_text(json.dumps({"verdict": "PASS", "arms": {"solution": 1.0}}),
                                   encoding="utf-8")

    ev = run_arms.write_evidence(str(pkg), str(out))

    assert os.path.isfile(os.path.join(ev, "solution", "run.log")), "这一轮的臂日志没进包"
    assert not os.path.exists(os.path.join(ev, "stale-arm.log")), \
        "上一轮的残留还在 —— 证据树跨了两轮，审计会对着一份假的完整证据"
    top = json.load(open(os.path.join(str(pkg), "evidence", "arms.json"), encoding="utf-8"))
    assert top["verdict"] == "PASS", "顶层 evidence/arms.json 没被这一轮覆盖（pkg 闸门读的是它）"


def test_write_evidence_is_a_noop_when_out_is_already_the_evidence_dir(tmp_path):
    """不带 `--out` 跑时 out 就是证据目录本身 —— 不许把它删了再拷自己。"""
    import run_arms

    pkg = tmp_path / "pkg"
    ev = pkg / "evidence" / "arms"
    ev.mkdir(parents=True)
    (ev / "solution").mkdir()
    (ev / "solution" / "run.log").write_text("x", encoding="utf-8")
    (ev / "arms.json").write_text('{"verdict": "PASS"}', encoding="utf-8")

    run_arms.write_evidence(str(pkg), str(ev))

    assert (ev / "solution" / "run.log").is_file(), "把 out 当成别的目录删掉了 —— 证据被自己清空"
    assert (pkg / "evidence" / "arms.json").is_file()
