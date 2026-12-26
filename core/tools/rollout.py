#!/usr/bin/env python3
"""rollout.py <题包> [--model M] [--attempts N] [--out DIR] [--batch NAME] [--concurrency K]

跑一次（或 N 次）解题，然后判分。10 类共用这一个，因为判分统一走 verify.sh —— 它只认一个 0–1 的数。

一次尝试做的事，顺序是固定的：
  1. 用题包记下的镜像 id 起一个容器（id 不是 tag）
  2. 身份自检：解题者必须是非 root、工作区可写、声明过不可读的东西确实读不到。不过关就不跑 ——
     跑了也是废数据，还会让人以为「这题大家都做不出来」
  3. 题面从 stdin 喂进去；每次工具派发前核验解题容器，原始轨迹实时写在宿主机
  4. 超时就只杀 agent 进程，产物照收
  5. 按 task.toml 的 artifacts 收产物，**产物落盘之后才删容器**
  6. 调 verify.sh 判分，把 reward/invalid 原样收进来
  7. 写一行摊平的 result.json，并追加到批次的 index.jsonl

字段分组照 Inspect AI 的日志结构（身份 / 过程 / 结果 / 统计 / 状态），terminated 和 truncated 分开
（照 OpenEnv）：做完了和被截断，在训练数据里必须分得清。

两个轴，别混（2026-12-02）：
  * `valid` / `invalid_reason` 记录是否量到了分数。运行时容器失联、判据没跑成或分数读不出来均为未测。
  * `agent_end` 只管**解题者这一侧是怎么结束的**：
        completed      CLI 正常收尾（result 事件 subtype=success）
        max_turns      撞了 --max-turns（result 事件 subtype=error_max_turns）
        agent_timeout  撞了 agent 时限，被我们杀掉
        agent_error    CLI 自己报错收尾（其它 result subtype）
        agent_died     trace 里没有 result 事件、也不是我们杀的：进程中途没了（OOM、崩溃、被外部杀）
    只有 `valid and agent_end == "completed"` 的 0 分才是「交了答案、判 0」。其余几种的分数照记，
    但它们量的是「半截工作区」，不能拿去说「这题不公平 / 这题太难」。
    来处：2026-12-02 质检，54 次盲解里 vstgui 跑到 455 秒 agent 进程中途没了（trace 停在一次编译里，
    没有 result 事件），却被记成有效 0；librime-lua 等 4 条撞了 500 轮上限，和「做不出来」混在一起。
"""
import argparse
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

CODE = os.path.dirname(os.path.abspath(__file__))
DOCKER = "docker"
CONTAINER_CHECK_TIMEOUT = 2
TOOL_POLL_INTERVAL = 0.5
TOOL_GATE = "/logs/rollout-tools"
TOOL_HOOK = rf"""
cat >/dev/null
if request=$(mktemp -d {TOOL_GATE}/request.XXXXXXXXXX); then
    for ((i = 0; i < 80; i++)); do
        [ ! -f "$request/allow" ] || exit 0
        sleep 0.25
    done
fi
: > {TOOL_GATE}/stopped
printf '%s\n' '{{"continue":false,"stopReason":"Rollout could not confirm the original tool session","hookSpecificOutput":{{"hookEventName":"PreToolUse","permissionDecision":"deny"}}}}'
"""
RECOVERY_CHECKS = 3
RECOVERY_DELAY = 0.5


def sh(*a, **kw):
    kw.setdefault("capture_output", True)
    kw.setdefault("text", True)
    kw.setdefault("timeout", 600)
    try:
        return subprocess.run(list(a), **kw)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(a, 124, "", "timeout")


class ContainerLost(Exception):
    pass


class AgentSession:
    """Interactive Claude CLI session bound to the container created by this attempt."""

    def __init__(self, name, container_id):
        self.name = name
        self.container_id = container_id
        self.started_at = None
        self.tool_calls = 0

    def container_error(self):
        r = sh(DOCKER, "inspect", "--type", "container", self.name, timeout=CONTAINER_CHECK_TIMEOUT)
        if r.returncode != 0:
            return (r.stderr or "").strip() or "docker inspect exited %d" % r.returncode
        try:
            container, = json.loads(r.stdout)
            state = container["State"]
            started_at = state["StartedAt"]
            if (container["Id"] == self.container_id and state["Running"] is True
                    and not state.get("Paused") and not state.get("Restarting")
                    and self.started_at in (None, started_at)):
                self.started_at = started_at
                return None
            return "original container identity or running state changed: %s %s" % (
                container["Id"], state.get("Status", state["Running"]))
        except (KeyError, TypeError, ValueError):
            return "docker inspect returned no usable container state"

    def check_container(self, *gate_args):
        # A failed inspect and a failed gate exec consume the same recovery budget.
        # Neither check restarts the container or replays the model's tool command.
        for check in range(RECOVERY_CHECKS):
            error = self.container_error()
            if error is None:
                if not gate_args:
                    return
                r = sh(DOCKER, "exec", "-u", "agent", self.container_id, *gate_args,
                       timeout=CONTAINER_CHECK_TIMEOUT)
                if r.returncode == 0:
                    return r.stdout
                error = (r.stderr or "").strip() or "tool gate exited %d" % r.returncode
            if check + 1 < RECOVERY_CHECKS:
                time.sleep(RECOVERY_DELAY)
        raise ContainerLost(error)

    def run(self, cmd, d, timeout):
        self.check_container()
        deadline = time.monotonic() + timeout
        pending_requests = ('for request in %s/request.*; do '
                            '[ -d "$request" ] && [ ! -e "$request/allow" ] && printf "%%s\n" "$request"; '
                            'done; if [ ! -d %s ] || [ -e %s/stopped ]; then '
                            'echo "Original tool session could not be continued" >&2; exit 1; fi'
                            % (TOOL_GATE, TOOL_GATE, TOOL_GATE))
        with (open(os.path.join(d, "trace.jsonl"), "wb") as trace,
              open(os.path.join(d, "stderr.txt"), "wb") as err,
              subprocess.Popen(cmd, stdout=trace, stderr=err) as proc):
            try:
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return True
                    try:
                        rc = proc.wait(timeout=min(TOOL_POLL_INTERVAL, remaining))
                    except subprocess.TimeoutExpired:
                        for request in self.check_container("sh", "-c", pending_requests).splitlines():
                            if not re.fullmatch(re.escape(TOOL_GATE) + r"/request\.[a-zA-Z0-9]{10}", request):
                                continue
                            if time.monotonic() >= deadline:
                                return True
                            self.check_container("touch", request + "/allow")
                            self.tool_calls += 1
                        continue

                    if rc != 0:
                        with open(err.name, "rb") as diagnostic:
                            diagnostic.seek(max(0, os.fstat(diagnostic.fileno()).st_size - 1000))
                            detail = diagnostic.read().decode(errors="replace").strip()
                        # Preserve the exec diagnostic even if inspecting the container now fails too.
                        try:
                            self.check_container()
                        except ContainerLost as exc:
                            detail = "%s (%s)" % (detail, exc)
                        raise ContainerLost("docker exec exited %d: %s" % (rc, detail))
                    # A clean CLI exit still needs a working execution channel. The hook
                    # can have asked Claude to stop while its container remained running.
                    self.check_container("sh", "-c", pending_requests)
                    return False
            finally:
                if proc.poll() is None:
                    proc.kill()

    def collect(self, *args, timeout=900):
        """Check the original exec channel during slow archive creation or transfer."""
        deadline = time.monotonic() + timeout
        with (tempfile.TemporaryFile() as err,
              subprocess.Popen([DOCKER, *args], stdout=subprocess.DEVNULL, stderr=err) as proc):
            try:
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return subprocess.CompletedProcess(args, 124, "", "timeout")
                    try:
                        rc = proc.wait(timeout=min(1, remaining))
                    except subprocess.TimeoutExpired:
                        self.check_container("true")
                        continue
                    err.seek(max(0, err.tell() - 1000))
                    return subprocess.CompletedProcess(args, rc, "", err.read().decode(errors="replace"))
            finally:
                if proc.poll() is None:
                    proc.kill()


def record_result(d, out_root, meta):
    meta["ended_at"] = time.strftime("%F %T")
    with open(os.path.join(d, "result.json"), "w") as f:
        json.dump(meta, f, indent=1)
    with open(os.path.join(out_root, "index.jsonl"), "a") as f:
        f.write(json.dumps(meta, ensure_ascii=False) + "\n")
    print("%s attempt%d reward=%s valid=%s agent_end=%s %s" % (
        meta["task_id"], meta["attempt"], meta["reward"], meta["valid"], meta["agent_end"],
        meta["invalid_reason"] or ""))


def read_pkg(pkg):
    t = tomllib.load(open(os.path.join(pkg, "task.toml"), "rb"))
    img = json.load(open(os.path.join(pkg, "environment", "IMAGE.json")))
    loom = t.get("loom", {})
    return {
        "image": img.get("id") or img.get("image_id"),
        "task_id": t.get("task", {}).get("name") or os.path.basename(pkg.rstrip("/")),
        "judge": loom.get("judge", "ratio"),
        "category": loom.get("category", ""),
        "subtype": loom.get("subtype", ""),
        "language": loom.get("language", []),
        "repo": loom.get("repo", ""),
        "commit": loom.get("commit", ""),
        "ws": loom.get("workspace", "/workspace"),
        "agent_timeout": int(float(t.get("agent", {}).get("timeout_sec", 28800))),
        "verifier_timeout": int(float(t.get("verifier", {}).get("timeout_sec", 1800))),
        "agent_net": (t.get("environment", {}) or {}).get("network_mode", "no-network"),
        "cpus": (t.get("environment", {}) or {}).get("cpus", 2),
        "mem": (t.get("environment", {}) or {}).get("memory_mb", 4096),
        "artifacts": t.get("artifacts", [{"source": loom.get("workspace", "/workspace")}]),
        "attempts": int(loom.get("attempts", 5)),
    }


def identity_probe(c, ws, hidden):
    """解题者视角的自检。oracle 拿满分证明不了这些：要证明的是他**不能**做什么。"""
    script = ("id -u; test -w %s && echo WRITABLE; sudo -n true 2>/dev/null && echo SUDO; "
              "for f in %s; do test -r $f && echo READABLE:$f; done" % (ws, " ".join(hidden) or "/nonexistent"))
    out = sh(DOCKER, "exec", "-u", "agent", c, "bash", "-lc", script).stdout
    return {"solver_uid": (out.split("\n") or ["?"])[0].strip(),
            "workspace_writable": "WRITABLE" in out,
            "passwordless_sudo": "SUDO" in out,
            "readable_hidden": [l.split(":", 1)[1] for l in out.splitlines() if l.startswith("READABLE:")]}


def parse_trace(path, *, completed_tools=False):
    """用量按每条 assistant 消息累加。只读最后那个 result 事件会漏掉被杀掉的尝试 —— 它根本没有 result。

    但流式输出里每条 assistant 消息带的 output_tokens 是 0（实测 2026-11-30 那批 54 次盲解，
    index.jsonl 里 output_tokens 全是 0，而 result 事件里是两万多）。所以有 result 事件时，
    output_tokens 取两者里大的那个；没有 result 事件（被杀掉的尝试）就只能用累加值。
    """
    m = {"steps": 0, "tool_calls": 0, "api_calls": 0, "input_tokens": 0, "output_tokens": 0,
         "cache_read_tokens": 0, "ended": "error", "result_seen": False}
    if not os.path.exists(path):
        return m
    completed = set()
    for line in open(path, errors="replace"):
        try:
            e = json.loads(line)
        except Exception:
            continue
        if not isinstance(e, dict):
            continue
        if e.get("type") == "assistant":
            m["steps"] += 1
            m["api_calls"] += 1
            u = (e.get("message") or {}).get("usage") or {}
            m["input_tokens"] += u.get("input_tokens", 0) or 0
            m["output_tokens"] += u.get("output_tokens", 0) or 0
            m["cache_read_tokens"] += u.get("cache_read_input_tokens", 0) or 0
            for b in (e.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    m["tool_calls"] += 1
        elif completed_tools and e.get("type") == "user":
            for b in (e.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_result" and isinstance(b.get("tool_use_id"), str):
                    completed.add(b["tool_use_id"])
        elif e.get("type") == "result":
            m["result_seen"] = True
            m["ended"] = "complete" if e.get("subtype") == "success" else str(e.get("subtype"))
            ru = e.get("usage") or {}
            m["output_tokens"] = max(m["output_tokens"], ru.get("output_tokens", 0) or 0)
    if completed_tools:
        m["tool_calls"] = len(completed)
    return m


def classify_agent_end(trace, truncated):
    """解题者这一侧是怎么结束的。判据那一侧（valid）另算，见文件头。"""
    if truncated:
        return "agent_timeout"
    if not trace.get("result_seen"):
        return "agent_died"
    if trace.get("ended") == "complete":
        return "completed"
    if trace.get("ended") == "error_max_turns":
        return "max_turns"
    return "agent_error"


def read_agent_exit(c):
    """agent 收尾时留下的两样证据，删容器之前读：CLI 的退出码（/logs/rc）和容器内存 cgroup 的 OOM 杀进程次数。
    agent_died 的时候靠它们说清是 OOM（137 + oom_kill>0）还是别的 —— 不然只能事后翻日志猜。"""
    out = {"agent_rc": None, "agent_oom_kills": None}
    r = sh(DOCKER, "exec", c, "cat", "/logs/rc", timeout=CONTAINER_CHECK_TIMEOUT)
    s = (r.stdout or "").strip()
    if r.returncode == 0 and re.fullmatch(r"-?\d+", s):
        out["agent_rc"] = int(s)
    r = sh(DOCKER, "exec", c, "sh", "-c",
           "cat /sys/fs/cgroup/memory.events /sys/fs/cgroup/memory/memory.oom_control 2>/dev/null", timeout=CONTAINER_CHECK_TIMEOUT)
    k = re.search(r"^oom_kill\s+(\d+)", r.stdout or "", re.M)
    if k:
        out["agent_oom_kills"] = int(k.group(1))
    return out


def retain_container_archive(container_id, out):
    """Keep an archive already on disk, including from a stopped original container."""
    with tempfile.TemporaryDirectory(dir=out) as staging:
        partial = os.path.join(staging, "artifact.tar.gz")
        copied = sh(DOCKER, "cp", "%s:/logs/art.tar.gz" % container_id, partial,
                    timeout=CONTAINER_CHECK_TIMEOUT)
        if copied.returncode != 0 or os.path.islink(partial) or not os.path.isfile(partial):
            return
        gzip_check = sh("gzip", "-t", partial, timeout=CONTAINER_CHECK_TIMEOUT)
        if gzip_check.returncode != 0:
            return
        tar_check = sh("tar", "-tzf", partial, capture_output=False, stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE, timeout=CONTAINER_CHECK_TIMEOUT)
        if tar_check.returncode == 0:
            os.replace(partial, os.path.join(out, "recovered-artifact.tar.gz"))


def one_attempt(pkg, p, model, n, out_root, a):
    d = os.path.join(out_root, p["task_id"].replace("/", "__"), model, "attempt%d" % n)
    os.makedirs(d, exist_ok=True)
    inst = open(os.path.join(pkg, "instruction.md")).read()
    open(os.path.join(d, "instruction.md"), "w").write(inst)
    c = "%s-solve-%s-%d-%s" % (os.environ.get("LOOM_CPREFIX", "loom"),
                               re.sub(r"[^a-z0-9]+", "-", p["task_id"].lower())[:36], n, uuid.uuid4().hex[:6])
    meta = {"task_id": p["task_id"], "category": p["category"], "subtype": p["subtype"], "language": p["language"],
            "repo": p["repo"], "commit": p["commit"], "model": model, "attempt": n,
            "batch": os.path.basename(out_root), "image_id": p["image"], "cli": a.cli,
            "agent_timeout_sec": p["agent_timeout"], "max_turns": a.max_turns,
            "network": p["agent_net"], "started": time.strftime("%F %T"),
            "format_version": "loom-1", "rollout_schema": "loom-1"}
    t0 = time.time()
    # agent 的网络 != 任务声明的网络。任务说 no-network 指的是「解题时没有外网」，
    # 而 harness 必须够得到模型服务；判分容器才是真的 --network none。
    net = os.environ.get("LOOM_AGENT_NET", "bridge")
    sh(DOCKER, "rm", "-f", c)
    r = sh(DOCKER, "run", "-d", "--init", "--name", c, "--network", net, "--cpus", str(p["cpus"]),
           "--memory", "%dm" % p["mem"], "-v", "%s:/usr/local/bin/claude:ro" % a.cli,
           "--entrypoint", "sleep", p["image"], "infinity")
    if r.returncode != 0:
        # 这里原先把**任何** `docker run` 失败都标成 `image_missing`，而真实原因在 stderr 里。
        # 2026-12-05 的代价：我为此两次去查镜像（甚至改了 blind_solve 去装镜像），
        # 而第二次的 `ensure.log` 明写 `image present` —— 真因是两边用了不同的 daemon。
        # 名字不对会把人引到错的地方，所以按 stderr 分类。
        _e = (r.stderr or "").lower()
        _why = ("image_missing" if "no such image" in _e else
                "network_missing" if "network" in _e and "not found" in _e else
                "name_conflict" if "already in use" in _e else
                "no_space" if "no space left" in _e else
                "container_start_failed")
        meta.update(valid=False, invalid_reason=_why, detail=r.stderr[:300])
        json.dump(meta, open(os.path.join(d, "result.json"), "w"), indent=1)
        return meta
    session = AgentSession(c, r.stdout.strip())
    archives = []
    got = False
    try:
        # Keep the startup identity probe on the named container used by docker run.
        meta.update(identity_probe(c, p["ws"], a.hidden))
        c = session.container_id
        if meta["passwordless_sudo"] or not meta["workspace_writable"] or meta["readable_hidden"]:
            meta.update(valid=False, invalid_reason="image_unfit",
                        detail="solver identity probe failed; the attempt was not run")
            json.dump(meta, open(os.path.join(d, "result.json"), "w"), indent=1)
            return meta
        # 必须以 root 做：成品镜像的默认用户就是 agent，而镜像里可能已经有一个 root 的 /logs
        # （2026-11-30 实测：目录没建成、agent 一步没跑，错误却出现在最后收产物那一步）。
        # 只给 /logs 本身和 home，/logs/verifier 不动。
        mk = sh(DOCKER, "exec", "-u", "0", c, "bash", "-lc",
                "mkdir -p /logs/home %s && chown agent:agent /logs /logs/home %s && "
                "install -o agent -g agent -m 0644 /dev/null /logs/instruction.md" % (TOOL_GATE, TOOL_GATE))
        if mk.returncode != 0:
            meta.update(valid=False, invalid_reason="image_unfit", detail=("/logs 建不起来：" + (mk.stderr or ""))[:300])
            json.dump(meta, open(os.path.join(d, "result.json"), "w"), indent=1)
            return meta
        copy = sh(DOCKER, "cp", os.path.join(d, "instruction.md"), "%s:/logs/instruction.md" % c)
        if copy.returncode != 0:
            session.check_container()
            raise ContainerLost((copy.stderr or "").strip() or "could not send the instruction to the container")
        url = a.model_url
        if net == "bridge" and ("127.0.0.1" in url or "localhost" in url):
            gw = sh(DOCKER, "network", "inspect", "bridge", "--format",
                    "{{(index .IPAM.Config 0).Gateway}}").stdout.strip()
            if gw:
                url = url.replace("127.0.0.1", gw).replace("localhost", gw)
        meta["model_url_host"] = url.split("//")[-1]
        meta["agent_network"] = net
        # 声明了 no-network 的任务，agent 容器真能出外网就是环境没配对：这次测量作废，不许当成绩记
        probe = sh(DOCKER, "exec", c, "python3", "-c",
                   "import socket;s=socket.socket();s.settimeout(2);"
                   "s.connect(('1.1.1.1',443));print('OPEN')")
        meta["network_detected"] = "OPEN" in (probe.stdout or "")
        if meta["network_detected"] and p["agent_net"] != "public":
            meta.update(valid=False, invalid_reason="network_detected",
                        detail="任务声明断网，但 agent 容器能出外网")
            json.dump(meta, open(os.path.join(d, "result.json"), "w"), indent=1)
            sh(DOCKER, "rm", "-f", c)
            return meta
        env = {"HOME": "/logs/home", "IS_SANDBOX": "1",
               "ANTHROPIC_BASE_URL": url, "ANTHROPIC_API_KEY": a.model_key,
               "ANTHROPIC_MODEL": model, "ANTHROPIC_SMALL_FAST_MODEL": model,
               "ANTHROPIC_DEFAULT_HAIKU_MODEL": model, "ANTHROPIC_DEFAULT_SONNET_MODEL": model,
               "ANTHROPIC_DEFAULT_OPUS_MODEL": model, "CLAUDE_CODE_SUBAGENT_MODEL": model,
               "CLAUDE_CODE_MAX_CONTEXT_TOKENS": str(a.max_context),
               "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(a.max_output),
               "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": str(a.autocompact),
               "API_TIMEOUT_MS": "3600000", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
               "DISABLE_AUTOUPDATER": "1", "DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1",
               "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1", "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS": "1",
               "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"}
        # 镜像里可能带着构建期的代理变量（实测：指向一个早就不在的代理），CLI 会照着走，连不上模型服务 ——
        # 样子是「agent 一步没动就结束」。解题容器唯一该连的就是上面那个地址。
        env.update({k: "" for k in ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")})
        env.update(no_proxy="*", NO_PROXY="*")
        # PATH 以镜像自己的为准（工具链常在 /opt 下），上面那份只是兜底。
        ip = sh(DOCKER, "image", "inspect", "-f", "{{range .Config.Env}}{{println .}}{{end}}", p["image"]).stdout
        ip = [x[5:] for x in (ip or "").splitlines() if x.startswith("PATH=")]
        if ip and ip[0]:
            env["PATH"] = ip[0]
        # 题面从普通 stdin 读取。显式 PreToolUse 钩子请求宿主在原容器中放行工具。
        settings = {"hooks": {"PreToolUse": [{"hooks": [
            {"type": "command", "command": shlex.join(["bash", "-c", TOOL_HOOK]), "timeout": 25}
        ]}]}}
        agent = ("cd %s && claude -p --model %s --dangerously-skip-permissions --max-turns %d "
                 "--output-format stream-json --verbose --settings %s "
                 "--disallowedTools ScheduleWakeup CronCreate CronDelete RemoteTrigger PushNotification Monitor "
                 "< /logs/instruction.md; echo $? > /logs/rc"
                 % (shlex.quote(p["ws"]), shlex.quote(model), a.max_turns, shlex.quote(json.dumps(settings))))
        cmd = [DOCKER, "exec", "-u", "agent", "-w", p["ws"]]
        for k, v in env.items():
            cmd += ["-e", "%s=%s" % (k, v)]
        cmd += [c, "bash", "-lc", agent]
        truncated = session.run(cmd, d, p["agent_timeout"])
        if truncated:
            session.check_container()
            sh(DOCKER, "exec", c, "bash", "-lc", "pkill -u agent -f '[c]laude' || true", timeout=120)
        meta.update(read_agent_exit(c))

        # 当一项产物可完整解包时才保留该归档，后续收集失败时仍能查阅。
        sub = os.path.join(d, "submission")
        os.makedirs(sub, exist_ok=True)
        for i, art in enumerate(p["artifacts"]):
            src = art["source"] if isinstance(art, dict) else art
            excl = " ".join("--exclude=%s" % e for e in (art.get("exclude") or [])) if isinstance(art, dict) else ""
            # A disjoint rerun may have writable files under a read-only
            # attempt directory. Stage privately and keep failures recoverable.
            staging = d
            if not os.access(d, os.W_OK):
                staging = tempfile.mkdtemp(prefix="loom-artifact-")
                meta.setdefault("recovery_dirs", []).append(staging)
            archive = os.path.join(staging, "artifact-%d.tar.gz" % i)
            partial = archive + ".partial"
            try:
                tar = session.collect("exec", c, "bash", "-lc",
                                      "cd %s && tar czf /logs/art.tar.gz %s ." % (src, excl))
                if tar.returncode == 0:
                    tar = session.collect("cp", "%s:/logs/art.tar.gz" % c, partial)
                if tar.returncode == 0:
                    tar = sh("tar", "-C", sub, "-xzf", partial)
                if tar.returncode != 0:
                    try:
                        session.check_container("true")
                    except ContainerLost as exc:
                        detail = (tar.stderr or "").strip()
                        raise ContainerLost("%s (%s)" % (detail, exc) if detail else str(exc)) from exc
                    meta.update(parse_trace(os.path.join(d, "trace.jsonl")))
                    meta.update(valid=False, reward=None, invalid_reason="artifact_collection_failed",
                                detail=(tar.stderr or "")[-1000:], truncated=truncated, terminated=False,
                                container_kept=c,
                                agent_end=classify_agent_end(meta, truncated), secs=round(time.time() - t0))
                    record_result(d, out_root, meta)
                    return meta
                os.replace(partial, archive)
                archives.append(archive)
            finally:
                if os.path.exists(partial):
                    os.remove(partial)
        got = True
    except ContainerLost as exc:
        meta.update(parse_trace(os.path.join(d, "trace.jsonl"), completed_tools=True))
        meta.update(valid=False, reward=None, invalid_reason="container_lost", execution_error=str(exc),
                    agent_end="container_lost", truncated=True, terminated=False,
                    tool_calls=max(meta["tool_calls"], session.tool_calls),
                    secs=round(time.time() - t0), container_kept=c)
        record_result(d, out_root, meta)
        # 只碰原容器。断开 exec 客户端后再尝试终止仍留在容器内的 CLI。
        sh(DOCKER, "exec", c, "bash", "-lc", "pkill -u agent -f '[c]laude' || true",
           timeout=CONTAINER_CHECK_TIMEOUT)
        retain_container_archive(c, d)
        return meta
    finally:
        # 产物落盘之后才删容器。收集不完整时保留容器及已落盘的归档。
        if got:
            sh(DOCKER, "rm", "-f", c)
        else:
            meta["container_kept"] = c
            print("WARNING %s: artefacts incomplete, kept container %s" % (d, c))

    for archive in archives:
        os.remove(archive)
    for staging in meta.pop("recovery_dirs", []):
        os.rmdir(staging)
    meta.update(parse_trace(os.path.join(d, "trace.jsonl")))
    meta["truncated"] = truncated
    meta["terminated"] = (not truncated) and meta.get("ended") == "complete"
    meta["agent_end"] = classify_agent_end(meta, truncated)
    meta["secs"] = round(time.time() - t0)
    # 判分：统一走 verify.sh，它只回一行 reward=.. valid=.. reason=..
    v = sh("bash", os.path.join(CODE, "verify.sh"), pkg, os.path.join(d, "submission"),
           "--out", os.path.join(d, "verifier"), timeout=max(1800, p["verifier_timeout"] + 900))
    line = (v.stdout or "").strip().splitlines()[-1] if v.stdout else ""
    kv = dict(re.findall(r"(\w+)=([^\s]*)", line))
    meta["reward"] = float(kv["reward"]) if kv.get("reward") else None
    meta["valid"] = kv.get("valid") == "1"
    meta["invalid_reason"] = kv.get("reason") or None
    if kv.get("access"):
        # 判据把 /logs/verifier 收成了宿主账号读不进去的样子，分数是经容器里的 root 读回来的（见 verify.sh 第 5 步）
        meta["reward_access"] = kv["access"]
    meta["verifier_line"] = line
    record_result(d, out_root, meta)
    return meta


def mean_reward(rows):
    if not rows:
        return "n/a"
    return "%.4f" % (sum(r["reward"] for r in rows) / len(rows))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pkg")
    ap.add_argument("--model", default=os.environ.get("LOOM_MODEL", ""))
    ap.add_argument("--model-url", default=os.environ.get("LOOM_MODEL_URL", ""))
    ap.add_argument("--model-key", default=os.environ.get("LOOM_MODEL_KEY", "sk-local-Loom"))
    ap.add_argument("--cli", default=os.environ.get("LOOM_CLI", "claude"))
    ap.add_argument("--attempts", type=int, default=0, help="默认用 task.toml 里 [loom].attempts")
    ap.add_argument("--out", default="")
    ap.add_argument("--batch", default=time.strftime("%Y%m%d-%H%M"))
    ap.add_argument("--concurrency", type=int, default=1)
    ap.add_argument("--max-turns", type=int, default=500)
    ap.add_argument("--agent-timeout", type=int, default=0,
                    help="agent 时限上限（秒）；0 = 用 task.toml 的 [agent].timeout_sec。外层另有总时限时必须给，"
                         "否则 rollout 会在写出 result.json 之前被外层杀掉，留下一个没人删的容器")
    ap.add_argument("--max-context", type=int, default=int(os.environ.get("LOOM_CTX", "262144")))
    ap.add_argument("--max-output", type=int, default=int(os.environ.get("LOOM_MAX_OUTPUT", "32000")))
    ap.add_argument("--autocompact", type=int, default=int(os.environ.get("LOOM_AUTOCOMPACT", "75")))
    ap.add_argument("--hidden", nargs="*", default=[], help="解题者必须读不到的路径，用来做身份自检")
    a = ap.parse_args()
    # 外层（blind_solve.sh 的 timeout）发 SIGTERM 时让 finally 照常跑：产物没收齐就按原规矩保留容器，
    # 但会打印 WARNING 和容器名 —— 而不是悄无声息地死掉、留一个谁也不知道的容器。
    # 真正的修法是 --agent-timeout：解题者先到自己的时限，外层 timeout 只剩兜底。
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    pkg = os.path.abspath(a.pkg)
    p = read_pkg(pkg)
    if a.agent_timeout and a.agent_timeout < p["agent_timeout"]:
        p["agent_timeout"] = a.agent_timeout
    # 成品镜像随包交付：在一台新机器上第一次跑，先装进本地 docker 并核对 id
    ens = sh("bash", os.path.join(CODE, "ensure_image.sh"), pkg, timeout=3600)
    if ens.returncode != 0:
        print("镜像装不进来，停止：" + (ens.stdout or "")[-200:] + (ens.stderr or "")[-200:])
        return 2
    # 同一个镜像在经典存储里的 id 是 config digest、在 containerd 存储里是 manifest digest。
    # 题包记的那个在这台机器上不一定叫得出来，用 ensure_image 核对内容之后给出的本地 id。
    m = re.search(r"^RESOLVED (\S+)", ens.stdout or "", re.M)
    if m:
        p["image"] = m.group(1)
    n_att = a.attempts or p["attempts"]
    out_root = os.path.abspath(a.out or os.path.join(pkg, "..", "rollouts", a.batch))
    os.makedirs(out_root, exist_ok=True)
    print("task=%s image=%s judge=%s attempts=%d out=%s" % (p["task_id"], (p["image"] or "?")[:19],
                                                            p["judge"], n_att, out_root))
    if a.concurrency <= 1:
        for i in range(1, n_att + 1):
            one_attempt(pkg, p, a.model, i, out_root, a)
    else:
        ths = []
        for i in range(1, n_att + 1):
            while sum(1 for x in ths if x.is_alive()) >= a.concurrency:
                time.sleep(5)
            t = threading.Thread(target=one_attempt, args=(pkg, p, a.model, i, out_root, a))
            t.start()
            ths.append(t)
        for t in ths:
            t.join()
    # 一次尝试都没留下记录 ⇒ 说清楚是哪一步挂的，不要拿 FileNotFoundError 的 traceback 盖住真因。
    #
    # 2026-12-04 的代价：harbor 段上线当晚 38 次真解判 not-measured，日志里只有
    # `FileNotFoundError: …/index.jsonl`，查了二十分钟才看出真因是**并发下的瞬时失败**
    # （同一条线 flink 第一次挂、第二次 reward=1.0 就过了）。
    # one_attempt 自己的日志里有原因，这里把它捞上来。
    idx = os.path.join(out_root, "index.jsonl")
    if not os.path.exists(idx):
        why = []
        for root, _dirs, files in os.walk(out_root):
            if "result.json" not in files:
                continue
            try:
                d = json.load(open(os.path.join(root, "result.json"), encoding="utf-8"))
            except Exception:
                continue
            why.append("  %s: valid=%s %s" % (
                os.path.relpath(root, out_root), d.get("valid"),
                d.get("invalid_reason") or d.get("agent_end") or "没写原因"))
        print("一次有效测量都没有：%s 不存在 —— 每一次尝试都没跑到判分。" % idx)
        print("\n".join(why) if why else
              "  连 result.json 都没有 —— 容器大概没起来（镜像、daemon、密封网络这三样先核）")
        # image_missing 是最常见的一种，而且是可以自己修的：镜像随包带着归档。
        if any("image_missing" in x for x in why):
            print("  ⇒ image_missing：先 `bash $CODE/tools/ensure_image.sh <题包>` 把随包归档里的镜像装上，再解。")
        return 1
    rows = [json.loads(l) for l in open(idx)]
    ok = [r for r in rows if r.get("valid")]
    print("valid %d/%d  mean reward %s（只对有效测量求平均，无效的不记 0）"
          % (len(ok), len(rows), mean_reward(ok)))
    ends = {}
    for r in ok:
        ends[r.get("agent_end") or "?"] = ends.get(r.get("agent_end") or "?", 0) + 1
    done = [r for r in ok if r.get("agent_end") == "completed"]
    print("agent_end %s；交了答案的 %d 次 mean reward %s（其余几种量的是半截工作区，不拿来判难度/公平）"
          % (" ".join("%s=%d" % kv for kv in sorted(ends.items())), len(done), mean_reward(done)))


if __name__ == "__main__":
    sys.exit(main())
