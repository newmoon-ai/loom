#!/usr/bin/env python3
"""loomd.py [--max-agents N] [--poll SECONDS] [line_id ...]

The one daemon on 合成机 (tmux loom-d). It moves every line (default: all under $P/lines) through
  NEW -> author d1 -> reviewer d1 -> (REVISE -> author d2 -> reviewer d2 ...) -> CONVERGED
      -> author i1 -> auditor i1 -> (REVISE -> author i2 -> auditor i2 ...) -> READY
State lives in files only (STATE, ROUND, IROUND, review/<round>-<VERDICT>, in/<round>.txt), so the daemon can be
restarted at any time. At most --max-agents rounds (author or reviewer) run at once across all lines; the model
server is shared with the rollouts. Control files: <line>/STOP stops a line; $P/PAUSE stops new rounds everywhere.
A dead model endpoint pauses dispatch on its own (model_up), so an outage costs waiting, not rounds.
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import runpy

_ROUND_ID = runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "round_liveness.py"))

# 车道根必须由调用方给（`P`）。少了它就**明确地**失败，不要让 KeyError 当报错。
#
# 2026-11-30：这里原先是 `P = os.environ["P"]`，少了环境变量就抛裸的
# `KeyError: 'P'`。实测代价：三个类别（各 13 条线、合计 39 条）的守护进程
# 在启动时就这么崩了，而日志最后一行是一段 traceback —— 看上去像「某个 Python 报错」，
# 不像「启动参数少了一个」。三类整小时零轮次启动，是靠对比各类的 LAUNCH 计数才发现的。
if "P" not in os.environ:
    sys.stderr.write(
        "loomd: 环境变量 P 没设 —— 它是这条车道的根目录（下面是 lines/ 和 loom.env）。\n"
        "       正确的起法是先 `. <引擎>/core/tools/env.sh`（它会连带设好 CODE/ADAPTER），\n"
        "       或者直接 `P=<车道根> python loomd.py`。\n"
        "       少了它这个守护进程什么都派不出去，而车道看上去只是「安静」。\n")
    raise SystemExit(2)
P = os.environ["P"]
# 引擎自己在哪，由 env.sh 设的 CODE 决定（campaign 目录和代码目录不一定是父子关系）。
# 按 $P/code 猜过一次，结果每 30 秒重启一轮：脚本找不到，STATE 不变，调度器又派一次。
CODE = os.environ.get("CODE") or os.environ.get("LOOM_CORE") or os.path.join(P, "code", "core")
TOOLS = os.path.join(CODE, "tools")
EVENTS = os.path.join(P, "EVENTS.log")


def event(msg):
    with open(EVENTS, "a") as f:
        f.write("%s %s\n" % (time.strftime("%F %T"), msg))


def rd(path, default=""):
    try:
        return open(path).read().strip()
    except OSError:
        return default


# 模型端点活着吗。**端点死了就不要派轮次** —— 这是把 2026-11-28 那次人工干预自动化。
#
# 那天 16:01 推理服务因 cuBLAS 执行失败自杀退出，而守护进程每 30 秒照旧派活：
# 26 条线在 13 秒内全部 NOVERDICT（各几小时的 agent 时间），而且每次重试又生一条。
# 当时是我手工往十个类目录放 PAUSE 才止住的。
# 事后统计：全部 89 条 NOVERDICT 里 **83 条**来自那一次 —— 平时只有 6 条。
# 也就是说这一个检查能挡掉这类损失的绝大部分。
#
# 口径：
#   * 探测结果缓存 PROBE_TTL 秒，别每轮循环都打一次 HTTP；
#   * 探不到**不是**「服务一定死了」，但也绝不该当成「活着」—— 不派活是安全的那一侧
#     （轮次等几分钟没有代价，对着死端点烧掉一轮有）；
#   * 状态翻转时各写一条事件，这样事后能从 EVENTS.log 看出停了多久。
_PROBE = {"t": 0.0, "up": True, "said": None}
PROBE_TTL = 45.0
if os.getenv("LOOM_BATCH") == "P19-checkpoint":
    # The optional ledger binding stays in the supervisor process.
    for _field in ("relay", "relay_tag", "relay_model"):
        _PROBE[_field] = os.environ.pop("LOOM_P19_PROBE_" + _field.upper(), "")


def _p19_loopback(url):
    return (os.environ.get("LOOM_BATCH") == "P19-checkpoint"
            and os.environ.get("LOOM_MODEL_PROBE") == "1"
            and bool(re.fullmatch(r'http://127\.0\.0\.1:[1-9][0-9]{0,4}/?', url)))


def _p19_recent_role(url, now):
    """Reuse a recent working stream only inside the same validated queue.

    A new relay, a cold start, a failed check or an ambiguous log always
    requires a real probe. No log can move a DOWN queue back to UP.
    """
    import datetime
    from pathlib import Path
    if not (_p19_loopback(url) and _PROBE["said"] is True and _PROBE["up"]
            and _PROBE.get("checked_url") == url and _PROBE.get("checked_model") == os.getenv("LOOM_MODEL")
            and 0 <= now - _PROBE.get("checked_at", 0) < 120):
        return False
    try:
        log = Path(_PROBE["relay"])
        pointer = Path(P) / "P19_RELAY_LOG"
        if pointer.resolve() != pointer or pointer.read_text().strip() != str(log):
            return False
        if not log.is_absolute() or log.resolve() != log or not log.is_file():
            return False
        with log.open("rb") as file:
            st = os.fstat(file.fileno())
            if (st.st_uid != os.getuid() or st.st_mode & 0o077 or st.st_nlink != 1
                    or (st.st_dev, st.st_ino) != _PROBE["relay_id"]):
                return False
            if st.st_size > 384000:
                file.seek(-384000, os.SEEK_END)
                file.readline()
            lines = file.read(384000).splitlines()
        calls = {}
        replies = set()
        successes = []
        tag = _PROBE["relay_tag"]
        for raw in lines:
            if not raw.startswith(b"{"):
                return False
            row = json.loads(raw)
            if row.get("role") != "role":
                continue
            t = datetime.datetime.fromisoformat(row["at"]).timestamp()
            if t < max(_PROBE["checked_at"], now - 80):
                continue
            if t > now + 2 or row["tag"] != tag or "failed" in row:
                return False
            if "request" in row:
                key = row["request"]
                if key in calls:
                    return False
                calls[key] = (row["stream"] is True and row["operation"] == "/v1/messages"
                              and row["model"] == _PROBE["checked_model"] and row["tools"] > 0)
            elif "response" in row:
                key = row["response"]
                if row["http"] != 200 or key in replies:
                    return False
                replies.add(key)
            elif "done" in row:
                key = row["done"]
                if (row["error"] is not False or row["stop"] is not True
                        or row["meter_overflow"] is not False or row["bytes"] <= 0):
                    return False
                if row["actual"] != _PROBE["relay_model"]:
                    return False
                if calls.pop(key, False) and key in replies and row["output_tokens"] > 0:
                    successes.append(t)
                replies.discard(key)
        return bool(successes and now - successes[-1] <= 25)
    except (AttributeError, OSError, TypeError, ValueError, OverflowError, KeyError, RuntimeError):
        return False


def _p19_pin_probe(url, now):
    """Pin only a launcher-selected log, after the endpoint passed its probe."""
    _PROBE.pop("relay_id", None)
    if not _p19_loopback(url):
        return
    _PROBE.update(checked_at=now, checked_url=url, checked_model=os.getenv("LOOM_MODEL"))
    try:
        info = os.stat(_PROBE["relay"], follow_symlinks=False)
        if _PROBE["relay_model"] and _PROBE["relay_tag"]:
            _PROBE["relay_id"] = (info.st_dev, info.st_ino)
    except (KeyError, OSError, TypeError, ValueError):
        pass


def _probe_models(url):
    """本地推理服务那条路：`GET /v1/models` 的响应里带 `max_model_len`。零成本。"""
    try:
        import urllib.request
        with urllib.request.urlopen(url.rstrip("/") + "/v1/models", timeout=8) as r:
            return r.status == 200 and b"max_model_len" in r.read(4096)
    except Exception:
        return False


def _probe_messages(url):
    """中转端点那条路：**探 agent 真正走的那条**，`POST /v1/messages`，1 个 token。

    2026-11-30：上面那个检查是按本地推理服务的形状写死的（要 `/v1/models` 且响应里有
    `max_model_len`）。换到 Anthropic 兼容的中转端点上，那个路径根本不存在 ⇒ 永远判 DOWN
    ⇒ **一条线都不派发**。实测把第二条车道整个挡住了：线开出来、`d1.txt` 86 KB 就绪、
    守护在跑，EVENTS.log 里只有一行 `MODEL DOWN`，26 分钟零动静。

    为什么不是「`/v1/models` 返 200 就算活」：那只证明有个 HTTP 服务在，不证明
    base_url + key + 模型名这三样配对。一个 1 token 的 POST 把三样一起验了 ——
    这也正是 11-29 那个「凭据写死成 sk-local-Loom」的洞，`/v1/models` 探不出来、
    只有真发一次才会暴露（401 而 CLI 遇到 401 是静默结束，看起来像轮次正常跑完）。

    代价：每 PROBE_TTL 秒每类一次、1 个 token，可以忽略。
    """
    key = os.environ.get("LOOM_MODEL_KEY", "")
    model = os.environ.get("LOOM_MODEL", "")
    if not model:
        return False
    body = json.dumps({"model": model, "max_tokens": 1,
                       "messages": [{"role": "user", "content": "ping"}]}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/v1/messages", data=body,
                                 method="POST")
    req.add_header("content-type", "application/json")
    req.add_header("anthropic-version", "2023-06-01")
    if key:
        # 两个头都给：不同端点认的不一样（x-api-key vs Authorization: Bearer）
        req.add_header("x-api-key", key)
        req.add_header("authorization", "Bearer " + key)
    try:
        # A queued request can wait longer than 20 s for its first byte.
        timeout = 65 if _p19_loopback(url) else 20
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status != 200:
                return False
            d = json.loads(r.read(8192) or b"{}")
            # 认「真的生成了东西」：有 content 或 usage。只看 200 会把错误包装成 200 的端点放过。
            return bool(d.get("content") or d.get("usage"))
    except Exception:
        return False


def model_up():
    now = time.time()
    if now - _PROBE["t"] < PROBE_TTL:
        return _PROBE["up"]
    _PROBE["t"] = now
    url = os.environ.get("LOOM_MODEL_URL", "")
    if not url:
        return True                      # 没配就不管这件事，行为同以前
    if _p19_recent_role(url, now):
        return True
    up = _probe_models(url) or _probe_messages(url)
    if _p19_loopback(url):
        # Start the cooldown after a slow probe, including a failed one.
        _PROBE["t"] = time.time()
        if up:
            _p19_pin_probe(url, _PROBE["t"])
    _PROBE["up"] = up
    if _PROBE["said"] != up:
        was = _PROBE["said"]
        _PROBE["said"] = up
        event("MODEL %s %s" % ("UP" if up else "DOWN", url))
        # 端点回来之后，把判决重试计数器清零。
        # 2026-11-28 16:01–17:14 端点中断 73 分钟，杀掉 239 个在飞的轮次；复核/审计轮死在
        # 「报告写完」和「touch 判决标记」之间，于是集体记成 NOVERDICT，两次重试预算当场烧光。
        # 结果 20+ 条线永久不再被调度、停了 13.5 小时。端点挂掉不该算在线头上 —— 那不是它的轮次有问题。
        if up and was is False:
            n = 0
            for d in glob.glob(os.path.join(glob.escape(P), "lines", "*", ".attempts-verdict-*")):
                try:
                    os.remove(d)
                    n += 1
                except OSError:
                    pass
            if n:
                event("端点恢复，清掉 %d 个判决重试计数器（那些轮次是被端点杀的，不该扣预算）" % n)
    return up


def clear_counter_residue():
    """清掉旧 bug 攒出来的判决重试残值。新代码下这个计数器最多到 4；实测残值到过 **1663**
    （过了上限还每轮自增，见 _nov_tries 的注释）。残值会让线一启动就落到「上限之后」那一支、
    永远不再被派发，而且只在端点 DOWN→UP 翻转时才清 —— 守护重启不清
    （2026-11-29 实测 03/wolfcw__libfaketime 的 .attempts-verdict-i9 至今还是 1663）。
    只清 > 5 的：合法值不可能超过 4，所以这不会掩盖真实的重试预算。"""
    n = 0
    for f in glob.glob(os.path.join(glob.escape(P), "lines", "*", ".attempts-verdict-*")):
        try:
            if int(rd(f, "0") or 0) > 5:
                os.remove(f)
                n += 1
        except (OSError, ValueError):
            pass
    if n:
        event("启动清理：%d 个判决重试计数器是旧 bug 的残值（>5 不可能是真实重试），已清" % n)


_CAN_LAUNCH = [True]   # 这一轮还有没有槽位。见下面 step() 里用到它的地方。


PROCS = {}  # line dir -> Popen of the round this daemon started (poll() reaps it; an unreaped child is a zombie)


def alive(L):
    if L in PROCS:
        if PROCS[L].poll() is None:
            return True
        del PROCS[L]
        return False
    return bool(_ROUND_ID["active_pid"](L))


# `h` 是 harbor 轮（2026-12-04 加）。不加进来 round_label("harbor-h1") 返回空串，
# 这一轮就拿不到引擎锁 —— 跑到一半换版，三连的结论和写标记的代码可能来自两份引擎。
_ROUND_RE = re.compile(r"\b([dih]\d+)\b")


def round_label(what):
    """`impl-i16` / `audit-i15` / `retry-impl-i16` / `d1` → `i16` / `i15` / `i16` / `d1`。"""
    m = _ROUND_RE.search(what)
    return m.group(1) if m else ""


def engine_for(L, what):
    """锁住一轮用的引擎目录 —— 同一轮的作者、闸门、审计必须是同一份代码。

    `LOOM_CORE` 指的是 `…/loomforge-cur/core` 这种**符号链接**：发版就是换链接，立即对所有线生效。
    于是一轮跑几个小时，中途换版，闸门就拿新规则去判旧产物。2026-11-30 实测 09/rust-lang__cargo：
    作者启动时是 untagged、交付闸门开跑时是 `loom-20261130-17`，闸门自己打了一句
    「下面可能有本轮开始之后才加的规则」—— 那句话成了闸门汇总的第一行，于是一个四门全绿的包
    被判 `DELIVER-BLOCKED` 退回作者，而作者拿到的输入是「去修交付门」。

    第一次为某一轮解析出真实路径就记在 `.engine-<轮>` 里；这一轮之后的每次派发（判决轮、重试）
    都复用它。换版只影响**下一轮**。
    """
    lab = round_label(what)
    if not lab:
        return ""
    f = os.path.join(L, ".engine-" + lab)
    locked = rd(f)
    if locked and os.path.isdir(os.path.join(locked, "tools")):
        return locked
    real = os.path.realpath(CODE)
    if not os.path.isdir(os.path.join(real, "tools")):
        return ""
    try:
        open(f, "w").write(real + "\n")
    except OSError:
        pass
    return real


def launch(L, what, argv):
    env = dict(os.environ, P=P)
    eng = engine_for(L, what)
    tag = ""
    if eng:
        # 入口脚本也换成锁住的那一份：argv[0] 是 `$CODE/tools/<脚本>`，而 CODE 可能是符号链接。
        argv = [os.path.join(eng, "tools", os.path.basename(x)) if x.startswith(TOOLS + os.sep) else x
                for x in argv]
        env["LOOM_CORE"] = env["CODE"] = env["CORE"] = eng
        tag = os.path.basename(os.path.dirname(eng))
    log = open(os.path.join(L, "round.log"), "a")
    log.write("\n==== %s %s\n" % (time.strftime("%F %T"), " ".join(argv)))
    log.flush()
    p = subprocess.Popen(["bash"] + argv, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         start_new_session=True, env=env)
    PROCS[L] = p
    _ROUND_ID["mark"](L, p.pid, what, time.strftime("%F %T"))
    event("%s LAUNCH %s pid=%d%s" % (os.path.basename(L), what, p.pid, (" engine=" + tag) if tag else ""))


def bump(L, key):
    """Count attempts at one thing, in a file, so a daemon restart does not reset it to zero."""
    p = os.path.join(L, ".attempts-" + key)
    n = int(rd(p, "0") or 0) + 1
    open(p, "w").write(str(n))
    return n


IMPL_CAP = int(os.environ.get("LOOM_IMPL_ROUND_CAP", "8"))
CAND_CAP = int(os.environ.get("LOOM_CAND_ROUND_CAP", "6"))
HARBOR_CAP = int(os.environ.get("LOOM_HARBOR_ROUND_CAP", "4"))
DELIVER_SLOTS = int(os.environ.get("LOOM_DELIVER_SLOTS", "6"))


def cand_cap_hold(L, nxt):
    """候选轮也要有终止规则 —— 和实现轮是同一个洞的另一半。

    2026-12-03 实测 10/apache__superset：候选阶段跑到 **d8** 还在打回，19 小时没产出一道题；
    历史上 06-refactor/arx 更极端 —— **12 个候选轮、80 agent-h、0 个题包**。
    实现轮的上限是 12-02 加的，候选轮当时漏了，于是空转换了个地方继续。
    判据相同：到顶不再派作者轮，写裁定请求，协调方三条路 —— 加额度（绝对轮号）、
    照现状推进实现（候选已经够用就手工写 `review/d<N>-CONVERGED`）、或放弃（`STOP`）。
    """
    cap = max(CAND_CAP, int(rd(os.path.join(L, "CAP-OVERRIDE-D"), "0") or 0))
    return _cap_hold(L, nxt, "d", cap, "候选",
                     "候选已经够用就手工收敛：`touch %s/review/d%d-CONVERGED`" % (L, nxt - 1))


def impl_cap_hold(L, nxt):
    """实现轮数到顶就停下来问协调方，不再自动开下一轮。返回 True = 这一轮别派。

    2026-12-02 实测：10/apache__airflow 走了 **14 个实现轮 / 55 小时**才交付，
    10/tryghost__ghost 到**第 61 轮**还在转。每一轮都是「闸门过了、上一轮的实例修好了、
    同一条性质的下一个通道还没堵」—— 审计方每轮都写「封口：同类变体我下轮不再逐个打回」，
    然后下一轮照旧。每一轮的新臂都是真实测量，所以没有哪一轮是错的；
    错的是**没人在问「还值不值得再追一轮」** —— 那是成本判断，属于协调方，
    而默认「值得」是审计方每轮替他做的。

    到顶之后只拦**作者轮**：判决轮照跑（别把跑完的轮次撂在半路），写一份裁定请求，报一次。
    协调方三条路：加额度（`CAP-OVERRIDE` 里写一个数）、照现状交付（直接跑交付闸门）、
    放弃（放 `STOP`）。额度一加，这里自然放行，所以忘了删 `COORD-RULING` 也不会把线卡死。
    """
    # `CAP-OVERRIDE` 写的是**允许跑到第几轮**（绝对轮号），不是「再加几轮」。
    # 2026-12-03 实测：一条线卡在 i16 时按「加 2 轮」写了 2，上限算成 8+2=10，还是小于 17 ——
    # 裁定写了、线照样停着，而事件里只说「到顶了」，看起来像裁定没生效。
    # 绝对轮号没有这个歧义：写 18 就是允许到 i18。
    cap = max(IMPL_CAP, int(rd(os.path.join(L, "CAP-OVERRIDE"), "0") or 0))
    return _cap_hold(L, nxt, "i", cap, "实现",
                     "照现状交付：`bash $CODE/tools/deliver.sh %s/work/out/pkg <批次>`" % L)


def harbor_cap_hold(L, nxt):
    """harbor 轮（READY 之后作者自己跑官方三连）也有上限，判据和另外两段相同。

    这一段 2026-12-04 才加，所以上限先给 4：三连全绿通常一到两轮就够
    （up / verify 挂的多是一行就能改的东西），连修四轮还不绿，说明问题不在收尾，
    而在题包本身或者题面 —— 那是成本判断，归协调方。
    """
    cap = max(HARBOR_CAP, int(rd(os.path.join(L, "CAP-OVERRIDE-H"), "0") or 0))
    return _cap_hold(L, nxt, "h", cap, "harbor",
                     "跳过这一段直接交付（**会失去「按发布样子验过」这个保证**）："
                     "`LOOM_SKIP_HARBOR=1 bash $CODE/tools/deliver.sh %s/work/out/pkg <批次>`" % L)


def deliver_next(lid, L):
    """三连过了就**自己起交付**，不再等协调方手工跑。

    2026-12-05 的代价：harbor 段是当天加的，我只接了「READY → harbor」，
    没接「harbor 过了 → 交付」—— 于是流水线把线推到「三连全过」就停住等人。
    那天 163 条线里 **52 条堆在这一步**，全天 0 道交付，而每一条的闸门其实都绿了。
    一个人工动作塞在自动流程中间，就是这个结果。

    两道防重（这一支不写 STATE，所以守护每 30 秒还会看到同一个 HDONE）：
      1. `.deliver-dispatched-i<N>` 标记 —— 这一轮派过就不再派；
      2. pgrep 核一次这个包有没有在交付（标记丢了也不会重复起）。
    交付本身过**全局并发闸**（6 个槽）：它要转格式 + 重建镜像 + 跑全部臂，
    12-04 实测 853 个容器时参考解臂会假阴性。
    """
    if not os.path.exists(os.path.join(L, "harbor", "OK")):
        return None
    n = int(rd(os.path.join(L, "IROUND"), "0") or 0)
    mark = os.path.join(L, ".deliver-dispatched-i%d" % n)
    if os.path.exists(mark):
        return None
    pkg = os.path.join(L, "work", "out", "pkg")
    if not os.path.isdir(pkg):
        return None
    d = rd(os.path.join(L, "DELIVERED"))
    if ("i%d " % n) in d:
        return None
    try:
        if subprocess.run(["pgrep", "-f", "deliver.sh %s" % pkg],
                          capture_output=True).returncode == 0:
            return None
    except Exception:
        pass
    batch = os.environ.get("LOOM_BATCH") or "ACCEPT-%s" % time.strftime("%Y%m%d", time.gmtime())
    open(mark, "w").write("%s %s\n" % (time.strftime("%F %T"), batch))
    event("%s 三连过了，自动起交付（批次 %s）" % (lid, batch))
    return ("deliver-i%d" % n,
            [os.path.join(TOOLS, "slot.sh"), "deliver", str(DELIVER_SLOTS),
             os.path.join(TOOLS, "deliver.sh"), pkg, batch])


def harbor_next(lid, L):
    """READY 之后的收尾段：要不要再派一轮 harbor（作者自己跑官方三连）。

    `harbor/OK` 在 ⇒ 这一段过了，线停下等交付闸门冻结。
    不在 ⇒ 按上限再派一轮；到顶写裁定请求（三条路见 harbor_cap_hold）。

    为什么用「文件在不在」而不是 STATE 里的字样：OK 是 harbor.sh 三步全过时才写的，
    作者改不了它（提示词里也写明了「不要自己造这个文件」）—— 和判决一样，产出方不能自己签收。
    """
    if os.environ.get("LOOM_BATCH") == "P19-checkpoint":
        # The signed workspace coordinator already ran both controls, solver and replay.
        return None
    if os.path.exists(os.path.join(L, "harbor", "OK")):
        return deliver_next(lid, L)
    if os.environ.get("LOOM_SKIP_HARBOR") == "1":
        return None                       # 协调方显式跳过（会在交付记录里留痕）
    nxt = int(rd(os.path.join(L, "HROUND"), "0") or 0) + 1
    if harbor_cap_hold(L, nxt):
        return None
    return ("harbor-h%d" % nxt, [os.path.join(TOOLS, "harbor_round.sh"), lid])


def author_mustfix(L, tag):
    """审计方这一轮给作者留了几条必修。读不出来返回 None（别把「不知道」当成 0）。

    权威是 findings 开头那句「作者侧新增 MUST-FIX：N 条」—— 审计提示词要求每轮都写。
    """
    try:
        body = open(os.path.join(L, "review", "%s-findings.md" % tag),
                    encoding="utf-8", errors="replace").read()
    except OSError:
        return None
    m = _mustfix_count(body)
    return m


# 审计方实际写的「必修条数」有四种形状（issue #158，每种都有实测坐标）：
#   `MUST-FIX **1** 条`      03-4/review/d5-findings.md:7
#   `必修 **0** 条`          04/review/i2-findings.md:16
#   `必修 0 条**`            04-4/review/i2-findings.md:10
#   `作者侧 MUST-FIX = **0**` 04-3/review/i1-findings.md:5   ← 用 = 且没有「条」
# 旧正则 `MUST[- ]FIX[：:]?\s*\**\s*(\d+)\s*条` 对这四种**一个都不中**，
# 于是 `author_mustfix` 永远返回 None，而那道防空转的机械闸判的是 `== 0` ——
# `None == 0` 为假 ⇒ 闸门从不触发。
#
# 「没有『条』」那一支**必须**有显式分隔符（= / ： / :）：
# `MUST-FIX 1 已修` 里的 1 是第 1 条的**编号**，不是「1 条」。把编号读成条数
# 比读不到更坏 —— 读不到是 None（可识别），读错是一个看起来正常的数。
_MUSTFIX_PROSE = re.compile(
    r"(?:MUST[- ]FIX|必修)"
    r"(?:"
    r"[：:]?\s*\**\s*(\d+)\s*\**\s*条"      # …… N 条 / …… **N** 条 / …… N 条**
    r"|"
    r"\s*[=：:]\s*\**\s*(\d+)\s*\**(?!\s*条)"  # …… = **N**（无「条」，必须有分隔符）
    r")")

# 机器可读字段，优先于散文。审计提示词以后直接发这个就不用再猜措辞。
# 必修小标题。审计方写的是 `### MF-1（d5）` / `### MF-i1-1`，旧正则只认 `M\d`。
# **提成模块常量**是为了让测试能用到真的那一个 —— 把正则照抄进测试里再跑，
# 等于测我自己的复述：它在未打补丁的代码上也会绿（实测如此，9 条里那 1 条
# 两边都过的就是它）。
_MUSTFIX_HEAD = re.compile(r"^#+ ((?:M\d|MF[-\d])[^\n]*)", re.M)

_MUSTFIX_FIELD = re.compile(r"MUSTFIX_COUNT\s*=\s*(\d+)")


def _mustfix_count(body):
    """从 findings 开头读「作者侧新增必修 N 条」。读不到返回 None。

    None 和 0 是**两件事**：前者是「量不到」，后者是「审计方明说零条」。
    调用方那道机械闸判的是 0，所以这个区分是承重的。
    """
    head = body[:2500]
    m = _MUSTFIX_FIELD.search(head)
    if m:
        return int(m.group(1))
    m = _MUSTFIX_PROSE.search(head)
    if not m:
        return None
    return int(m.group(1) if m.group(1) is not None else m.group(2))


def _cap_hold(L, nxt, kind, cap, what, middle_option):
    """到顶就停下来问协调方（候选轮和实现轮共用）。返回 True = 这一轮别派。"""
    if nxt <= cap:
        return False
    lid = os.path.basename(L)
    f = os.path.join(L, "COORD-RULING")
    if not os.path.exists(f):
        musts, read, counts, missing = [], 0, [], []
        for r in range(max(1, nxt - 3), nxt):
            fp = os.path.join(L, "review", "%s%d-findings.md" % (kind, r))
            try:
                body = open(fp, encoding="utf-8", errors="replace").read()
            except OSError:
                missing.append("%s%d" % (kind, r))
                continue
            read += 1
            for m in _MUSTFIX_HEAD.findall(body):
                musts.append("%s%d: %s" % (kind, r, m[:160]))
            # 审计方每轮都写一句「作者侧新增 MUST-FIX：N 条」。那句话是**条数的权威**，
            # 而且不依赖他有没有用 `## M1` 这种小标题 —— 上面那个正则只认小标题，
            # 于是「必修 0 条」和「读不到文件」在裁定书里长得一模一样（见下）。
            mc = _mustfix_count(body)
            if mc is not None:
                counts.append((r, mc))
        if musts:
            ev = "\n".join("  - " + x for x in musts)
        elif read and counts and all(c == 0 for _, c in counts):
            # 这是**确定答复**，不是「不知道」：读到了 findings，审计方自己写着作者必修 0 条。
            #
            # 12-05 的代价：原先这两种情况都打印「（读不到 review/i*-findings.md）」，
            # 于是最该影响裁定的那个事实被写成了「读不到」。实测 04 的五条线
            # （duckdb i22、grafana i18、torrent-file-editor i16、cpulimit i20、cargo i16）
            # 连续 8–19 轮作者必修 0 条，裁定书却一条证据都没有 —— 24 份裁定全部不可裁。
            # 这和「确定答复错记成 unknown」是同一个错，第二次了。
            ev = ("  **最近 %d 轮审计方都写：作者侧必修 0 条**（%s）。\n"
                  "  也就是说作者无事可做 —— 再加额度只会继续空转，闸门挂的是他改不了的东西。\n"
                  "  先去读闸门原文（`gates/%s<轮>-*.txt`）确认是**我们这边的测量/口径问题**还是题本身的问题；\n"
                  "  是前者 ⇒ 修闸门然后重跑一轮，不要加额度；是后者 ⇒ 第 2 或第 3 条路。"
                  % (len(counts), "、".join("%s%d:%d 条" % (kind, r, c) for r, c in counts), kind))
        elif read:
            ev = "  （读到了 %d 份 findings，但里面既没有 M* 小标题、也没有「MUST-FIX：N 条」那句话）" % read
        else:
            ev = "  （这几轮的 findings 都不在：%s）" % ("、".join(missing) or "没算出轮号")
        try:
            open(f, "w", encoding="utf-8").write(
                "# 要裁定：%s 的%s轮到顶了（下一轮是 %s%d，上限 %d）\n\n"
                "最近三轮的必修 —— 看是不是同一条性质在换通道：\n%s\n\n"
                "三条路，选一条：\n"
                "  1. 还值得追：`echo <允许到第几轮，绝对轮号> > %s/%s && rm -f %s`\n"
                "  2. %s\n"
                "  3. 放弃这条线：`touch %s/STOP`，并在里面写明理由\n"
                % (lid, what, kind, nxt, cap, ev,
                   L, "CAP-OVERRIDE-D" if kind == "d" else "CAP-OVERRIDE", f,
                   middle_option, L))
        except OSError:
            pass
    say_once("%s-%s-cap" % (lid, kind),
             "%s COORD-NEEDED %s轮到顶（下一轮 %s%d > 上限 %d）—— 裁定请求 %s/COORD-RULING，"
             "三条路：加额度 / 照现状推进 / 放弃" % (lid, what, kind, nxt, cap, L))
    return True


def verdict(L, rnd, options):
    for v in options:
        if os.path.exists(os.path.join(L, "review", "%s-%s" % (rnd, v))):
            return v
    return None


said = set()
_SAID_LOADED = []     # 空列表当「还没读盘」的标志（比 not said 可靠，见 say_once）


def say_once(key, msg):
    """同一件事只喊一次 —— 而且**跨守护进程重启也只喊一次**。

    2026-11-28：我重启了十个守护进程，`said` 是内存集合，于是整个协调请求积压
    在 17:08 被一次性重播 —— 十几条 COORD-NEEDED 在同一秒涌出来。
    这个方向的噪声和它的反面一样坏：之前吃过「复核方的裁决请求 20 多轮没人看见」，
    而一次性涌出十几条同样会把真信号埋掉（看的人只会划过去）。
    所以把状态落到盘上：$P/.said，一行一个 key。
    """
    f = os.path.join(P, ".said")
    # 用独立的标志判断「读过盘没有」，**不要**用 `not said`：
    # 那样只有第一次调用会读盘，之后盘上其余的 key 就再也不会被检查到
    # （第一次喊的是个新 key ⇒ said 非空 ⇒ 后面每个 key 都当成没喊过）。
    if not _SAID_LOADED:
        _SAID_LOADED.append(True)
        try:
            with open(f) as fh:
                said.update(x.strip() for x in fh if x.strip())
        except OSError:
            pass
    if key in said:
        return
    said.add(key)
    try:
        with open(f, "a") as fh:
            fh.write(key + "\n")
    except OSError:
        pass                               # 落盘失败不影响喊这一声
    event(msg)


def _died_compacting(L, role):
    """上一轮是不是死在会话压缩上。CLI 不认识这个模型名时压缩会失败，`.err` 里留
    `query_source":"compact"`；而 `"sdk"` 那条同名警告每轮都有，是噪声，不能当判据。"""
    fs = sorted(glob.glob(os.path.join(glob.escape(L), "rounds", "%s-r*.err" % role)), key=os.path.getmtime)
    return bool(fs) and 'query_source":"compact"' in rd(fs[-1], "")


def _session_rotation_allowed(pointer):
    """P19 binds each role to one native session, even on a failed launch."""
    return os.environ.get("LOOM_BATCH") != "P19-checkpoint" and os.path.exists(pointer)


def _nov_tries(L, n, stage="i"):
    """只**读**重试次数，不自增。原先只有会自增的 bump()，于是「检查上限」这个动作本身
    每轮都把计数器 +1 —— 实测涨到 24/20，计数器变成了「被拒绝多少次」。"""
    return int(rd(os.path.join(L, ".attempts-verdict-%s%d" % (stage, n)), "0") or 0)


_RLOG_ROLE = re.compile(r"^role=(\S+) .*?\brc=(\d+)\b", re.M)


def agent_finished(L):
    """这一轮的 agent 到底跑完了没有：看 round.log 最后一个 `==== ` 之后有没有 run_agent.sh 的 role= 行。

    不能看 `.running` —— 里面存的是**进程组** pid，轮次结束后不清，而轮后的闸门链还活着，
    所以「pid 活着 + 轨迹不动」会稳定误报（2026-11-29 实测 01/dlclark__regexp2 就是这么来的）。
    """
    try:
        t = open(os.path.join(L, "round.log"), errors="replace").read()
    except OSError:
        return None
    # 补尾巴（finish_impl.sh / finish_cand.sh）的启动行也是一个 `==== ` 块，但它里面没有 agent ——
    # 能派出补尾巴，说明 agent 在它前面那一块里已经跑完了。所以从后往前跳过这种块再看。
    # 2026-11-30 实测：补尾巴跑到一半被停掉之后，这里读到的是补尾巴自己那一块（没有 role= 行），
    # 于是判成「agent 没跑完」，七条线各重派了一整轮作者。
    blocks = re.split(r"(?m)^==== ", t)
    for blk in reversed(blocks):
        if re.match(r"\S+ \S+ \S*/finish_(impl|cand)\.sh ", blk):
            continue
        m = _RLOG_ROLE.search(blk)
        return m.groups() if m else None
    return None


def reap(L, st):
    """STATE 还是 RUNNING、进程已经不在：返回一个派发，或 None（= 按老路径当 FAILED 重试）。

    2026-11-29 实测：**23 条线**卡在这个状态，闲置 14.6–23.3 小时，其中 21 条的 agent 早已正常跑完
    （rc=0/1），丢的只是轮后那段尾巴（闸门/结算）。老代码把 RUNNING 一律当 FAILED：
    要么重跑一个已经跑完的作者轮（中位 3 小时），要么 `.retries` 用尽后永久停摆**且不报事件**。

    判别只有一条：agent 跑完了没有（round.log 里有没有 role= 行）。
      * 没跑完 ⇒ 返回 None，老路径带 --resume 重试同一轮。pause_line.sh / resume_line.sh 正是靠这条，
        不能动它。
      * 跑完了、是复核/审计轮 ⇒ 判决结算丢了。写成 NOVERDICT，交给救判决/重判那一支（findings 常常
        已经在盘上，救回来零成本）。
      * 跑完了、是作者轮 ⇒ 只补跑 finish_{impl,cand}.sh（闸门+快照+结算，没有 agent 时间）。
    """
    lid = os.path.basename(L)
    rnd = st[1] if len(st) > 1 else ""
    role = st[2] if len(st) > 2 else ""
    fin = agent_finished(L)
    if not fin or len(rnd) < 2 or rnd[0] not in "id" or not rnd[1:].isdigit():
        return None
    n, rc = int(rnd[1:]), fin[1]
    if not _CAN_LAUNCH[0]:
        return None          # 没槽位就别扣预算：这一轮根本派不出去
    if bump(L, "reap-%s" % rnd) > 2:
        say_once("%s-reap-%s" % (lid, rnd), "%s COORD-NEEDED %s 补了两次尾巴还停在 RUNNING —— 需要人看" % (lid, rnd))
        return None
    if role in ("auditor", "reviewer"):
        head = ("IDONE i%d audited=NOVERDICT" % n) if rnd[0] == "i" else ("DONE d%d reviewed=NOVERDICT" % n)
        open(os.path.join(L, "STATE"), "w").write("%s rc=%s %s\n" % (head, rc, time.strftime("%F %T")))
        for f in glob.glob(os.path.join(glob.escape(L), ".attempts-verdict-%s" % rnd)):
            try:
                os.remove(f)
            except OSError:
                pass
        event("%s REAPED %s %s 跑完了但判决结算丢了（STATE 还停在 RUNNING）—— 记成 NOVERDICT 交给救判决" % (lid, role, rnd))
        return None
    tool = "finish_impl.sh" if rnd[0] == "i" else "finish_cand.sh"
    argv = [os.path.join(TOOLS, tool), lid, str(n), rc, "1"]
    if rnd[0] == "d":
        argv.append(next((x[7:] for x in st if x.startswith("prompt=")), ""))
    event("%s REAPED 作者轮 %s 跑完了但尾巴（闸门+结算）丢了 —— 只补尾巴，不重跑 agent" % (lid, rnd))
    return ("finish-%s" % rnd, argv)


def try_salvage(lid, L, stage, n):
    """免费救一次判决：findings 常常已经写完（33 KB 的报告都在盘上），丢的只是 touch 标记那一下。
    救回来 0 成本，重判一轮要 2 小时。救不了就返回 False（salvage_verdict.py 自己拒绝猜）。"""
    rnd = "%s%d" % (stage, n)
    if os.path.exists(os.path.join(L, "review", "%s-SALVAGED.md" % rnd)):
        return False
    r = subprocess.run([sys.executable, os.path.join(TOOLS, "salvage_verdict.py"), lid, stage, str(n), "--apply"],
                       cwd=P, capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip()
    if out.startswith("SALVAGED"):
        event("%s %s" % (lid, out[:200]))
        return True
    return False



def _round_made_no_text(L):
    """这一轮的 agent 有没有产出过文本。

    判据是**最新那份 jsonl 里有没有非空的 assistant 文本块**。
    一个坏会话 resume 之后的样子就是：跑 2–3 步、一个字不写、退出。
    （2026-11-30 实测 09/etcd-io__etcd：r5–r11 连续七轮 `unrecognized_model` + 2–3 turns。）

    看不到 jsonl 就返回 False —— 宁可不换会话，也不要因为读不到文件就把好会话扔了。
    """
    import glob
    js = glob.glob(os.path.join(glob.escape(L), "rounds", "*.jsonl"))
    if not js:
        return False
    f = max(js, key=os.path.getmtime)
    try:
        for ln in open(f, errors="replace"):
            if '"type":"assistant"' not in ln and '"type": "assistant"' not in ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            for c in r.get("message", {}).get("content", []):
                if c.get("type") == "text" and (c.get("text") or "").strip():
                    return False
    except OSError:
        return False
    return True


def step(L):
    """Return (what, argv) for the next round of this line, or None.

    File-driven, in this order:
      1. an input file the line has not consumed yet (in/i<IROUND+1>.txt, then in/d<ROUND+1>.txt) -- whoever wrote it,
         the reviewer composing the next round or the coordinator opening one by hand, it runs;
      2. a finished round with no verdict marker -> dispatch the reviewer (candidate) or auditor (implement);
      3. a round that died -> retry it, at most twice, then ask the coordinator.
    Checking pending inputs FIRST is what lets the coordinator reopen a line: renaming the READY marker and
    dropping in/i(N+1).txt used to leave the line stuck on "audited without a verdict marker".
    """
    lid = os.path.basename(L)
    if os.path.exists(os.path.join(L, "STOP")):
        return None
    st = rd(os.path.join(L, "STATE")).split()
    if not st:
        return None
    # 线根的 READY 也要核对「审计真的跑过」—— 和 review/iK-READY 一样的口径。
    #
    # 2026-11-28 实测 05/jinzhu__copier：STATE 是 `IDONE i5 check=PASS pkg=PASS arms=PASS`、
    # 没有 audited=、review/ 里也没有 i5 判决标记，而**线根有一个 READY 文件，写于作者轮结束那一刻**。
    # 于是 step() 第一行就 return None —— 这条线被**静默停住 76 分钟**，
    # 没有事件、没有日志、健康扫描也看不见（它既不算在跑，也不算失败）。
    #
    # 引擎此前只防住了 review/iK-READY 那一种自述判决，**线根这一种没防**，
    # 而它更严重：那边只是被忽略并重新派发，这边是整条线不再被调度。
    if os.path.exists(os.path.join(L, "READY")):
        if any(x.startswith("audited=READY") for x in st):
            # 审计验收完了 —— 但 2026-12-04 加了 harbor 段之后，这里**不再是终点**：
            # READY 只说「题包本身对」，发布出去还成立吗、题真的可解吗，要作者自己跑完三连。
            # 原先这一行直接 return None，于是新引擎上线后 01/apache__kafka 这条 READY 线
            # 一轮 harbor 都没派 —— 状态机根本没走到 IDONE 那一支（实测 5 分钟零事件）。
            # 三连过了，harbor_next 自己会返回 None，线照旧停在这里等交付。
            return harbor_next(os.path.basename(L), L)
        # 2026-12-14（issue #162）：只看当前 STATE 会在 harbor 跑完之后误判。
        # harbor 完成时 STATE 被整行覆盖成 `HDONE h1 harbor=OK`，`audited=` 这个词就
        # 消失了 —— 于是审计方签的那个**合法** READY 被判成作者伪造、挪走，并留下
        # `READY-selfwritten-*` 这个指控作者的文件名。
        #
        # 实测代价：campaign/.said 34 行里 31 行是这个误报（91%），真实协调请求只有 3 条；
        # 6 条线的 mtime 全部对得上（READY 的 mtime == 审计签字时刻，改名时刻落在 harbor
        # 完成之后）。而且它**只在成功的线上响** —— 恰恰是最不需要人看的那些线。
        #
        # `audited=` 证明的是「审计判过」；当前 STATE 里没有它，只证明「现在不在审计阶段」。
        # 所以判「作者是不是自己写的」要问**历史**，不是问当前这一行。
        if not glob.glob(os.path.join(glob.escape(L), "review", "i*-READY")):
            say_once(os.path.basename(L) + "-rootready",
                     "%s COORD-NEEDED 线根有 READY 文件但 STATE 没有 audited=READY —— "
                     "疑似作者自己写的，已挪开并继续调度" % os.path.basename(L))
            try:
                os.rename(os.path.join(L, "READY"),
                          os.path.join(L, "READY-selfwritten-%s" % time.strftime("%Y%m%d%H%M")))
            except OSError:
                return None
    k = int(rd(os.path.join(L, "ROUND"), "0") or 0)
    n = int(rd(os.path.join(L, "IROUND"), "0") or 0)
    head = st[0]
    if head == "RUNNING":  # a round whose process is gone
        r = reap(L, st)
        if r is not None:
            return r
        if rd(os.path.join(L, "STATE")).split()[:1] != st[:1]:
            return None          # reap 改了 STATE（记成 NOVERDICT）：下一次 poll 按新状态走
        head = "FAILED"

    if head == "STATION-HOLD":
        if (os.environ.get("LOOM_BATCH") != "P19-checkpoint" or not _CAN_LAUNCH[0] or
                len(st) != 4 or st[1:3] != ["i%d" % (n + 1), "author"]):
            return None
        # The coordinator alone can validate and release a held draft. Dispatch on the next poll.
        try:
            result = subprocess.run([os.environ.get("LOOM_PY") or sys.executable, "-IB",
                                     os.path.join(CODE, "..", "tools", "workspace_coordinator.py"),
                                     "station-release", L, str(n + 1)], cwd=P, timeout=120,
                                    capture_output=True, text=True)
            if result.returncode in (0, 75):
                return None
        except (OSError, subprocess.TimeoutExpired):
            pass
        say_once(lid+"-station-"+st[3], lid+" COORD-NEEDED station hold requires inspection")
        return None

    if head == "NEW":
        return ("d1", [os.path.join(TOOLS, "cand_round.sh"), lid, os.path.join(L, "in", "d1.txt")])

    # 待消费的输入对**所有**状态都算，包括 FAILED。
    #
    # 2026-11-30：这个条件原先是 `head in ("DONE", "IDONE")`，而本文件开头的 docstring
    # 写的是「an input file the line has not consumed yet … whoever wrote it … it runs」
    # 和「Checking pending inputs FIRST is what lets the coordinator reopen a line」——
    # **说明和代码不一致**。后果：一条 RUNNING 但进程已死、reap 又判不出来的线，
    # head 会变成 FAILED，于是**永远到不了这条检查**；而 `reopen.sh` 又因为
    # 「已有未消费的输入」拒绝重开。线就卡在两者之间，不动也不报。
    # 实测两条线（容量调度时被杀掉的实现轮）这样停了十几个小时。
    # 待消费的输入就是「有人明确要求跑这一轮」，它该优先于重试预算那条路。
    # 只改这个条件就够了，不要再为 FAILED 补一条「跑 in/i<n>.txt」——
    # 轮次被杀时 IROUND **没有**推进（实测：STATE 写着 i5，而 IROUND=4），
    # 所以 `in/i<n+1>.txt` 正好就是那一轮的输入。补 `in/i<n>.txt` 会让线重跑**上一轮**。
    # （2026-11-30 我先这么写了，算了一遍 reopen.sh 的 N+1 才发现，发版前撤掉。）
    if head in ("DONE", "IDONE", "FAILED"):
        nxt_i = os.path.join(L, "in", "i%d.txt" % (n + 1))
        if os.path.exists(nxt_i):
            if impl_cap_hold(L, n + 1):
                return None
            return ("impl-i%d" % (n + 1), [os.path.join(TOOLS, "impl_round.sh"), lid, nxt_i])
        nxt_d = os.path.join(L, "in", "d%d.txt" % (k + 1))
        if os.path.exists(nxt_d) and n == 0:
            if cand_cap_hold(L, k + 1):
                return None
            return ("cand-d%d" % (k + 1), [os.path.join(TOOLS, "cand_round.sh"), lid, nxt_d])

    if head == "DONE":
        v = verdict(L, "d%d" % k, ("CONVERGED", "ABANDON", "REVISE"))
        if v is None:
            if any(x.startswith("reviewed=") for x in st):
                # the review ran but left no verdict: usually it died mid-flight (a model restart killed eight
                # lines for 60 h once). Re-dispatch it a couple of times before asking for help.
                # 和实现支同一套处置（见 IDONE 分支的长注释）：先免费救判决，再重试，
                # 允许更换会话的配置在第 3 次起换新会话，到顶之后**不再自增计数器**但每小时重报一次。
                if try_salvage(lid, L, "d", k):
                    return None
                if not _CAN_LAUNCH[0]:
                    return None      # 同上：没槽位不扣判决重试预算
                _tries = bump(L, "verdict-d%d" % k) if _nov_tries(L, k, "d") <= 2 else _nov_tries(L, k, "d")
                if _tries <= 2:
                    return ("review-d%d" % k, [os.path.join(TOOLS, "review_round.sh"), lid, str(k)])
                if _tries <= 4:
                    _s = os.path.join(L, "session.reviewer")
                    if _session_rotation_allowed(_s):
                        try:
                            os.rename(_s, _s + "-compacted-%s" % time.strftime("%Y%m%d%H%M"))
                            event("%s 第 %d 次仍无判决，换新 reviewer 会话重判 d%d（旧会话疑似被压缩）" % (lid, _tries, k))
                        except OSError:
                            pass
                    bump(L, "verdict-d%d" % k)
                    return ("review-d%d" % k, [os.path.join(TOOLS, "review_round.sh"), lid, str(k)])
                say_once("%s-d%d-nov-%s" % (lid, k, time.strftime("%Y%m%d%H")),
                         "%s COORD-NEEDED d%d 复核跑过但没落判决（重试计数 %d）"
                         "—— 线停在这里，需要协调方补判决或重开" % (lid, k, _tries))
                return None
            return ("review-d%d" % k, [os.path.join(TOOLS, "review_round.sh"), lid, str(k)])
        if v == "CONVERGED" and n == 0 and not os.path.exists(os.path.join(L, "in", "i1.txt")):
            # 判了 CONVERGED、实现线却没开 —— 和 REVISE 那一支同一个毛病：
            # 拼下一轮输入的动作在**落判决之后**，那一轮要是死在中间，判决和输入就都没有。
            # 原先这里只 say_once，于是线永久停在「CONVERGED 但没 in/i1.txt」。现在自己补拼。
            say_once("%s-d%d-conv" % (lid, k),
                     "%s CONVERGED d%d 但没有 in/i1.txt —— 已自动补拼实现线的第一轮输入" % (lid, k))
            subprocess.run([sys.executable, os.path.join(TOOLS, "compose_round.py"), lid, "i", "0"],
                           cwd=P, capture_output=True, text=True)
        return None

    if head == "IDONE":
        v = verdict(L, "i%d" % n, ("READY", "REVISE", "BLOCKED"))
        # 判决标记只有在**审计真的跑过**（STATE 里有 audited=）之后才算数。
        # 2026-11-27 实测 06/arx__arxlibertatis-smoke：作者轮 02:04→08:23 之间，
        # 08:04 出现了一个 review/i3-READY 标记，而 i3 从头到尾没有任何 AUDIT-START/END ——
        # 也就是**作者给自己写了 READY**。于是这条线被当成完成，空转了 5.5 小时。
        # 这是「判定不能自报」在流程层的同一个毛病：产出方不能自己签收。
        if v is not None and not any(x.startswith("audited=") for x in st):
            say_once("%s-i%d-selfverdict" % (lid, n),
                     "%s COORD-NEEDED i%d 有 %s 标记但 STATE 没有 audited= —— "
                     "判决标记疑似作者自己写的，已忽略并重新派发审计" % (lid, n, v))
            v = None
        if v is None:
            if any(x.startswith("audited=") for x in st):
                # NOVERDICT 的死胡同（2026-11-29 子代理在 09 排查出来的，两条线卡死 13 小时，
                # 其中 anaskhan96__soup 的 i7 是全类唯一一个三门全绿的轮次）。
                # 原先这里有三个缺陷叠在一起：
                #   1. 过了上限还在 bump —— 计数器涨到 24/20，只记录「被拒绝多少次」，失去诊断意义；
                #   2. say_once ⇒ 第一次报过之后 13 小时完全静默；
                #   3. 没有自愈分支 —— 隔壁 REVISE 那一支早就有「缺输入就重拼」，这一支漏了。
                # 而且重试是 **resume 同一个会话**：那一轮往往正是因为会话被压缩才没落判决
                # （实测 `.err` 里 `query_source":"compact"`、jsonl 已 14 MB），
                # resume 回去只会再压缩一次。仅允许轮换会话的配置可换新会话重判。
                # 先免费救一次：findings 常常已经写完了（33 KB 的报告都在盘上），丢的只是
                # `touch review/iN-<判决>` 这一下。救回来 0 成本，重判一轮要 2 小时。
                if try_salvage(lid, L, "i", n):
                    return None              # 判决落了，下一次 poll 按正常路径走
                if not _CAN_LAUNCH[0]:
                    return None      # 同上：没槽位不扣判决重试预算
                _tries = bump(L, "verdict-i%d" % n) if _nov_tries(L, n) <= 2 else _nov_tries(L, n)
                # 上一轮死于**会话压缩**时，resume 回去必然再死一次 —— 不要等计数到 3。
                # 实测 09：12 个轮次的 .err 是 `query_source":"compact"`，
                # anaskhan96__soup 的 i7 在同一个 5.17 MB 的会话上烧了四次。
                if (_tries <= 2 and os.environ.get("LOOM_BATCH") != "P19-checkpoint"
                        and _died_compacting(L, "reviewer")):
                    _tries = 3
                if _tries <= 2:
                    return ("audit-i%d" % n, [os.path.join(TOOLS, "audit_round.sh"), lid, str(n)])
                if _tries <= 4:
                    # 换新会话：把 session.reviewer 挪开，audit_round.sh 下一次就是全新会话。
                    _s = os.path.join(L, "session.reviewer")
                    if _session_rotation_allowed(_s):
                        try:
                            os.rename(_s, _s + "-compacted-%s" % time.strftime("%Y%m%d%H%M"))
                            event("%s 第 %d 次仍无判决，换新 reviewer 会话重判 i%d"
                                  "（旧会话疑似被压缩）" % (lid, _tries, n))
                        except OSError:
                            pass
                    bump(L, "verdict-i%d" % n)
                    return ("audit-i%d" % n, [os.path.join(TOOLS, "audit_round.sh"), lid, str(n)])
                # 上限之后**不再 bump**，但每小时重报一次 —— 静默 13 小时比报多了坏得多。
                _k = "%s-i%d-nov-%s" % (lid, n, time.strftime("%Y%m%d%H"))
                say_once(_k, "%s COORD-NEEDED i%d 审计跑过但没落判决（重试计数 %d）"
                              "—— 线停在这里，需要协调方补判决或重开" % (lid, n, _tries))
                return None
            return ("audit-i%d" % n, [os.path.join(TOOLS, "audit_round.sh"), lid, str(n)])
        # 判决有了、下一轮的输入没有 ⇒ 补拼一次，别让线静默停住。
        #
        # 2026-11-28 实测 05/google__nftables-smoke：审计轮连两次 rc=1（NOVERDICT），
        # 协调方按 findings 里的 `## VERDICT REVISE` 手工补了 `review/i8-REVISE`。
        # 但下一轮的输入本来是 **audit_round.sh 在落判决之后**才拼的（第 50 行），
        # 而那一轮死在落判决之前 ⇒ 判决和输入都没有。
        # 补了判决之后，`head in ("DONE","IDONE")` 那一支找不到 `in/i(N+1).txt`，
        # 落到这里又因为「判决已存在」返回 None —— **线永久不再被调度，而且不报任何事件**。
        # 机械兜底：判了 REVISE，可审计方自己写着「作者侧必修 0 条」⇒ 这是**自相矛盾**，
        # REVISE 的意思就是「作者去改」，而他没有能改的东西。按 BLOCKED 处理，立刻要裁定。
        #
        # 为什么光有 BLOCKED 这个判决态不够（12-05 实测）：审计方知道阻断是协调方的，
        # 也照规则写进了 COORD-NOTE，但它同时守着另一条规则——「强制闸门 FAIL 时
        # 结论只能是 REVISE」——于是照旧发 REVISE。两条规则打架，它选了后者。
        # 后果是 11 条线合计 **88 个空转轮**（04/duckdb 19 轮、04/grafana 15 轮、
        # 04/torrent-file-editor 13 轮、04/cpulimit 10 轮、03/git 6 轮…），
        # 每一轮作者都被正常派出去、正常跑完、什么也改不了。
        # 提示词管不住这种打架，引擎这一层必须有一道机械闸：**0 条必修 ⇒ 不许派作者轮。**
        if v == "REVISE" and author_mustfix(L, "i%d" % n) == 0:
            say_once("%s-i%d-nomustfix" % (lid, n),
                     "%s COORD-NEEDED i%d 判了 REVISE 但审计方写着作者必修 0 条 —— "
                     "按 BLOCKED 处理（再派作者轮是空转）" % (lid, n))
            v = "BLOCKED"
        if v == "REVISE" and not os.path.exists(os.path.join(L, "in", "i%d.txt" % (n + 1))):
            say_once("%s-i%d-recompose" % (lid, n),
                     "%s COORD-NEEDED i%d 有 %s 判决但没有 in/i%d.txt（审计轮多半死在落判决之前）"
                     "—— 已自动补拼下一轮输入" % (lid, n, v, n + 1))
            subprocess.run([sys.executable, os.path.join(TOOLS, "compose_round.py"), lid, "i", str(n)],
                           cwd=P, capture_output=True, text=True)
        if v == "READY":
            return harbor_next(lid, L)
        if v == "BLOCKED":
            # 审计判「作者侧必修 0 条、阻断全在协调方」——**立刻**要裁定，不要再派作者轮。
            #
            # 2026-12-05 的代价：判决原先只有 READY / REVISE 两个。阻断全是协调方的活时
            # （闸门要的证据没人写、转换器要的超集池不在本机、确定性从没实现），
            # 审计方正确地写进 COORD-NOTE 并判 REVISE —— 这是它唯一能选的 ——
            # 于是引擎照旧派下一轮作者轮，作者无事可做，一轮一轮空转：
            # 04 这一类 9 条线各到 i16，更早 04/p-h-c 那条 **i5→i41 空转 37 轮**。
            # 多一个判决态，就把 16 轮变成 1 轮。
            r = os.path.join(L, "COORD-RULING")
            if not os.path.exists(r):
                with open(r, "w") as f:
                    f.write(
                        "# 要裁定：%s 的 i%d 被判 BLOCKED —— 作者侧必修 0 条，阻断全在协调方\n"
                        "#\n"
                        "# 审计方的理由见 review/COORD-NOTE.md 和 review/i%d-findings.md。\n"
                        "# 协调方三条路：修掉那个阻断（最常见）／放弃（STOP）／确认阻断可以带着走再放行。\n"
                        "# 注意：**不要**简单地加额度就放回去 —— 作者无事可做，加额度只会继续空转。\n"
                        "#\n"
                        "# 修好阻断之后，解除这条线要**三步**（2026-12-05 我自己只做了第一步，\n"
                        "# 11 条线一步没动：删了这个文件，而判决标记还在，下一次轮询又把它原样写回来）：\n"
                        "#   1. rm %s/COORD-RULING\n"
                        "#   2. mv %s/review/i%d-BLOCKED %s/review/i%d-BLOCKED-resolved-<时间戳>\n"
                        "#      （判决标记不挪开，verdict() 永远返回 BLOCKED）\n"
                        "#   3. 拼下一轮作者输入，闸门要在作者轮里重跑才能验证修复：\n"
                        "#      cd <类目录> && set -a && . ./loom.env && . $CODE/tools/env.sh && set +a \\\n"
                        "#        && export LOOM_ROOT=$PWD P=$PWD \\\n"
                        "#        && \"$LOOM_PY\" \"$CODE/tools/compose_round.py\" %s i %d\n"
                        "#      （直接调 python 会 KeyError: CODE —— 那个变量是 env.sh 导出的）\n"
                        % (lid, n, n, L, L, n, L, n, lid, n))
            else:
                # 2026-12-14（issue #157）：裁定书已经在了，但它可能是**另一个问题**的。
                # 实测 03-4：`COORD-RULING` 是 17 小时前那张 d-cap 的（「候选轮到顶了」），
                # 而那个问题 7 小时前就解决了（d7-CONVERGED + CAP-OVERRIDE-D=10），
                # 协调方只做了加额度那半步、没 rm 这个文件。于是 i2 的 BLOCKED
                # 既没有自己的裁定书，也没有事件 —— 一条线停了，而看板上它和「正在跑」一样。
                #
                # 不覆盖旧裁定书（协调方可能正在处理它），但要把新问题**追加**进去。
                _old = rd(r, "")
                # 守卫要查**它自己写的那个串**。第一版查 `"i%d BLOCKED"` 而写进去的是
                # `"i%d 被判 BLOCKED"` —— 两个串对不上，幂等守卫从不生效，
                # 测试实测追加了 3 次。两种形式都认：散文形式让协调方手写的
                # 裁定书也不会被重复追加。
                if (("i%d BLOCKED" % n) not in _old
                        and ("i%d 被判 BLOCKED" % n) not in _old):
                    try:
                        with open(r, "a") as f:
                            f.write(
                                "\n# ---- 追加于 %s ----\n"
                                "# 又一个要裁定的：%s 的 i%d 被判 BLOCKED（作者侧必修 0 条，"
                                "阻断全在协调方）。\n"
                                "# 上面那个问题如果已经处理完，请 rm 本文件后再看这一条 ——\n"
                                "# 一张陈旧的裁定书会把后续的 BLOCKED 吞掉（这正是加这段的原因）。\n"
                                "# 审计方的理由见 review/COORD-NOTE.md 和 review/i%d-findings.md。\n"
                                % (time.strftime("%F %T"), lid, n, n))
                    except OSError:
                        pass
            # 事件**在 if 外面**：一条线进入 BLOCKED 总要喊一声，不管裁定书在不在。
            # 直接用 event() 会每个轮询周期刷一次屏，所以用 say_once —— key 带上线 id
            # 和轮号，于是每条线每轮只喊一次，且跨守护重启仍然只喊一次。
            say_once("%s-blocked-i%d" % (lid, n),
                     "%s COORD-NEEDED i%d BLOCKED：作者侧必修 0 条，阻断全在协调方 —— "
                     "不再派作者轮，等裁定" % (lid, n))
            return None
        return None

    if head == "HDONE":
        # 这一轮的 harbor 三连跑完了。OK 就停下等交付（交付闸门只认 harbor/OK）；
        # 没 OK 就按上限再派一轮，让作者接着修。
        return harbor_next(lid, L)

    if head == "FAILED":
        if not _CAN_LAUNCH[0]:
            return None              # 同上：没槽位不扣 .retries
        tries = int(rd(os.path.join(L, ".retries"), "0") or 0)
        # 连着失败而且**一个字都没产出** ⇒ 这个角色的会话大概率坏了，换新的再试。
        #
        # 2026-11-30：此前只有**复核方**有换会话这条路（见上面 `session.reviewer` 两处），
        # **作者没有**。代价实测到了：09/etcd-io__etcd 的作者轮连续
        # `unrecognized_model` + 2–3 turns 就退出，而引擎每轮照旧 `--resume` 同一个会话 ——
        # **连续 45 轮空转**，98 轮里 48 次 REVISE、0 次收敛。
        # 那条线的复核方把性质写得很准：「派发/基础设施问题，不是候选产物缺陷」。
        # 同一个模型名在另外 24 条线上好着，所以不是模型的问题，是会话的。
        if tries >= 1 and _round_made_no_text(L):
            _role = "author"
            if len(st) > 2 and st[2] in ("reviewer", "auditor"):
                _role = st[2]
            _s = os.path.join(L, "session." + _role)
            if _session_rotation_allowed(_s):
                try:
                    os.rename(_s, _s + "-poisoned-%s" % time.strftime("%Y%m%d%H%M"))
                    event("%s 连续失败且零文本输出，换新 %s 会话重试（旧会话疑似坏了，已挪开不删）"
                          % (lid, _role))
                except OSError:
                    pass
        if tries >= 2:
            say_once(lid + "-failed", "%s COORD-NEEDED round failed twice: %s" % (lid, " ".join(st)[:200]))
            return None
        open(os.path.join(L, ".retries"), "w").write(str(tries + 1))
        rnd = st[1] if len(st) > 1 else ""

        def _prompt(stage_round):
            """重试要用的输入。**不在就现场重拼**，不要因为文件没了就把线挂住。

            2026-11-28（故障恢复后实测）：6 条线落到 `COORD-NEEDED round failed twice:
            FAILED d2 rc=2 no-report`，而 round.log 里的真实原因是
            `no prompt file .../in/d2.txt` —— 输入在那一轮跑过之后不见了
            （`in/` 里只剩 d1.txt 和 with-inbox-author-r2.txt）。
            谁删的没查出来，但引擎不该因此卡住：轮次输入是**可以重新拼出来的**
            （compose_round.py 读的都是盘上现成的东西），这正是「修好再继续」那条口径。
            实现阶段早先已经加过同样的自愈（IDONE 分支会重拼缺失的 in/i(N+1).txt），
            候选阶段漏了，这里补齐。
            """
            f = os.path.join(L, "in", stage_round + ".txt")
            if os.path.exists(f):
                return f
            stage = "d" if stage_round.startswith("d") else "i"
            # **compose_round.py <lid> <stage> K 写的是 in/<stage>(K+1).txt** —— 它拿「上一轮的轮号」，
            # 产出「下一轮的输入」。所以要重拼 dN，得传 N-1。
            # 2026-11-28：我第一版直接传了 N，于是 5 条线的 in/ 里被写出 d3.txt（而 ROUND 还是 1）——
            # 那比原来的 bug 更坏：引擎会**跳过 d2 直接派 d3**，等于凭空跳一轮。
            # 已经把那 5 个越号文件删掉了。这里按正确的偏移传，并且**只在号码对得上时**才认。
            try:
                prev = int(stage_round[1:]) - 1
            except ValueError:
                return os.path.join(L, "in", stage_round + ".txt")
            if prev < 0:
                return os.path.join(L, "in", stage_round + ".txt")
            try:
                out = subprocess.run([sys.executable, os.path.join(TOOLS, "compose_round.py"),
                                      lid, stage, str(prev)],
                                     capture_output=True, text=True, timeout=300,
                                     env=dict(os.environ, P=P))
                if out.returncode == 0 and os.path.exists(f) and os.path.getsize(f) > 0:
                    event("%s RECOMPOSED %s（重试时输入文件不在，已重拼）" % (lid, stage_round))
                    return f
                # 重拼没产出要的那个文件，但可能写出了别的号 —— 那种文件会让引擎跳轮，必须清掉。
                for junk in glob.glob(os.path.join(glob.escape(L), "in", stage + "*.txt")):
                    base = os.path.basename(junk)[:-4]
                    try:
                        num_j = int(base[1:])
                    except ValueError:
                        continue
                    if num_j > int(stage_round[1:]) and os.path.getmtime(junk) > time.time() - 120:
                        os.remove(junk)
                        event("%s 清掉重拼误产的越号输入 %s" % (lid, base))
                event("%s COORD-NEEDED 重试需要 in/%s.txt，重拼也没成功：rc=%d %s"
                      % (lid, stage_round, out.returncode, (out.stderr or "")[:160]))
            except Exception as e:                        # noqa: BLE001 - 重拼失败要带原因
                event("%s COORD-NEEDED 重拼 in/%s.txt 抛了 %s: %s"
                      % (lid, stage_round, type(e).__name__, e))
            return f          # 还是返回原路径：轮次脚本会打 no prompt file，至少原因清楚

        if rnd.startswith("i"):
            if "auditor" in st:
                return ("retry-audit-" + rnd, [os.path.join(TOOLS, "audit_round.sh"), lid, rnd[1:]])
            return ("retry-impl-" + rnd, [os.path.join(TOOLS, "impl_round.sh"), lid, _prompt(rnd)])
        if "reviewer" in st:
            return ("retry-review-" + rnd, [os.path.join(TOOLS, "review_round.sh"), lid, rnd[1:]])
        return ("retry-cand-" + rnd, [os.path.join(TOOLS, "cand_round.sh"), lid, _prompt(rnd)])
    return None


def dispatch_status(state, manual, paused, pending, clock=time.monotonic):
    """Report transitions, then hourly manual holds or five-minute model outages."""
    now = clock()
    why = "manual" if manual else "model" if paused else ""
    if why != state.get("why", ""):
        if state.get("why"):
            event("DISPATCH END_HOLD reason=%s elapsed_s=%d" %
                  (state["why"], max(0, now - state["since"])))
        state.update(why=why, since=now, last=None)
    if not why:
        return
    if state["last"] is None or now - state["last"] >= (3600 if manual else 300):
        event("DISPATCH HOLD reason=%s elapsed_s=%d pending=%d" %
              (why, max(0, now - state["since"]), pending))
        state["last"] = now


class P19AgentLimit:
    """Optionally vary the number of new starts up to the operator's hard cap.

    A smaller value drains naturally. Running rounds and solve jobs are never
    signalled. Replace the private text file atomically with a decimal count.
    A bad update retains the last valid value. Before the first valid reading
    the dispatcher does bookkeeping only.
    """

    def __init__(self, maximum):
        self.maximum = maximum
        self.path = None
        if os.environ.get("LOOM_BATCH") == "P19-checkpoint":
            self.path = os.environ.pop("LOOM_P19_AGENT_LIMIT_FILE", None)
        self.current = maximum if self.path is None else 0
        self.invalid = False

    def _read(self):
        import stat
        path = self.path
        if not os.path.isabs(path) or os.path.realpath(path) != path:
            raise ValueError
        parent = os.stat(os.path.dirname(path), follow_symlinks=False)
        if parent.st_uid != os.getuid() or parent.st_mode & 0o077:
            raise ValueError
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or info.st_mode & 0o077 or info.st_size > 32):
                raise ValueError
            raw = os.read(fd, 33)
            if (len(raw) != info.st_size or not re.fullmatch(rb"[1-9][0-9]*\n?", raw)
                    or not os.path.samestat(info, os.lstat(path))):
                raise ValueError
            value = int(raw)
            if value > self.maximum:
                raise ValueError
            return value
        finally:
            os.close(fd)

    def poll(self):
        if self.path is None:
            return self.maximum
        try:
            value = self._read()
        except (OSError, ValueError):
            if not self.invalid:
                event("P19 invalid agent limit, retaining %d of %d" % (self.current, self.maximum))
            self.invalid = True
        else:
            if value != self.current or self.invalid:
                event("P19 agent limit %d of %d" % (value, self.maximum))
            self.current = value
            self.invalid = False
        return self.current


def p19_dispatch_order(line, now):
    """Rank ready work only. step() remains the authority for all transitions."""
    path = os.path.join(line, "STATE")
    state = rd(path).split()
    head = state[0] if state else ""
    implementation = head == "IDONE" or int(rd(os.path.join(line, "IROUND"), "0") or 0) > 0
    # An interrupted review still owes the same verdict. step() checks
    # salvage and retry budgets before it can request another round.
    if head == "IDONE" and ("audited=NOVERDICT" in state or
                            not any(x.startswith("audited=") for x in state)):
        grade = 0  # author has returned, independent auditor still due
    elif "audited=TRIAL" in state or any(x.startswith("station-released=") for x in state):
        grade = 1
    # A failed first author round has not incremented IROUND. Give the
    # first explicit no-report retry a chance before fresh candidates.
    # This never launches a retry or changes the counter in step().
    elif (head == "FAILED" and len(state) >= 4
          and re.fullmatch(r"[di][1-9][0-9]*", state[1])
          and state[2:4] == ["rc=1", "no-report"]
          and rd(os.path.join(line, ".retries"), "0") == "0"):
        grade = 1
    elif implementation or (head == "DONE" and (
            "reviewed=NOVERDICT" in state or not any(x.startswith("reviewed=") for x in state))):
        grade = 2
    elif head == "DONE" and "reviewed=CONVERGED" in state:
        grade = 2
    else:
        grade = 3
    try:
        ready = min(os.stat(path, follow_symlinks=False).st_mtime, now)
    except OSError:
        ready = now
    # Keep final reviews and trial permissions ahead of the backlog.
    # After two hours even an untouched candidate can compete by age
    # with ordinary revisions. Otherwise that queue can grow forever.
    age = now - ready
    if grade == 0 or ("audited=TRIAL" in state and age >= 1800):
        priority = 0
    elif grade == 1:
        priority = 1
    elif age >= 7200 or (grade == 2 and age >= 1800):
        priority = 2
    elif grade == 2 or age >= 1800:
        priority = 3
    else:
        priority = 4
    return priority, ready, line


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-agents", type=int, default=int(os.environ.get("LOOM_MAX_AGENTS", "8")))
    ap.add_argument("--poll", type=int, default=60)
    ap.add_argument("lines", nargs="*")
    a = ap.parse_args()
    clear_counter_residue()
    dispatch = {}
    agent_limit = P19AgentLimit(a.max_agents)
    event("loomd start max_agents=%d lines=%s" % (a.max_agents, a.lines or "all"))
    while True:
        max_agents = agent_limit.poll()
        lines = [os.path.join(P, "lines", x) for x in a.lines] if a.lines else sorted(glob.glob(os.path.join(glob.escape(P), "lines", "*")))
        # 槽位不够时，**实现阶段优先**。原先按字母序派活，于是一条已经收敛、只差把题包做出来的线
        # 会排在另一条刚开第一轮的候选线后面 —— 而前者离「一道能交付的题」只有一两轮，后者还有五六轮。
        # 判据：线里有没有未消费的 in/i*.txt（实现阶段的输入），或者 IROUND 已经大于 0。
        # 2026-11-28 再加一档：**收尾的判决轮优先于开新活的作者轮**。
        # 实测：05/copier 已经 IDONE（三闸门全绿、只差审计落一个判决）却等了 16 分钟没派活，
        # 因为 05 的槽位刚好被同一类里一条新收敛的线的 i1 作者轮占满了 ——
        # 两条都算「实现阶段」，于是并列，按路径名 anaskhan96 < jinzhu 分出胜负。
        # 那是优先级反转：**一条离「交付」只差一个判决的线，让给了一条刚开始做题包的线。**
        # STATE 的头是 DONE/IDONE 就意味着下一步是判决轮（审计/复核），给它最高优先级。
        def _impl_first(L):
            head = (rd(os.path.join(L, "STATE"), "") or "").split(" ")[0]
            verdict_next = head in ("DONE", "IDONE")
            pend_i = bool(glob.glob(os.path.join(glob.escape(L), "in", "i*.txt")))
            started_i = int(rd(os.path.join(L, "IROUND"), "0") or 0) > 0
            return (0 if verdict_next else 1, 0 if (pend_i or started_i) else 1, L)
        if os.environ.get("LOOM_BATCH") == "P19-checkpoint":
            now = time.time()
            lines.sort(key=lambda line: p19_dispatch_order(line, now))
        else:
            lines.sort(key=_impl_first)
        running = [L for L in lines if alive(L)]
        # 端点死了等同于暂停：对着死端点派轮次只会把几小时的 agent 时间烧成 NOVERDICT。
        paused = os.path.exists(os.path.join(P, "PAUSE")) or not model_up()
        manual = paused and os.path.exists(os.path.join(P, "PAUSE"))
        pending = 0
        for L in lines:
            if alive(L):
                continue
            # 满载时零成本的记账照跑（救判决、改状态、报协调），但**会消耗重试预算的派发不要走**：
            # 2026-11-29 实测 09/vtereshkov__umka-lang 的 REAPED 在 30 秒里打了两次 ——
            # reap() 已经 bump 了计数器并记了事件，而循环因为没槽位把派发丢掉了，
            # 于是每个 poll 重复一次、两次之后就「补了两次尾巴还在 RUNNING」地报人，而它一次都没真跑。
            _CAN_LAUNCH[0] = not paused and len(running) < max_agents
            # 槽位满（或整类 PAUSE）时**仍然跑 step()**，只是不派活。
            # 2026-11-29（01 与 08 都报了同一条）：原先 `break` 在 step() 之前，于是满载时
            # 救判决、补尾巴、改状态、报 COORD-NEEDED 这些**零成本**的事全都不做 ——
            # 08 在 cap 从 10 降到 5 之后，直到在飞轮跌到 ≤4 才恢复记账；
            # 01 有两条线因此躺了 15.3 小时，而它们要的只是一次状态修正。
            nxt = step(L)
            if nxt and not paused and len(running) < max_agents:
                if not nxt[0].startswith("retry-"):
                    try:
                        os.remove(os.path.join(L, ".retries"))
                    except OSError:
                        pass
                launch(L, nxt[0], nxt[1])
                running.append(L)
            elif paused and nxt:
                pending += 1
        dispatch_status(dispatch, manual, paused, pending)
        time.sleep(a.poll)


if __name__ == "__main__":
    sys.exit(main())
