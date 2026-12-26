"""模型端点的凭据必须来自环境，不许硬编码。

2026-11-29：`run_agent.sh` 原先写死 `ANTHROPIC_API_KEY=sk-local-Loom` —— 本机推理服务
不校验 key，所以一直没人发现。而每类的 `loom.env` 里**本来就有** `LOOM_MODEL_KEY`，
从来没被任何一行读过。后果是这套引擎只能跑在不鉴权的端点上：换到需要鉴权的中转
（实测单流 147.5 tok/s，是本机十条流分摊后的 3.9 倍）时，每一轮都会 401，
而 CLI 遇到这种错是**直接结束**，看起来像「这一轮正常跑完了」（run_agent.sh 顶部注释里
记着这个坑）—— 一条线可以这样空转一整天。

这里钉两件事：取值来自 `LOOM_MODEL_KEY`，以及**兜底值仍然存在**（本机那条线不能被我改坏）。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = open(os.path.join(ROOT, "core", "tools", "run_agent.sh"), encoding="utf-8").read()


def test_the_key_is_read_from_loom_model_key():
    m = re.search(r"^_mk=(.+)$", BODY, re.M)
    assert m, "找不到凭据的取值（期望一个 _mk=... 行）"
    expr = m.group(1)
    assert "LOOM_MODEL_KEY" in expr, "凭据不是从 LOOM_MODEL_KEY 取的：%s" % expr
    assert ":-" in expr, "没有兜底值 —— 本机不鉴权的端点会拿到空 key：%s" % expr


def test_no_hardcoded_key_on_the_export_line():
    """export 行上不许再出现写死的 key。"""
    for ln in BODY.splitlines():
        if "ANTHROPIC_API_KEY=" not in ln:
            continue
        val = ln.split("ANTHROPIC_API_KEY=", 1)[1].split()[0]
        assert val.startswith("$"), "ANTHROPIC_API_KEY 被写死成 %r —— 换到鉴权端点会每轮 401" % val


def test_both_credential_variables_get_the_same_value():
    """不同端点认的头不一样（x-api-key / Authorization: Bearer），两个都要给。"""
    line = [x for x in BODY.splitlines() if "ANTHROPIC_BASE_URL=" in x and "export" in x]
    assert line, "找不到 ANTHROPIC_BASE_URL 的 export 行"
    ln = line[0]
    for v in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        assert v + "=$_mk" in ln, "%s 没有取同一个值：%s" % (v, ln)


def test_the_context_window_still_falls_back_to_loom_ctx():
    """顺带守住旁边那条已修过的坑：窗口问不到服务端时要退回 LOOM_CTX，不许再硬编码。

    *来处*：2026-11-28 这里写死过 262144，而 loom.env 里的 `LOOM_CTX` 被忽略。
    """
    assert "LOOM_CTX" in BODY, "窗口不再读 LOOM_CTX 了"
    assert "CLAUDE_CODE_MAX_CONTEXT_TOKENS=$_ctx" in BODY, "窗口不是从探测结果来的"
