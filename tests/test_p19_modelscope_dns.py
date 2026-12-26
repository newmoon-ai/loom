from pathlib import Path
import runpy
import socket
import subprocess
from types import SimpleNamespace
import pytest


dns=runpy.run_path(str(Path(__file__).resolve().parents[1]/'tools/p19_modelscope_dns.py'))
HOST=dns['HOST']


def test_resolvers_only_from_config():
    conf=' # ignore\nnameserver 192.0.2.1 # alpha\nnameserver \nnameserver localhost\nnameserver ::1\nsearch example.test'
    assert list(dns['servers'](conf))==['192.0.2.1','::1']


@pytest.mark.parametrize('bad',['127.0.0.1','169.254.1.1','192.0.2.8','0.0.0.0','224.0.0.1',
                                'TEST','::1','198.51.100.1','example.org','203.0.113.5','255.255.255.255'])
def test_exact_name_global_a_only(bad):
    raw=(f'Server: resolver\nAddress: 8.8.8.8:53\nName: {HOST}.example\nAddress: 1.1.1.1\n'
         f'Name: {HOST}\nAddress: {bad}\nName: {HOST}.\nAddress: 8.8.4.4\nAddress: 1.1.1.1\n')
    assert list(dns['answers'](raw))==['8.8.4.4']


@pytest.mark.parametrize('host,port,family,kind,proto,flags',[
    ('modelscope.cn',443,0,1,0,0),('localhost',443,0,1,0,0),(HOST,80,0,1,0,0),
    (HOST+'.example.org',443,0,1,0,0),(HOST,443,socket.AF_INET6,1,0,0),
    (HOST,443,0,socket.SOCK_DGRAM,0,0),(HOST,443,0,1,socket.IPPROTO_UDP,0),
    (HOST,443,0,1,0,socket.AI_NUMERICHOST)])
def test_other_lookups_are_unchanged(monkeypatch,host,port,family,kind,proto,flags):
    f=dns['resolve_with']
    monkeypatch.setitem(f.__globals__,'addresses',lambda:pytest.fail('out of scope DNS call'))
    lookup=f(lambda *a:a)
    args=(host,port,family,kind,proto,flags)
    assert lookup(*args)==args


@pytest.mark.parametrize('outcome',['ok','none','error'])
def test_only_numeric_connect_addresses(monkeypatch,outcome):
    f=dns['resolve_with']
    def fetch():
        if outcome=='error':raise OSError()
        return ['1.1.1.1','8.8.8.8']if outcome=='ok'else []
    monkeypatch.setitem(f.__globals__,'addresses',fetch)
    seen=[]
    def system(*a):
        seen.append(a)
        return [a]
    lookup=f(system)
    actual=lookup(HOST,443,socket.AF_UNSPEC,socket.SOCK_STREAM)
    assert seen==actual
    if outcome=='ok':
        assert actual==[(ip,443,socket.AF_INET,socket.SOCK_STREAM,0,socket.AI_NUMERICHOST)
                        for ip in ('1.1.1.1','8.8.8.8')]
    else:assert actual==[(HOST,443,socket.AF_UNSPEC,socket.SOCK_STREAM,0,0)]


@pytest.mark.parametrize('reason',['failure','timeout','missing','noaddress'])
def test_bounded_dns_fallback_never_copies_credentials(monkeypatch,reason):
    calls=[]
    def run(argv,**kw):
        assert argv[:4]==['/bin/busybox','nslookup','-type=A',HOST]
        assert kw['env']=={'LC_ALL':'C','PATH':'/usr/bin:/bin'}
        assert kw['timeout']<=4
        calls.append(argv[-1])
        if len(calls)==1:
            if reason=='timeout':raise subprocess.TimeoutExpired(argv,1)
            if reason=='missing':raise FileNotFoundError()
            return SimpleNamespace(returncode=int(reason=='failure'),stdout=b'')
        return SimpleNamespace(returncode=0,stdout=(('Name: '+HOST+'\nAddress: 1.1.1.1\n')*2).encode())
    def config(path,*a,**kw):
        assert path==Path('/etc/resolv.conf')
        return 'nameserver 192.0.2.2\nnameserver \nnameserver 192.0.2.2\nnameserver 192.0.2.3'
    monkeypatch.setattr(subprocess,'run',run)
    monkeypatch.setattr(Path,'read_text',config)
    assert dns['addresses']()==['1.1.1.1'] and calls==['192.0.2.2','192.0.2.3']


def test_install_scope(monkeypatch):
    prior=socket.getaddrinfo
    monkeypatch.setattr(socket,'getaddrinfo',prior)
    dns['install']()
    assert socket.getaddrinfo is not prior


ALIAS=HOST+'.w.kunlunaq.com'


def test_explicit_cdn_cname_keeps_original_host():
    raw=(f'Server: resolver\nAddress: 8.8.8.8:53\n\nNon-authoritative answer:\n'
         f'{HOST}\tcanonical name = {ALIAS}\nName:\t{ALIAS}\nAddress: 8.8.4.4\n'
         f'Name:\t{ALIAS}.\nAddress: 1.1.1.1\nName: {HOST}\nAddress: 8.8.8.8\n')
    assert list(dns['answers'](raw))==['8.8.4.4','1.1.1.1','8.8.8.8']
    assert list(dns['answers'](raw.replace(HOST,HOST.upper())))==['8.8.4.4','1.1.1.1','8.8.8.8']


@pytest.mark.parametrize('bad',['unlinked','foreign','unrelated','chain','suffix','extra','missing','reorder',
                                'multicast','wrong-kind','loopback','server-address','bad-name','multiple-dots'])
def test_ignore_unbound_cdn_addresses(bad):
    record=f'{HOST} canonical name = {ALIAS}'
    name=f'Name: {ALIAS}'
    addr='Address: 8.8.4.4'
    if bad=='unlinked':record=''
    elif bad=='foreign':record='example.org canonical name = '+ALIAS
    elif bad=='unrelated':record=f'{HOST} canonical name = unrelated.example';name='Name: unrelated.example'
    elif bad=='chain':record=f'{HOST} canonical name = unrelated.example\nunrelated.example canonical name = {ALIAS}'
    elif bad=='suffix':record+='.other';name+='.other'
    elif bad=='extra':record+=' extra'
    elif bad=='missing':name=''
    elif bad=='reorder':record,addr=addr,record
    elif bad=='multicast':addr='Address: 224.0.0.1'
    elif bad=='wrong-kind':name='PTR: '+ALIAS
    elif bad=='loopback':addr='Address: 127.0.0.1'
    elif bad=='server-address':name='Server: '+ALIAS
    elif bad=='bad-name':name='Name: '+ALIAS+'.bogus'
    elif bad=='multiple-dots':name+='..'
    assert list(dns['answers'](record+'\n'+name+'\n'+addr+'\n'))==[]


def test_cdn_permission_lasts_one_response():
    answer=f'Name: {ALIAS}\nAddress: 1.1.1.1\n'
    assert list(dns['answers'](f'{HOST}. canonical name = {ALIAS}.\n'+answer))==['1.1.1.1']
    assert list(dns['answers'](answer))==[]
    assert list(dns['answers'](f'Name: {HOST}\nServer: test\nAddress: 1.1.1.1\n'))==[]
