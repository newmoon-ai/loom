"""Local DNS lookup for ModelScope LFS readback in a dedicated P19 process.

The URL, TLS SNI and normal certificate checks stay with the HTTP client.
No proxy, custom nameserver, persistent address or resolver configuration.
"""
import ipaddress
from pathlib import Path
import socket
import subprocess

HOST='cdn-lfs-cn-1.modelscope.cn'


def servers(config):
    for line in config.splitlines():
        bits=line.split('#')[0].split()
        if len(bits)!=2 or bits[0]!='nameserver':continue
        try:server=ipaddress.ip_address(bits[1])
        except ValueError:continue
        yield str(server)


def answers(output):
    # Some configured resolvers return the original name and others include
    # an explicit CDN alias. Trust it only in this answer and for this host.
    cdn=HOST+'.w.kunlunaq.com'
    accepted={HOST}
    name=None
    for line in output.splitlines():
        bits=line.split()
        previous,name=name,None
        if (len(bits)==5 and bits[1:4]==['canonical','name','='] and
                bits[0].lower().removesuffix('.')==HOST and
                bits[4].lower().removesuffix('.')==cdn):
            accepted.add(cdn)
        if len(bits)!=2:continue
        if bits[0]=='Name:':
            name=bits[1].lower().removesuffix('.')
        elif bits[0]=='Address:' and previous in accepted:
            try:a=ipaddress.IPv4Address(bits[1])
            except ValueError:continue
            if a.is_global and not (a.is_multicast or a.is_reserved):
                yield str(a)


def addresses():
    conf=Path('/etc/resolv.conf').read_text(encoding='ascii',errors='replace')
    for ns in list(dict.fromkeys(servers(conf)))[:3]:
        try:
            proc=subprocess.run(['/bin/busybox','nslookup','-type=A',HOST,ns],
                    stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL,stdout=subprocess.PIPE,
                    timeout=4,env={'LC_ALL':'C','PATH':'/usr/bin:/bin'})
        except (OSError,subprocess.TimeoutExpired):continue
        if proc.returncode:continue
        ips=list(dict.fromkeys(answers(proc.stdout.decode('ascii',errors='replace'))))
        if ips:return ips[:32]
    return []


def resolve_with(system):
    def lookup(host,port,family=0,type=0,proto=0,flags=0):
        if (host==HOST and port in (443,'443') and family in (0,socket.AF_INET)
                and type==socket.SOCK_STREAM and proto in (0,socket.IPPROTO_TCP) and flags==0):
            try:
                ips=addresses()
                if ips:
                    return [row for ip in ips for row in system(ip,port,socket.AF_INET,type,proto,socket.AI_NUMERICHOST)]
            except OSError:pass
        return system(host,port,family,type,proto,flags)
    return lookup


def install():
    """Only call at the entry point of a dedicated readback subprocess."""
    socket.getaddrinfo=resolve_with(socket.getaddrinfo)
