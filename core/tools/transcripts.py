#!/usr/bin/env python3
"""transcripts.py index|export|verify <线目录> [--out DIR]

把一条线的原始轨迹整理成**别人和外面的监督 agent 能直接读**的东西。

为什么要专门做这件事：两个 agent 的轨迹是这条产线唯一的一手证据 —— 后面要迭代提示词、要查「这个判断是哪一轮
谁下的」、要让外部监督方复核我们有没有自己放水，都只能靠它。轨迹散在 rounds/、in/、gates/、review/、snap/ 五个
地方，不索引就等于没有。

  index   从文件系统重建 LINE.jsonl（幂等）：每一轮一行，输入 → 产物 → 闸门 → 判决，带用量与墙钟
  export  生成人读的 TRANSCRIPT.md：逐轮的输入摘要、agent 的消息与工具调用、闸门结论、判决原文
  verify  检查链条完整：每一轮都要有输入、有原始事件流、有产物快照、有判决；缺什么逐条列出

**原始文件一律不删、不改写**（`rounds/*.jsonl` 是 harness 的原始事件流）。要别的格式就从它现场转 ——
我们有过一次转换器丢了注入块、系统提示词、工具声明三层，那批轨迹就不能用了。
"""
import argparse
import glob
import json
import os
import re
import sys
import time


def rd(p, limit=None):
    try:
        s = open(p, encoding="utf-8", errors="replace").read()
    except OSError:
        return ""
    return s if limit is None or len(s) <= limit else s[:limit] + "\n…(截断，全文见 %s)" % p


def parse_jsonl(p):
    """原始事件流 → 一轮的摘要。用量按每条 assistant 消息累加：被杀掉的轮次没有 result 事件。"""
    m = {"events": 0, "steps": 0, "tool_calls": 0, "tools": {}, "input_tokens": 0, "output_tokens": 0,
         "cache_read_tokens": 0, "session": "", "result": "", "duration_s": 0, "last_text": "",
         # 心跳：`system/thinking_tokens` 是 harness 每估一次 thinking token 就发一条的计数器事件，
         # 不带任何内容。实测一轮作者 72586 条事件里有 71216 条是它（24 MB 里的 14 MB）。
         # 它必须单独记：算进 events 的话，「这一轮多少个事件」会虚高两个数量级，指标就没用了。
         "heartbeat": 0,
         # 压缩边界：这一轮里上下文被压掉几次。**这是给读轨迹的人的警告**，不是统计口味 ——
         # 压缩之后 agent 是从摘要里重建任务的，它后面说的话不一定还对得上最初那份输入。
         # 实测单轮压缩过 3 次。
         "compacts": 0,
         # 有的推理服务（实测 sglang 的 Anthropic 接口）每条 assistant 事件都报 output_tokens=0。
         # 那时 out=0 不是「没输出」，而是「没上报」。用 assistant 的文本 + 工具参数字符数当实测替代量，
         # 并把 output_reported 记下来，免得后面有人把 0 当成真值去算成本或筛数据。
         "assistant_chars": 0, "output_reported": False}
    if not os.path.exists(p):
        return m
    if p.endswith(".gz"):
        import gzip
        fh = gzip.open(p, "rt", errors="replace")
    else:
        fh = open(p, errors="replace")
    for line in fh:
        try:
            e = json.loads(line)
        except Exception:
            continue
        t = e.get("type")
        if t == "system":
            sub = e.get("subtype")
            if sub == "thinking_tokens":
                m["heartbeat"] += 1
                continue
            if sub == "compact_boundary":
                m["compacts"] += 1
        m["events"] += 1
        if e.get("session_id") and not m["session"]:
            m["session"] = e["session_id"]
        if t == "assistant":
            m["steps"] += 1
            u = (e.get("message") or {}).get("usage") or {}
            m["input_tokens"] += u.get("input_tokens", 0) or 0
            m["output_tokens"] += u.get("output_tokens", 0) or 0
            m["cache_read_tokens"] += u.get("cache_read_input_tokens", 0) or 0
            for b in (e.get("message") or {}).get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    m["tool_calls"] += 1
                    m["tools"][b.get("name", "?")] = m["tools"].get(b.get("name", "?"), 0) + 1
                    m["assistant_chars"] += len(json.dumps(b.get("input") or "", ensure_ascii=False))
                elif b.get("type") == "text" and b.get("text", "").strip():
                    m["last_text"] = b["text"][-4000:]
                    m["assistant_chars"] += len(b["text"])
            if (u.get("output_tokens") or 0) > 0:
                m["output_reported"] = True
        elif t == "result":
            m["result"] = str(e.get("subtype"))
            m["duration_s"] = round((e.get("duration_ms") or 0) / 1000)
    fh.close()
    return m


def rounds(L):
    """这条线的每一轮，按发生顺序：(阶段, 编号, 角色, 文件们)。"""
    # 同一轮可能以三种形态存在：线目录里的原始 `.jsonl`，周期包里的 `.jsonl.gz`（原样压缩）
    # 和 `.slim.jsonl`（去掉心跳）。verify 要能直接跑在**别人收到的那份周期包**上，
    # 所以三种都认，按这个优先级取一份。
    seen, out = {}, []
    for pat, kind in (("*-r*.jsonl", "raw"), ("*-r*.jsonl.gz", "gz"), ("*-r*.slim.jsonl", "slim")):
        for f in sorted(glob.glob(os.path.join(L, "rounds", pat))):
            b = os.path.basename(f)
            mt = re.match(r"(author|reviewer)-r(\d+)\.(jsonl|jsonl\.gz|slim\.jsonl)$", b)
            if not mt:
                continue
            key = (mt.group(1), int(mt.group(2)))
            if key in seen:
                continue
            seen[key] = kind
            stem = os.path.join(os.path.dirname(f), "%s-r%s" % (mt.group(1), mt.group(2)))
            out.append({"role": mt.group(1), "n": int(mt.group(2)), "jsonl": f, "kind": kind,
                        "meta": rd(stem + ".meta").strip(), "err": stem + ".err",
                        "mtime": os.path.getmtime(f)})
    return sorted(out, key=lambda r: r["mtime"])


def verdicts(L):
    v = {}
    for p in glob.glob(os.path.join(L, "review", "*-*")):
        b = os.path.basename(p)
        mt = re.match(r"([di]\d+)-(CONVERGED|REVISE|ABANDON|READY)$", b)
        if mt:
            v[mt.group(1)] = mt.group(2)
    return v


def do_index(L):
    rows = []
    vs = verdicts(L)
    for r in rounds(L):
        s = parse_jsonl(r["jsonl"])
        rows.append({
            "line": os.path.basename(L.rstrip("/")), "role": r["role"], "round": r["n"],
            "at": time.strftime("%F %T", time.localtime(r["mtime"])),
            "session": s["session"], "steps": s["steps"], "tool_calls": s["tool_calls"],
            "tools": s["tools"], "input_tokens": s["input_tokens"], "output_tokens": s["output_tokens"],
            "cache_read_tokens": s["cache_read_tokens"], "result": s["result"], "duration_s": s["duration_s"],
            "assistant_chars": s["assistant_chars"], "output_tokens_reported": s["output_reported"],
            "events": s["events"], "heartbeat_events": s["heartbeat"], "compacts": s["compacts"],
            "transcript": os.path.relpath(r["jsonl"], L), "meta": r["meta"],
        })
    for k, v in sorted(vs.items()):
        rows.append({"line": os.path.basename(L.rstrip("/")), "verdict": v, "stage_round": k,
                     "findings": "review/%s-findings.md" % k, "request": "review/%s-request.md" % k})
    p = os.path.join(L, "LINE.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("写了 %s（%d 行）" % (p, len(rows)))
    return rows


def do_export(L, out):
    os.makedirs(out, exist_ok=True)
    lid = os.path.basename(L.rstrip("/"))
    vs = verdicts(L)
    body = ["# 轨迹 · %s" % lid, "",
            "原始事件流在 `rounds/*.jsonl`（harness 原样输出，不做转换）。这份是给人和外部监督方读的索引。", "",
            "- 线目录：`%s`" % L,
            "- 原料（BRIEF）：", "", "```", rd(os.path.join(L, "BRIEF.md"), 2000), "```", ""]
    tot = {"steps": 0, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "assistant_chars": 0}
    for r in rounds(L):
        s = parse_jsonl(r["jsonl"])
        for k in tot:
            tot[k] += s[k]
        tag = ("d%d" % r["n"]) if r["role"] == "author" else None
        body += ["---", "", "## %s 第 %d 轮（%s）" % ("作者" if r["role"] == "author" else "复核/审计",
                                                     r["n"], time.strftime("%F %T", time.localtime(r["mtime"]))), "",
                 "- 会话 `%s`，%d 步，%d 次工具调用（%s），in %d / out %s / cached %d，输出字符 %d，%s，%d 秒"
                 % (s["session"][:8], s["steps"], s["tool_calls"],
                    ", ".join("%s×%d" % kv for kv in sorted(s["tools"].items())) or "无",
                    s["input_tokens"],
                    str(s["output_tokens"]) if s["output_reported"] else "未上报",
                    s["cache_read_tokens"], s["assistant_chars"], s["result"] or "没有 result 事件",
                    s["duration_s"]),
                 "- 原始流：`%s`（%d 个事件，另有 %d 条 thinking_tokens 心跳未计）"
                 % (os.path.relpath(r["jsonl"], L), s["events"], s["heartbeat"]), ""]
        if s["compacts"]:
            body += ["> **这一轮上下文被压缩了 %d 次。** 压缩之后 agent 是从摘要里重建任务的，"
                     "它后面的判断不一定还对得上 `in/` 里那份输入原文 —— 读到后半段有漂移时，"
                     "先看这个数，再看输入。" % s["compacts"], ""]
        if s["last_text"]:
            body += ["<details><summary>这一轮最后说的话（报告）</summary>", "", "```", s["last_text"], "```",
                     "</details>", ""]
    body += ["---", "", "## 判决", ""]
    for k, v in sorted(vs.items()):
        body += ["- `%s` → **%s**；意见 `review/%s-findings.md`，指令 `review/%s-request.md`" % (k, v, k, k)]
    body += ["", "## 合计", "",
             "- %d 步、%d 次工具调用、in %d token、输出 %d 字符" % (tot["steps"], tot["tool_calls"],
                                                                   tot["input_tokens"], tot["assistant_chars"]),
             "- out token：%s（这台推理服务每条 assistant 事件都报 0，所以上面用实测的输出字符数代替）"
             % (tot["output_tokens"] or "未上报"), ""]
    p = os.path.join(out, "TRANSCRIPT.md")
    open(p, "w", encoding="utf-8").write("\n".join(body) + "\n")
    print("写了 %s" % p)


def do_verify(L):
    """链条完整性。

    注意「还在跑」和「坏了」要分开：.meta、产物快照、会话 id、判决都是**一轮结束时**才写的，
    所以正在跑的那一轮缺它们是正常的。不分开的话，verify 对每条活着的线都报 FAIL，没人会再信它。
    """
    bad = []
    state = rd(os.path.join(L, "STATE")).strip()
    live = state.startswith("RUNNING")
    if live:
        print("注意：这条线正在跑（%s）——在飞的那一轮缺 .meta / 快照 / 判决是正常的" % state[:60])
    rs = rounds(L)
    if not rs:
        bad.append("没有任何 rounds/*.jsonl —— 这条线还没跑过，或者轨迹被删了")
    vs = verdicts(L)
    newest = max((r["mtime"] for r in rs), default=0)
    for r in rs:
        tag = "%s%d" % ("d" if r["role"] == "author" else "rev", r["n"])
        inflight = live and r["mtime"] == newest
        if os.path.getsize(r["jsonl"]) == 0 and not inflight:
            bad.append("%s 的原始流是空的" % tag)
        if not r["meta"] and not inflight:
            bad.append("%s 没有 .meta（谁、第几轮、会话、退出码）" % tag)
    # 作者的每一轮都要有当初喂进去的输入原文
    for p in sorted(glob.glob(os.path.join(L, "in", "d*.txt"))) + sorted(glob.glob(os.path.join(L, "in", "i*.txt"))):
        if os.path.getsize(p) == 0:
            bad.append("输入 %s 是空的" % os.path.basename(p))
    na = sum(1 for r in rs if r["role"] == "author")
    ns = len(glob.glob(os.path.join(L, "snap", "*")))
    done_a = na - (1 if live else 0)          # 已经结束的作者轮
    if done_a > 0 and not ns:
        bad.append("有 %d 轮作者已结束但没有任何产物快照（snap/）" % done_a)
    if done_a > 0 and not vs:
        bad.append("有已结束的轮次但没有任何判决标记（review/<轮>-<判决>）")
    if not os.path.exists(os.path.join(L, "session.author")) and done_a > 0:
        bad.append("缺 session.author —— 会话 id 没记下来，后面续不上同一个会话")
    nr = len(rs) - na
    if nr > 0 and not os.path.exists(os.path.join(L, "session.reviewer")):
        bad.append("跑过复核但缺 session.reviewer")
    print("轮次 %d（作者 %d / 复核 %d），快照 %d，判决 %d" % (len(rs), na, len(rs) - na, ns, len(vs)))
    for b in bad:
        print("FAIL " + b)
    print("\nOVERALL %s" % ("PASS" if not bad else "FAIL（%d）" % len(bad)))
    return 1 if bad else 0


BUNDLE_README = """# 生成周期包 · {lid}

这**不是**任务包。任务包里装的是评测要用的东西（Harbor 目录 + 成品镜像），不含轨迹。
这一份装的是**这道题是怎么被做出来的**：两个 agent 的原始轨迹、每一轮喂进去的原文、
协调方自己重跑的闸门、复核方的意见与判决。给外部监督方和以后迭代提示词的人看。

## 这条线做了什么

- 类别：`{cat}`
- 原料（统一输入，只有这一个超集 docker 镜像）：见 `BRIEF.md`
- 轮次：作者 {na} 轮 / 复核 {nr} 轮
- 判决：{verdicts}
- 用量合计：{steps} 步、{tools} 次工具调用、in {tin} token、out {tout}

## 怎么读

| 看什么 | 读哪里 |
|---|---|
| 一眼看完全过程 | `TRANSCRIPT.md`（逐轮索引：会话、步数、工具分布、用量、这一轮最后说的话） |
| 机器可读的链 | `LINE.jsonl`（一行一轮：输入 → 产物 → 闸门 → 判决） |
| **agent 当时看到的是什么** | `in/<轮>.txt` —— 每一轮喂进去的原文，含上一轮意见与闸门原文 |
| agent 当时做了什么 | `rounds/<角色>-rN.jsonl.gz` —— harness 的原始事件流，**没有做过任何转换**，只是压了一下 |
| 同上，但好读 | `rounds/<角色>-rN.slim.jsonl` —— 和上面那份一样，**只去掉了 `system/thinking_tokens` 心跳**（不带内容的 token 计数器事件，占了 76% 的行）。要逐字节核对就用 `.gz` 那份 |
| 每一轮交出来的东西 | `snap/<轮>/` |
| 协调方自己量到了什么 | `gates/`（**不是** agent 自报的，是协调方独立重跑的） |
| 对面怎么说的 | `review/<轮>-findings.md`、`-request.md`、以及判决标记文件 |

## 两条要知道的规矩

1. 闸门由协调方重跑，**作者报告里的「全绿」不算证据** —— 所以 `gates/` 和 agent 的说法可能不一致，
   不一致时以 `gates/` 为准。
2. 原始事件流不删不改写。要别的格式就从它现场转。
3. **上下文压缩过的轮次要当心。** `TRANSCRIPT.md` 会在那一轮下面写明压了几次；压缩之后 agent 是从
   摘要里重建任务的，后半段的判断不一定还对得上 `in/` 里那份输入原文。

体量：原始事件流 {raw_mb:.1f} MB，压成 {gz_mb:.1f} MB；去掉心跳的 slim 共 {slim_mb:.1f} MB。
"""


def pack_rounds(L, dst):
    """原始事件流搬进周期包：**原样 gzip 一份**，再另给一份去掉心跳的 slim 供阅读。

    为什么不直接拷：事件流里 76% 的行是 `system/thinking_tokens` 心跳（实测一轮 24 MB 里 14 MB，
    71216 条里 0 条带内容）。整场战役的 rounds/ 已经 500 MB，再翻几倍就没人会去下载它了 ——
    而轨迹的全部价值就在「有人真的会去读」。

    但也**不许**把心跳从唯一的那份里删掉：我们有过一次转换器丢了注入块/系统提示词/工具声明三层，
    那批轨迹直接作废。所以规矩是「原始的那份一个字节都不动，只是压起来；要好读的另给一份，
    并写明它少了什么」。gzip 对这种重复 JSON 很狠：24 MB → 3.2 MB。
    """
    import gzip
    os.makedirs(dst, exist_ok=True)
    raw_b = gz_b = slim_b = 0
    for src in sorted(glob.glob(os.path.join(L, "rounds", "*"))):
        b = os.path.basename(src)
        if not b.endswith(".jsonl"):
            if os.path.isfile(src):                      # .meta / .err 原样拷
                open(os.path.join(dst, b), "wb").write(open(src, "rb").read())
            continue
        raw_b += os.path.getsize(src)
        with open(src, "rb") as fh, gzip.open(os.path.join(dst, b + ".gz"), "wb", compresslevel=6) as gz:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                gz.write(chunk)
        gz_b += os.path.getsize(os.path.join(dst, b + ".gz"))
        slim = os.path.join(dst, b[:-6] + ".slim.jsonl")
        kept = dropped = 0
        with open(src, encoding="utf-8", errors="replace") as fh, open(slim, "w", encoding="utf-8") as sf:
            for line in fh:
                if '"thinking_tokens"' in line:
                    dropped += 1
                    continue
                sf.write(line)
                kept += 1
        slim_b += os.path.getsize(slim)
        print("  %s: 原始 %.1f MB → gz %.1f MB；slim 留 %d 条 / 去掉 %d 条心跳"
              % (b, os.path.getsize(src) / 1e6, os.path.getsize(os.path.join(dst, b + ".gz")) / 1e6,
                 kept, dropped))
    return raw_b, gz_b, slim_b


def do_bundle(L, out):
    import shutil
    lid = os.path.basename(L.rstrip("/"))
    rows = do_index(L)
    # **按类别分层**。线名只在一个类别里唯一：01 和 07 都有 `etcd-io__raft`，
    # 同一批里按线名建目录的话后者会覆盖前者 —— 第一批 15 条线打出来索引只剩 14 条就是这么丢的。
    cat = os.environ.get("LOOM_ADAPTER", "").rstrip("/").split("/")[-1]
    dst = os.path.join(out, cat, lid) if cat else os.path.join(out, lid)
    os.makedirs(dst, exist_ok=True)
    # 轨迹全量搬过去：输入、快照、闸门、意见与判决。镜像和大产物不搬（任务包里有）。
    for sub in ("in", "snap", "gates", "review"):
        src = os.path.join(L, sub)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(dst, sub), dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("images", "*.image.tar.gz", "*.tar.gz", "ws"))
    # 原始事件流单独处理（见 pack_rounds 的说明）
    raw_b, gz_b, slim_b = pack_rounds(L, os.path.join(dst, "rounds"))
    for f in ("BRIEF.md", "LINE.jsonl", "STATE", "REPO_ID", "session.author", "session.reviewer"):
        if os.path.exists(os.path.join(L, f)):
            shutil.copy2(os.path.join(L, f), os.path.join(dst, f))
    do_export(L, dst)
    rs = rounds(L)
    tot = {"steps": 0, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "assistant_chars": 0}
    for r in rs:
        s2 = parse_jsonl(r["jsonl"])
        for k in tot:
            tot[k] += s2[k]
    vs = verdicts(L)
    open(os.path.join(dst, "README.md"), "w", encoding="utf-8").write(BUNDLE_README.format(
        lid=lid, cat=os.environ.get("LOOM_ADAPTER", "?").rstrip("/").split("/")[-1],
        na=sum(1 for r in rs if r["role"] == "author"), nr=sum(1 for r in rs if r["role"] == "reviewer"),
        verdicts=", ".join("%s=%s" % kv for kv in sorted(vs.items())) or "（还没有判决）",
        steps=tot["steps"], tools=tot["tool_calls"], tin=tot["input_tokens"],
        tout=("%d" % tot["output_tokens"]) if tot["output_tokens"] else "未上报（见 TRANSCRIPT.md）",
        raw_mb=raw_b / 1e6, gz_mb=gz_b / 1e6, slim_mb=slim_b / 1e6))
    # 校验和：外面的人能自证这份轨迹没被动过
    import hashlib
    lines = []
    for root, _, files in os.walk(dst):
        for f in sorted(files):
            if f == "SHA256SUMS":
                continue
            fp = os.path.join(root, f)
            h = hashlib.sha256()
            with open(fp, "rb") as fh:
                for c in iter(lambda: fh.read(1 << 20), b""):
                    h.update(c)
            lines.append("%s  %s" % (h.hexdigest(), os.path.relpath(fp, dst)))
    open(os.path.join(dst, "SHA256SUMS"), "w").write("\n".join(sorted(lines)) + "\n")
    n = sum(len(f) for _, _, f in os.walk(dst))
    print("生成周期包：%s（%d 个文件）" % (dst, n))
    return dst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["index", "export", "verify", "bundle"])
    ap.add_argument("line")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    L = os.path.abspath(a.line)
    if a.cmd == "index":
        do_index(L)
    elif a.cmd == "export":
        do_index(L)
        do_export(L, a.out or os.path.join(L, "transcript"))
    elif a.cmd == "bundle":
        do_bundle(L, a.out or os.path.join(os.environ.get("P", os.path.dirname(L)), "cycles",
                                           time.strftime("%Y%m%d")))
    else:
        return do_verify(L)
    return 0


if __name__ == "__main__":
    sys.exit(main())
