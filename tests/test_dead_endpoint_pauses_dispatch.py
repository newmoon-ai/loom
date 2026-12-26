"""模型端点死了，守护进程必须停止派轮次。

2026-11-28 16:01：推理服务因 `CUBLAS_STATUS_EXECUTION_FAILED` 自杀退出，
而守护进程每 30 秒照旧派活 —— **26 条线在 13 秒内全部 NOVERDICT**，每条都是几小时的 agent 时间，
而且每次重试又生一条。当时是手工往十个类目录放 PAUSE 才止住。

事后统计：全部 89 条 NOVERDICT 里 **83 条**来自那一次，平时只有 6 条 ——
也就是说这一个检查能挡掉这类损失的绝大部分。

口径（这个测试钉住的就是这几条）：
  * 探测有缓存，不是每轮循环打一次 HTTP；
  * **探不到就不派活**（不派活的代价是等几分钟，对着死端点派活的代价是烧掉一轮）；
  * 状态翻转写事件，事后能从 EVENTS.log 看出停了多久；
  * 没配 LOOM_MODEL_URL 时行为不变（不要让这个检查反过来卡住别的部署）。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = open(os.path.join(ROOT, "core", "tools", "loomd.py"), encoding="utf-8").read()


def test_dispatch_is_gated_on_the_endpoint():
    m = re.search(r"^\s*paused = (.+)$", BODY, re.M)
    assert m, "loomd 里找不到 paused 的赋值"
    assert "model_up()" in m.group(1), "派发没有受端点状态约束：%s" % m.group(1)
    assert "PAUSE" in m.group(1), "手工 PAUSE 这条路不许丢"


def test_probe_is_cached():
    assert "PROBE_TTL" in BODY, "探测没有缓存 —— 会把每轮循环都变成一次 HTTP"
    m = re.search(r"PROBE_TTL\s*=\s*([0-9.]+)", BODY)
    assert m and float(m.group(1)) >= 10, "缓存窗口太短：%s" % (m and m.group(1))


def test_unreachable_counts_as_down():
    """探不到 ≠ 一定死了，但绝不能当成活着 —— 不派活是安全的那一侧。

    2026-11-30 改写：异常处理下移到了两个探路函数（`_probe_models` / `_probe_messages`），
    因为健康检查要同时认本地推理服务和 Anthropic 兼容中转两种形状。保证没变、只是位置变了，
    所以这里改成**逐个探路函数**查：每个都必须在 except 里 `return False`，
    而且 `up` 必须当场从它们算出来、不许回落到缓存里的上一次结果。
    """
    for fn in ("_probe_models", "_probe_messages"):
        i = BODY.index("def %s(" % fn)
        # 必须按**函数边界**截断：固定宽度的窗口会越到下一个函数里，
        # 于是把 `_probe_models` 的 except 改成 return True 时，正则在
        # `_probe_messages` 身上匹配到了，突变测试照样全绿。
        j = BODY.find("\ndef ", i + 1)
        seg = BODY[i:j if j > 0 else len(BODY)]
        assert re.search(r"except Exception:\s*\n\s*return False", seg), \
            "%s 的异常路径没有算 down" % fn
    m = re.search(r"^\s*up = (.+)$", BODY, re.M)
    assert m, "找不到 up 的赋值"
    expr = m.group(1)
    assert "_probe" in expr, "up 不是从探路函数算出来的：%s" % expr
    assert '_PROBE["up"]' not in expr, \
        "up 回落到了缓存里的上一次结果 —— 端点死了会被当成还活着：%s" % expr


def test_state_flip_is_logged():
    i = BODY.index("def model_up")
    seg = BODY[i:i + 1400]
    assert 'event("MODEL' in seg, "端点状态翻转没有写事件 —— 事后看不出停了多久"


def test_missing_url_keeps_old_behaviour():
    i = BODY.index("def model_up")
    seg = BODY[i:i + 900]
    assert "return True" in seg, "没配 LOOM_MODEL_URL 时应当不管这件事，保持原行为"
