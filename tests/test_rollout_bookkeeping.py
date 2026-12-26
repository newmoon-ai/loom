# -*- coding: utf-8 -*-
"""盲解的记账：判据那一侧（valid）和解题者那一侧（agent_end）分开记，三种「没量到真分数」的情况
都要落在字段上，不靠事后读日志猜。

来处（2026-12-02 质检，54 次盲解）：
  * 09/umka：判据写了 reward.txt=1，但把 /logs/verifier 改成了 root 0700，宿主账号读不到 ⇒
    verify.sh 落到 else 分支 ⇒ 记成 missing_reward。一道被解出的题在账上成了「没量到」。
  * 10/vstgui：agent 进程跑到 455 秒中途没了（trace 停在一次编译里，没有 result 事件），
    判据照常判了半截工作区 ⇒ 有效 0 分 ⇒ 被当成「这题做不出来」。
  * librime-lua 等 4 条撞了 500 轮上限，和「做不出来」混在一起。
  * index.jsonl 里 output_tokens 全是 0：流式 assistant 消息自带的 output_tokens 就是 0。
交付前盲解（blind_solve.sh）调的是同一套 rollout.py，这些错会直接变成 BLIND-SUSPECT 误报。
"""
import importlib.util
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "core", "tools")


def _rollout():
    spec = importlib.util.spec_from_file_location("rollout_t", os.path.join(TOOLS, "rollout.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _trace(tmp_path, events):
    p = tmp_path / "trace.jsonl"
    p.write_text("".join(json.dumps(e) + "\n" for e in events))
    return str(p)


ASSIST = {"type": "assistant", "message": {"usage": {"input_tokens": 100, "output_tokens": 0},
                                           "content": [{"type": "tool_use", "name": "Bash"}]}}


# ---- 解题者这一侧怎么结束的 ----------------------------------------------------------

def test_a_clean_finish_is_completed(tmp_path):
    r = _rollout()
    t = r.parse_trace(_trace(tmp_path, [ASSIST, {"type": "result", "subtype": "success"}]))
    assert r.classify_agent_end(t, truncated=False) == "completed"


def test_hitting_max_turns_is_its_own_end(tmp_path):
    r = _rollout()
    t = r.parse_trace(_trace(tmp_path, [ASSIST, {"type": "result", "subtype": "error_max_turns"}]))
    assert r.classify_agent_end(t, truncated=False) == "max_turns"


def test_a_trace_without_a_result_event_is_a_dead_agent_not_a_zero(tmp_path):
    """vstgui 的形状：几百条事件之后戛然而止，没有 result。"""
    r = _rollout()
    t = r.parse_trace(_trace(tmp_path, [ASSIST, ASSIST, {"type": "tool_progress"}]))
    assert t["result_seen"] is False
    assert r.classify_agent_end(t, truncated=False) == "agent_died"


def test_our_own_timeout_is_not_a_dead_agent(tmp_path):
    r = _rollout()
    t = r.parse_trace(_trace(tmp_path, [ASSIST]))
    assert r.classify_agent_end(t, truncated=True) == "agent_timeout"


def test_other_cli_errors_are_agent_errors(tmp_path):
    r = _rollout()
    t = r.parse_trace(_trace(tmp_path, [ASSIST, {"type": "result", "subtype": "error_during_execution"}]))
    assert r.classify_agent_end(t, truncated=False) == "agent_error"


def test_output_tokens_come_from_the_result_event_when_streaming_reports_zero(tmp_path):
    r = _rollout()
    t = r.parse_trace(_trace(tmp_path, [ASSIST, ASSIST,
                                        {"type": "result", "subtype": "success",
                                         "usage": {"output_tokens": 21837}}]))
    assert t["output_tokens"] == 21837 and t["tool_calls"] == 2


def test_rollout_reads_the_exit_evidence_before_the_container_goes():
    body = open(os.path.join(TOOLS, "rollout.py"), encoding="utf-8").read()
    i_read, i_rm = body.index("meta.update(read_agent_exit(c))"), body.index('sh(DOCKER, "rm", "-f", c)\n        else')
    assert i_read < i_rm
    assert '"agent_end"' in body and "classify_agent_end(meta, truncated)" in body


# ---- 判据那一侧：分数写了但读不到 ------------------------------------------------------

def test_verify_recovers_a_root_only_reward_instead_of_calling_it_missing():
    body = open(os.path.join(TOOLS, "verify.sh"), encoding="utf-8").read()
    i_fix = body.index('docker exec -u 0 "$C" chown -R "$(id -u):$(id -g)" /logs/verifier')
    i_read = body.index('elif [ -s "$R/reward.txt" ]')
    assert i_fix < i_read                                   # 先还给宿主账号，再读分
    assert "reason=reward_unreadable" in body               # 还不回来有自己的原因码
    assert "access=root_only" in body                       # 还回来了也留痕（判据违反了 /logs 归属契约）
    # 正常路径的输出行不变：别的工具按 key=value 解析，但别让每一行都多一个字段
    assert 'echo "reward=$(tr -d \' \\n\' < "$R/reward.txt") valid=1 reason= rc=$RC"' in body


# ---- 交付前盲解怎么标 ----------------------------------------------------------------

def _blind(tmp_path, row, env=None):
    """用假 rollout.py 跑 blind_solve.sh：假 rollout 记下自己的参数、写一行给定的 index.jsonl。"""
    P = tmp_path / "camp"
    (P / "lines" / "x" / "gates").mkdir(parents=True)
    pkg = P / "lines" / "x" / "work" / "out" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "task.toml").write_text('[task]\nname = "t"\n')
    core = tmp_path / "core2"
    (core / "tools").mkdir(parents=True)
    for fn in os.listdir(TOOLS):
        if fn != "rollout.py":
            try:
                os.symlink(os.path.join(TOOLS, fn), core / "tools" / fn)
            except OSError:
                pass
    argv_file = tmp_path / "argv.json"
    (core / "tools" / "rollout.py").write_text(
        "import json,os,sys\n"
        "json.dump(sys.argv,open(%r,'w'))\n"
        "o=sys.argv[sys.argv.index('--out')+1]\n"
        "os.makedirs(o,exist_ok=True)\n"
        "row=json.loads(%r)\n"
        "if row: open(os.path.join(o,'index.jsonl'),'w').write(json.dumps(row)+'\\n')\n"
        % (str(argv_file), json.dumps(row)))
    e = dict(os.environ, P=str(P), LOOM_ROOT=str(P), LOOM_CORE=str(core),
             LOOM_ADAPTER=os.path.join(ROOT, "adapters", "01-bugfix"), LOOM_PY=sys.executable,
             LOOM_SOLVE_MODEL="m", LOOM_SOLVE_URL="http://x")
    e.update(env or {})
    r = subprocess.run(["bash", os.path.join(TOOLS, "blind_solve.sh"), str(pkg), "blind-t"],
                       capture_output=True, text=True, env=e)
    j = P / "lines" / "x" / "gates" / "blind-t-blind.json"
    return (r, json.load(open(j, encoding="utf-8")) if j.exists() else None,
            json.load(open(argv_file)) if argv_file.exists() else None)


def test_a_real_zero_from_a_finished_agent_is_still_a_fairness_suspect(tmp_path):
    r, j, _ = _blind(tmp_path, {"reward": 0.0, "valid": True, "agent_end": "completed", "secs": 900})
    assert r.returncode == 0, r.stderr[-800:]
    assert j["flag"] == "suspect-unfair" and "blind=suspect-unfair" in r.stdout


def test_a_dead_agent_is_not_a_fairness_suspect(tmp_path):
    r, j, _ = _blind(tmp_path, {"reward": 0.0, "valid": True, "agent_end": "agent_died",
                                "agent_rc": 137, "agent_oom_kills": 3, "secs": 455})
    assert j["flag"] == "agent-died" and j["agent_rc"] == 137 and j["agent_oom_kills"] == 3
    assert "suspect" not in r.stdout


def test_an_unreadable_reward_is_not_measured_not_unfair(tmp_path):
    r, j, _ = _blind(tmp_path, {"reward": None, "valid": False, "invalid_reason": "reward_unreadable"})
    assert j["flag"] == "not-measured" and "reward_unreadable" in j["why"]
    assert "suspect" not in r.stdout


def test_running_out_of_turns_is_capped_not_unfair(tmp_path):
    r, j, _ = _blind(tmp_path, {"reward": 0.0, "valid": True, "agent_end": "max_turns", "secs": 4422})
    assert j["flag"] == "capped"


def test_no_result_at_all_is_not_measured(tmp_path):
    r, j, _ = _blind(tmp_path, {})
    assert j["state"] == "no-result" and j["flag"] == "not-measured"


def test_old_rows_without_agent_end_still_work(tmp_path):
    """旧格式的行没有 agent_end：ended 缺省按正常收尾算，ended=error 按 agent 中途没了算。"""
    _, j, _ = _blind(tmp_path, {"reward": 0.0, "valid": True, "secs": 1200})
    assert j["flag"] == "suspect-unfair"
    _, j2, _ = _blind(tmp_path / "b", {"reward": 0.0, "valid": True, "ended": "error", "secs": 1200})
    assert j2["flag"] == "agent-died"


def test_the_agent_gets_its_own_time_limit_inside_the_outer_one(tmp_path):
    """外层 timeout 只是兜底：解题者的时限要传进 rollout，否则 rollout 会在写结果之前被杀。"""
    _, _, argv = _blind(tmp_path, {"reward": 1.0, "valid": True, "agent_end": "completed", "secs": 3000},
                        env={"LOOM_SOLVE_TIMEOUT": "1234"})
    assert argv[argv.index("--agent-timeout") + 1] == "1234"


def test_delivery_routes_not_measured_away_from_the_fairness_event():
    body = open(os.path.join(TOOLS, "deliver.sh"), encoding="utf-8").read()
    i_nm = body.index("blind=not-measured*|blind=agent-died*)")
    seg = body[i_nm:body.index("\n", body.index("loom_event", i_nm))]
    assert "BLIND-NOMEASURE" in seg and "BLIND-SUSPECT" not in seg


def test_the_arms_gate_warns_when_the_judge_took_over_the_score_channel():
    """判据改 /logs/verifier 归属 = 契约违反。它不改判决，但必须出现在闸门文本里 —— 留痕没人看等于没留。"""
    import os
    body = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             "core", "tools", "run_arms.py"), encoding="utf-8").read()
    # measure 把标记带进 reason
    assert 'if kv.get("access") == "root_only":' in body
    assert '"access=root_only"' in body
    # 闸门结尾报 WARN，且不改 verdict 本身
    i_warn = body.index('WARN 判据改了 /logs/verifier 的归属')
    i_verdict = body.index('print("verdict=%s%s"')
    assert i_warn < i_verdict
    assert 'rooted = sorted(' in body


def _controlled_solve(tmp_path):
    """Run the real controller and CLI transport against a scripted Docker executable."""
    from pathlib import Path

    core = tmp_path / "core"
    tools = core / "tools"
    tools.mkdir(parents=True)
    for name in ("env.sh", "pkg_fp.sh", "rollout.py", "blind_solve.sh", "harbor.sh"):
        (tools / name).symlink_to(Path(TOOLS) / name)
    (tools / "ensure_image.sh").write_text("exit 0\n")
    (tools / "slot.sh").write_text('shift 2\nexec "$@"\n')
    (tools / "verify.sh").write_text(
        'test "$(cat "$2/answer")" = correct || exit 1\necho "reward=1 valid=1 reason="\n')
    line = tmp_path / "line"
    pkg = line / "work" / "out" / "pkg"
    (pkg / "environment").mkdir(parents=True)
    (line / "gates").mkdir()
    (pkg / "environment" / "IMAGE.json").write_text('{"id":"test-image"}')
    # Exercise a prompt larger than the stdin pipe and the exec argument limit.
    (pkg / "instruction.md").write_text("Solve this task.\n" + "题面\n" * 20000, encoding="utf-8")
    (pkg / "task.toml").write_text('[task]\nname="controlled"\n[agent]\ntimeout_sec=60\n')
    live = tmp_path / "live"
    live.mkdir()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker = fake_bin / "docker"
    docker.write_text("#!" + sys.executable + "\n" + r'''
import io
import json
import os
import shlex
import shutil
from pathlib import Path
import subprocess
import sys
import tarfile
import time

root = Path(os.environ["CONTROLLED_DOCKER"])
mode = os.environ["CONTROLLED_MODE"]
op, *args = sys.argv[1:]
containers = [f for f in root.glob("id-*") if f.name[3:].isdecimal()]
if op == "run":
    if mode == "start-failed":
        sys.exit("Error: No such image")
    sequence = len(containers) + 1
    cid = f"id-{sequence}"
    (root / cid).write_text(args[args.index("--name") + 1])
    print(cid)
elif op == "inspect":
    cid = next(f.name for f in containers if f.read_text() == args[-1])
    container_id, running, started = cid, True, "original"
    loss = root / (cid + ".loss")
    if loss.exists():
        with (root / (cid + ".checks")).open("a") as f:
            f.write("check\n")
        if mode == "replacement":
            container_id = "different-id"
        elif mode in ("stopped", "stopped-archive"):
            running = False
        elif mode == "restarted":
            started = "changed"
        else:
            if mode == "hung":
                time.sleep(30)
            if mode == "recovers":
                loss.unlink()
            sys.exit("Error: No such container")
    print(json.dumps([{"Id": container_id, "State": {"Running": running, "StartedAt": started}}]))
elif op == "exec" and " && claude -p " in args[-1]:
    cid = next(arg for arg in args if arg.startswith("id-"))
    workspace = root / (cid + ".workspace")
    workspace.mkdir()
    prefix, launch = args[-1].split(" && claude -p ", 1)
    assert prefix == "cd /workspace"
    invocation, redirect = launch.split(" < /logs/instruction.md", 1)
    assert redirect == "; echo $? > /logs/rc"
    command = ("cd %s && claude -p %s < %s; echo $? > %s" %
               (shlex.quote(str(workspace)), invocation, shlex.quote(str(root / (cid + ".instruction"))),
                shlex.quote(str(root / (cid + ".rc")))))
    os.environ["CONTROLLED_CONTAINER"] = cid
    os.execvp("bash", ["bash", "-c", command])
elif op == "exec" and args[-2:-1] == ["-c"] and args[-1].startswith("for request in "):
    cid = args[2]
    if mode == "execution-loss" and (root / (cid + ".exec-down")).exists():
        sys.exit("original execution channel disconnected")
    remote = "/logs/rollout-tools"
    local = str(root / (cid + ".gate"))
    result = subprocess.run(["sh", "-c", args[-1].replace(remote, local)], capture_output=True, text=True)
    print(result.stdout.replace(local, remote), end="")
    print(result.stderr, end="", file=sys.stderr)
    sys.exit(result.returncode)
elif op == "exec" and args[-2:-1] == ["touch"]:
    cid = args[2]
    (root / (cid + ".gate") / Path(args[-1]).parent.name / "allow").touch()
elif op == "exec" and args[-1] == "/logs/rc":
    print((root / (args[0] + ".rc")).read_text(), end="")
elif op == "exec" and "tar czf" in args[-1]:
    if "/second" in args[-1] and mode == "artifact-loss" and args[0] == "id-1":
        (root / (args[0] + ".loss")).touch()
        time.sleep(60)
elif op == "exec" and args[0].startswith("-"):
    if "id -u" in args[-1]:
        assert any(f.read_text() == args[2] for f in containers)
        print("1000\nWRITABLE")
    elif "/logs/rollout-tools" in args[-1]:
        (root / (args[2] + ".gate")).mkdir()
elif op == "cp" and args[-1].endswith(":/logs/instruction.md"):
    cid = args[-1].split(":")[0]
    shutil.copyfile(args[0], root / (cid + ".instruction"))
elif op == "cp":
    cid = args[0].split(":")[0]
    cached = root / (cid + ".cached.tar.gz")
    if cached.exists():
        shutil.copyfile(cached, args[-1])
        sys.exit(0)
    if (root / (cid + ".loss")).exists():
        sys.exit("Error: No such container")
    with tarfile.open(args[-1], "w:gz") as archive:
        answer = (root / (cid + ".answer")).read_bytes()
        member = tarfile.TarInfo("answer")
        member.size = len(answer)
        archive.addfile(member, io.BytesIO(answer))
'''.lstrip())
    docker.chmod(0o755)
    cli = fake_bin / "claude"
    cli.write_text("#!" + sys.executable + "\n" + r'''
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import time

root = Path(os.environ["CONTROLLED_DOCKER"])
mode = os.environ["CONTROLLED_MODE"]
cid = os.environ["CONTROLLED_CONTAINER"]
args = sys.argv[1:]
assert "--input-format" not in args
assert sys.stdin.read() == "Solve this task.\n" + "题面\n" * 20000
settings = json.loads(args[args.index("--settings") + 1])
hook, = settings["hooks"]["PreToolUse"][0]["hooks"]
assert hook["type"] == "command"
hook_command = hook["command"].replace("/logs/rollout-tools", str(root / (cid + ".gate")))
def emit(**message):
    print(json.dumps(message), flush=True)
should_lose = mode in ("missing", "replacement", "stopped", "restarted", "recovers", "hung", "idle",
                       "stopped-archive", "broken-archive") and cid == "id-1"
for i in range(2):
    tid = str(i)
    emit(type="assistant", message={"content": [{"type": "tool_use", "name": "Bash", "id": tid}]})
    dispatch = subprocess.run(hook_command, input=json.dumps({"tool_use_id": tid}),
                              shell=True, text=True, capture_output=True)
    assert dispatch.returncode == 0, dispatch.stderr
    if dispatch.stdout:
        decision = json.loads(dispatch.stdout)
        if decision.get("continue") is False:
            sys.exit(0)
        assert decision.get("hookSpecificOutput", {}).get("permissionDecision") != "deny"
    with (root / (cid + ".calls")).open("a") as f:
        f.write(tid + "\n")
    cmd = "echo 'Error: No such container' >&2; exit 1" if i == 0 else "printf correct"
    shell = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True)
    emit(type="user", message={"content": [{"type": "tool_result", "tool_use_id": tid,
          "is_error": shell.returncode != 0, "content": shell.stderr or shell.stdout}]})
    if i == 0 and should_lose:
        cached = root / (cid + ".cached.tar.gz")
        if mode == "stopped-archive":
            with tarfile.open(cached, "w:gz") as archive:
                candidate = tarfile.TarInfo("last-candidate")
                candidate.size = len(b"partial answer")
                archive.addfile(candidate, io.BytesIO(b"partial answer"))
        elif mode == "broken-archive":
            cached.write_bytes(b"unfinished archive")
        (root / (cid + ".loss")).touch()
        if mode == "idle":
            time.sleep(60)
    if i == 0 and mode == "execution-loss":
        (root / (cid + ".exec-down")).touch()
        break
    if i == 0 and mode == "hook-stop":
        (root / (cid + ".gate") / "stopped").touch()
        break
    if i == 1:
        (root / (cid + ".answer")).write_text(shell.stdout)
emit(type="result", subtype="success")
'''.lstrip())
    cli.chmod(0o755)
    date = fake_bin / "date"
    date.write_text("#!/bin/sh\necho 20261210000000\n")
    date.chmod(0o755)
    env = dict(os.environ, PATH=str(fake_bin) + os.pathsep + os.environ["PATH"],
               LOOM_PY=sys.executable, LOOM_CORE=str(core), LOOM_ROOT=str(tmp_path), P=str(tmp_path),
               LOOM_ADAPTER=os.path.join(ROOT, "adapters", "01-bugfix"),
               LOOM_SOLVE_MODEL="m", LOOM_SOLVE_URL="http://model.test",
               LOOM_SOLVE_OUT=str(tmp_path / "solve"), CONTROLLED_DOCKER=str(live))
    return tools, line, pkg, live, env


def _run_controlled(tmp_path, mode, *, harbor=False):
    tools, line, pkg, live, env = _controlled_solve(tmp_path)
    env["CONTROLLED_MODE"] = mode
    if mode == "artifact-loss":
        with (pkg / "task.toml").open("a") as f:
            f.write('[[artifacts]]\nsource="/workspace"\n[[artifacts]]\nsource="/second"\n')
    if harbor:
        cmd = ["bash", str(tools / "harbor.sh"), "rollout", str(pkg)]
    else:
        cmd = [sys.executable, str(tools / "rollout.py"), str(pkg), "--attempts", "1",
               "--model", "m", "--model-url", "http://model.test", "--out", str(tmp_path / "solve")]
    result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
    records = sorted((tmp_path / "solve").rglob("result.json"))
    return result, records, live, line


def test_container_loss_stops_dispatch_within_the_recovery_budget(tmp_path):
    for mode in ("missing", "stopped", "replacement", "restarted", "hung", "idle"):
        _, records, live, _ = _run_controlled(tmp_path / mode, mode)
        row = json.loads(records[0].read_text())
        assert row["invalid_reason"] == "container_lost" and row["tool_calls"] == 1
        assert (live / "id-1.calls").read_text().splitlines() == ["0"]
        assert (live / "id-1.checks").read_text().splitlines() == ["check"] * 3


def test_same_live_session_can_resume_after_a_transient_inspect_failure(tmp_path):
    _, records, live, _ = _run_controlled(tmp_path, "recovers")
    row = json.loads(records[0].read_text())
    assert row["valid"] and row["reward"] == 1
    assert (live / "id-1.calls").read_text().splitlines() == ["0", "1"]
    assert (live / "id-1.checks").read_text().splitlines() == ["check"]


def test_the_tool_hook_stops_the_session_without_host_approval(tmp_path):
    r = _rollout()
    sleep = tmp_path / "sleep"
    sleep.write_text("#!/bin/sh\nexit 0\n")
    sleep.chmod(0o755)
    cmd = r.TOOL_HOOK.replace(r.TOOL_GATE, str(tmp_path))
    result = subprocess.run(["bash", "-c", cmd], input="{}", text=True, capture_output=True,
                            timeout=5, env=dict(os.environ, PATH=str(tmp_path) + os.pathsep + os.environ["PATH"]))
    result.check_returncode()
    reply = json.loads(result.stdout)
    assert reply["continue"] is False
    assert reply["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert (tmp_path / "stopped").exists()


def test_execution_loss_is_unmeasured_even_if_inspect_and_cli_exit_look_healthy(tmp_path):
    for mode, detail in [("execution-loss", "original execution channel disconnected"),
                         ("hook-stop", "Original tool session could not be continued")]:
        _, records, live, _ = _run_controlled(tmp_path / mode, mode)
        row = json.loads(records[0].read_text())
        assert row["valid"] is False and row["reward"] is None
        assert row["invalid_reason"] == "container_lost" and row["tool_calls"] == 1
        assert detail in row["execution_error"]
        assert (live / "id-1.calls").read_text().splitlines() == ["0"]
        assert not (records[0].parent / "submission").exists()


def test_loss_is_indexed_without_container_logs_or_submission(tmp_path):
    result, records, _, _ = _run_controlled(tmp_path, "missing")
    row = json.loads(records[0].read_text())
    assert row["valid"] is False and row["reward"] is None
    assert "No such container" in row["execution_error"]
    assert row["tool_calls"] == 1 and row["agent_end"] == "container_lost"
    assert not (records[0].parent / "submission").exists()
    trace = (records[0].parent / "trace.jsonl").read_text()
    assert '"type": "tool_result"' in trace
    assert json.loads((tmp_path / "solve" / "index.jsonl").read_text()) == row
    assert "valid 0/1  mean reward n/a" in result.stdout


def test_loss_during_collection_keeps_the_last_complete_archive(tmp_path):
    import tarfile

    _, records, _, _ = _run_controlled(tmp_path, "artifact-loss")
    row = json.loads(records[0].read_text())
    assert row["valid"] is False and row["reward"] is None and row["tool_calls"] == 2
    with tarfile.open(records[0].parent / "artifact-0.tar.gz") as archive:
        assert archive.extractfile("answer").read() == b"correct"
    assert not (records[0].parent / "artifact-1.tar.gz").exists()


def test_harbor_retries_container_loss_without_reusing_same_second_records(tmp_path):
    result, records, live, line = _run_controlled(tmp_path, "missing", harbor=True)
    first, second = [json.loads(path.read_text()) for path in records]
    assert first["invalid_reason"] == "container_lost" and first["reward"] is None
    assert second["valid"] and second["reward"] == 1
    assert (live / "id-1.calls").read_text().splitlines() == ["0"]
    assert (live / "id-2.calls").read_text().splitlines() == ["0", "1"]
    summaries = [json.loads(path.read_text()) for path in sorted((line / "gates").glob("*-blind.json"))]
    assert [s["flag"] for s in summaries] == ["not-measured", "easy"]
    assert summaries[0]["execution_error"] == "Error: No such container"
    assert summaries[0]["out"] != summaries[1]["out"]
    assert "重试一次" in result.stdout


def test_retry_retains_the_original_archive_without_scoring_it(tmp_path):
    import tarfile

    _, records, _, _ = _run_controlled(tmp_path, "stopped-archive", harbor=True)
    first, second = [json.loads(p.read_text()) for p in records]
    assert first["valid"] is False and first["reward"] is None
    assert second["valid"] is True and second["reward"] == 1
    with tarfile.open(records[0].parent / "recovered-artifact.tar.gz") as archive:
        assert archive.extractfile("last-candidate").read() == b"partial answer"
    assert not (records[0].parent / "submission").exists()


def test_loss_does_not_publish_an_unverifiable_candidate_archive(tmp_path):
    _, records, _, _ = _run_controlled(tmp_path, "broken-archive")
    row = json.loads(records[0].read_text())
    assert row["valid"] is False and row["reward"] is None
    assert not list(records[0].parent.glob("recovered-artifact*"))


def test_repeated_blind_tag_uses_a_fresh_summary_even_without_a_batch_index(tmp_path):
    from pathlib import Path

    tools, line, pkg, _, env = _controlled_solve(tmp_path)
    cmd = ["bash", str(tools / "blind_solve.sh"), str(pkg), "same-tag"]
    summary = line / "gates" / "same-tag-blind.json"
    first = subprocess.run(cmd, env=dict(env, CONTROLLED_MODE="healthy"),
                           capture_output=True, text=True, timeout=15)
    assert first.returncode == 0, first.stderr
    old = json.loads(summary.read_text())
    second = subprocess.run(cmd, env=dict(env, CONTROLLED_MODE="start-failed"),
                            capture_output=True, text=True, timeout=15)
    assert second.returncode == 0, second.stderr
    new = json.loads(summary.read_text())
    assert old["valid"] is True and old["reward"] == 1
    assert new["valid"] is False and new["reward"] is None
    assert new["flag"] == "not-measured" and new["invalid_reason"] == "image_missing"
    assert old["out"] != new["out"] and not (Path(new["out"]) / "index.jsonl").exists()
    assert json.loads((Path(old["out"]) / "blind.json").read_text()) == old


def test_a_shell_failure_with_docker_diagnostic_is_still_a_tool_result(tmp_path):
    _, records, live, _ = _run_controlled(tmp_path, "healthy")
    row = json.loads(records[0].read_text())
    assert row["valid"] and row["reward"] == 1 and row["agent_end"] == "completed"
    assert (live / "id-1.calls").read_text().splitlines() == ["0", "1"]
    trace = [json.loads(line) for line in (records[0].parent / "trace.jsonl").read_text().splitlines()]
    result, = [b for e in trace if e["type"] == "user" for b in e["message"]["content"] if b["is_error"]]
    assert result["content"] == "Error: No such container\n"
