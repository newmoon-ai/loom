"""Give one solver a disposable Unix socket, never the station relay credential."""
from contextlib import closing,contextmanager
import http.client
import http.server
import os
from pathlib import Path
import socket
import socketserver
import stat
import tempfile
import threading
from urllib.parse import urlsplit
from .package import need


# This marker is public. Authorization comes only from the scoped socket mount.
MARKER = 'local-socket-only'
POLICY = 'isolated-unix-v1'
LIMIT = 24 * 1024 * 1024
FIELDS = {'anthropic-version','anthropic-beta','content-type','accept','user-agent'}


class Connection(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__('localhost',timeout=900)
        self.path=path

    def connect(self):
        channel=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        try:
            channel.settimeout(self.timeout)
            channel.connect(os.fspath(self.path))
            self.sock=channel
        except BaseException:
            channel.close()
            raise


class Endpoint(http.server.BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    timeout=900
    def log_message(self,*args):
        pass

    def reject(self,code):
        self.close_connection=True
        self.send_response(code)
        self.send_header('Content-Length','0')
        self.send_header('Connection','close')
        self.end_headers()

    def do_POST(self):
        self.close_connection=True
        url=urlsplit(self.path)
        if url.scheme or url.netloc or url.fragment or url.path not in ('/v1/messages','/v1/messages/count_tokens'):
            return self.reject(404)
        if self.headers.get('x-api-key')!=MARKER and self.headers.get('authorization')!='Bearer '+MARKER:
            return self.reject(403)
        if 'transfer-encoding' in self.headers or len(self.headers.get_all('content-length',[]))!=1:
            return self.reject(400)
        size=self.headers['content-length']
        if not (size.isascii() and size.isdecimal() and len(size)<=9 and 0<int(size)<=LIMIT):
            return self.reject(413)
        body=self.rfile.read(int(size))
        if len(body)!=int(size):
            return self.reject(400)
        headers={k:v for k,v in self.headers.items() if k.lower() in FIELDS}
        headers['x-api-key']=self.server.credential
        sent=False
        try:
            # One request, no retries. The configured relay still pins and checks the model.
            with closing(Connection(self.server.backend)) as connection:
                connection.request('POST',self.path,body=body,headers=headers)
                with connection.getresponse() as result:
                    self.send_response(result.status)
                    self.send_header('Content-Type',result.getheader('Content-Type','application/json'))
                    self.send_header('Connection','close')
                    self.end_headers()
                    sent=True
                    while data:=result.read1(65536):
                        self.wfile.write(data)
        except (OSError,http.client.HTTPException):
            if not sent:
                self.reject(502)


class Server(socketserver.ThreadingMixIn,socketserver.UnixStreamServer):
    daemon_threads=True

    def handle_error(self,*args):
        # Do not log messages, headers or responses.
        pass


@contextmanager
def bridge(env):
    """The owner-only parent is never mounted. Only the socket node crosses into the container."""
    backend=Path(env['LOOM_SOLVE_SOCKET'])
    credential=os.environ['LOOM_SOLVE_KEY']
    need(backend.is_absolute() and backend.resolve()==backend and backend.is_socket()
         and backend.stat().st_uid==os.getuid() and backend.parent.stat().st_uid==os.getuid()
         and stat.S_IMODE(backend.parent.stat().st_mode)&0o077==0,'untrusted solver relay')
    need(credential and credential!=MARKER and all(32<ord(c)<127 for c in credential)
         and env['ANTHROPIC_API_KEY']==MARKER and credential not in env.values(),'invalid solver environment')
    tmpdir=tempfile.gettempdir()
    if len(os.fsencode(tmpdir))>80:
        tmpdir='/tmp'
    with tempfile.TemporaryDirectory(prefix='p19-',dir=tmpdir) as temp:
        path=Path(temp)/'model.sock'
        need(stat.S_IMODE(path.parent.stat().st_mode)==0o700,'relay directory must be private')
        with Server(str(path),Endpoint) as server:
            server.credential=credential
            server.backend=backend
            # The only client with access is the one UID in the read-only single-file bind.
            path.chmod(0o666)
            thread=threading.Thread(target=server.serve_forever,args=(0.1,),daemon=True)
            thread.start()
            try:
                yield dict(env,LOOM_SOLVE_SOCKET=str(path))
            finally:
                server.shutdown()
                thread.join()
