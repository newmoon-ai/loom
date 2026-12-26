"""TLS for an optional operator stream-local model transport."""
from http.client import HTTPSConnection
from pathlib import Path
import os
import socket
import ssl
import stat
import time


class ModelTransport(HTTPSConnection):
    """Select a stream only during connect, before any HTTP request is sent."""

    def __init__(self, host, routes, *, observe, handshake=24, timeout=160):
        self.routes = tuple(Path(p) for p in routes)
        if not self.routes or not 0 < handshake <= timeout:
            raise ValueError('invalid handshake settings')
        self.observe = observe
        self.handshake = handshake
        super().__init__(host, 443, timeout=timeout, context=ssl.create_default_context())

    def _open(self, path):
        meta = path.lstat()
        if (not stat.S_ISSOCK(meta.st_mode) or meta.st_uid != os.getuid()
                or meta.st_mode & 0o077 or path.resolve(strict=True) != path):
            raise PermissionError('operator socket required')
        stream = socket.socket(socket.AF_UNIX)
        try:
            stream.settimeout(self.handshake)
            stream.connect(str(path))
            stream = self._context.wrap_socket(stream, server_hostname=self.host)
            stream.settimeout(self.timeout)
            return stream
        except BaseException:
            stream.close()
            raise

    def connect(self):
        if self.sock is not None or self._tunnel_host:
            raise RuntimeError('invalid connection state')
        for index, path in enumerate(self.routes):
            before = time.monotonic()
            try:
                self.sock = self._open(path)
            except OSError as exc:
                self.observe(index, type(exc).__name__, time.monotonic() - before)
                if isinstance(exc, (ssl.SSLCertVerificationError, PermissionError)) or index + 1 == len(self.routes):
                    raise
            else:
                self.observe(index, 'connected', time.monotonic() - before)
                return
