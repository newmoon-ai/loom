#!/usr/bin/env python3
"""campaign_times.py [--root <放各类战役根的目录>] [rounds|split|api] [--window-min N]

一场战役的时间都花在哪 —— 给「开多少并发、一天出多少题」的估算用。只读盘上已有的东西，不重跑任何事。

  rounds  每一轮的起止（round.log），按阶段出中位数 / p25 / p75 / 步数；正在跑的轮单列（右删失，不进中位数）；
          轮与轮之间的交接等了多久；复核判决分布；线龄。
  split   已结束的轮里，时间花在「等模型 / 跑工具 / 等子 agent」上各占多少（主会话文件的时间戳）。
  api     最近 N 分钟里每次 API 请求的模型耗时与输入大小（主会话文件的时间戳）。

目录形状：<root>/<类别>/lines/<线>/{round.log, STATE, review/, .cc-<角色>/projects/*/<会话>.jsonl}

口径（都是实测踩过的）：
- round.log 每轮开头一行 `==== <开始> <脚本> <线> …`，结束追加 run_agent 的 meta 行（start/end/turns）。
  脚本名决定阶段。smoke 线复制的主线历史保留原日志头的线名，独立轮记录自己的线名。
  按 (类别, 开始, 脚本, 日志头的线名) 去重。
- 一条模型回复会分几行写进会话文件（思考块、正文、工具调用各一行，同一个 message.id）：
  块与块之间也是模型在生成，要算进「等模型」。只算第一行时，「其它」会虚高到 45%。
- 会话文件里事件不足 10 个的轮（会话不在这条线目录下）不进占比，单独计数。
"""
import argparse
import collections
import glob
import json
import os
import re
import statistics as st
import time
from datetime import datetime

STAGE = {"cand_round.sh": "候选·作者", "review_round.sh": "候选·复核",
         "impl_round.sh": "实现·作者", "audit_round.sh": "实现·审计"}
now = time.time()


def lines(root):
    for L in sorted(glob.glob(os.path.join(root, "*", "lines", "*"))):
        if "/_removed/" not in L and os.path.exists(os.path.join(L, "round.log")):
            yield L


def lid(L):
    return "%s/%s" % (os.path.basename(os.path.dirname(os.path.dirname(L)))[:2], os.path.basename(L))


def t_local(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").timestamp()


def t_iso(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def q(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(p * len(v)))] if v else float("nan")


def h(s):
    return "%.1f h" % (s / 3600) if s >= 5400 else "%.0f 分" % (s / 60)


def parse_rounds(L, seen):
    """[{stage, start, end, turns, dup}]，dup=这一轮是 smoke 线抄来的主线历史"""
    category = os.path.basename(os.path.dirname(os.path.dirname(L)))
    out, cur = [], None
    for ln in open(os.path.join(L, "round.log"), errors="replace").read().splitlines():
        m = re.match(r"==== (\S+ \S+) \S*/(\w+_round\.sh) (\S+)", ln)
        if m:
            key = (category, m.group(1), m.group(2), m.group(3))
            cur = {"stage": STAGE.get(m.group(2), m.group(2)), "start": t_local(m.group(1)), "end": None,
                   "turns": None, "dup": key in seen}
            seen.add(key)
            out.append(cur)
            continue
        m = re.match(r"role=\w+ round=\d+ rc=(\d+) start=\S+ \S+ end=(\S+ \S+)", ln)
        if m and cur is not None and cur["end"] is None:
            cur["end"] = t_local(m.group(2))
            tm = re.search(r"turns=(\d+)", ln)
            cur["turns"] = int(tm.group(1)) if tm else None
    return out


def alive(L):
    try:
        pid = open(os.path.join(L, ".running")).read().split(" ")[0]
    except OSError:
        return False
    return pid.isdigit() and os.path.isdir("/proc/" + pid)


def cmd_rounds(root):
    seen = set()
    done = collections.defaultdict(list)
    running = collections.defaultdict(list)
    gaps, verdicts, ages = [], collections.Counter(), []
    for L in lines(root):
        rs = parse_rounds(L, seen)
        prev = None
        for i, r in enumerate(rs):
            if not r["dup"]:
                if prev and prev["end"] and r["start"] >= prev["end"]:
                    gaps.append((r["start"] - prev["end"], prev["stage"], r["stage"], lid(L)))
                if r["end"]:
                    done[r["stage"]].append((r["end"] - r["start"], r["turns"]))
                elif i == len(rs) - 1 and alive(L):
                    running[r["stage"]].append((now - r["start"], lid(L)))
            prev = r
        if rs:
            ages.append((now - min(r["start"] for r in rs)) / 3600)
        for p in glob.glob(os.path.join(L, "review", "[di][0-9]*-*")):
            m = re.search(r"/([di])\d+-(CONVERGED|REVISE|ABANDON|READY)$", p)
            if m:
                verdicts["%s(%s)" % (m.group(2), "候选" if m.group(1) == "d" else "实现")] += 1
    print("## 已结束的轮")
    print("%-8s %4s %9s %9s %9s %9s  %s" % ("阶段", "轮数", "中位", "p25", "p75", "最长", "步数中位"))
    for k in STAGE.values():
        v = [x[0] for x in done[k]]
        tv = [x[1] for x in done[k] if x[1]]
        if v:
            print("%-8s %4d %9s %9s %9s %9s  %s" % (k, len(v), h(st.median(v)), h(q(v, .25)), h(q(v, .75)),
                                                h(max(v)), int(st.median(tv)) if tv else "-"))
        else:
            print("%-8s %4d  （还没有结束的）" % (k, 0))
    print("\n## 正在跑的轮（已跑时长；没结束，不进上面的中位数）")
    for k in STAGE.values():
        v = running[k]
        if v:
            print("%-8s %3d 条  已跑中位 %s，最长 %s（%s）" % (k, len(v), h(st.median([x[0] for x in v])),
                                                     h(max(v)[0]), max(v)[1]))
    g = [x[0] for x in gaps]
    if g:
        print("\n## 交接（上一轮结束 → 下一轮开始）：%d 次，中位 %s，p90 %s，超过 30 分钟 %d 次" % (
            len(g), h(st.median(g)), h(q(g, .9)), sum(1 for x in g if x > 1800)))
        for x in sorted(gaps, reverse=True)[:5]:
            if x[0] > 1800:
                print("   %8s  %s → %s  %s" % (h(x[0]), x[1], x[2], x[3]))
    print("\n## 判决：" + "  ".join("%s %d" % kv for kv in sorted(verdicts.items())))
    if ages:
        print("## 线龄：%d 条，从第一轮到现在中位 %.1f h，最老 %.1f h" % (len(ages), st.median(ages), max(ages)))


def session_events(L):
    ev = []
    for f in glob.glob(os.path.join(L, ".cc-*", "projects", "*", "*.jsonl")):
        if "/subagents/" in f:
            continue
        for ln in open(f, errors="replace"):
            try:
                o = json.loads(ln)
            except Exception:
                continue
            t = t_iso(o["timestamp"]) if o.get("timestamp") else None
            if t:
                ev.append((t, o))
    ev.sort(key=lambda x: x[0])
    return ev


def out_tokens(ev, a, b):
    """时间窗里 assistant 回复的输出 token 合计（同一 message.id 多行时取最大的那个 usage）"""
    best = {}
    for t, o in ev:
        if a <= t <= b + 5 and o.get("type") == "assistant":
            m = o.get("message") or {}
            n = (m.get("usage") or {}).get("output_tokens") or 0
            k = m.get("id") or id(o)
            best[k] = max(best.get(k, 0), n)
    return sum(best.values())


def sub_events(L):
    ev = []
    for f in glob.glob(os.path.join(L, ".cc-*", "projects", "*", "*", "subagents", "*.jsonl")):
        for ln in open(f, errors="replace"):
            try:
                o = json.loads(ln)
            except Exception:
                continue
            t = t_iso(o["timestamp"]) if o.get("timestamp") else None
            if t:
                ev.append((t, o))
    return ev


def cmd_split(root):
    seen = set()
    agg = collections.defaultdict(collections.Counter)
    toks = collections.defaultdict(list)
    skip = collections.Counter()
    for L in lines(root):
        rs = [r for r in parse_rounds(L, seen) if r["end"] and not r["dup"]]
        if not rs:
            continue
        ev = session_events(L)
        sev = sub_events(L)
        names = {}
        for r in rs:
            a, b, stage = r["start"], r["end"], r["stage"]
            win = [(t, o) for t, o in ev if a <= t <= b + 5]
            if len(win) < 10:
                skip[stage] += 1
                continue
            ids, last_u, last_a = set(), None, None
            for t, o in win:
                m = o.get("message") or {}
                if o.get("type") == "assistant":
                    for c in m.get("content") or []:
                        if isinstance(c, dict) and c.get("type") == "tool_use":
                            names[c.get("id")] = c.get("name")
                    mid = m.get("id")
                    if mid in ids:
                        if last_a is not None:
                            agg[stage]["model"] += t - last_a
                        last_a = t
                        continue
                    ids.add(mid)
                    if last_u is not None:
                        agg[stage]["model"] += t - last_u
                    last_a, last_u = t, None
                elif o.get("type") == "user":
                    cs = m.get("content") if isinstance(m.get("content"), list) else []
                    tr = [c for c in cs if isinstance(c, dict) and c.get("type") == "tool_result"]
                    if tr and last_a is not None:
                        k = "sub" if names.get(tr[0].get("tool_use_id")) in ("Agent", "Task") else "tool"
                        agg[stage][k] += t - last_a
                    last_u = t
            agg[stage]["total"] += b - a
            agg[stage]["n"] += 1
            toks[stage].append((out_tokens(ev, a, b), out_tokens(sev, a, b)))
    for stage in STAGE.values():
        c = agg.get(stage)
        if not c or not c["total"]:
            continue
        tot = c["total"]
        print("%-8s %3d 轮 共 %6.1f h：等模型 %3.0f%%  等子agent %3.0f%%  跑工具 %3.0f%%  其它 %3.0f%%" % (
            stage, c["n"], tot / 3600, 100 * c["model"] / tot, 100 * c["sub"] / tot, 100 * c["tool"] / tot,
            100 * (tot - c["model"] - c["sub"] - c["tool"]) / tot))
    print("\n每轮输出 token（主会话 + 子 agent；这是推理吞吐真正花掉的量）：")
    for stage in STAGE.values():
        v = toks.get(stage)
        if v:
            tot = [x[0] + x[1] for x in v]
            print("%-8s %3d 轮  中位 %5.0fk（主 %4.0fk + 子 %4.0fk），p75 %5.0fk" % (
                stage, len(v), st.median(tot) / 1000, st.median([x[0] for x in v]) / 1000,
                st.median([x[1] for x in v]) / 1000, q(tot, .75) / 1000))
    if skip:
        print("会话事件不足、没进占比的轮：", dict(skip))


def cmd_api(root, window_min):
    lat, inp, cached = [], [], []
    for L in lines(root):
        for f in glob.glob(os.path.join(L, ".cc-*", "projects", "*", "*.jsonl")):
            if "/subagents/" in f or now - os.path.getmtime(f) > window_min * 60:
                continue
            prev_u, ids = None, set()
            for ln in open(f, errors="replace"):
                try:
                    o = json.loads(ln)
                except Exception:
                    continue
                t = t_iso(o["timestamp"]) if o.get("timestamp") else None
                if t is None:
                    continue
                if o.get("type") == "user":
                    prev_u = t
                elif o.get("type") == "assistant":
                    m = o.get("message") or {}
                    if m.get("id") in ids:
                        continue
                    ids.add(m.get("id"))
                    if now - t <= window_min * 60 and prev_u and 0 < t - prev_u < 3600:
                        lat.append(t - prev_u)
                        u = m.get("usage") or {}
                        tot = sum(u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens",
                                                          "cache_creation_input_tokens"))
                        if tot:
                            inp.append(tot)
                            cached.append((u.get("cache_read_input_tokens") or 0) / tot)
                    prev_u = None
    print("最近 %d 分钟 %d 次请求（到首个内容块为止；同一回复后续块的生成时间不在内）" % (window_min, len(lat)))
    if lat:
        print("每次请求：中位 %.0f 秒，p75 %.0f，p90 %.0f，最长 %.0f" % (st.median(lat), q(lat, .75), q(lat, .9), max(lat)))
    if inp:
        print("每次输入：中位 %.0fk token，p90 %.0fk；缓存命中中位 %.0f%%" % (
            st.median(inp) / 1000, q(inp, .9) / 1000, 100 * st.median(cached)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", nargs="?", default="rounds", choices=["rounds", "split", "api"])
    ap.add_argument("--root", default=os.environ.get("LOOM_CAMPAIGNS"),
                    help="放各类战役根的目录（<root>/<类别>/lines/<线>）；默认取环境变量 LOOM_CAMPAIGNS")
    ap.add_argument("--window-min", type=int, default=45)
    a = ap.parse_args()
    if not a.root:
        ap.error("要 --root 或环境变量 LOOM_CAMPAIGNS")
    {"rounds": lambda: cmd_rounds(a.root), "split": lambda: cmd_split(a.root),
     "api": lambda: cmd_api(a.root, a.window_min)}[a.what]()


if __name__ == "__main__":
    main()
