"""模型健康检查要认两种端点形状，不能只认本地推理服务那一种。

2026-11-30 实测损失：`model_up()` 原先只做 `GET <url>/v1/models` 并要求响应体里有
`max_model_len` —— 那是本地推理服务的形状。换到 Anthropic 兼容的中转端点上，
那个路径根本不存在 ⇒ 永远判 DOWN ⇒ **一条线都不派发**。
第二条车道被整个挡住：线开出来了、`d1.txt` 86 KB 就绪、守护在跑，
`EVENTS.log` 里只有一行 `MODEL DOWN https://.../apps/anthropic`，26 分钟零动静。

为什么退路必须是 **POST /v1/messages** 而不是「`/v1/models` 返 200 就算活」：
后者只证明有个 HTTP 服务在，不证明 base_url + key + 模型名这三样配得上。
一个 1 token 的 POST 把三样一起验了 —— 11-29 那个「凭据写死成 sk-local-Loom」的洞
就是 `/v1/models` 探不出来的：它会 401，而 CLI 遇到 401 是**静默结束**，
看起来像「这一轮正常跑完了」，一条线能这样空转一整天。

钉五件：两条探路都在、顺序是先零成本那条、POST 真的发到 `/v1/messages`、
两个鉴权头都给、以及「只看 200 不够」（要有 content 或 usage）。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = open(os.path.join(ROOT, "core", "tools", "loomd.py"), encoding="utf-8").read()


def test_both_probes_exist_and_cheap_one_goes_first():
    m = re.search(r"^\s*up = (.+)$", BODY, re.M)
    assert m, "找不到 model_up 里的探测赋值"
    expr = m.group(1)
    assert "_probe_models" in expr and "_probe_messages" in expr, \
        "只有一条探路：%s" % expr
    assert expr.index("_probe_models") < expr.index("_probe_messages"), \
        "先发了 POST 再试零成本那条 —— 本地那条车道会白花 token：%s" % expr
    assert " or " in expr, "两条探路不是「前者不成才试后者」：%s" % expr


def test_the_fallback_posts_to_messages():
    i = BODY.find("def _probe_messages(")
    assert i > 0, "没有中转那条探路"
    blk = BODY[i:i + 2600]
    assert '"/v1/messages"' in blk, "退路探的不是 agent 真正走的 /v1/messages"
    assert 'method="POST"' in blk, "退路不是 POST"
    assert '"max_tokens": 1' in blk, "退路没把输出限到 1 个 token —— 探测不该花钱"


def test_both_auth_headers_are_sent():
    """只认 `add_header(...)` 的**调用**，不认注释里提到的名字。

    第一版写成「这一段里出现过 x-api-key 就算过」，而本函数的 docstring 里正好解释了
    「不同端点认的不一样（x-api-key vs Authorization: Bearer）」—— 于是把
    `req.add_header("x-api-key", key)` 整行删掉，测试照样全绿（突变没抓到）。
    """
    i = BODY.find("def _probe_messages(")
    blk = BODY[i:i + 2600]
    calls = re.findall(r'add_header\(\s*"([^"]+)"', blk)
    low = [c.lower() for c in calls]
    assert "x-api-key" in low, "没有 add_header(\"x-api-key\", ...)：实际发的头是 %s" % calls
    assert "authorization" in low, "没有 add_header(\"authorization\", ...)：实际发的头是 %s" % calls
    assert "LOOM_MODEL_KEY" in blk, "凭据不是从 LOOM_MODEL_KEY 取的"


def test_a_200_alone_is_not_enough():
    """有的端点把错误包装成 200 —— 只看状态码会把死端点当活的。"""
    i = BODY.find("def _probe_messages(")
    blk = BODY[i:i + 2600]
    assert re.search(r'd\.get\("content"\)\s*or\s*d\.get\("usage"\)', blk), \
        "只看 200 就算活 —— 把错误包装成 200 的端点会被当成健康"


def test_down_still_means_do_not_dispatch():
    """守住原来的语义：探不到就不派活（轮次等几分钟没代价，对着死端点烧一轮有）。"""
    assert "MODEL %s %s" in BODY, "状态翻转不再写事件了 —— 事后查不出停了多久"
    assert re.search(r"if\s+up\s+and\s+was\s+is\s+False", BODY), \
        "端点回来之后不再清判决重试计数器了（11-28 那次 73 分钟中断烧光 20+ 条线的预算）"


def _setup(tmp_path, monkeypatch):
    import runpy
    log = tmp_path / "relay.log"
    log.touch(mode=0o600)
    import socket
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    for k, v in dict(P=tmp_path, LOOM_BATCH="P19-checkpoint", LOOM_MODEL_PROBE="1",
                     LOOM_MODEL_URL=url, LOOM_MODEL="target", LOOM_P19_PROBE_RELAY=log,
                     LOOM_P19_PROBE_RELAY_TAG="unit", LOOM_P19_PROBE_RELAY_MODEL="official").items():
        monkeypatch.setenv(k, str(v))
    (tmp_path / "P19_RELAY_LOG").write_text(str(log))
    scope = runpy.run_path(os.path.join(ROOT, "core/tools/loomd.py"))
    return scope["model_up"].__globals__, log, url


def _events():
    import datetime
    def record(sec, **kwargs):
        at = datetime.datetime.fromtimestamp(sec, datetime.timezone.utc).isoformat()
        return dict(role="role", at=at, tag="unit", **kwargs)
    return [record(112, request=1, stream=True, operation="/v1/messages", model="target", tools=2),
            record(135, response=1, http=200),
            record(149, done=1, error=False, stop=True, bytes=123, actual="official",
                   meter_overflow=False, output_tokens=7)]


def _write_rows(log, rows):
    import json
    log.write_text("".join(json.dumps(r)+"\n" for r in rows))


def test_queue_tolerates_slow_probe_but_checks_real_response(tmp_path, monkeypatch):
    import io
    d, _, url = _setup(tmp_path, monkeypatch)
    timeouts = []
    def fetch(req, timeout):
        timeouts.append(timeout)
        f = io.BytesIO(b'{"content":[],"usage":{}}' if len(timeouts)==1 else b'{"content":["ok"]}')
        f.status = 200
        return f
    monkeypatch.setattr(d["urllib"].request, "urlopen", fetch)
    assert not d["_probe_messages"](url)
    assert d["_probe_messages"](url)
    assert d["_probe_messages"](url.replace("127.0.0.1", "localhost"))
    monkeypatch.setenv("LOOM_BATCH", "other")
    assert d["_probe_messages"](url)
    assert timeouts == [65, 65, 20, 20]


def test_recent_stream_can_extend_only_a_successful_probe(tmp_path, monkeypatch):
    from types import SimpleNamespace
    d, log, url = _setup(tmp_path, monkeypatch)
    queries = []
    now = [100]
    def perform(u):
        queries.append(u)
        return len(queries) == 1
    d.update(time=SimpleNamespace(time=lambda: now[0]), event=lambda _:None,
             _probe_models=lambda url:False, _probe_messages=perform)
    _write_rows(log, _events())
    assert d["model_up"]()
    now[0]=150
    assert d["model_up"]() and queries == [url]
    now[0]=260
    assert not d["model_up"]() and queries == [url,url]
    assert not d["_p19_recent_role"](url,150)
    assert "LOOM_P19_PROBE_RELAY" not in os.environ


def test_slow_negative_probe_starts_cooldown_on_completion(tmp_path, monkeypatch):
    from types import SimpleNamespace
    d, _, _ = _setup(tmp_path,monkeypatch)
    clock=[100]
    def slow(url):
        clock[0]+=65
        return False
    d.update(time=SimpleNamespace(time=lambda:clock[0]),event=lambda _:None,
             _probe_models=lambda url:False,_probe_messages=slow)
    assert not d["model_up"]()
    assert not d["model_up"]()
    assert clock[0]==165


def test_foreign_partial_or_failed_stream_requires_live_probe(tmp_path, monkeypatch):
    d, log, url = _setup(tmp_path,monkeypatch)
    d["_p19_pin_probe"](url,100)
    d["_PROBE"].update(said=True, up=True)
    valid=d["_p19_recent_role"]
    for row,key,value in [(0,"tools",0),(0,"stream",False),(0,"operation","other"),
                           (0,"model","foreign"),(1,"http",503),(1,"http",429),(1,"http",401),
                           (2,"tag","other"),(2,"done",2),(2,"output_tokens",0),
                           (2,"stop",False),(2,"meter_overflow",True),(2,"actual","wrong"),
                           (2,"error",True),(2,"role","solve"),(2,"bytes",0),(2,"at","bad")]:
        rows=_events()
        rows[row][key]=value
        _write_rows(log,rows)
        assert not valid(url,150),key
    for extra in [dict(response=2,http=403),dict(failed=2)]:
        rows=_events()
        rows.append(dict(role="role",at=rows[-1]["at"],tag="unit",**extra))
        _write_rows(log,rows)
        assert not valid(url,150)
    _write_rows(log,_events())
    assert valid(url,150)
    assert not valid(url,180)
    assert not valid(url,300)
    assert not valid(url+"0",150)
    log.chmod(0o644)
    assert not valid(url,150)
    log.chmod(0o600)
    log.rename(tmp_path/"archived")
    _write_rows(log,_events())
    log.chmod(0o600)
    assert not valid(url,150)
