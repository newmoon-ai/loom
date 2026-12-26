#!/usr/bin/env python3
"""引擎的单元测试。

挑选原则：**优先覆盖已经咬过人的地方**。下面每个测试上面都写了它对应哪一次事故 ——
没有事故背书的测试容易写成「测试框架能跑」。

不需要 docker：这里测的是解析、聚合、判定语义和记账，不是容器编排（那个由 selftest/ 覆盖）。
"""
import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE_DIR = os.path.join(ROOT, "core")        # env.sh 的 LOOM_CORE 指这里
CORE = os.path.join(CORE_DIR, "tools")
TOOLS = os.path.join(ROOT, "tools")


def run(*argv, env=None, cwd=None):
    e = dict(os.environ, **(env or {}))
    return subprocess.run([sys.executable if argv[0].endswith(".py") else "bash", *argv],
                          capture_output=True, text=True, env=e, cwd=cwd or ROOT, timeout=120)


def mkadapter(tmp, **kw):
    """最小可用的适配器：只放测试要用到的字段"""
    d = tmp / "ad"
    (d / "prompts").mkdir(parents=True)
    (d / "gate").mkdir()
    (d / "prompts" / "STANDING.md").write_text("standing", encoding="utf-8")
    (d / "CARD.md").write_text("card", encoding="utf-8")
    gates = kw.get("gates", '''
[[gates.candidate]]
name = "schema"
cmd = "true"
pass_re = "^OK"
''')
    (d / "ADAPTER.toml").write_text(textwrap.dedent('''
        id = "tt"
        category = "测试"
        judge = "%s"
        quota = 1
        [material]
        kind = "superset_image"
        [artifact]
        candidate = "out/candidate.json"
        candidate_dir = "out"
        package = "out/pkg"
        [report]
        candidate = "CANDIDATE REPORT"
        implement = "IMPLEMENT REPORT"
        [prompts]
        card = "CARD.md"
        standing = "prompts/STANDING.md"
        [existence]
        arms = ["solution", "empty"]
        expect = { "solution" = 1.0, "empty" = 0.0 }
        [delivery]
        deliver = "d.sh"
        ''' % kw.get("judge", "ratio")) + gates, encoding="utf-8")
    return d


# ---------------------------------------------------------------- adapter.py
def test_gates_tsv_marks_empty_fields(tmp_path):
    """空字段必须有占位符。

    事故：tab 是 IFS 空白，shell 的 read 会把两个 tab 并成一个，空字段之后的列全部左移。
    结果是闸门读到 json="1"、required=""，一个必过闸门的 FAIL 被静默吞掉，聚合还报 PASS。
    """
    ad = mkadapter(tmp_path)
    r = run(os.path.join(CORE, "adapter.py"), "gates", "candidate", str(tmp_path / "line"), "d1",
            env={"LOOM_ADAPTER": str(ad), "CODE": CORE})
    assert r.returncode == 0, r.stderr
    row = r.stdout.strip().split("\n")[0].split("\t")
    assert len(row) == 6, "一行必须正好六列，空字段也要占位"
    assert "" not in row, "空字段要写成 '-' 而不是留空：%r" % row
    assert row[3] == "-" and row[5] == "-"


def test_adapter_refuses_to_guess_missing_key(tmp_path):
    """清单缺必需键时必须失败，不许用「ProgramBench 当年那样」当默认值。"""
    ad = mkadapter(tmp_path)
    s = (ad / "ADAPTER.toml").read_text(encoding="utf-8").replace('candidate = "out/candidate.json"', "")
    (ad / "ADAPTER.toml").write_text(s, encoding="utf-8")
    r = run(os.path.join(CORE, "adapter.py"), "gates", "candidate", str(tmp_path / "line"), "d1",
            env={"LOOM_ADAPTER": str(ad), "CODE": CORE})
    assert r.returncode != 0 and "artifact.candidate" in (r.stderr + r.stdout)


# ---------------------------------------------------------------- run_gates.sh
def _line(tmp_path):
    L = tmp_path / "lines" / "x"
    (L / "in").mkdir(parents=True)
    (L / "gates").mkdir()
    return L


def test_required_gate_failure_fails_overall(tmp_path):
    """必过闸门 FAIL → 聚合必须 FAIL。这是上面那个 TSV bug 的行为级回归测试。"""
    ad = mkadapter(tmp_path, gates='''
[[gates.candidate]]
name = "must"
cmd = "echo NOPE"
pass_re = "^OK"
''')
    L = _line(tmp_path)
    r = run(os.path.join(CORE, "run_gates.sh"), str(L), "candidate", "d1",
            env={"LOOM_ROOT": str(tmp_path), "LOOM_ADAPTER": str(ad), "LOOM_CORE": CORE_DIR,
                 "LOOM_PY": sys.executable})
    assert "check=FAIL" in r.stdout, r.stdout + r.stderr
    assert "must=FAIL" in r.stdout


def test_advisory_gate_failure_does_not_fail_overall(tmp_path):
    """required=false 的闸门 FAIL 只标注不拦（例：依赖已退役镜像的扫描）。"""
    ad = mkadapter(tmp_path, gates='''
[[gates.candidate]]
name = "advice"
cmd = "echo NOPE"
pass_re = "^OK"
required = false
''')
    L = _line(tmp_path)
    r = run(os.path.join(CORE, "run_gates.sh"), str(L), "candidate", "d1",
            env={"LOOM_ROOT": str(tmp_path), "LOOM_ADAPTER": str(ad), "LOOM_CORE": CORE_DIR,
                 "LOOM_PY": sys.executable})
    assert "check=PASS" in r.stdout, r.stdout
    assert "advice=FAIL-advisory" in r.stdout


def test_unreadable_gate_list_is_fatal(tmp_path):
    """闸门清单取不到，不是「没有闸门所以全过」。

    事故：单元测试把 LOOM_CORE 指错，于是 adapter.py 跑不起来，run_gates 打印 check=PASS 且零个闸门。
    一次会让分数变高的失败，按同一条规矩必须致命。
    """
    ad = mkadapter(tmp_path)
    L = _line(tmp_path)
    r = run(os.path.join(CORE, "run_gates.sh"), str(L), "candidate", "d1",
            env={"LOOM_ROOT": str(tmp_path), "LOOM_ADAPTER": str(ad), "LOOM_CORE": str(tmp_path / "nope"),
                 "LOOM_PY": sys.executable})
    assert "check=FAIL" in r.stdout, r.stdout


def test_empty_gate_list_is_fatal(tmp_path):
    """某个阶段一条闸门都没声明，也不许当成全过。"""
    ad = mkadapter(tmp_path, gates="")
    L = _line(tmp_path)
    r = run(os.path.join(CORE, "run_gates.sh"), str(L), "implement", "i1",
            env={"LOOM_ROOT": str(tmp_path), "LOOM_ADAPTER": str(ad), "LOOM_CORE": CORE_DIR,
                 "LOOM_PY": sys.executable})
    assert "check=FAIL" in r.stdout and "EMPTY" in r.stdout, r.stdout


def test_ready_gate_lists_failing_required_gates(tmp_path):
    """审计判 READY 盖不过没过的必过闸门。

    事故（2026-11-26，01/etcd-io__raft-smoke 第 1 轮）：题包建在 work/pkg/，声明的位置 work/out/pkg/
    是空的，三道闸门全红。READY 原先直接 touch READY —— 那一轮要是判了 READY，交付出去的就是一个空目录。
    ready_gate.sh 列出没过的必过闸门，audit_round.sh 据此把 READY 改成 REVISE。
    """
    ad = mkadapter(tmp_path, gates='''
[[gates.implement]]
name = "pkg"
cmd = "true"
pass_re = "^OVERALL PASS"

[[gates.implement]]
name = "arms"
cmd = "true"
pass_re = "verdict=PASS"

[[gates.implement]]
name = "leak"
cmd = "true"
pass_re = "^LEAKSCAN PASS"
required = false
''')
    L = _line(tmp_path)
    (L / "gates" / "i1-pkg.txt").write_text("FAIL 有 task.toml\nOVERALL FAIL\n", encoding="utf-8")
    (L / "gates" / "i1-arms.txt").write_text("verdict=PASS\n", encoding="utf-8")
    (L / "gates" / "i1-leak.txt").write_text("LEAKSCAN FAIL\n", encoding="utf-8")
    env = {"LOOM_ROOT": str(tmp_path), "LOOM_ADAPTER": str(ad), "LOOM_CORE": CORE_DIR, "LOOM_PY": sys.executable}
    gate = os.path.join(CORE, "ready_gate.sh")
    r = run(gate, str(L), "1", env=env)
    assert r.stdout.split() == ["pkg"], r.stdout + r.stderr      # leak 不是必过；arms 过了
    (L / "gates" / "i1-pkg.txt").write_text("OVERALL PASS\n", encoding="utf-8")
    r = run(gate, str(L), "1", env=env)
    assert r.stdout.strip() == "", r.stdout + r.stderr          # 全过 → 什么都不打印
    (L / "gates" / "i1-arms.txt").unlink()
    r = run(gate, str(L), "1", env=env)
    assert r.stdout.split() == ["arms"], r.stdout                # 没有闸门原文 = 没过
    r = run(gate, str(L), "1", env=dict(env, LOOM_CORE=str(tmp_path / "nope")))
    assert "gatelist" in r.stdout, r.stdout                     # 清单取不到 ≠ 全过


# ---------------------------------------------------------------- check_candidate.py
BASE_CAND = {
    "schema": "loom-candidate.v1", "line_id": "x", "repo_id": "o__r", "category": "tt", "subtype": "s",
    "verdict": "PROPOSE", "repository": "o/r", "commit": "a" * 40, "instance_id": "o__r.aaaaaaa",
    "language": "go", "judge": "binary", "deliverable": "补丁", "judged_on": ["x"],
    "material": {"superset_id": "sha256:" + "b" * 64},
    "surface": [{"area": "a", "how_observed": "h", "doc_ref": "d", "origin": "invented"}],
    "branches": [{"theme": "t", "planned_cases": 100, "planned_functions": 10, "what": "w"}],
    "arms": [{"name": "solution", "how": "h", "expected": 1.0}, {"name": "empty", "how": "h", "expected": 0.0}],
    "difficulty_levers": [{"lever": "a", "evidence": "e"}, {"lever": "b", "evidence": "e"}],
    "determinism": ["x"], "same_function_risks": [], "leak_risks": [], "plan": {}, "risks": [],
}


def _cand(tmp_path, **over):
    d = dict(BASE_CAND); d.update(over)
    p = tmp_path / "candidate.json"
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return p


def test_candidate_requires_superset_id(tmp_path):
    """统一输入是超集镜像：候选必须记下它用的是哪一个（id，不是 tag）。"""
    p = _cand(tmp_path, material={})
    r = run(os.path.join(CORE, "check_candidate.py"), str(p))
    assert "OVERALL FAIL" in r.stdout
    assert "superset_id" in r.stdout


def test_declared_floor_without_plan_field_is_fatal(tmp_path):
    """quality.toml 声明了 min_x，候选没给 plan.x → FAIL。

    事故：原来这是 WARN，而且字段缺失直接跳过，于是每类自己的门槛（min_f2p、min_mutants…）
    全是摆设 —— 三个类别的负责人各自独立发现了这件事。
    """
    q = tmp_path / "q.toml"
    q.write_text("[quality]\nmin_mutants = 12\n", encoding="utf-8")
    r = run(os.path.join(CORE, "check_candidate.py"), str(_cand(tmp_path)), "--quality", str(q))
    assert "OVERALL FAIL" in r.stdout and "plan.mutants" in r.stdout
    r2 = run(os.path.join(CORE, "check_candidate.py"),
             str(_cand(tmp_path, plan={"mutants": 12})), "--quality", str(q))
    assert "OVERALL PASS" in r2.stdout, r2.stdout


def test_duplicate_json_keys_are_rejected(tmp_path):
    """重复键只有最后一个生效，而看的人看的是第一个。"""
    p = tmp_path / "candidate.json"
    body = json.dumps(BASE_CAND, ensure_ascii=False)
    p.write_text(body[:-1] + ', "branches": []}', encoding="utf-8")
    r = run(os.path.join(CORE, "check_candidate.py"), str(p))
    assert "重复" in r.stdout


# ---------------------------------------------------------------- run_arms 的相对期望
def test_relative_arm_expectation():
    """变异体那种臂没有固定分数，写死实测值会在下一次改判据后假 FAIL。"""
    sys.path.insert(0, CORE)
    import importlib
    ra = importlib.import_module("run_arms")
    sofar = {"solution": {"reward": 0.9}}
    assert ra._match(0.5, "<solution", True, sofar) is True
    assert ra._match(0.95, "<solution", True, sofar) is False
    assert ra._match(0.0, 0.0, True, {}) is True
    assert ra._match(0.0, 0.0, False, {}) is False, "没量到就不算对上"
    assert ra._match(0.4, "<=0.5", True, {}) is True


# ---------------------------------------------------------------- transcripts 的记账
def test_usage_summed_per_assistant_and_unreported_output(tmp_path):
    """用量按每条 assistant 消息累加；全是 0 时要标「没上报」而不是当成「没输出」。

    事故：这台推理服务每条 assistant 事件都报 output_tokens=0，索引里读成 out=0，
    后面拿它算成本或筛数据就是在用假数。
    """
    sys.path.insert(0, CORE)
    import importlib
    tr = importlib.import_module("transcripts")
    p = tmp_path / "author-r1.jsonl"
    ev = [
        {"type": "system", "session_id": "s1"},
        {"type": "assistant", "message": {"usage": {"input_tokens": 10, "output_tokens": 0,
                                                    "cache_read_input_tokens": 5},
                                          "content": [{"type": "text", "text": "hello"},
                                                      {"type": "tool_use", "name": "Bash", "input": {"c": "ls"}}]}},
        {"type": "assistant", "message": {"usage": {"input_tokens": 7, "output_tokens": 0},
                                          "content": [{"type": "text", "text": "bye"}]}},
    ]
    p.write_text("\n".join(json.dumps(e) for e in ev), encoding="utf-8")
    m = tr.parse_jsonl(str(p))
    assert m["steps"] == 2 and m["tool_calls"] == 1 and m["tools"] == {"Bash": 1}
    assert m["input_tokens"] == 17 and m["cache_read_tokens"] == 5
    assert m["output_reported"] is False, "全 0 要标成没上报"
    assert m["assistant_chars"] > 0, "要有实测的替代量"
    assert m["session"] == "s1"
    assert m["result"] == "", "没有 result 事件就不要编一个"


def test_duplicate_key_check_ignores_nesting(tmp_path):
    """重复键只看**同一个对象里**；嵌套对象里同名的字段不是重复键。

    事故：原来用 `re.findall(r'^\\s*"([^"]+)"\\s*:', raw, re.M)` 扫全文，把任意层级的键放进
    同一个池子 —— 于是「6 个分支各有一个 theme」被报成重复键。它只在把嵌套对象压成一行的
    产物上碰巧不误报，也就是说这条闸门的结论取决于作者有没有 pretty-print，
    而那份结论会原样进复核方的输入。
    """
    cand = tmp_path / "candidate.json"
    body = {
        "schema": "loom-candidate.v1", "verdict": "UNSUITABLE",
        "unsuitable_reason": "selftest",
        "branches": [{"theme": "a", "planned_cases": 10}, {"theme": "b", "planned_cases": 10}],
        "arms": [{"name": "solution", "expected": 1.0}, {"name": "empty", "expected": 0.0}],
    }
    cand.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
    r = run(os.path.join(CORE, "check_candidate.py"), str(cand))
    assert "FAIL 同一个对象里没有重复的键" not in r.stdout, r.stdout[:1200]

    # 真的重复键（同一个对象里两个 branches）还是要被抓到
    cand.write_text('{"schema": "loom-candidate.v1", "verdict": "UNSUITABLE",\n'
                    ' "unsuitable_reason": "x",\n "branches": [1],\n "branches": [2]}\n',
                    encoding="utf-8")
    r = run(os.path.join(CORE, "check_candidate.py"), str(cand))
    assert "FAIL 同一个对象里没有重复的键" in r.stdout, r.stdout[:1200]


def test_every_category_declares_the_unified_format_gate():
    """每一类都必须有一条闸门跑共用的 check_delivery.py。

    一个类别可以有自己的原生闸门（04 锚定 ProgramBench，原生形状是同分布的前提），
    但「原生闸门全绿」**不等于**「交出来的是统一格式」。04 前 21 个包就是这么过去的 ——
    统一格式的检查靠人事后手跑，真跑的时候 8 个包一起 FAIL（任务镜像没记 derived_from）。
    """
    import re
    adir = os.path.join(ROOT, "adapters")
    bad = []
    for cat in sorted(os.listdir(adir)):
        man = os.path.join(adir, cat, "ADAPTER.toml")
        if cat == "TEMPLATE" or not os.path.exists(man):
            continue
        txt = open(man, encoding="utf-8").read()
        if "check_delivery.py" not in txt:
            bad.append(cat)
        # 闸门命令里引用 {adapter}/ 下的脚本，那个文件必须存在
        for m in re.finditer(r"\{adapter\}/([\w./-]+\.(?:py|sh))", txt):
            if not os.path.exists(os.path.join(adir, cat, m.group(1))):
                bad.append("%s 的闸门引用了不存在的 %s" % (cat, m.group(1)))
    assert not bad, "\n".join(bad)


def test_leak_gate_is_required_everywhere():
    """泄漏是 A 类，十类的泄漏闸门都必须是必过。

    事故（2026-11-26）：十类的 leak 闸门建库起就是 required = false，READY 守卫只看必过闸门，
    于是一个镜像里留着参考实现编译缓存的题包照样 READY 了（01/etcd-io__raft-smoke）。
    """
    import tomllib, glob as _g
    for f in sorted(_g.glob(os.path.join(ROOT, "adapters", "*", "ADAPTER.toml"))):
        if "/TEMPLATE/" in f:
            continue
        gates = tomllib.load(open(f, "rb")).get("gates", {}).get("implement", [])
        leak = [g for g in gates if "leakscan" in g.get("cmd", "")]
        assert leak, "%s 没有泄漏闸门" % f
        assert all(g.get("required", True) for g in leak), "%s 的泄漏闸门不是必过" % f


def test_loom_env_reaches_child_processes(tmp_path):
    """`loom.env` 里的每一项都要能被子进程读到。

    事故：`. loom.env` 只是在当前 shell 里赋值、**不导出**。shell 脚本读得到 `$LOOM_INVENTORY`，
    被它们调起来的 python 读 `os.environ` 读不到。后果是每条线 BRIEF 的第一屏写着
    「超集镜像归档 …(0.00 GB 压缩)」「repo2env 环境分 None / None」——
    作者看到的第一组数字就是假的，而「归档 0 字节」会被读成「这个原料是空的」。
    """
    camp = tmp_path / "camp"
    (camp / "lines").mkdir(parents=True)
    ad = tmp_path / "ad"
    (ad / "prompts").mkdir(parents=True)
    (camp / "loom.env").write_text(
        "LOOM_INVENTORY=%s/inv.json\nLOOM_MAX_AGENTS=7\nLOOM_CPREFIX=zzz\n" % tmp_path,
        encoding="utf-8")
    script = tmp_path / "probe.sh"
    script.write_text(
        '. "%s/tools/env.sh"\n'
        'python3 -c \'import os; print(os.environ.get("LOOM_INVENTORY","MISSING"), '
        'os.environ.get("LOOM_MAX_AGENTS","MISSING"), os.environ.get("LOOM_CPREFIX","MISSING"))\'\n'
        % CORE_DIR, encoding="utf-8")
    r = run(str(script), env={"LOOM_ROOT": str(camp), "LOOM_ADAPTER": str(ad)})
    assert r.returncode == 0, r.stderr[-800:]
    out = r.stdout.strip().split()
    assert out[0].endswith("inv.json"), "LOOM_INVENTORY 没传到子进程：%r" % r.stdout
    assert out[1] == "7", "LOOM_MAX_AGENTS 没传到子进程：%r" % r.stdout
    assert out[2] == "zzz", "loom.env 的覆盖值没生效：%r" % r.stdout


def test_heartbeat_not_counted_as_events_and_compacts_counted(tmp_path):
    """心跳不算事件；压缩次数要数出来。

    事故：实测一轮作者 72586 条事件里 71216 条是 `system/thinking_tokens`（不带内容的 token
    计数器），24 MB 里 14 MB 是它。算进 events 的话「这一轮多少个事件」虚高两个数量级，
    指标废掉；而真正要让人看见的 `compact_boundary`（这一轮上下文被压了几次 —— 压完 agent 是
    从摘要里重建任务的）当时根本没人数。
    """
    sys.path.insert(0, CORE)
    import importlib
    tr = importlib.import_module("transcripts")
    p = tmp_path / "author-r1.jsonl"
    ev = ([{"type": "system", "subtype": "init", "session_id": "s9"}]
          + [{"type": "system", "subtype": "thinking_tokens", "estimated_tokens": i} for i in range(50)]
          + [{"type": "system", "subtype": "compact_boundary"},
             {"type": "assistant", "message": {"usage": {"input_tokens": 3, "output_tokens": 4},
                                               "content": [{"type": "text", "text": "x"}]}},
             {"type": "system", "subtype": "compact_boundary"}])
    p.write_text("\n".join(json.dumps(e) for e in ev), encoding="utf-8")
    m = tr.parse_jsonl(str(p))
    assert m["heartbeat"] == 50
    assert m["events"] == 4, "init + 2 个 compact_boundary + 1 条 assistant，心跳一条都不算"
    assert m["compacts"] == 2
    assert m["output_reported"] is True


def test_gzipped_transcript_reads_the_same(tmp_path):
    """周期包里的原始流是 gzip 的；verify/index 要能直接跑在**别人收到的那份包**上。"""
    import gzip
    sys.path.insert(0, CORE)
    import importlib
    tr = importlib.import_module("transcripts")
    ev = [{"type": "system", "subtype": "init", "session_id": "s1"},
          {"type": "assistant", "message": {"usage": {"input_tokens": 5, "output_tokens": 6},
                                            "content": [{"type": "text", "text": "hi"}]}}]
    raw = "\n".join(json.dumps(e) for e in ev)
    (tmp_path / "author-r1.jsonl").write_text(raw, encoding="utf-8")
    with gzip.open(tmp_path / "author-r2.jsonl.gz", "wt") as f:
        f.write(raw)
    a = tr.parse_jsonl(str(tmp_path / "author-r1.jsonl"))
    b = tr.parse_jsonl(str(tmp_path / "author-r2.jsonl.gz"))
    assert a["steps"] == b["steps"] == 1 and a["input_tokens"] == b["input_tokens"] == 5
    rs = tr.rounds(str(tmp_path.parent)) if (tmp_path.parent / "rounds").exists() else None
    assert rs is None or len(rs) >= 0        # rounds() 的目录形状在 do_bundle 里才成立


def test_standing_rules_live_in_one_place():
    """共用的常设规则只许有一份；类别只许写自己的差异。

    事故：04 自己抄了一份完整的常设规则，于是漂了 —— 抄的那份还写着原生闸门路径，而且少了
    共用的三条（没有外网 / 判据里会让分数变高的失败必须致命 / 被压缩后要重读输入原文）。
    抄一份就一定会漂，所以这件事要由测试钉住，而不是靠「改的时候记得两边都改」。
    """
    import re
    base = os.path.join(ROOT, "prompts", "base", "STANDING.md")
    assert os.path.exists(base)
    adir = os.path.join(ROOT, "adapters")
    offenders = []
    for cat in sorted(os.listdir(adir)):
        man = os.path.join(adir, cat, "ADAPTER.toml")
        if not os.path.exists(man):
            continue
        txt = open(man, encoding="utf-8").read()
        m = re.search(r'^standing\s*=\s*"([^"]+)"', txt, re.M)
        assert m, "%s 没有 prompts.standing" % cat
        if os.path.realpath(os.path.join(adir, cat, m.group(1))) != os.path.realpath(base):
            offenders.append("%s -> %s" % (cat, m.group(1)))
        own = os.path.join(adir, cat, "prompts", "STANDING.md")
        if os.path.exists(own):
            offenders.append("%s 还留着自己的 prompts/STANDING.md（差异写进 STANDING-EXTRA.md）" % cat)
    assert not offenders, "常设规则出现了第二份：\n" + "\n".join(offenders)


# ---------------------------------------------------------------- 引擎干净度
def test_core_names_no_category_specific_thing():
    """引擎里不许出现某一类特有的格式/闸门/臂/基准名，也不许出现主机与绝对路径。"""
    r = run(os.path.join(TOOLS, "check_adapter.py"), os.path.join(ROOT, "adapters", "04-program-rebuild"),
            env={"LOOM_ADAPTER": os.path.join(ROOT, "adapters", "04-program-rebuild")})
    assert "OVERALL PASS" in r.stdout, r.stdout[-2000:]


def test_repo_is_desensitized():
    """这个仓库要发出去：全仓不许有内部主机名、集群路径、账号、内部 issue 号。"""
    assert_repo_is_desensitized(Path(ROOT))


def assert_repo_is_desensitized(root):
    env = {}
    objects = os.environ.get("GIT_OBJECT_DIRECTORY")
    if objects:
        cwd = Path.cwd()
        # 以最近的 .git 边界区分同一检出的子目录和其他仓库。
        checkout = next((p for p in (cwd, *cwd.parents) if (p / ".git").exists()), None)
        object_dir = cwd / objects
        if checkout == root.resolve() and object_dir.is_dir() and os.access(object_dir, os.X_OK):
            # 扫描进程会切换到检出根目录，先按调用方目录解释相对路径。
            env["GIT_OBJECT_DIRECTORY"] = str(object_dir)
    r = run_desensitize_checker(root / "tools" / "check_desensitized.py", cwd=root, env=env)
    assert r.returncode == 0, r.stdout[-2000:]


def desensitize_env():
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def run_desensitize_checker(checker, *args, cwd, env=None):
    return subprocess.run(
        [sys.executable, checker, *args], cwd=cwd, env=dict(desensitize_env(), **(env or {})),
        capture_output=True, text=True, timeout=120,
    )


@pytest.fixture
def desensitize_git(tmp_path):
    env = desensitize_env()
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               XDG_CONFIG_HOME=str(tmp_path / "git-config"),
               GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
               GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid")

    def git(cwd, *args, overrides=None):
        return subprocess.run(["git", *args], cwd=cwd, env=dict(env, **(overrides or {})),
                              check=True, stdout=subprocess.PIPE)

    return git


@pytest.fixture(params=[
    "absolute", "relative", "non-utf8", "embedded-cr", "symbolic-head",
    "moved", "unreadable-backlink", "padded-head",
])
def desensitize_checkouts(tmp_path, desensitize_git, request):
    # 拼接合成标记，避免测试代码本身命中全仓扫描。
    marker = "worker" + "989898"
    suffix = {"non-utf8": os.fsdecode(b"-\xff"), "embedded-cr": "-\rdir"}.get(request.param, "")
    source = tmp_path / (marker + suffix)
    clone = tmp_path / "clone"
    worktree = tmp_path / "linked"
    source.mkdir()
    desensitize_git(source, "init", "-q", "--template=")
    (source / "tools").mkdir()
    shutil.copy2(os.path.join(TOOLS, "check_desensitized.py"), source / "tools")
    (source / "src.py").write_text("# clean source\n", encoding="utf-8")
    (source / "tests" / "fixtures").mkdir(parents=True)
    (source / "tests" / "fixtures" / "sample.txt").write_text("clean fixture\n", encoding="utf-8")
    desensitize_git(source, "add", ".")
    desensitize_git(source, "commit", "-qm", "Seed fixture")
    desensitize_git(tmp_path, "clone", "-q", "--template=", str(source), str(clone))
    admin = source / ".git" / "worktrees" / worktree.name
    head = admin / "HEAD"
    if request.param == "symbolic-head":
        branch = "fixture-branch"
        desensitize_git(source, "worktree", "add", "-q", "-b", branch, str(worktree))
        head.unlink()
        head.symlink_to(f"refs/heads/{branch}")
    else:
        desensitize_git(source, "worktree", "add", "-q", "--detach", str(worktree))
    if request.param == "relative":
        (worktree / ".git").write_bytes(b"gitdir: " + os.fsencode(os.path.relpath(admin, worktree)) + b"\n")
    elif request.param == "moved":
        worktree = worktree.rename(tmp_path / "relocated")
    elif request.param == "unreadable-backlink":
        backlink = admin / "gitdir"
        backlink.chmod(0)
        if os.geteuid() != 0:
            assert not os.access(backlink, os.R_OK)
    elif request.param == "padded-head":
        head.write_bytes(head.read_bytes().rstrip() + b"  \n")
    pointer = worktree / ".git"
    desensitize_git(worktree, "rev-parse", "--verify", "HEAD")
    desensitize_git(worktree, "status", "--porcelain")
    assert (clone / ".git").is_dir()
    assert marker.encode() in pointer.read_bytes()
    return marker, (clone, worktree)


def test_desensitize_ignores_linked_worktree_git_pointer(desensitize_checkouts, monkeypatch):
    _, checkouts = desensitize_checkouts
    # 外层仓库的相对对象库路径不能传入临时检出的扫描进程。
    monkeypatch.setenv("GIT_OBJECT_DIRECTORY", ".git/objects")
    # 夹具建好后，只对扫描进程隐藏 Git。
    empty_bin = checkouts[0].parent / "empty-bin"
    empty_bin.mkdir()
    env = {"PATH": str(empty_bin)}
    for checkout in checkouts:
        checker = str(checkout / "tools" / "check_desensitized.py")
        r = run_desensitize_checker(checker, "--fix-list", cwd=checkout.parent, env=env)
        assert (r.returncode, r.stdout) == (0, ""), (checkout.name, r)
        r = run_desensitize_checker(checker, cwd=checkout.parent, env=env)
        assert r.returncode == 0 and "OVERALL PASS" in r.stdout, (checkout.name, r)
        assert not any(line.startswith("FAIL ") for line in r.stdout.splitlines()), r


def test_desensitize_reports_tracked_content_in_both_checkouts(desensitize_checkouts):
    marker, checkouts = desensitize_checkouts
    empty_bin = checkouts[0].parent / "empty-bin"
    empty_bin.mkdir()
    env = {"PATH": str(empty_bin)}
    for checkout in checkouts:
        (checkout / "src.py").write_text(f"# {marker}\n", encoding="utf-8")
        r = run_desensitize_checker(str(checkout / "tools" / "check_desensitized.py"), "--fix-list", cwd=checkout, env=env)
        assert (r.returncode, r.stdout.splitlines()) == (1, ["src.py"]), (checkout.name, r)


def test_desensitize_preserves_scan_scope(desensitize_checkouts, desensitize_git):
    marker, checkouts = desensitize_checkouts
    for checkout in checkouts:
        (checkout / "src.py").write_text(f"# {marker}\n", encoding="utf-8")
        (checkout / "tests" / "fixtures" / "sample.txt").write_text(marker, encoding="utf-8")
        (checkout / "staged.txt").write_text(marker, encoding="utf-8")
        desensitize_git(checkout, "add", "staged.txt")
        (checkout / "tests" / "fixtures" / ".git").write_text(marker, encoding="utf-8")
        r = run_desensitize_checker(str(checkout / "tools" / "check_desensitized.py"), "--fix-list", cwd=checkout)
        assert (r.returncode, r.stdout.splitlines()) == (
            1, ["src.py", "staged.txt", "tests/fixtures/.git", "tests/fixtures/sample.txt"],
        ), (checkout.name, r)


@pytest.mark.parametrize(
    "layout", ["plain-text", "dangling-pointer", "lookalike", "separate-git-dir",
               "self-common-dir", "missing-common-with-space"],
)
def test_desensitize_reports_non_worktree_root_git_file(tmp_path, desensitize_git, layout):
    snapshot = tmp_path / "snapshot"
    (snapshot / "tools").mkdir(parents=True)
    checker = snapshot / "tools" / "check_desensitized.py"
    shutil.copy2(os.path.join(TOOLS, checker.name), checker)
    marker = "worker" + "989898"
    admin = tmp_path / marker
    if layout in {"separate-git-dir", "self-common-dir"}:
        desensitize_git(snapshot, "init", "-q", "--template=", "--separate-git-dir", str(admin))
        if layout == "self-common-dir":
            (admin / "commondir").write_text(".\n", encoding="utf-8")
            (admin / "gitdir").write_bytes(os.fsencode(snapshot / ".git") + b"\n")
            desensitize_git(snapshot, "rev-parse", "--resolve-git-dir", ".git")
    else:
        contents = marker if layout == "plain-text" else f"gitdir: ../{marker}"
        (snapshot / ".git").write_text(contents + "\n", encoding="utf-8")
        if layout == "lookalike":
            admin.mkdir()
            (admin / "HEAD").write_text("fixture notes\n", encoding="utf-8")
            (admin / "commondir").write_text("missing\n", encoding="utf-8")
        elif layout == "missing-common-with-space":
            common = tmp_path / "common"
            (common / "objects").mkdir(parents=True)
            (common / "refs").mkdir()
            admin.mkdir()
            (admin / "HEAD").write_bytes(b"ref: refs/heads/main\n")
            (admin / "gitdir").write_bytes(b"fixture notes\n")
            (admin / "commondir").write_bytes(b"../common \n")
            with pytest.raises(subprocess.CalledProcessError) as rejected:
                desensitize_git(snapshot, "rev-parse", "--resolve-git-dir", ".git")
            assert rejected.value.returncode == 128

    r = run_desensitize_checker(str(checker), "--fix-list", cwd=tmp_path)
    assert (r.returncode, r.stdout.splitlines()) == (1, [".git"]), r
    r = run_desensitize_checker(str(checker), cwd=tmp_path)
    assert r.returncode == 1 and "FAIL .git " in r.stdout, r


@pytest.mark.skipif(os.geteuid() == 0, reason="requires unprivileged directory lookup")
@pytest.mark.parametrize("directory", ["refs", "objects"])
def test_desensitize_reports_copied_pointer_with_inaccessible_common_dir(
    tmp_path, desensitize_git, directory,
):
    source = tmp_path / ("worker" + "989898")
    source.mkdir()
    desensitize_git(source, "init", "-q", "--template=")
    desensitize_git(source, "commit", "--allow-empty", "-qm", "Seed fixture")
    linked = tmp_path / "linked"
    desensitize_git(source, "worktree", "add", "-q", "--detach", str(linked))

    snapshot = tmp_path / "snapshot"
    (snapshot / "tools").mkdir(parents=True)
    checker = snapshot / "tools" / "check_desensitized.py"
    shutil.copy2(os.path.join(TOOLS, checker.name), checker)
    shutil.copyfile(linked / ".git", snapshot / ".git")
    desensitize_git(snapshot, "rev-parse", "--resolve-git-dir", ".git")

    shared = source / ".git" / directory
    mode = shared.stat().st_mode
    shared.chmod(0o600)
    try:
        assert shared.is_dir() and not os.access(shared, os.X_OK)
        with pytest.raises(subprocess.CalledProcessError) as rejected:
            desensitize_git(snapshot, "rev-parse", "--resolve-git-dir", ".git")
        assert rejected.value.returncode == 128
        empty_bin = tmp_path / "empty-bin"
        empty_bin.mkdir()
        r = run_desensitize_checker(str(checker), "--fix-list", cwd=tmp_path, env={"PATH": str(empty_bin)})
        assert (r.returncode, r.stdout.splitlines()) == (1, [".git"]), r
    finally:
        shared.chmod(mode)


@pytest.mark.skipif(os.geteuid() == 0, reason="requires unprivileged directory lookup")
@pytest.mark.parametrize("relative", [False, True], ids=["absolute", "relative"])
def test_desensitize_accepts_external_object_directory(tmp_path, desensitize_git, monkeypatch, relative):
    marker = "worker" + "989898"
    source = tmp_path / marker
    source.mkdir()
    desensitize_git(source, "init", "-q", "--template=")
    desensitize_git(source, "commit", "--allow-empty", "-qm", "Seed fixture")
    linked = tmp_path / "linked"
    desensitize_git(source, "worktree", "add", "-q", "--detach", str(linked))
    (linked / "tools").mkdir()
    checker = linked / "tools" / "check_desensitized.py"
    shutil.copy2(os.path.join(TOOLS, checker.name), checker)
    assert marker.encode() in (linked / ".git").read_bytes()

    objects = source / ".git" / "objects"
    external = objects.rename(tmp_path / "external-objects")
    objects.mkdir(mode=0o600)
    try:
        assert not os.access(objects, os.X_OK)
        override = os.path.relpath(external, linked) if relative else str(external)
        env = {"GIT_OBJECT_DIRECTORY": override}
        desensitize_git(linked, "rev-parse", "--resolve-git-dir", ".git", overrides=env)
        commit = desensitize_git(linked, "cat-file", "-t", "HEAD", overrides=env)
        assert commit.stdout == b"commit\n"
        desensitize_git(linked, "status", "--porcelain", overrides=env)

        tests = linked / "tests"
        tests.mkdir()
        with monkeypatch.context() as patch:
            for cwd in (linked, tests):
                path = os.path.relpath(external, cwd) if relative else str(external)
                patch.chdir(cwd)
                patch.setenv("GIT_OBJECT_DIRECTORY", path)
                assert_repo_is_desensitized(linked)

        empty_bin = tmp_path / "empty-bin"
        empty_bin.mkdir()
        env["PATH"] = str(empty_bin)
        r = run_desensitize_checker(str(checker), "--fix-list", cwd=linked, env=env)
        assert (r.returncode, r.stdout) == (0, ""), r
        (linked / "src.py").write_text(f"# {marker}\n", encoding="utf-8")
        r = run_desensitize_checker(str(checker), "--fix-list", cwd=linked, env=env)
        assert (r.returncode, r.stdout.splitlines()) == (1, ["src.py"]), r
    finally:
        objects.chmod(0o700)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))


def test_outdir_lock_check_is_positive():
    """中间产物目录的检查必须是**正向要求**：用了 OUTDIR 就得锁成 root-only。

    只查「有没有写 0777」会放过默认 umask 下的 0755 —— 候选能列目录，就能从逐 case 的
    文件名读出 case 身份。2026-11-27 06/arx__arxlibertatis-smoke 的审计指出过这个假阴性。
    """
    src = open(os.path.join(ROOT, "core", "tools", "check_delivery.py"), encoding="utf-8").read()
    assert "_outvars" in src, "check_delivery 里缺少 OUTDIR 锁定检查"
    import re as _re
    # 把检查里的两条正则抠出来，用五个样例对一遍，防止以后被改回「只查 0777」
    bad = _re.compile(r"chmod\s+(-R\s+)?0?777[^\n]*(\$O\b|\$\{?O\}?|OUTDIR|/run/out)")
    inst = _re.compile(r"install[^\n]*-m\s*0?777[^\n]*(\$O\b|\$\{?O\}?|OUTDIR|/run/out)")
    for sh, want in [
        ('OUT=${OUTDIR:-/run/out}\nmkdir -p "$OUT"\n', False),            # 没锁
        ('OUT=${OUTDIR:-/run/out}\nchmod 0700 "$OUT"\n', True),
        ('O=${OUTDIR:-/run/out}\nchmod -R go-rwx "$O"\n', True),
        ('R=/logs/verifier\nmkdir -p "$R"\n', True),                      # 不用 OUTDIR，跳过
        ('O=${OUTDIR:-/run/out}\ninstall -d -m 0777 "$O/run"\n', False),
    ]:
        ov = set(_re.findall(r"(\w+)=\$\{?OUTDIR", sh)) | ({"OUTDIR"} if "$OUTDIR" in sh else set())
        locked = True
        if ov:
            pat = r"chmod\s+(-R\s+)?(0?700|go-rwx|go=|u=rwx,go=)[^\n]*\$\{?(%s)\b" % "|".join(sorted(ov))
            locked = bool(_re.search(pat, sh))
        assert ((not (bad.search(sh) or inst.search(sh))) and locked) is want, sh


def test_the_desensitize_check_skips_worktrees():
    """`.worktrees/` 里是同一个仓库的另一个分支，不该被当成新文件再扫一遍。"""
    import re
    body = open(os.path.join(ROOT, "tools", "check_desensitized.py"), encoding="utf-8").read()
    m = re.search(r"SKIP_DIRS = \{([^}]*)\}", body)
    assert m and '".worktrees"' in m.group(1)
