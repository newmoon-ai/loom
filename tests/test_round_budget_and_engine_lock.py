# -*- coding: utf-8 -*-
"""三条 2026-12-02 加的收敛装置：轮数到顶问人、一轮锁一个引擎版本、交付前盲解只记录不挡。

为什么要测：这三条都是「不触发时完全看不见」的规则 —— 写错了不会红，只会在某条线上
悄悄不生效（而那正是它们要防的那种失效）。
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "core", "tools")


def _loomd(p, env=None):
    """在给定的 campaign 根上导入 loomd（它在 import 时就读 $P / $CODE）。"""
    import importlib.util
    e = dict(os.environ, P=str(p), CODE=os.path.join(ROOT, "core"))
    e.update(env or {})
    old = dict(os.environ)
    os.environ.clear()
    os.environ.update(e)
    try:
        spec = importlib.util.spec_from_file_location("loomd_t", os.path.join(TOOLS, "loomd.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    finally:
        os.environ.clear()
        os.environ.update(old)


def _line(p, lid="x", iround=3, state="IDONE i3 audited=REVISE"):
    L = p / "lines" / lid
    (L / "in").mkdir(parents=True)
    (L / "review").mkdir()
    (L / "STATE").write_text(state + "\n")
    (L / "IROUND").write_text("%d\n" % iround)
    (L / "ROUND").write_text("2\n")
    return L


def test_the_next_author_round_runs_below_the_cap(tmp_path):
    m = _loomd(tmp_path, {"LOOM_IMPL_ROUND_CAP": "8"})
    L = _line(tmp_path)
    (L / "in" / "i4.txt").write_text("do it")
    nxt = m.step(str(L))
    assert nxt and nxt[0] == "impl-i4"
    assert not (L / "COORD-RULING").exists()


def test_at_the_cap_it_asks_instead_of_launching(tmp_path):
    m = _loomd(tmp_path, {"LOOM_IMPL_ROUND_CAP": "3"})
    L = _line(tmp_path, iround=3)
    (L / "in" / "i4.txt").write_text("do it")
    (L / "review" / "i3-findings.md").write_text("## MUST-FIX\n### M1 · cache 边界还漏了 dirfd\n")
    assert m.step(str(L)) is None
    ask = (L / "COORD-RULING").read_text()
    assert "i4" in ask and "CAP-OVERRIDE" in ask and "放弃" in ask
    assert "i3: M1 · cache 边界还漏了 dirfd" in ask
    # 报一次，不是每个 poll 一次
    ev = (tmp_path / "EVENTS.log").read_text()
    assert ev.count("COORD-NEEDED") == 1
    m.step(str(L))
    assert (tmp_path / "EVENTS.log").read_text().count("COORD-NEEDED") == 1


def test_an_override_names_the_round_it_may_reach(tmp_path):
    """写的是**绝对轮号**：一条卡在 i16 的线写 2 却当成「加 2 轮」，上限 10 还是拦着它，
    而事件只说「到顶了」—— 看起来像裁定没生效。"""
    m = _loomd(tmp_path, {"LOOM_IMPL_ROUND_CAP": "3"})
    L = _line(tmp_path, iround=15)
    (L / "in" / "i16.txt").write_text("do it")
    (L / "CAP-OVERRIDE").write_text("2\n")
    assert m.step(str(L)) is None                      # 2 < 16：不是「再加 2 轮」
    (L / "CAP-OVERRIDE").write_text("18\n")
    assert (m.step(str(L)) or ["?"])[0] == "impl-i16"  # 允许到 i18
    assert "绝对轮号" in (L / "COORD-RULING").read_text()


def test_an_override_lets_it_through_even_if_the_ask_is_left_behind(tmp_path):
    m = _loomd(tmp_path, {"LOOM_IMPL_ROUND_CAP": "3"})
    L = _line(tmp_path, iround=3)
    (L / "in" / "i4.txt").write_text("do it")
    (L / "CAP-OVERRIDE").write_text("4\n")
    (L / "COORD-RULING").write_text("老的裁定请求，忘了删\n")
    nxt = m.step(str(L))
    assert nxt and nxt[0] == "impl-i4"


def test_verdict_rounds_still_run_at_the_cap(tmp_path):
    """到顶只拦作者轮 —— 跑完的轮次必须还能落判决，否则线被撂在半路。"""
    m = _loomd(tmp_path, {"LOOM_IMPL_ROUND_CAP": "1"})
    L = _line(tmp_path, iround=3, state="IDONE i3 check=PASS pkg=PASS arms=PASS")
    nxt = m.step(str(L))
    assert nxt and nxt[0] == "audit-i3"


def test_a_round_keeps_the_engine_it_started_with(tmp_path):
    """发版 = 换符号链接。换了之后，**同一轮**的判决轮必须还用开轮时那一份。"""
    rel1, rel2 = tmp_path / "rel1" / "core", tmp_path / "rel2" / "core"
    for r in (rel1, rel2):
        (r / "tools").mkdir(parents=True)
    cur = tmp_path / "cur"
    cur.symlink_to(rel1)
    m = _loomd(tmp_path, {"CODE": str(cur)})
    L = _line(tmp_path)
    assert m.engine_for(str(L), "impl-i4") == str(rel1)
    cur.unlink()
    cur.symlink_to(rel2)                      # 发版
    assert m.engine_for(str(L), "audit-i4") == str(rel1)      # 同一轮：还是旧的
    assert m.engine_for(str(L), "retry-impl-i4") == str(rel1)
    assert m.engine_for(str(L), "impl-i5") == str(rel2)       # 下一轮：新的
    assert (L / ".engine-i4").read_text().strip() == str(rel1)


def test_round_label_reads_every_dispatch_name():
    m = _loomd("/tmp")
    assert [m.round_label(x) for x in
            ("d1", "cand-d2", "review-d3", "impl-i16", "audit-i15", "retry-impl-i16", "retry-audit-i5")] == \
           ["d1", "d2", "d3", "i16", "i15", "i16", "i5"]
    assert m.round_label("loomd start") == ""


def test_a_vanished_engine_dir_does_not_pin_a_round(tmp_path):
    """锁文件指向一个已经被清掉的发布目录时，必须回落到当前版本，而不是拿不存在的路径去派活。"""
    rel = tmp_path / "rel" / "core"
    (rel / "tools").mkdir(parents=True)
    m = _loomd(tmp_path, {"CODE": str(rel)})
    L = _line(tmp_path)
    (L / ".engine-i4").write_text(str(tmp_path / "releases" / "gone" / "core") + "\n")
    assert m.engine_for(str(L), "impl-i4") == str(rel)


def _blind(tmp_path, env):
    """跑 blind_solve.sh，返回 (stdout 最后一行, 写出的 json 或 None)。"""
    P = tmp_path / "camp"
    (P / "lines" / "x" / "gates").mkdir(parents=True)
    pkg = P / "lines" / "x" / "work" / "out" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "task.toml").write_text('[task]\nname = "t"\n')
    e = dict(os.environ, P=str(P), LOOM_ROOT=str(P), LOOM_CORE=os.path.join(ROOT, "core"),
             LOOM_ADAPTER=os.path.join(ROOT, "adapters", "01-bugfix"), LOOM_PY=sys.executable)
    e.update(env)
    r = subprocess.run(["bash", os.path.join(TOOLS, "blind_solve.sh"), str(pkg), "blind-t"],
                       capture_output=True, text=True, env=e)
    j = P / "lines" / "x" / "gates" / "blind-t-blind.json"
    return r, (json.load(open(j, encoding="utf-8")) if j.exists() else None)


def test_without_a_solver_endpoint_it_skips_and_delivery_goes_on(tmp_path):
    r, j = _blind(tmp_path, {"LOOM_SOLVE_MODEL": "", "LOOM_SOLVE_URL": ""})
    assert r.returncode == 0 and "blind=skipped" in r.stdout
    assert j["state"] == "skipped"


def test_it_flags_a_zero_as_a_fairness_suspect_but_exits_zero(tmp_path):
    """reward=0 要被标出来给人看 —— 但 blind_solve 自己绝不能让交付失败。"""
    fake = tmp_path / "fakepy"
    fake.mkdir()
    # 假 rollout.py：写一行 index.jsonl 就退出
    (fake / "rollout.py").write_text(
        "import json,os,sys\n"
        "o=sys.argv[sys.argv.index('--out')+1]\n"
        "os.makedirs(o,exist_ok=True)\n"
        "open(os.path.join(o,'index.jsonl'),'w').write(json.dumps("
        "{'reward':0.0,'valid':True,'secs':1200,'tool_calls':88,'model':'m'})+'\\n')\n")
    sh = (tmp_path / "wrap.sh")
    sh.write_text("")
    env = {"LOOM_SOLVE_MODEL": "m", "LOOM_SOLVE_URL": "http://x", "LOOM_BLIND_FAKE_TOOLS": str(fake)}
    # 用一个只替换 rollout.py 的 CODE 拷贝（env.sh 要在旁边，所以软链其余工具）
    core = tmp_path / "core2"
    (core / "tools").mkdir(parents=True)
    for fn in os.listdir(TOOLS):
        if fn != "rollout.py":
            try:
                os.symlink(os.path.join(TOOLS, fn), core / "tools" / fn)
            except OSError:
                pass
    (core / "tools" / "rollout.py").write_text((fake / "rollout.py").read_text())
    env["LOOM_CORE"] = str(core)
    r, j = _blind(tmp_path, env)
    assert r.returncode == 0, r.stderr[-800:]
    assert "blind=suspect-unfair" in r.stdout
    assert j["reward"] == 0 and j["flag"] == "suspect-unfair" and j["state"] == "measured"


def test_delivery_logs_the_blind_result_and_never_gates_on_it():
    body = open(os.path.join(TOOLS, "deliver.sh"), encoding="utf-8").read()
    i_blind, i_freeze = body.index("blind_solve.sh"), body.index('cp -al "$PKG" "$D"')
    assert i_blind < i_freeze                      # 闸门之后、冻结之前
    seg = body[i_blind:i_freeze]
    assert "exit" not in seg                       # 盲解不是门
    assert "BLIND-SUSPECT" in seg and "BLIND-EASY" in seg
    assert "- 交付前盲解：$BLIND" in body          # 写进验收记录


def test_the_blind_solve_runs_on_the_gate_daemon():
    """解题容器必须跑在有解题网络的那个 daemon 上 —— 跑错了会把好题标成「可能不公平」。"""
    body = open(os.path.join(TOOLS, "blind_solve.sh"), encoding="utf-8").read()
    assert "export DOCKER_HOST=${LOOM_SOLVE_DOCKER_HOST:-${LOOM_GATE_DOCKER_HOST:-${DOCKER_HOST:-}}}" in body
    assert body.index("export DOCKER_HOST") < body.index("rollout.py")


def test_candidate_rounds_have_a_cap_too(tmp_path):
    """候选轮空转是同一个洞的另一半：一条线跑到 d8 还在打回，19 小时没产出；
    历史上更极端的一条是 12 个候选轮、0 个题包。"""
    m = _loomd(tmp_path, {"LOOM_CAND_ROUND_CAP": "3"})
    L = _line(tmp_path, iround=0, state="DONE d3 check=PASS rc=0")
    (L / "ROUND").write_text("3\n")
    (L / "review" / "d3-REVISE").write_text("")
    (L / "in" / "d4.txt").write_text("再来一轮")
    assert m.step(str(L)) is None
    ask = (L / "COORD-RULING").read_text()
    assert "候选轮到顶" in ask and "CAP-OVERRIDE-D" in ask and "d4" in ask
    assert "d3-CONVERGED" in ask            # 中间那条路：手工收敛
    (L / "CAP-OVERRIDE-D").write_text("6\n")
    assert (m.step(str(L)) or ["?"])[0] == "cand-d4"


def test_the_two_caps_do_not_share_their_budget(tmp_path):
    """实现轮的额度不能顺手把候选轮也放开 —— 两个轴各记各的。"""
    m = _loomd(tmp_path, {"LOOM_CAND_ROUND_CAP": "2", "LOOM_IMPL_ROUND_CAP": "8"})
    L = _line(tmp_path, iround=0, state="DONE d2 check=PASS rc=0")
    (L / "ROUND").write_text("2\n")
    (L / "review" / "d2-REVISE").write_text("")
    (L / "in" / "d3.txt").write_text("x")
    (L / "CAP-OVERRIDE").write_text("20\n")      # 实现轮的额度
    assert m.step(str(L)) is None                # 候选轮照样挡住


def test_the_blind_record_carries_the_judge_reason():
    """告警要能一眼分辨：`compliant_rejected` 是本类明写的要求（公平的 0），
    `target_mismatch` / `tmp_carry` 才是题面没写的判零条件。没有 reason 就得每次进容器翻日志。"""
    body = open(os.path.join(TOOLS, "blind_solve.sh"), encoding="utf-8").read()
    assert '"verifier_reason": vreason' in body
    assert "reason=%s" in body
    # 先读 verifier.log，再组装记录
    assert body.index('"verifier.log" in _fs') < body.index('"verifier_reason": vreason')
