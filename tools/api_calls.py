#!/usr/bin/env python3
"""api_calls.py <放各类战役根的目录> <分钟>

每次 API 调用：发出（api-request.timestamp）→ 回复最后一个内容块写完（requestRef 指回的 assistant 行的最大时间戳）。
同时取输出 token（这些行里 usage.output_tokens 的最大值）、思考时长（thinkingDurationMs），算每次调用的生成速度。只读。

读会话日志：api-request 是发出时刻，assistant 行的 requestRef 指回请求。2026-11-26 用它回答「是不是在等模型」：
中位 23 秒/次、思考占 75%、≥2 分钟的 11% 调用占 51% 时长。
"""
import glob, json, os, sys, time, statistics as st
from datetime import datetime
ROOT = sys.argv[1]; WIN = float(sys.argv[2]) * 60
now = time.time()
def ts(s):
    try: return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception: return None
req, last, outk, think, inp = {}, {}, {}, {}, {}
for f in glob.glob(ROOT + "/*/lines/*/.cc-*/projects/*/**/*.jsonl", recursive=True):
    if now - os.path.getmtime(f) > WIN + 3600: continue
    for ln in open(f, errors="replace"):
        if '"api-request"' not in ln and '"requestRef"' not in ln: continue
        try: o = json.loads(ln)
        except Exception: continue
        t = ts(o.get("timestamp", ""))
        if t is None: continue
        if o.get("type") == "api-request":
            req[o["id"]] = t
        elif o.get("type") == "assistant" and o.get("requestRef"):
            r = o["requestRef"]; u = (o.get("message") or {}).get("usage") or {}
            last[r] = max(last.get(r, 0), t)
            outk[r] = max(outk.get(r, 0), u.get("output_tokens") or 0)
            inp[r] = max(inp.get(r, 0), (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0))
            if o.get("thinkingDurationMs"): think[r] = max(think.get(r, 0), o["thinkingDurationMs"] / 1000)
rows = []
for r, t0 in req.items():
    if r in last and now - t0 <= WIN and last[r] >= t0:
        d = last[r] - t0
        rows.append((d, outk.get(r, 0), think.get(r, 0), inp.get(r, 0)))
def q(v, p):
    v = sorted(v); return v[min(len(v) - 1, int(p * len(v)))]
print("最近 %.0f 分钟：%d 次 API 调用（主会话 + 子 agent）" % (WIN / 60, len(rows)))
if not rows:
    sys.exit(0)

lat = [r[0] for r in rows]
ok = [r for r in rows if r[1] > 0 and r[0] > 0.5]
print("每次调用 发出→回复写完：中位 %.0f 秒，p25 %.0f，p75 %.0f，p90 %.0f，最长 %.0f" % (
    st.median(lat), q(lat, .25), q(lat, .75), q(lat, .9), max(lat)))
thinking = [r[2] for r in ok if r[2]]
if ok:
    output = [r[1] for r in ok]
    thinking_summary = "中位 %.0f 秒" % st.median(thinking) if thinking else "无有效样本"
    print("每次调用的输出：中位 %.0f token，p90 %.0f；其中思考时长%s" % (
        st.median(output), q(output, .9), thinking_summary))
    spd = [r[1] / r[0] for r in ok]
    print("每次调用的生成速度（输出 token ÷ 用时）：中位 %.1f tok/s，p25 %.1f，p75 %.1f" % (st.median(spd), q(spd, .25), q(spd, .75)))
else:
    print("每次调用的输出：无有效样本")
    print("每次调用的生成速度（输出 token ÷ 用时）：无有效样本")

input_tokens = [r[3] for r in rows if r[3]]
if input_tokens:
    print("每次调用的输入：中位 %.0fk token" % (st.median(input_tokens) / 1000))
else:
    print("每次调用的输入：无有效样本")
b = [(0, 10), (10, 30), (30, 60), (60, 120), (120, 300), (300, 1e9)]
print("耗时分布：" + "  ".join("%s %d%%" % (("%d–%ds" % x) if x[1] < 1e9 else ">%ds" % x[0], 100 * sum(1 for v in lat if x[0] <= v < x[1]) / len(lat)) for x in b))
big = sorted(ok, key=lambda r: -r[0])[:5]
slowest_summary = "；".join("%.0f 秒 / %d token / %.1f tok/s" % (r[0], r[1], r[1] / r[0]) for r in big)
print("最慢的 5 次：" + (slowest_summary or "无有效样本"))
tot = sum(r[0] for r in rows); th = sum(min(r[2], r[0]) for r in rows)
slow = sum(r[0] for r in rows if r[0] >= 120)
slow_calls = 100 * sum(1 for r in rows if r[0] >= 120) / len(rows)
if tot:
    print("合计：全部调用共 %.1f 小时，其中思考占 %.0f%%；≥2 分钟的那 %.0f%% 调用占了总时长的 %.0f%%" % (
        tot / 3600, 100 * th / tot, slow_calls, 100 * slow / tot))
else:
    print("合计：全部调用共 0.0 小时，≥2 分钟的调用占 %.0f%%；思考和慢调用时长占比无法计算（总时长为零）" % slow_calls)
# 思考样本来自 ok。各指标都有样本时沿用基座的汇总文案。
legacy_note = "（中位 23 秒被长尾拉高）" if thinking and input_tokens else ""
print("平均每次调用 %.0f 秒%s；输出撞上 32000 上限的 %d 次" % (
    tot / len(rows), legacy_note, sum(1 for r in rows if r[1] >= 32000)))
