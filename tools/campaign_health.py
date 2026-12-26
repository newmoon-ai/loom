#!/usr/bin/env python3
"""campaign_health.py   协调方每一轮的健康扫描：状态分布、死掉 / 要人 / 停着的线、READY 包、近期 COORD/FAILED 事件、
推理服务负载、docker 数据盘。只读。

LOOM_CAMPAIGNS=<放各类战役根的目录> [LOOM_MODEL_URL=http://127.0.0.1:<端口>] [LOOM_DOCKER_DATA=<docker 数据目录>] \
  python3 tools/campaign_health.py

推理负载读 sglang 的 /metrics —— 那是瞬时值，只用来看「有没有排队」；算产能用服务日志（见 docs/THROUGHPUT.md）。
"""
import io
import glob, os, re, subprocess, collections, json, sys, time
import runpy
from pathlib import Path
_base = Path(__file__).resolve().parents[1]
_round_path = next(path for path in (_base / "core/tools/round_liveness.py",
                                    _base / "core-observed/tools/round_liveness.py") if path.is_file())
_active_pid = runpy.run_path(str(_round_path))["active_pid"]
ROOT = os.environ.get("LOOM_CAMPAIGNS") or sys.exit("要环境变量 LOOM_CAMPAIGNS（放各类战役根的目录）")
MODEL = os.environ.get("LOOM_MODEL_URL", "").rstrip("/")
DDATA = os.environ.get("LOOM_DOCKER_DATA", "/var/lib/docker")
now = time.time()
state = collections.Counter(); problems = []; ready = []; conv = []
def _rd(p, d="", *, errors=None):
    try:
        return open(p, errors=errors).read().strip()
    except OSError:
        return d


def lane_dispatch(folder, at):
    """Report only observed endpoint intervals. A PAUSE stops probes, so its status is unknown."""
    current = None
    last = "-"
    seconds = 0
    count = 0
    try:
        pause_at = os.stat(os.path.join(folder, "PAUSE")).st_mtime
    except OSError:
        pause_at = None
    try:
        with open(os.path.join(folder, "EVENTS.log"), errors="replace") as events:
            for row in events:
                if not row[19:].startswith((" MODEL ", " loomd start ", " DISPATCH HOLD reason=manual")):
                    continue
                try:
                    when = time.mktime(time.strptime(row[:19], "%Y-%m-%d %H:%M:%S"))
                except (ValueError, OverflowError):
                    continue
                if when > at or pause_at is not None and when > pause_at:
                    continue
                if row[20:].startswith("MODEL DOWN"):
                    last = "DOWN"
                    if current is None:
                        count += 1
                        current = when
                elif row[20:].startswith(("MODEL UP", "loomd start ", "DISPATCH HOLD reason=manual")):
                    if current is not None:
                        seconds += max(0, when-current)
                        current = None
                    last = "UP" if row[20:].startswith("MODEL UP") else "-"
    except OSError:
        pass
    active = max(0, (at if pause_at is None else min(pause_at, at))-current) if current is not None else 0
    paused = None if pause_at is None else max(0, int(at-pause_at))
    return dict(pause_s=paused, last=last, outages=count, observed_down_s=int(seconds+active),
                down_s=None if paused is not None else int(active))


def dispatch_report(root, now, problems):
    for d in sorted(glob.glob(os.path.join(glob.escape(root), "*", "lines"))):
        folder = os.path.dirname(d)
        name = os.path.basename(folder)
        info = lane_dispatch(folder, now)
        if info["pause_s"] is not None:
            problems.append("%s PAUSED %ds，手工暂停期间端点状态未知" % (name, info["pause_s"]))
        elif info["down_s"] is not None and info["down_s"] >= 300:
            problems.append("%s 最近一次 MODEL DOWN 持续 %ds，待核实" % (name, info["down_s"]))
        if info["outages"]:
            print("%s 端点记录 %d 次中断，累计观察 %ds，末次探测 %s" %
                  (name, info["outages"], info["observed_down_s"], info["last"]))


def pair_hold(line):
    if os.path.exists(os.path.join(line, "DELIVERED")):
        return None
    path = os.path.join(line, "PAIR-PAUSE")
    if os.path.realpath(path) != os.path.abspath(path) or not os.path.isfile(path):
        return None
    try:
        with open(path) as f:
            data = json.loads(f.read(4096))
        if (isinstance(data, dict) and data.get("task") == os.path.basename(line)
                and str(data.get("issue")).isdigit()
                and re.fullmatch(r"[a-z0-9._-]+", str(data.get("peer", "")))
                and re.fullmatch(r"[0-9a-f]{64}", str(data.get("pair", "")))):
            return "%s PAIR-PAUSE 等待同仓主版本 %s，反馈 #%s，原配对 %s" % (
                data["task"], data["peer"], data["issue"], data["pair"][:12])
    except (OSError, ValueError, RecursionError):
        pass
    return os.path.basename(line) + " PAIR-PAUSE 待复查"


dispatch_report(ROOT, now, problems)
delivery = collections.Counter()
pair_holds = []
for L in sorted(glob.glob(ROOT + "/*/lines/*")):
    cat = os.path.relpath(L, ROOT).split("/")[0]
    # 04 类只纳入状态汇总与 STOP 告警。
    include_details = not cat.startswith("04")
    # 04 类的 STATE 和 STOP 理由可能直接包含文件系统路径字节。
    errors = None if include_details else "replace"
    lid = "%s/%s" % (cat[:2], os.path.basename(L))
    if include_details:
        st = open(L + "/STATE").read().split() if os.path.exists(L + "/STATE") else ["?"]
    else:
        # 04 类的 STOP/READY 标记独立于 STATE，缺失的上下文不影响告警和计数。
        st = _rd(L + "/STATE", errors=errors).split()
    # STATE 原地覆盖时，扫描可能读到截断后尚未写入的文件。
    head = st[0] if st else "?"
    pid = _active_pid(L)
    live = bool(pid)
    has_ready = os.path.exists(L + "/READY")
    # 暂停会保留 READY。04 类仍需检查 STOP 告警，状态汇总继续优先计 READY。
    stop_path = L + "/STOP"
    why = None
    if (not has_ready or not include_details) and os.path.exists(stop_path):
        try:
            with open(stop_path, errors=errors) as stop:
                why = stop.read().strip()
        except FileNotFoundError:
            pass  # 恢复操作已移除 STOP，按线的其他标记继续统计。
        except OSError:
            why = ""  # 已确认停线，但理由不可读，沿用原有告警。
    if why is not None:
        if not why:
            problems.append("%s 停着（STOP，没写理由）%s" % (lid, " ".join(st[:3])))
        if not has_ready:
            state["STOP"] += 1
            if why:
                state["PARKED"] += 1
            continue
    if has_ready:
        hold = pair_hold(L)
        if hold:
            pair_holds.append(hold)
        if os.path.isfile(L + "/DELIVERED"):
            delivery["exported"] += 1
        elif hold:
            delivery["paired_hold"] += 1
        else:
            delivery["reviewed"] += 1
        state["READY"] += 1
        if include_details:
            ready.append(lid)
        continue
    if include_details:
        for v in glob.glob(L + "/review/d*-CONVERGED"):
            conv.append(lid)
    if any(glob.glob(L + "/review/d*-ABANDON")) and not live:
        state["ABANDON"] += 1; continue
    key = head + (" " + st[1][0] if len(st) > 1 and st[1][:1] in "di" else "")
    state[key + ("" if live or head not in ("RUNNING",) else "(死)")] += 1
    if not include_details:
        continue
    if head == "RUNNING" and not live:
        problems.append("%s RUNNING 但进程没了（守护进程会重试）%s" % (lid, " ".join(st[:4])))
    if head == "FAILED":
        problems.append("%s FAILED %s" % (lid, " ".join(st[:6])[:120]))
    r = L + "/.retries"
    if os.path.exists(r) and open(r).read().strip() not in ("", "0"):
        problems.append("%s 重试计数 %s" % (lid, open(r).read().strip()))
    # **线根的 READY 文件挡死派发**：loomd 的 step() 第一句就是
    # `if exists(L/STOP) or exists(L/READY): return None`。所以线根有 READY、
    # 而审计判的是 REVISE，这条线就永久不再被派发 —— 而且**没有任何报错**，
    # 症状只有「线不动」，平时的解释太多（容量满、排队、模型慢），所以必须专门查。
    # 2026-11-27 实测：全场 11 条线这样静默卡着，包括缺类的 10/tamasfe__aide；
    # 我自己的 coord_revoke 也漏了这一步（已修），撤回「成功」却一条都没起来。
    # **作者自己写的判决标记**：停在 IDONE、有 iK-READY/REVISE 标记、而 STATE 里没有 audited=，
    # 说明审计从没跑过（2026-11-27 实测 06/arx__arxlibertatis-smoke：标记是作者轮中途 08:04
    # 冒出来的，i3 全程没有 AUDIT-START/END，线被当成完成空转 5.5 小时）。
    # 注意只能在 IDONE 上判：线一开下一轮，STATE 就不再有 audited=，旧标记还在 —— 那不是问题。
    if st and st[0] == "IDONE" and "audited=" not in " ".join(st):
        _k = _rd(L + "/IROUND", "0")
        for _v in ("READY", "REVISE"):
            if os.path.exists("%s/review/i%s-%s" % (L, _k, _v)):
                problems.append("%s i%s-%s 标记在但审计没跑过（STATE 无 audited=）—— "
                                "判决疑似作者自报，挪开标记让审计真的跑" % (lid, _k, _v))
    if os.path.exists(L + "/READY") and "audited=REVISE" in " ".join(st):
        problems.append("%s 线根有 READY 文件但审计判 REVISE —— 派发被挡死，"
                        "把它挪成 READY-stale-i<K> 就会继续" % lid)

# 卡住的工具调用：一条 Bash 跑了超过 1 小时。不一定是坏事（大构建），但要人看一眼 ——
# 实测 2026-11-26 一个审计的 `grep -rl … /` 钻进 /proc，满 CPU 卡了 1 小时 41 分钟。
hung = []
alive_long = []   # 跑得久但确认还活着的（子 agent 在写）
for L in sorted(glob.glob(ROOT + "/*/lines/*")):
    pid = _active_pid(L)
    if not pid:
        continue
    js = sorted(glob.glob(L + "/rounds/*-r*.jsonl"), key=os.path.getmtime)
    if not js:
        continue
    try:
        with open(js[-1], "rb") as fh:
            fh.seek(max(0, os.path.getsize(js[-1]) - 4000))
            tail = fh.read().decode("utf-8", "replace").splitlines()[-1]
        o = json.loads(tail)
    except Exception:
        continue
    if o.get("type") == "tool_progress" and (o.get("elapsed_time_seconds") or 0) > 3600:
        # 长时间的 Agent 调用多半不是卡住，而是子 agent 在做盲测解题（那本来就要几小时）。
        # 看这条线下有没有子 agent 的记录在最近 10 分钟里被写过 —— 有就是活的，别报成卡住。
        # 实测 2026-11-27：08/arriven__db1000n 的 Agent 跑了 114 分钟被报成卡住，
        # 其实它的盲测子 agent 一直在写 —— 这种假警报每轮都要人手查一遍。
        live = ""
        subs = glob.glob(L + "/.cc-*/projects/*/*/subagents/*.jsonl")
        if subs:
            age = (now - max(os.path.getmtime(x) for x in subs)) / 60
            if age < 10:
                live = "（子 agent %.0f 分钟前还在写，盲测常态，不算卡）" % age
        # 还要分清「在烧 CPU」和「不动」：长时间的 Bash 多半是大构建、全盘哈希、打桩遍历 —— 在跑就别去杀它。
        # 实测 2026-11-27：01/etcd-io__raft 的 python3 跑了 89 分钟但 113% CPU（在算镜像归档哈希）、
        # 06/stripe__smokescreen-smoke 的 loominject 106 分钟 163% CPU。两个都在干活，杀了白丢。
        # 真正要人管的是「跑很久且几乎不占 CPU」—— 那种是等一个永远不来的东西（实测过 grep -rl / 钻进 /proc、
        # 以及在伪造时间下等闹钟的测试程序）。
        if not live:
            try:
                ps = subprocess.run(["ps", "-eo", "pid,ppid,stat,etimes,pcpu,comm", "--no-headers"],
                                    capture_output=True, text=True, timeout=20).stdout.splitlines()
                par, rows = {}, {}
                for ln2 in ps:
                    f = ln2.split(None, 5)
                    if len(f) == 6:
                        par[f[0]] = f[1]; rows[f[0]] = f
                busy = []
                for q, f in rows.items():
                    x, seen = q, 0
                    while x in par and seen < 40:
                        if x == pid:
                            busy.append(f); break
                        x = par[x]; seen += 1
                if busy:
                    top = max(busy, key=lambda f: float(f[4]))
                    if float(top[4]) > 20:
                        # 不要把「在烧 CPU」当成「在推进」—— 实测 2026-11-27：01/etcd-io__raft 的
                        # `iter(lambda: open(f).read(n), b'')` 死循环以 113% CPU 跑了 120 分钟，
                        # 上一版据此判它「在干活，不算卡」，判错了。现在只说事实，并把命令打出来让人看一眼。
                        live = "（后代 %s 占 %.0f%% CPU —— 在烧 CPU，但不一定在推进：死循环也这样，看下面的命令）" % (
                            top[5], float(top[4]))
                    else:
                        live = ""   # 几乎不占 CPU：保留在「可能卡住」里
            except Exception:
                pass
        line = "%s/%s %s 已跑 %.0f 分钟%s" % (os.path.relpath(L, ROOT).split("/")[0][:2], os.path.basename(L),
                                             o.get("tool_name"), o["elapsed_time_seconds"] / 60, live)
        (alive_long if live else hung).append(line)
coord = []
for f in glob.glob(ROOT + "/*/EVENTS.log"):
    for ln in open(f, errors="replace").read().splitlines()[-400:]:
        if "COORD-NEEDED" in ln or "FAILED" in ln:
            coord.append(ln[:160])
print("状态：", dict(sorted(state.items())))
print("READY：", ready or "无", " | 收敛过的线：", sorted(set(conv)) or "无")
print("要处理的：" + ("\n  " + "\n  ".join(problems) if problems else " 无"))
print("跑了超过 1 小时、可能卡住的工具调用：" + ("\n  " + "\n  ".join(hung) if hung else " 无"))
if alive_long:
    print("跑得久但确认还活着的：\n  " + "\n  ".join(alive_long))
print("近期 COORD/FAILED 事件：" + ("\n  " + "\n  ".join(coord[-6:]) if coord else " 无"))
try:
    m = subprocess.run(["curl", "-s", "--max-time", "5", MODEL + "/metrics"], capture_output=True, text=True).stdout if MODEL else ""
    g = {k: re.search(r"^sglang:%s\S* ([\d.]+)" % k, m, re.M) for k in ("num_running_reqs", "num_queue_reqs", "gen_throughput", "token_usage")}
    print("推理：" + "  ".join("%s=%s" % (k, v.group(1)[:7] if v else "?") for k, v in g.items()))
except Exception as e:
    print("推理：读不到", e)
d = subprocess.run(["df", "-h", DDATA], capture_output=True, text=True).stdout.splitlines()[-1].split()
print("docker 盘：%s 已用，余 %s" % (d[4], d[3]))

if delivery:
    print("READY 中，本地已导出 %d，等待同仓复核 %d，其余待导出 %d。外部交付须另验回读。" %
          (delivery["exported"], delivery["paired_hold"], delivery["reviewed"]))
for hold in pair_holds:
    print(hold)

def selfwritten_root_ready(lines):
    """线根有 READY 但 STATE 没有 audited=READY —— 作者自己写的，整条线会被静默停掉。

    2026-11-28 实测 05/jinzhu__copier：三闸门全绿、等审计，而线根的 READY 写于作者轮结束那一刻，
    于是 loomd 的 step() 第一行就 return None，**线被静默停住 76 分钟**：
    不算在跑、不算失败、不发事件，这个健康扫描当时也看不见它。
    """
    out = []
    for L in lines:
        if not os.path.exists(os.path.join(L, "READY")):
            continue
        st = ""
        try:
            st = io.open(os.path.join(L, "STATE"), encoding="utf-8", errors="replace").read()
        except OSError:
            pass
        if "audited=READY" not in st:
            out.append((L, (st.split() or ["?"])[0]))
    return out
