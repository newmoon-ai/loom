"""静态规则只在**变过**的时候重发；没变就只发一句指针。

实测（01/jinzhu__copier 的 `in/i10.txt` 132 KB，整份喂给 CLI 的 175 KB）：
常设规则 27.5 KB + 累加 STANDING RULES 18.1 KB + JUDGING 14.8 KB + 规则卡 17.4 KB
+ 共用臂库 8.7 KB = **86.5 KB 是静态的，每轮原样重发一遍**。
而 `run_agent.sh` 对每个角色是 `--resume` 同一个会话 —— 所以第 10 轮时这 86.5 KB
在会话里躺着 10 份。观测到的上下文 181k token、每步 25–60 秒，09:01 那批轮次里
单流有效速率低到 0.85 tok/s（一个 0 次工具调用的审计轮花了 57 分钟产出 7.9 KB）。

这里钉的是机制，不是「只发一次」：compose_round.py 里每一条内联都有注释记着它为什么
必须到达 agent（「沉淀进了仓库，却从来没到达 agent」「那份提示词只发一次 ⇒
已存在的线永远读不到更新」）。哈希机制两头都保住 —— 所以测试要同时验：
  * 第一轮（没有 .prompt-author.sha）→ 整份发；
  * 没变 → 只发指针，且指针里要给出文件路径（否则 agent 查不到）；
  * 变了 → 整份重发，并带「规则有更新」的提示。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = open(os.path.join(ROOT, "core", "tools", "compose_round.py"), encoding="utf-8").read()


def _block():
    i = BODY.find("_SHAF = ")
    assert i > 0, "compose_round.py 里找不到静态规则的哈希收口"
    return BODY[i:i + 2200]


def test_the_hash_is_over_the_whole_static_bundle():
    b = _block()
    assert "sha256(STANDING.encode" in b, "哈希算的不是整份静态规则"
    assert ".prompt-author.sha" in b, "没有按角色存哈希（和复核方那一侧同一个文件名约定）"


def test_unchanged_rounds_send_a_pointer_with_paths():
    b = _block()
    m = re.search(r"if _same:(.*?)else:", b, re.S)
    assert m, "没有「没变就发指针」这一支"
    ptr = m.group(1)
    assert "一字未变" in ptr, "指针里没说清这是「没变」而不是「没有规则」"
    for f in ("STANDING.md", "JUDGING.md", "CATALOG.md", "FIXED.md"):
        assert f in ptr, "指针里没给出 %s 的路径 —— agent 要查就查不到了" % f


def test_changed_rounds_resend_everything_and_say_so():
    b = _block()
    m = re.search(r"\nelse:(.*)$", b, re.S)
    assert m, "没有「变了就重发」这一支"
    els = m.group(1)[:800]
    assert "open(_SHAF" in els and '"w"' in els, "变了之后没有把新哈希存回去（会每轮都重发）"
    assert "规则有更新" in els, "整份重发时没告诉 agent 这是更新（它会以为又在重复）"


def test_gate_reports_are_excerpted_not_inlined_whole():
    i = BODY.find("def gate_sections(")
    assert i > 0
    g = BODY[i:i + 1400]
    assert "FAIL" in g and "WARN" in g, "闸门报告没有按 FAIL/WARN 摘要"
    assert "全文" in g, "摘要里没给出全文路径 —— 审计方要看细节就看不到了"


def test_same_is_actually_computed_from_the_stored_hash():
    """`_same` 必须真的从盘上那个哈希算出来 —— 不许被写成常量。

    第一版测试只扫「两个分支都在」，于是把 `_same = os.path.exists(...) == _sha` 改成
    `_same = False`（即退回每轮重发）时它照样全绿。扫形状的测试最容易在这里失效。
    """
    m = re.search(r"^_same = (.+)$", BODY, re.M)
    assert m, "找不到 _same 的赋值"
    expr = m.group(1)
    assert "_SHAF" in expr and "_sha" in expr, \
        "_same 没有从盘上的哈希和当前哈希比出来：%s" % expr
    assert expr.strip() not in ("False", "True"), "_same 被写成常量了：%s" % expr
