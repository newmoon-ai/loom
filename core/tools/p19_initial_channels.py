"""Route the first manager dispatch through the same private TLS lanes as later rounds."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import os
import stat


def identity(path):
    path=Path(path)
    s=path.lstat()
    if (path.resolve(strict=True)!=path or not stat.S_ISSOCK(s.st_mode)
            or s.st_mode & 0o077 or s.st_uid!=os.getuid()):
        raise PermissionError("a private operator stream is required")
    return s.st_dev,s.st_ino


@contextmanager
def initial_channels(relay, roles, solver, *, observe):
    """Use once at manager startup before any listener starts, in its own process.

    The manager's HTTP server receives the returned handler. The existing solver
    bridge keeps its own handler and authentication, with a different TLS route.
    Never retry a request. Fallback is confined to ModelTransport.connect().
    """
    from p19_model_tls import ModelTransport
    paths={'role':Path(roles),'solve':Path(solver)}
    backup=Path(relay.DS)
    identities=[identity(path) for path in (*paths.values(),backup)]
    if len(set(identities))!=3:
        raise ValueError('distinct role, solver and backup sockets required')
    here=ContextVar('p19_initial_channel',default='solve')
    def connection(name,primary=False):
        routes=(paths[name],) if primary else (paths[name],backup)
        def record(index,result,elapsed):
            observe(name,index,result,elapsed)
        return ModelTransport(relay.HOST,routes,observe=record,handshake=24,timeout=160)
    # A connection probe has no HTTP request, request body, API key or tools.
    for name in paths:
        probe=connection(name,primary=True)
        try:
            probe.connect()
            if not probe.sock.getpeercert():
                raise ValueError('model peer certificate unavailable')
        finally:
            probe.close()
    if identities!=[identity(path) for path in (*paths.values(),backup)]:
        raise RuntimeError('operator stream changed during preflight')
    class RoleEndpoint(relay.Endpoint):
        def handle(self):
            token=here.set('role')
            try:
                return super().handle()
            finally:
                here.reset(token)

    previous=relay.connect
    relay.connect=lambda:connection(here.get())
    try:
        yield RoleEndpoint
    finally:
        relay.connect=previous
