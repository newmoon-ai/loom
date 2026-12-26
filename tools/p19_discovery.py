"""TokenPlan transport for P19. Only the egress process holds the provider credential.

Use the Messages protocol on both sides. Model identity is pinned at egress.
Bodies and headers never go to the log, even when the upstream returns HTML.
"""
import contextlib
import hashlib
import http.client
import http.server
import json
import re
import secrets
import socketserver
import ssl
import threading
import time
from urllib.parse import urlsplit


HOST = "discovery-api.intern-ai.org.cn"
MODEL = "deepseek-v4.1-flash"
UPSTREAM = "deepseek-v4.1-flash-1214-official"
PATH = "/v1/messages"
COUNT = PATH + "/count_tokens"
BODY_LIMIT = 24 * 1024 * 1024
MAX_LINE = 1024 * 1024
CLIENT_HEADERS = {"anthropic-version", "anthropic-beta", "accept", "user-agent"}
COUNTERS = ("input_tokens", "output_tokens", "cache_read_input_tokens",
            "cache_creation_input_tokens")


def require(ok):
    if not ok:
        raise ValueError("invalid P19 Messages request")


def route(target):
    url = urlsplit(target)
    require(not url.scheme and not url.netloc and not url.fragment)
    require(url.path in (PATH, COUNT) and url.query in ("", "beta=true", "beta=false"))
    return url.path


def body_length(headers):
    lengths = headers.get_all("content-length", [])
    require("transfer-encoding" not in headers and len(lengths) == 1
            and re.fullmatch(r"[1-9][0-9]{0,7}", lengths[0]))
    length = int(lengths[0])
    require(length <= BODY_LIMIT)
    return length


def _pairs(entries):
    data = dict(entries)
    require(len(data) == len(entries))
    return data


def prepare(raw, path, *, provider):
    require(path in (PATH, COUNT) and 0 < len(raw) <= BODY_LIMIT)
    msg = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
    require(isinstance(msg, dict) and msg.get("model") == MODEL and
            isinstance(msg.get("messages"), list) and msg["messages"])
    tools = msg.get("tools", [])
    stream = msg.get("stream", False)
    cfg = msg.get("output_config") or {}
    require(type(stream) is bool and isinstance(tools, list) and isinstance(cfg, dict))
    effort = cfg.get("effort")
    info = dict(model=MODEL, operation=path, stream=stream, tools=len(tools),
                thinking=bool(msg.get("thinking")),
                effort=effort if effort in ("max", "high", "medium", "low", "xhigh") else None)
    if provider:
        msg["model"] = UPSTREAM
        raw = json.dumps(msg, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    return raw, info


def fields(headers, *, credential=None):
    out = {k.lower(): v for k, v in headers.items() if k.lower() in CLIENT_HEADERS}
    out.setdefault("anthropic-version", "2023-06-01")
    out.update({"content-type": "application/json", "accept-encoding": "identity",
                "connection": "close"})
    if credential is not None:
        require(isinstance(credential, str) and credential)
        out["x-api-key"] = credential
    return out


class Meter:
    """Extract numeric usage from unmodified responses and fragmented SSE."""
    def __init__(self, stream):
        self.stream = stream
        self.buffer = bytearray()
        self.overflow = False
        self.counts = {}
        self.final = self.error = False
        self.model = None

    def _accept(self, raw):
        if self.stream:
            if not raw.startswith(b"data:"):
                return
            raw = raw[5:].strip()
        try:
            event = json.loads(raw)
        except (ValueError, RecursionError):
            return
        if not isinstance(event, dict):
            return
        kind = event.get("type")
        self.final |= kind == "message_stop" or (not self.stream and kind == "message")
        self.error |= kind == "error"
        node = event.get("message", event) if kind == "message_start" else event
        if not isinstance(node, dict):
            return
        if "model" in node:
            live = node["model"]
            self.model = live if live in (MODEL, UPSTREAM) else "other"
        use = node.get("usage")
        if isinstance(use, dict):
            for name in COUNTERS:
                amount = use.get(name)
                if type(amount) is int and amount >= 0:
                    self.counts[name] = max(amount, self.counts.get(name, 0))

    def feed(self, chunk):
        if self.overflow:
            return
        self.buffer.extend(chunk)
        if self.stream:
            while b"\n" in self.buffer:
                pos = self.buffer.index(b"\n")
                row = self.buffer[:pos]
                del self.buffer[:pos+1]
                self._accept(row)
        if len(self.buffer) > MAX_LINE:
            self.buffer.clear()
            self.overflow = True

    def finish(self):
        if self.buffer and not self.overflow:
            self._accept(self.buffer)
            self.buffer.clear()
        return dict(stop=self.final, error=self.error, actual=self.model,
                    meter_overflow=self.overflow, **self.counts)


def _problem(status, body):
    # Return only bounded labels, never a provider-supplied error string.
    if status in (401, 403, 429):
        return {401: "authentication", 403: "permission", 429: "rate_limit"}[status]
    text = body.lower()
    for word in (b"context", b"quota", b"balance", b"capacity", b"overloaded", b"signature",
                 b"thinking", b"effort", b"tool", b"stream", b"unsupported", b"parameter"):
        if word in text:
            return word.decode()
    return "http"


class Handler(http.server.BaseHTTPRequestHandler):
    """One local client call per connection, never replay a POST at this layer."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def report(self, status, reason):
        self.close_connection = True
        value = {400: "invalid_request_error", 404: "not_found_error",
                 429: "rate_limit_error", 529: "overloaded_error"}.get(status, "api_error")
        content = json.dumps(dict(type="error", error=dict(type=value, message=reason))).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        self.report(404, "Unsupported path")

    def do_POST(self):
        self.close_connection = True
        svc = self.server.service
        start = time.monotonic()
        try:
            path = route(self.path)
            length = body_length(self.headers)
            tag, role = svc.client(self)
            if path == COUNT:
                # The provider does not implement this optional endpoint. Never
                # manufacture a token count or send a chargeable completion.
                svc.log(tag=tag, role=role, count_unsupported=1)
                return self.report(404, "Token counting is unavailable")
            raw = self.rfile.read(length)
            require(len(raw) == length)
            payload, info = prepare(raw, path, provider=svc.provider)
        except (ValueError, TypeError, RecursionError, UnicodeError):
            return self.report(400, "Invalid Messages request")
        except PermissionError:
            return self.report(403, "Invalid transport")
        request_id = svc.next_id()
        log = lambda **row: svc.log(tag=tag, role=role, **row)
        log(request=request_id, provider="discovery", **info)
        started = False
        try:
            client, headers = svc.destination(self.headers, tag, role)
            with contextlib.closing(client):
                client.request("POST", PATH, body=payload, headers=headers)
                response = client.getresponse()
                status = response.status
                log(response=request_id, http=status)
                if status != 200:
                    reason = _problem(status, response.read(16384))
                    log(problem=request_id, kind=reason)
                    started = True
                    return self.report(status if 400 <= status < 600 else 502,
                                       "TokenPlan %s (%d)" % (reason, status))
                media = response.getheader("content-type", "").split(";")[0].lower()
                require(media in ("text/event-stream", "application/json"))
                require(response.getheader("content-encoding", "identity") == "identity")
                stream = media == "text/event-stream"
                require(info["stream"] == stream)
                self.send_response(200)
                self.send_header("Content-Type", media)
                self.send_header("Connection", "close")
                self.end_headers()
                started = True
                total = 0
                meter = Meter(stream)
                while part := response.read1(65536):
                    total += len(part)
                    self.wfile.write(part)
                    self.wfile.flush()
                    meter.feed(part)
                result = meter.finish()
                result["seconds"] = round(time.monotonic() - start, 3)
                if result["error"] or not result["stop"] or not total:
                    log(failed=request_id, kind="incomplete", bytes=total, **result)
                else:
                    log(done=request_id, bytes=total, **result)
        except Exception as exc:
            log(failed=request_id, kind=type(exc).__name__)
            if not started:
                self.report(502, "TokenPlan transport unavailable")


class Service:
    def __init__(self, log):
        self.log = log
        self.lock = threading.Lock()
        self.count = 0

    def next_id(self):
        with self.lock:
            self.count += 1
            return self.count


class Provider(Service):
    provider = True

    def __init__(self, log, credential):
        super().__init__(log)
        self.credential = credential
        self.context = ssl.create_default_context()

    def client(self, request):
        tag = request.headers.get("x-p19-root", "")
        role = request.headers.get("x-p19-channel", "")
        if (not re.fullmatch("[1-9][0-9]{2}", tag) or role not in ("role", "solve")
                or "x-api-key" in request.headers or "authorization" in request.headers):
            raise PermissionError()
        return tag, role

    def destination(self, headers, tag, role):
        selected = fields(headers, credential=self.credential())
        return http.client.HTTPSConnection(HOST, timeout=480 if role == "solve" else 190,
                                            context=self.context), selected


class Node(Service):
    provider = False

    def __init__(self, log, root, address, context):
        super().__init__(log)
        self.tag = root
        self.local = secrets.token_hex(24)
        self.address = address
        self.context = context

    def client(self, request):
        candidates = [request.headers.get("x-api-key", ""),
                      request.headers.get("authorization", "").removeprefix("Bearer ")]
        if not any(secrets.compare_digest(v.encode(), self.local.encode()) for v in candidates):
            raise PermissionError()
        return self.tag, request.server.channel

    def destination(self, headers, tag, role):
        selected = fields(headers)
        selected["x-p19-root"] = tag
        selected["x-p19-channel"] = role
        host, port = self.address
        return http.client.HTTPSConnection(host, port, context=self.context,
                                            timeout=500 if role == "solve" else 210), selected


class Threads(socketserver.ThreadingMixIn):
    daemon_threads = True
    request_queue_size = 512

    def handle_error(self, request, client_address):
        self.service.log(problem="client_closed")


class Local(Threads, http.server.HTTPServer):
    channel = "role"


class Solver(Threads, socketserver.UnixStreamServer):
    channel = "solve"


class Mutual(Threads, http.server.HTTPServer):
    """Handshake per thread, with client certificate and source checks."""
    def process_request_thread(self, request, address):
        try:
            if address[0] != self.source:
                return
            request.settimeout(12)
            with self.context.wrap_socket(request, server_side=True) as conn:
                cert = conn.getpeercert(binary_form=True)
                if not cert or hashlib.sha256(cert).hexdigest() != self.peer:
                    return
                conn.settimeout(60)
                self.finish_request(conn, address)
        except (OSError, ValueError):
            self.service.log(problem="peer_closed")
        finally:
            self.shutdown_request(request)
