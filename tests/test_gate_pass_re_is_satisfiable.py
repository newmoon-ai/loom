"""每道闸门的 `pass_re` 必须能被它自己那条命令的输出命中。

2026-11-29 挖出来的事故：`adapters/04-program-rebuild/ADAPTER.toml` 的 leak 闸门写
`pass_re = "^LEAKSCAN PASS"`，而 04 用的是自己那份 `env/leakscan.sh`，它末行只打
`… same_function(x)=0 -> PASS` —— **从来不打 `LEAKSCAN` 这个词**。
另外九个类用 `core/tools/leakscan.sh`（它确实打这一行），所以只有 04 中招。

后果：leak 是必过闸门 ⇒ 38 个实现轮 leak=FAIL **38/38、零次 PASS** ⇒ 这一类永远判不出 READY
⇒ 交付门一次都没被引擎跑过。leakscan 自己说 PASS，闸门记 FAIL，整类焊死了一整天。
而且它把另一个真修复（`run_gates.sh` 导出 `LINE_DIR`）也挡在后面看不出效果。

做法：把脚本里**可能被打出来的字面量**抽出来（`echo "…"`、`print("…")`，以及
`print("前缀 " + 变量)` 这种拼接 —— 变量按 PASS/FAIL 两种可能各代一次），
看有没有一条能命中 `pass_re`。抽不出字面量的跳过，但最后卡一条「至少检查过 N 道闸门」，
免得正则写错把所有闸门都跳过、测试还是绿的（这个坑 11-28 已经踩过一次）。
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADAPTERS = os.path.join(ROOT, "adapters")
# 抽「可能被打出来的东西」：文件里所有带引号的字符串（不只是紧跟 echo/print 的 ——
# official_rollout.sh 走的是 `step "OFFICIAL PASS …"` 这种自定义函数），
# 外加拼接前缀 `print("前缀 " + 变量)`。再把占位符（%s / {} / $VAR）代入几种判决词。
QUOTED = re.compile(r"""["']([^"'\n]{3,160})["']""")
CONCAT = re.compile(r"""(?:print|echo)\s*\(?\s*["']([^"'\n]{3,80}?)["']\s*\+""")
PLACE = re.compile(r"%[sdr]|\{[a-zA-Z_]*\}|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?")
TOKENS = ("PASS", "FAIL", "OK", "")


def _gates(d):
    """用引擎自己的 adapter.py 读闸门表 —— 不自己解析 TOML，免得测试和引擎两个口径。"""
    out = []
    for stage in ("implement", "candidate", "deliver"):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "core", "tools", "adapter.py"), "gates", stage],
                           capture_output=True, text=True,
                           env=dict(os.environ, LOOM_ADAPTER=d, CODE=os.path.join(ROOT, "core"),
                                    LOOM_CORE=os.path.join(ROOT, "core")))
        for ln in r.stdout.splitlines():
            f = ln.split("\t")
            if len(f) >= 3 and f[0]:
                out.append((stage, f[0], f[1], f[2]))
    return out


def _scripts(cmd, d):
    """一道闸门的命令可能是条流水线（04 的 harbor 是 `to_harbor.py … && check_delivery.py …`），
    判定行由**最后**那一段打出来，所以要把所有能读到的脚本都算进去 —— 只看第一个会误报。"""
    out = []
    for tok in cmd.split():
        if not tok.endswith((".sh", ".py")):
            continue
        for cand in (tok, os.path.join(ROOT, tok.lstrip("/")), os.path.join(ROOT, tok)):
            if os.path.exists(cand):
                out.append(cand)
                break
    return out


def _emittable(path):
    body = open(path, encoding="utf-8", errors="replace").read()
    raw = set(QUOTED.findall(body))
    for pre in CONCAT.findall(body):
        raw |= {pre + v for v in TOKENS}
    out = set()
    for s in raw:
        out.add(s)
        if PLACE.search(s):
            for t in TOKENS:
                out.add(PLACE.sub(t, s))
    return out


def test_every_readable_gate_can_print_its_own_pass_line():
    checked, bad = 0, []
    for name in sorted(os.listdir(ADAPTERS)):
        d = os.path.join(ADAPTERS, name)
        if not os.path.isdir(d):
            continue
        for stage, gate, cmd, passre in _gates(d):
            ss = _scripts(cmd, d)
            if not ss or not passre:
                continue
            lits = set()
            for s in ss:
                lits |= _emittable(s)
            if not lits:
                continue
            checked += 1
            try:
                rx = re.compile(passre)
            except re.error:
                bad.append("%s/%s %s: pass_re 本身编译不了 %r" % (name, stage, gate, passre))
                continue
            if not any(rx.search(x) for x in lits):
                bad.append("%s/%s %s: pass_re %r 命中不了 %s 的任何输出"
                           % (name, stage, gate, passre,
                              ", ".join(os.path.relpath(x, ROOT) for x in ss)))
    assert checked >= 20, "只检查了 %d 道闸门 —— 抽取逻辑多半坏了，这个测试等于没跑" % checked
    assert not bad, "闸门永远不可能过：\n  " + "\n  ".join(bad)
