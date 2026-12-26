"""所有候选闸门必须对同一份 candidate.json 给出可同时满足的要求。

2026-11-30：`pluveto__upgit` 的审计方发 COORD-NEEDED 指出
「同一份 candidate.json 无法同时过两个候选闸门，两个 check_candidate 对 schema 的大小写要求相反」：

  core/tools/check_candidate.py           schema == "loom-candidate.v1"   小写 l
  adapters/04-program-rebuild/gate/…      schema == "Loom-candidate.v1"   大写 L

一个字母，堵死整条管线的候选阶段 —— 任何一份 candidate.json 必然挂掉其中一个，
作者无论怎么改都过不去。这种「两个闸门互斥」的洞不会报错，只会让线一直打回。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _gates():
    out = []
    for base in ("core/tools", "adapters"):
        for dp, _, fns in os.walk(os.path.join(ROOT, base)):
            if "__pycache__" in dp:
                continue
            for fn in fns:
                if fn.startswith("check_candidate") and fn.endswith(".py"):
                    out.append(os.path.join(dp, fn))
    return sorted(out)


def test_there_is_at_least_the_engine_gate():
    gs = _gates()
    assert any(g.endswith("core/tools/check_candidate.py") for g in gs), \
        "找不到引擎的候选闸门：%s" % gs


def test_every_gate_wants_the_same_schema_string():
    want = {}
    for g in _gates():
        t = open(g, encoding="utf-8").read()
        for m in re.finditer(r'schema"?\)?\s*==\s*"([^"]+)"', t):
            want.setdefault(m.group(1), []).append(os.path.relpath(g, ROOT))
    assert len(want) <= 1, (
        "候选闸门对 schema 的要求互斥 —— 同一份 candidate.json 不可能同时满足：\n  "
        + "\n  ".join("%r ← %s" % (k, ", ".join(v)) for k, v in sorted(want.items())))


def test_the_engine_spelling_is_lowercase():
    """引擎的拼法是共用契约，大小写错一个字母就互斥。"""
    t = open(os.path.join(ROOT, "core", "tools", "check_candidate.py"), encoding="utf-8").read()
    m = re.search(r'schema"?\)?\s*==\s*"([^"]+)"', t)
    assert m, "引擎闸门里找不到 schema 比对"
    assert m.group(1) == "loom-candidate.v1", "引擎的 schema 拼法变了：%r" % m.group(1)
