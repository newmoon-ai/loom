#!/usr/bin/env python3
"""rollout.py <pkg_dir> [--model M] [--attempts N] [--batch NAME] [--timeout S] [--max-turns N] [--concurrency N]

Let a model solve one task in its own cleanroom container, then grade the submission with grade_fresh.py, and write
the training-ready layout documented in docs/ROLLOUT-FORMAT.md:

    $P/rollouts/<batch>/<iid>/<model>/attempt<N>/{instruction.md,transcript.jsonl,stderr.txt,submission.tar.gz,
                                                  grade.json,meta.json}
    $P/rollouts/<batch>/index.jsonl     one row per attempt

Fixed, so attempts stay comparable (docs/ROLLOUT-FORMAT.md):
  * the solver is the non-root `agent` (D16: root ignores mode bits and would read the 0111 reference);
    the three identity facts are verified per attempt and recorded -- a readable reference marks the row unusable;
  * the prompt is prompts/solver/INSTRUCTION.md, the same for every task, stored verbatim with the attempt;
  * --network host, because 合成机 itself has no internet (measured) and the model endpoint is on the host;
  * grading is grade_fresh.py, the same grader the delivery gate uses, never the official CLI (see EVIDENCE.md §3).
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid

CODE = os.path.dirname(os.path.abspath(__file__))
P = os.environ.get("P", "$LOOM_ROOT")
DOCKER = os.environ.get("LOOM_DOCKER", "docker")
WS = "/workspace"
_lock = threading.Lock()


def sh(*args, timeout=600, check=False):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError("%s -> rc=%d\n%s" % (" ".join(args[:5]), r.returncode, (r.stdout + r.stderr)[-1500:]))
    return r


def tree_sha256(path):
    """Content digest of the delivered package, minus the image tar: pins which version of the task was solved."""
    h = hashlib.sha256()
    for d, dirs, fs in os.walk(path):
        dirs[:] = sorted(x for x in dirs if x not in ("images", "__pycache__"))
        for f in sorted(fs):
            fp = os.path.join(d, f)
            h.update(os.path.relpath(fp, path).encode())
            with open(fp, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
    return h.hexdigest()


def parse_transcript(path):
    """Steps, api calls, tokens and how the session ended, from the CLI's stream-json.

    Usage is summed per assistant message, not from the `result` event: an attempt killed at the time limit never
    emits a result, and those are exactly the attempts whose cost we need in order to size training data.
    """
    # output_tokens stays None unless the backend reports it: this server reports 0 per message and only gives an
    # aggregate in the `result` event, which a timed-out attempt never emits. Recording 0 there would read as
    # "produced nothing". assistant_chars is the honest size proxy for SFT accounting.
    out = {"steps": 0, "api_calls": 0, "input_tokens": 0, "output_tokens": None, "cache_read_tokens": 0,
           "tool_calls": 0, "assistant_chars": 0, "ended": "no_result", "num_turns": None, "cli_secs": None,
           "last_text": ""}
    try:
        fh = open(path, errors="replace")
    except OSError:
        return out
    with fh:
        for ln in fh:
            try:
                e = json.loads(ln)
            except Exception:
                continue
            t = e.get("type")
            if t == "assistant":
                out["steps"] += 1
                msg = e.get("message") or {}
                u = msg.get("usage") or {}
                if u:
                    out["api_calls"] += 1
                    out["input_tokens"] += u.get("input_tokens") or 0
                    out["cache_read_tokens"] += (u.get("cache_read_input_tokens") or 0)
                    if u.get("output_tokens"):  # this backend reports 0 here; stays None unless really reported
                        out["output_tokens"] = (out["output_tokens"] or 0) + u["output_tokens"]
                for c in msg.get("content", []) if isinstance(msg.get("content"), list) else []:
                    if c.get("type") == "tool_use":
                        out["tool_calls"] += 1
                        out["assistant_chars"] += len(json.dumps(c.get("input") or {}, ensure_ascii=False))
                    elif c.get("type") == "text" and c.get("text", "").strip():
                        out["assistant_chars"] += len(c["text"])
                        out["last_text"] = c["text"].strip()[-2000:]
            elif t == "result":
                out["ended"] = "result" if e.get("subtype") == "success" else (e.get("subtype") or "result")
                out["num_turns"] = e.get("num_turns")
                out["cli_secs"] = round((e.get("duration_ms") or 0) / 1000)
                tot = {}
                for v in (e.get("model_usage_since_last_result") or {}).values():
                    for k in ("inputTokens", "outputTokens", "cacheReadInputTokens"):
                        tot[k] = tot.get(k, 0) + (v.get(k) or 0)
                if tot.get("outputTokens"):
                    out["output_tokens"] = tot["outputTokens"]
                if tot.get("inputTokens") and not out["input_tokens"]:
                    out["input_tokens"] = tot["inputTokens"]
                    out["cache_read_tokens"] = tot.get("cacheReadInputTokens") or 0
    return out


def identity_probe(cid):
    """Red line 2 / D16, checked inside the very container this attempt runs in."""
    r = sh(DOCKER, "exec", "-u", "agent", "-w", WS, cid, "bash", "-c",
           "{ touch .loom_probe && rm -f .loom_probe && echo CAN_WRITE; }; test -x ./executable && echo CAN_EXEC; "
           "cat ./executable >/dev/null 2>&1 && echo CAN_READ || echo CANNOT_READ", timeout=120)
    got = r.stdout.split()
    return {"solver_user": "agent", "workspace_writable": "CAN_WRITE" in got,
            "reference_executable": "CAN_EXEC" in got,
            "reference_readable_by_solver": "CAN_READ" in got}


def one_attempt(pkg, iid, image, model, a, n, out_root, cli, pkg_sha):
    d = os.path.join(out_root, iid, model, "attempt%d" % n)
    os.makedirs(d, exist_ok=True)
    instruction = open(os.path.join(CODE, "..", "prompts", "solver", "INSTRUCTION.md")).read()
    open(os.path.join(d, "instruction.md"), "w").write(instruction)
    cname = "loom-solve-%s-%d-%s" % (re.sub(r"[^a-z0-9]+", "-", iid.lower())[:40], n, uuid.uuid4().hex[:6])
    meta = {"instance_id": iid, "model": model, "attempt": n, "batch": os.path.basename(out_root),
            "image": image, "pkg_sha256": pkg_sha, "grader": "grade_fresh", "cli": cli,
            "timeout_sec": a.timeout, "max_turns": a.max_turns, "network": "host (合成机 has no internet)",
            "started": time.strftime("%F %T")}
    t0 = time.time()
    sh(DOCKER, "rm", "-f", cname)
    sh(DOCKER, "run", "-d", "--name", cname, "--network", "host", "--cpus", str(a.cpus),
       "-v", "%s:/usr/local/bin/claude:ro" % cli, "--entrypoint", "sleep", image, "infinity", check=True)
    try:
        meta.update(identity_probe(cname))
        if meta["reference_readable_by_solver"] or not meta["workspace_writable"]:
            # the image breaks red line 2: a solver here would be root, or could read the reference
            meta["ended"] = "image_unfit"
            meta["note"] = "solver identity check failed; the attempt was not run (D16)"
            json.dump(meta, open(os.path.join(d, "meta.json"), "w"), indent=1)
            return meta
        sh(DOCKER, "exec", cname, "bash", "-c",
           "mkdir -p /logs/home && chown -R agent:agent /logs && install -o agent -g agent -m 0644 /dev/null /logs/instruction.md")
        sh(DOCKER, "cp", os.path.join(d, "instruction.md"), "%s:/logs/instruction.md" % cname, check=True)
        env = {"HOME": "/logs/home", "IS_SANDBOX": "1", "ANTHROPIC_BASE_URL": a.model_url,
               "ANTHROPIC_API_KEY": "sk-local-Loom", "ANTHROPIC_MODEL": model,
               "ANTHROPIC_SMALL_FAST_MODEL": model, "ANTHROPIC_DEFAULT_HAIKU_MODEL": model,
               "ANTHROPIC_DEFAULT_SONNET_MODEL": model, "ANTHROPIC_DEFAULT_OPUS_MODEL": model,
               "CLAUDE_CODE_SUBAGENT_MODEL": model, "CLAUDE_CODE_MAX_CONTEXT_TOKENS": str(a.max_context),
               "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(a.max_output), "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "75",
               "API_TIMEOUT_MS": "3600000", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
               "DISABLE_AUTOUPDATER": "1", "DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1",
               "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1", "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS": "1",
               "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"}
        # The prompt goes in on stdin: a 94 KB-median instruction on the command line blew past the kernel's
        # argument limit in the other rollout runner and the agent silently never started.
        agent = ("cd %s && claude -p --model %s --dangerously-skip-permissions "
                 "--disallowedTools ScheduleWakeup CronCreate CronDelete RemoteTrigger PushNotification Monitor "
                 "--max-turns %d --output-format stream-json --verbose "
                 "< /logs/instruction.md > /logs/transcript.jsonl 2> /logs/stderr.txt; echo $? > /logs/rc"
                 % (WS, model, a.max_turns))
        cmd = [DOCKER, "exec", "-u", "agent", "-w", WS]
        for k, v in env.items():
            cmd += ["-e", "%s=%s" % (k, v)]
        cmd += [cname, "bash", "-lc", agent]
        timed_out = False
        try:
            subprocess.run(cmd, capture_output=True, text=True, timeout=a.timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            sh(DOCKER, "exec", cname, "bash", "-c", "pkill -u agent -f '[c]laude' || true", timeout=120)
        for f in ("transcript.jsonl", "stderr.txt"):
            sh(DOCKER, "cp", "%s:/logs/%s" % (cname, f), os.path.join(d, f), timeout=900)
        # the submission is the agent's codebase: everything in /workspace except the reference it was handed
        sh(DOCKER, "exec", cname, "bash", "-c",
           "cd %s && tar czf /logs/submission.tar.gz --exclude=./executable --exclude=./.git ." % WS, timeout=900)
        sh(DOCKER, "cp", "%s:/logs/submission.tar.gz" % cname, os.path.join(d, "submission.tar.gz"), timeout=900)
        meta["timeout_hit"] = timed_out
        meta.update(parse_transcript(os.path.join(d, "transcript.jsonl")))
        if timed_out:
            meta["ended"] = "timeout"
    finally:
        # Only throw the container away once the attempt's artefacts are safely on disk. A silent `docker cp`
        # failure would otherwise lose a whole agent-hour of work with the container.
        got = [f for f in ("transcript.jsonl", "submission.tar.gz")
               if os.path.exists(os.path.join(d, f)) and os.path.getsize(os.path.join(d, f)) > 0]
        if len(got) == 2:
            sh(DOCKER, "rm", "-f", cname)
        else:
            meta["container_kept"] = cname
            meta["note"] = "artefacts incomplete (%s); container kept for recovery" % ",".join(got)
            print("WARNING %s: kept container %s, missing artefacts" % (d, cname))

    sub = os.path.join(d, "submission.tar.gz")
    has_compile = False
    if os.path.exists(sub):
        r = sh("tar", "tzf", sub, timeout=300)
        has_compile = any(x.strip() in ("./compile.sh", "compile.sh") for x in r.stdout.splitlines())
    meta["has_compile_sh"] = has_compile
    try:  # from the package, so `passed=0/330` reads correctly even for an attempt that produced nothing
        _tj = json.load(open(os.path.join(pkg, "tasks", iid, "tests.json")))["branches"]
        meta["active_tests"] = sum(len(v["tests"]) - len(v.get("ignored_tests") or [])
                                   for v in _tj.values() if not v.get("ignored"))
        meta["n_branches"] = sum(1 for v in _tj.values() if not v.get("ignored"))
    except Exception:
        pass
    if not has_compile:
        meta["ended"] = meta.get("ended") if meta.get("ended") in ("timeout",) else "no_submission"
        meta["score"] = 0.0
        meta["passed"] = 0
    else:
        g = sh(sys.executable, os.path.join(CODE, "grade_fresh.py"), pkg, sub, "--arm", "rollout",
               "--out", d, "--cpus", str(a.cpus), timeout=a.grade_timeout)
        open(os.path.join(d, "grade.log"), "w").write(g.stdout + g.stderr)
        gp = os.path.join(d, "rollout.json")
        if os.path.exists(gp):
            os.replace(gp, os.path.join(d, "grade.json"))
            gj = json.load(open(os.path.join(d, "grade.json")))
            meta["score"] = gj.get("score")
            meta["passed"] = gj.get("passed")
            meta["active_tests"] = gj.get("active_tests")
            meta["n_branches"] = len(gj.get("branches") or {})
            meta["compile_rc"] = next((s.get("returncode") for s in gj.get("log", []) if s.get("step") == "compile"), None)
            meta["executable_matches_reference"] = gj.get("executable_matches_reference")
        else:
            meta["score"] = None
            meta["grade_error"] = (g.stdout + g.stderr)[-600:]
    meta["secs"] = round(time.time() - t0)
    meta["ended_at"] = time.strftime("%F %T")
    json.dump(meta, open(os.path.join(d, "meta.json"), "w"), indent=1)
    row = {k: meta.get(k) for k in ("batch", "instance_id", "model", "attempt", "score", "passed", "active_tests",
                                    "n_branches", "steps", "tool_calls", "api_calls", "input_tokens",
                                    "output_tokens", "cache_read_tokens", "assistant_chars", "secs", "ended",
                                    "timeout_hit",
                                    "has_compile_sh", "compile_rc", "image", "pkg_sha256", "grader", "solver_user",
                                    "reference_readable_by_solver")}
    row["dir"] = os.path.relpath(d, out_root)
    with _lock:
        with open(os.path.join(out_root, "index.jsonl"), "a") as fh:
            fh.write(json.dumps(row) + "\n")
    print("%s %s attempt%d: score=%s passed=%s/%s steps=%s secs=%s ended=%s" % (
        iid, model, n, meta.get("score"), meta.get("passed"), meta.get("active_tests"), meta.get("steps"),
        meta["secs"], meta.get("ended")))
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pkg")
    ap.add_argument("--model", default=os.environ.get("LOOM_MODEL", "<model-id>"))
    ap.add_argument("--model-url", default=os.environ.get("LOOM_MODEL_URL", "http://<model-url>"))
    ap.add_argument("--attempts", type=int, default=1)
    ap.add_argument("--batch", default=time.strftime("%Y%m%d-%H%M%S"))
    ap.add_argument("--timeout", type=int, default=14400, help="wall clock for the agent, seconds (4 h like repoQA)")
    ap.add_argument("--grade-timeout", type=int, default=7200)
    ap.add_argument("--max-turns", type=int, default=900)
    ap.add_argument("--max-context", type=int, default=262144)
    ap.add_argument("--max-output", type=int, default=32000)
    ap.add_argument("--cpus", type=int, default=8)
    ap.add_argument("--concurrency", type=int, default=1)
    a = ap.parse_args()

    pkg = os.path.abspath(a.pkg)
    iid = sorted(os.listdir(os.path.join(pkg, "tasks")))[0]
    org = os.environ.get("LOOM_ORG", "Loom")
    image = "%s/%s:task_cleanroom_v6" % (org, iid.replace("__", "_1776_"))
    r = sh(DOCKER, "image", "inspect", image, "--format", "{{.Id}}")
    if r.returncode != 0:
        print("image %s not in this daemon" % image)
        return 2
    image_id = r.stdout.strip()
    cli = os.environ.get("LOOM_CLI", os.path.join(P, "bin", "claude"))
    out_root = os.path.join(P, "rollouts", a.batch)
    os.makedirs(out_root, exist_ok=True)
    pkg_sha = tree_sha256(pkg)
    print("task %s | image %s | model %s | %d attempt(s) | batch %s" % (iid, image_id[:19], a.model, a.attempts, a.batch))

    todo = list(range(1, a.attempts + 1))
    if a.concurrency <= 1:
        for n in todo:
            one_attempt(pkg, iid, image, a.model, a, n, out_root, cli, pkg_sha)
    else:
        ths = []
        for n in todo:
            t = threading.Thread(target=one_attempt, args=(pkg, iid, image, a.model, a, n, out_root, cli, pkg_sha))
            t.start(); ths.append(t)
            while sum(1 for x in ths if x.is_alive()) >= a.concurrency:
                time.sleep(5)
        for t in ths:
            t.join()
    print("index: %s" % os.path.join(out_root, "index.jsonl"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
