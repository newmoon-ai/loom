"""Offline contract tests for the one-provider P19 Messages transport."""
from contextlib import nullcontext
import hashlib
from http.client import HTTPMessage
import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace as Obj

import pytest


spec = importlib.util.spec_from_file_location(
    "discovery", Path(__file__).resolve().parents[1] / "tools/p19_discovery.py")
ds = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ds)


def headers(**data):
    h = HTTPMessage()
    for k, v in data.items():
        h[k.replace("_", "-")] = v
    return h


def body(**changes):
    msg = dict(model=ds.MODEL, messages=[dict(role="user", content="example body")],
               tools=[dict(name="example_tool")], output_config=dict(effort="max"))
    msg.update(changes)
    return json.dumps(msg).encode()


@pytest.mark.parametrize("target", ["/", "/v1/chat/completions", "//elsewhere/v1/messages",
                                    ds.PATH + "?choice=secondary", ds.PATH + "#fragment"])
def test_only_messages_paths(target):
    with pytest.raises(ValueError):
        ds.route(target)
    assert ds.route(ds.PATH + "?beta=true") == ds.PATH


def test_one_bounded_request_per_connection():
    h = headers(Content_Length="1")
    assert ds.body_length(h) == 1
    h["Content-Length"] = "1"
    for bad in [h, headers(), headers(content_length="0"), headers(content_length="-1"),
                headers(content_length=str(ds.BODY_LIMIT + 1)),
                headers(content_length="5", transfer_encoding="chunked")]:
        with pytest.raises(ValueError):
            ds.body_length(bad)


@pytest.mark.parametrize("bad", [body(model=ds.UPSTREAM), body(model="auto"),
                                 body(stream=1), body(tools=None), body(messages=[]),
                                 b'{"a":1,"a":1}', b'\xff', b'[]'])
def test_bad_input_never_selects_another_model(bad):
    for side in (True, False):
        with pytest.raises(ValueError):
            ds.prepare(bad, ds.PATH, provider=side)


def test_model_substitution_only_at_egress():
    raw = body(stream=True)
    mid, info = ds.prepare(raw, ds.PATH, provider=False)
    assert mid == raw and info["effort"] == "max" and info["tools"] == 1
    assert "example" not in repr(info)
    sent, _ = ds.prepare(mid, ds.PATH, provider=True)
    assert json.loads(sent) == dict(json.loads(raw), model="deepseek-v4.1-flash-1214-official")


@pytest.mark.parametrize("channel", ["role", "solve"])
def test_separate_node_and_provider_headers(monkeypatch, channel):
    seen = []
    def connect(host, *args, **kwargs):
        seen.append((host, kwargs["context"], kwargs["timeout"]))
    monkeypatch.setattr(ds.http.client, "HTTPSConnection", connect)
    node = ds.Node(None, "901", ("internal", 1234), object())
    ext = ds.Provider(None, lambda: "fixture")
    h = headers(Authorization="Bearer " + node.local, x_p19_channel="other",
                x_p19_root="106", cookie="example", anthropic_beta="test")
    route = node.client(Obj(headers=h, server=Obj(channel=channel)))
    assert route == ("901", channel)
    _, mh = node.destination(h, *route)
    assert node.local not in repr(mh) and "cookie" not in mh
    assert ext.client(Obj(headers=mh)) == route
    _, end = ext.destination(mh, *route)
    assert end["x-api-key"] == "fixture" and end["anthropic-beta"] == "test"
    assert not any(k.startswith("x-p19") for k in end)
    assert seen == [("internal", node.context, 500 if channel == "solve" else 210),
                    (ds.HOST, ext.context, 480 if channel == "solve" else 190)]
    with pytest.raises(PermissionError):
        node.client(Obj(headers=headers()))
    for bad in [headers(), headers(x_p19_root="a", x_p19_channel=channel),
                headers(x_p19_root="901", x_p19_channel=channel, x_api_key="not-forwarded")]:
        with pytest.raises(PermissionError):
            ext.client(Obj(headers=bad))


def sse(*events):
    return b"\r\n\r\n".join(b"data: " + json.dumps(d).encode() for d in events)


def test_streaming_totals_are_not_summed_twice():
    m = ds.Meter(True)
    raw = sse(dict(type="message_start", message=dict(model=ds.UPSTREAM, usage=dict(
        input_tokens=63, cache_read_input_tokens=256, output_tokens=1))),
        dict(type="message_delta", usage=dict(output_tokens=9, input_tokens=0)),
        dict(type="message_delta", usage=dict(output_tokens=8, cache_creation_input_tokens=-1)),
        dict(type="message_stop"))
    for b in raw:
        m.feed(bytes([b]))
    assert m.finish() == dict(stop=True, error=False, actual=ds.UPSTREAM, input_tokens=63,
                              cache_read_input_tokens=256, output_tokens=9, meter_overflow=False)


def test_incomplete_stream_and_oversize_are_visible(monkeypatch):
    m = ds.Meter(True)
    m.feed(sse(dict(type="error", model="unknown", usage=dict(input_tokens=True))))
    assert m.finish() == dict(stop=False, error=True, actual="other", meter_overflow=False)
    monkeypatch.setattr(ds, "MAX_LINE", 17)
    m = ds.Meter(False)
    m.feed(b"0" * 18)
    m.feed(b"ignored")
    assert m.finish()["meter_overflow"] and not m.buffer


def call(monkeypatch, *, status=200, data=None, target=ds.PATH, media="application/json",
         valid=True, payload=None):
    """Run a real handler with both sides bound to memory buffers."""
    rows, requests, statuses = [], [], []
    source = io.BytesIO(data if data is not None else json.dumps(
        dict(type="message", model=ds.UPSTREAM, usage=dict(output_tokens=47))).encode())
    source.status = status
    source.getheader = lambda k, default="": media if k == "content-type" else default
    svc = ds.Provider(lambda **e: rows.append(e), lambda: "fixture")
    dest = Obj(request=lambda *a, **k: requests.append((a, k)), close=lambda: None,
               getresponse=lambda: source)
    monkeypatch.setattr(ds.http.client, "HTTPSConnection", lambda *_a, **_kw: dest)
    h = ds.Handler.__new__(ds.Handler)
    h.server = Obj(service=svc)
    h.path = target
    data = payload if payload is not None else body(stream=media == "text/event-stream")
    h.headers = headers(content_length=str(len(data)), x_p19_root="904" if valid else "",
                        x_p19_channel="solve")
    h.send_response = statuses.append
    h.send_header = lambda *_: None
    h.end_headers = lambda: None
    h.rfile, h.wfile = io.BytesIO(data), io.BytesIO()
    h.do_POST()
    assert h.close_connection and len(statuses) == 1
    assert not any(v in repr(rows) for v in ("fixture", "example body", "example_tool"))
    return statuses[0], requests, rows, h.wfile.getvalue()


def test_count_unsupported_not_billed_and_invalid_requests_never_forwarded(monkeypatch):
    for kw, code in [({"target": ds.COUNT}, 404), ({"valid": False}, 403),
                     ({"payload": body(model="unknown")}, 400)]:
        status, requests, _, _ = call(monkeypatch, **kw)
        assert not requests and status == code


@pytest.mark.parametrize("status", [400, 401, 403, 429, 502, 529])
def test_upstream_failure_has_no_replay_or_error_body_disclosure(monkeypatch, status):
    code, requests, rows, data = call(monkeypatch, status=status, data=b"private example")
    assert code == status and len(requests) == 1
    assert "private example" not in repr(rows) and b"private example" not in data
    assert json.loads(data)["type"] == "error" and "problem" in rows[-1]


def test_both_messages_responses_are_auditable(monkeypatch):
    status, req, rows, data = call(monkeypatch)
    assert status == 200 and len(req) == 1 and req[0][0] == ("POST", ds.PATH)
    assert json.loads(data)["usage"]["output_tokens"] == rows[-1]["output_tokens"] == 47
    assert rows[-1]["done"] == rows[0]["request"]
    for end in ("message_stop", "error", "content_block_delta"):
        wire = sse(dict(type=end))
        _, req, rows, data = call(monkeypatch, media="text/event-stream", data=wire)
        assert data == wire and len(req) == 1
        assert ("done" if end == "message_stop" else "failed") in rows[-1]


@pytest.mark.parametrize("source,present", [("peer", True), ("peer", False), ("other", True)])
def test_mutual_endpoint_requires_matching_peer(source, present):
    server = ds.Mutual.__new__(ds.Mutual)
    calls = []
    peer = b"example"
    server.source, server.peer = "peer", hashlib.sha256(peer).hexdigest()
    conn = Obj(settimeout=lambda _: None, getpeercert=lambda **_: peer if present else b"")
    server.context = Obj(wrap_socket=lambda *a, **k: nullcontext(conn))
    server.finish_request = lambda *_: calls.append("forward")
    server.shutdown_request = lambda *_: calls.append("close")
    server.process_request_thread(conn, (source, 1))
    assert calls == (["forward", "close"] if source == "peer" and present else ["close"])
