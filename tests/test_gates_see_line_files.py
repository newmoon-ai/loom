"""闸门必须能读到线一级的文件（LINE_DIR）。

2026-11-29（04/visit1985__mdp 的审计定位为「框架 A」）：
`run_agent.sh` 导出 LINE_DIR/LINE_ID/REPO_ID，而 `run_gates.sh` **没有** ——
于是闸门跑的时候 $LINE_DIR 是空的。04 的 leakscan 从
`${LINE_DIR}/SAME-FUNCTION-NAMES` 读同功能名单，读不到 ⇒ 名单为空。

以前那是**假 PASS**（没名字可扫 → 0 命中 → 通过）；
11-28 我把它改成「没量到不是通过」之后，它变成硬 FAIL ——
实测 04 的 **37 个实现轮里 leak 挂了 36 个**，整类交付被堵死，
而作者那份 7 个名字的文件一直都在，闸门只是看不见。

两条教训都钉在这里：
  * 闸门和 agent 看到的线上下文必须一致，否则「作者给了、闸门说没有」；
  * 把假 PASS 改成 FAIL 是对的，但要同时确认 FAIL 的那个条件**可被满足**。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _body(name):
    return open(os.path.join(ROOT, "core", "tools", name), encoding="utf-8").read()


def test_run_gates_exports_the_line_context():
    b = _body("run_gates.sh")
    for v in ("LINE_DIR", "LINE_ID", "REPO_ID"):
        assert re.search(r"export[^\n]*\b%s=" % v, b), "run_gates.sh 没有导出 %s" % v


def test_agent_and_gates_agree_on_the_variables():
    """两边导出的那组变量要一致 —— 不一致就会出现「作者看得到、闸门看不到」。"""
    a, g = _body("run_agent.sh"), _body("run_gates.sh")
    for v in ("LINE_DIR", "LINE_ID", "REPO_ID"):
        assert re.search(r"export[^\n]*\b%s=" % v, a), "run_agent.sh 不再导出 %s" % v
        assert re.search(r"export[^\n]*\b%s=" % v, g), "run_gates.sh 不再导出 %s" % v


def test_the_consumer_still_reads_it():
    """04 的 leakscan 是这条的使用方；它改走别的路了，这个测试就该跟着改。"""
    p = os.path.join(ROOT, "adapters", "04-program-rebuild", "env", "leakscan.sh")
    s = open(p, encoding="utf-8").read()
    assert "LINE_DIR" in s and "SAME-FUNCTION-NAMES" in s
