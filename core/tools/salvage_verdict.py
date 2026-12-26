#!/usr/bin/env python3
"""salvage_verdict.py <ID> <i|d> <N> [--apply]

从 review/<轮>-findings.md 里把**已经写下来但没落成标记文件**的判决救回来。

为什么要有它（2026-11-29，十类子代理同时报上来的第一名阻塞）：
2026-11-28 16:01–17:14 推理端点中断 73 分钟，杀掉 239 个在飞的轮次。复核/审计轮的判决是
`touch review/<轮>-<判决>` 这个动作落的，而那个动作在报告写完**之后**。于是出现一大批
「33 KB 的 findings 已经写完、`## VERDICT` 段明明白白写着 REVISE，但标记文件没有」的轮次。
loomd 把这种轮记成 NOVERDICT，重试 2 次之后永久不再调度 —— 实测 20+ 条线因此停了 13.5 小时，
其中 09/anaskhan96__soup 的 i7 是该类唯一一个三门全绿的轮次。

它**不猜**。只在判决在 findings 里被明确写出、且唯一时才救：
  * findings 必须存在且 >= 2000 字节（真报告，不是半句话）；
  * 判决词必须出现在「判决上下文」里 —— `## VERDICT` 段内，或 `i9-REVISE` 这种标记名写法；
  * 该上下文里只能出现**一个**判决词，出现两个就拒绝（例如同时提到 READY 和 REVISE）。
拒绝时打印原因并退 1，让协调方自己看 —— 猜错一个 READY 就是交付一个没验过的包。

ABANDON 永不自动救：它是停线，不可逆，必须人来。

救回来之后走 settle_verdict.sh —— 和正常结算**同一条**路径（READY 照样要过 ready_gate.sh）。
"""
import os
import re
import subprocess
import sys

P = os.environ.get("LOOM_ROOT") or os.environ.get("P") or os.getcwd()
TOOLS = os.path.dirname(os.path.abspath(__file__))
OK = {"i": ("READY", "REVISE"), "d": ("CONVERGED", "REVISE")}
MIN_BYTES = 2000


def context(text, stage, n):
    """判决上下文：VERDICT 段 + 标记名写法。别在整篇报告里搜判决词 ——
    30 KB 的报告里 'REVISE' 'READY' 两个词到处都是（「上一轮判了 REVISE」「离 READY 还差」）。"""
    out = []
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if re.match(r"^\s*#{1,6}\s*\**\s*(VERDICT|判决)\b", ln, re.I) or re.search(r"\bVERDICT\s*[:：]", ln, re.I):
            out.append("\n".join(lines[i:i + 12]))
    # `i9-REVISE` / `d1-CONVERGED` —— 报告里直接写标记名的那种。
    # **必须行首锚定。** 2026-11-29 实测（09 的核查当面验的）：原先在整篇报告里 findall，
    # 于是正文里一句「我已经把 review/i7-READY 这个标记挪开了」就被当成判决上下文，
    # 结果救出一个 `READY` —— 而猜错一个 READY 就是交付一个**没判过**的包。
    # 一个文件名被顺口提到，不是一个判决。
    out += [m.group(0) for m in
            re.finditer(r"(?m)^[\s>*#`\-]*(%s%d-[A-Z_]+)\b" % (stage, n), text)]
    return "\n".join(out)


def main():
    a = sys.argv[1:]
    apply_ = "--apply" in a
    a = [x for x in a if x != "--apply"]
    if len(a) != 3:
        print(__doc__.strip().splitlines()[0])
        return 2
    lid, stage, n = a[0], a[1], int(a[2])
    if stage not in OK:
        print("stage 只能是 i 或 d")
        return 2
    L = os.path.join(P, "lines", lid)
    R = os.path.join(L, "review")
    rnd = "%s%d" % (stage, n)
    f = os.path.join(R, "%s-findings.md" % rnd)

    for v in OK[stage] + ("ABANDON",):
        if os.path.exists(os.path.join(R, "%s-%s" % (rnd, v))):
            print("NOTHING-TO-DO %s 已有判决标记 %s" % (rnd, v))
            return 0
    if not os.path.exists(f):
        print("REFUSE %s 没有 findings —— 这一轮多半死在写报告之前，必须重跑" % rnd)
        return 1
    sz = os.path.getsize(f)
    if sz < MIN_BYTES:
        print("REFUSE %s findings 只有 %d 字节（<%d）—— 半截报告不足以当判决" % (rnd, sz, MIN_BYTES))
        return 1

    text = open(f, errors="replace").read()
    ctx = context(text, stage, n)
    if not ctx.strip():
        print("REFUSE %s findings 里找不到判决段（没有 `## VERDICT`、也没有 %s-<判决> 的写法）" % (rnd, rnd))
        return 1
    # 否定式要剔掉：实测 02/trinodb__trino 的 findings 写的是「判 **REVISE**，不判 ABANDON」，
    # 12 行上下文窗把 ABANDON 也算成第二个判决词 ⇒ 保守误拒 ⇒ 白跑一整轮复核（~2 h）。
    _ctx = re.sub(r"(不判|不是|而非|not)\s*\**\s*(READY|REVISE|CONVERGED|ABANDON)", " ", ctx)
    hit = sorted({v for v in OK[stage] + ("ABANDON",) if re.search(r"\b%s\b" % v, _ctx)})
    if len(hit) != 1:
        print("REFUSE %s 判决段里出现 %d 个判决词 %s —— 不猜" % (rnd, len(hit), hit or "[]"))
        return 1
    v = hit[0]
    if v == "ABANDON":
        print("REFUSE %s 判决是 ABANDON（停线，不可逆）—— 只能协调方自己落" % rnd)
        return 1
    if not apply_:
        print("WOULD-SALVAGE %s -> %s（findings %d 字节）" % (rnd, v, sz))
        return 0

    quote = "\n".join(ctx.strip().splitlines()[:12])
    open(os.path.join(R, "%s-SALVAGED.md" % rnd), "w").write(
        "# 判决是救回来的，不是这一轮落的\n\n"
        "`%s` 跑完写出了 %d 字节的 findings，但没有落判决标记 —— 典型原因是传输/端点在\n"
        "「报告写完」和「touch 标记」之间断掉（2026-11-28 16:01 那次中断杀了 239 个轮次）。\n\n"
        "引擎按 findings 里明确写出的判决补了 `%s-%s`。依据原文：\n\n```\n%s\n```\n\n"
        "如果这不是审计/复核方的本意，挪开标记并重开本轮。\n" % (rnd, sz, rnd, v, quote))
    open(os.path.join(R, "%s-%s" % (rnd, v)), "w").close()
    st = open(os.path.join(L, "STATE"), errors="replace").read().split()
    rc = "1"
    for x in st:
        if x.startswith("rc="):
            rc = x[3:]
    r = subprocess.run(["bash", os.path.join(TOOLS, "settle_verdict.sh"), lid, stage, str(n), rc],
                       capture_output=True, text=True)
    print("SALVAGED %s -> %s rc=%s settle=%d %s" % (rnd, v, rc, r.returncode,
                                                    (r.stdout + r.stderr).strip()[:200]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
