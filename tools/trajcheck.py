#!/usr/bin/env python3
"""trajcheck.py --root <战役根的父目录>

逐条线、逐轮检查原始事件流（rounds/*.jsonl）是否健康。只读，不改任何东西。

查的东西，以及为什么查：
  停住      在跑的轮次，事件流多久没写了（>20 分钟可疑）
  API 报错  流里的 error 事件、assistant 文本里的 API Error / 4xx / 5xx / overloaded / rate limit
  结束方式  已结束的轮次 result.subtype 是不是 success（error_max_turns、error_during_execution 都算异常）
  原地打转  同一条工具调用（同名同参数）连续出现 ≥5 次
  工具失败  tool_result is_error 的比例（>30% 可疑）
  会话接续  第二轮起的轮次，session_id 应该和本线第一轮相同（resume 接上了）
  压缩      compact_boundary 次数（一轮 ≥4 次可疑：每压一次 agent 就从摘要里重建一次任务）
  stderr    .err 里除了已知无害的那一行（模型不在 CLI 目录里）之外还有什么
"""
import collections
import glob
import json
import os
import re
import time

now = time.time()
BENIGN_ERR = re.compile(r"unrecognized_model")
APIERR = re.compile(r"API Error|\b(400|401|403|404|408|413|429|500|502|503|504|529)\b.*(error|Error)|"
                    r"overloaded|rate.?limit|context.{0,20}(length|window|overflow)|prompt is too long",
                    re.I)


def scan(p):
    r = {"events": 0, "asst": 0, "tools": 0, "tool_err": 0, "compacts": 0, "api_err": [],
         "result": None, "session": None, "loops": [], "bad_json": 0, "last_text": ""}
    prev, streak = None, 0
    with open(p, errors="replace") as fh:
        for ln in fh:
            try:
                o = json.loads(ln)
            except Exception:
                r["bad_json"] += 1
                continue
            r["events"] += 1
            t = o.get("type")
            if o.get("session_id") and not r["session"]:
                r["session"] = o["session_id"]
            if t == "system" and o.get("subtype") == "compact_boundary":
                r["compacts"] += 1
            if t == "error" or (t == "system" and o.get("subtype") in ("api_error", "error")):
                r["api_err"].append(json.dumps(o, ensure_ascii=False)[:160])
            if t == "result":
                r["result"] = o.get("subtype")
                if o.get("is_error"):
                    r["api_err"].append("result.is_error: " + str(o.get("result"))[:140])
            if t == "assistant":
                r["asst"] += 1
                for c in (o.get("message") or {}).get("content") or []:
                    if not isinstance(c, dict):
                        continue
                    if c.get("type") == "text":
                        txt = c.get("text") or ""
                        r["last_text"] = txt[-300:]
                        if APIERR.search(txt) and len(txt) < 400:
                            r["api_err"].append("assistant 文本: " + txt[:140].replace("\n", " "))
                    if c.get("type") == "tool_use":
                        r["tools"] += 1
                        # 比较**完整参数的哈希**，不能截断：第一版只比前 400 个字符，于是「写不同的文件但开头都是同一段
                        # 许可证头」和「命令都以同一段很长的 cd 路径开头」全被误报成原地打转。
                        import hashlib
                        full = json.dumps(c.get("input"), sort_keys=True)
                        key = (c.get("name"), hashlib.sha1(full.encode()).hexdigest(), full[:100])
                        if key == prev:
                            streak += 1
                            if streak == 5:
                                r["loops"].append("%s ×5+: %s" % (key[0], key[2]))
                        else:
                            prev, streak = key, 1
            if t == "user":
                for c in (o.get("message") or {}).get("content") or []:
                    if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("is_error"):
                        r["tool_err"] += 1
    return r


rows, issues = [], collections.defaultdict(list)
import argparse
_ap = argparse.ArgumentParser(); _ap.add_argument("--root", required=True)
ROOT = _ap.parse_args().root
for L in sorted(glob.glob(ROOT + "/*/lines/*")):
    if not os.path.isdir(L):
        continue
    cat = os.path.basename(os.path.dirname(os.path.dirname(L)))
    lid = "%s/%s" % (cat.split("-")[0], os.path.basename(L))
    pid = ""
    if os.path.exists(L + "/.running"):
        pid = open(L + "/.running").read().split(" ")[0]
    alive = pid.isdigit() and os.path.isdir("/proc/" + pid)
    js = sorted(glob.glob(L + "/rounds/*-r*.jsonl"), key=os.path.getmtime)
    if not js:
        continue
    sess_by_role = {}
    for p in js:
        b = os.path.basename(p)
        role = b.split("-r")[0]
        s = scan(p)
        newest = (p == js[-1])
        meta = p[:-6] + ".meta"
        done = os.path.exists(meta)
        tag = "%s %s" % (lid, b.replace(".jsonl", ""))
        # 会话接续：同一角色第二轮起应当是同一个 session
        if s["session"]:
            first = sess_by_role.setdefault(role, s["session"])
            if s["session"] != first:
                issues["会话没接上"].append("%s  本轮 %s ≠ 首轮 %s" % (tag, s["session"][:8], first[:8]))
        if done and s["result"] not in ("success", None):
            issues["轮次异常结束"].append("%s  result=%s" % (tag, s["result"]))
        if done and s["result"] is None and s["asst"] > 0:
            issues["轮次结束但没有 result 事件"].append(tag)
        if s["api_err"]:
            issues["API 报错"].append("%s  %d 条，例：%s" % (tag, len(s["api_err"]), s["api_err"][0]))
        if s["loops"]:
            issues["原地打转"].append("%s  %s" % (tag, s["loops"][0]))
        if s["tools"] >= 20 and s["tool_err"] / max(1, s["tools"]) > 0.30:
            issues["工具调用大面积失败"].append("%s  %d/%d 失败" % (tag, s["tool_err"], s["tools"]))
        if s["compacts"] >= 4:
            issues["压缩次数过多"].append("%s  %d 次" % (tag, s["compacts"]))
        if s["bad_json"] > 1:
            issues["事件流有坏行"].append("%s  %d 行" % (tag, s["bad_json"]))
        if newest and alive:
            idle = (now - os.path.getmtime(p)) / 60
            if idle > 20:
                issues["在跑但停住了"].append("%s  %.0f 分钟没写事件流" % (tag, idle))
        err = p[:-6] + ".err"
        if os.path.exists(err):
            extra = [l for l in open(err, errors="replace").read().splitlines()
                     if l.strip() and not BENIGN_ERR.search(l)]
            if extra:
                issues["stderr 有非预期内容"].append("%s  %s" % (tag, extra[0][:140]))
        rows.append((tag, s["asst"], s["tools"], s["tool_err"], s["compacts"], s["result"], alive and newest))

print("扫了 %d 条线的 %d 个轮次（%d 个在跑）\n"
      % (len({r[0].split(" ")[0] for r in rows}), len(rows), sum(1 for r in rows if r[6])))
tot_tools = sum(r[2] for r in rows); tot_err = sum(r[3] for r in rows)
print("全体：assistant 步 %d、工具调用 %d、工具失败 %d（%.1f%%）、压缩 %d 次"
      % (sum(r[1] for r in rows), tot_tools, tot_err, 100.0 * tot_err / max(1, tot_tools),
         sum(r[4] for r in rows)))
res = collections.Counter(r[5] for r in rows if not r[6])
print("已结束轮次的结束方式：", dict(res))
print()
if not issues:
    print("没有发现异常。")
for k in ["在跑但停住了", "API 报错", "轮次异常结束", "轮次结束但没有 result 事件", "原地打转",
          "工具调用大面积失败", "会话没接上", "压缩次数过多", "事件流有坏行", "stderr 有非预期内容"]:
    v = issues.get(k)
    if not v:
        print("✓ %-22s 0" % k)
        continue
    print("✗ %-22s %d 处" % (k, len(v)))
    for x in v[:8]:
        print("     " + x)
    if len(v) > 8:
        print("     … 还有 %d 处" % (len(v) - 8))
