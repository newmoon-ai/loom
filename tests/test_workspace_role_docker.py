from pathlib import Path
import os
import subprocess as sp
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace.role_docker import render


@pytest.fixture
def invoke(tmp_path):
    station=tmp_path/"site with ' quote"
    station.write_text('#!/bin/bash\nprintf "%s\\0" "$@"\nexit 39\n')
    station.chmod(0o700)
    wrapper=tmp_path/'docker'
    wrapper.write_text(render(station))
    wrapper.chmod(0o700)
    def run(role,args):
        env={'PATH':os.defpath}
        if role:env['LOOM_P19_ROLE']=role
        return sp.run([wrapper,*args],capture_output=True,env=env,timeout=5)
    return run


@pytest.mark.parametrize('role',['author','reviewer'])
@pytest.mark.parametrize('args',[['system','df'],['system','df','-v'],['volume','ls','--quiet'],
                                  ['container','ls','-aq'],['ps'],['ps','-a','--format','{{.ID}}'],
                                  ['ps','-q'],['ps','--filter','name='],
                                  ['stats'],['stats','--no-stream','--format','{{.Name}} {{.MemUsage}}'],
                                  ['stats','--format={{.Name}}'],['container','stats','--all'],
                                  ['container','stats','--no-stream','--format','json']])
def test_machine_wide(invoke,role,args):
    result=invoke(role,args)
    assert result.returncode==64 and b'df -P .' in result.stderr and not result.stdout


@pytest.mark.parametrize('role',['author','reviewer',None])
@pytest.mark.parametrize('args',[['ps','--filter','label=io.loom.receiver=abc','-aq'],
                                  ['ps','--filter=name=one'],['ps','-fname=one'],
                                  ['volume','ls','-f','label=one'],
                                  ['system','df','--help'],['stats','--help'],
                                  ['stats','one','--no-stream'],['stats','--format','{{.Name}}','one'],
                                  ['container','stats','--no-stream','one','two'],
                                  ['container','stats','--format={{.Name}}','one'],['info'],['inspect','deadbeef'],
                                  ['compose','-p','one','ps'],['image','ls','-q','target'],
                                  ['exec','-i','one','printf','quoted; value "$x"'],
                                  ['run','--network=none','one','system','df']])
def test_original_argv_and_status(invoke,role,args):
    result=invoke(role,args)
    assert result.returncode==39 and not result.stderr
    assert result.stdout==b''.join(a.encode()+b'\0' for a in args)


def test_other_callers(invoke):
    for role in [None,'solver','other']:
        assert invoke(role,['system','df']).returncode==39
    assert invoke('author',[]).returncode==39


def test_reject_ambiguous_path(tmp_path):
    with pytest.raises(ValueError):
        render(Path('docker'))
    other=tmp_path/'link'
    other.symlink_to(sys.executable)
    with pytest.raises(ValueError):
        render(other)


@pytest.fixture
def import_shell(tmp_path):
    station=tmp_path/'station'
    station.write_text('#!/bin/bash\nprintf "reached\\n"\nif [[ "${READ_INPUT:-}" == yes ]]; then cat; fi\nexit 39\n')
    station.chmod(0o700)
    wrapper=tmp_path/'docker'
    wrapper.write_text(render(station))
    wrapper.chmod(0o700)
    return wrapper


def import_args():
    return ['run','-i','--rm','--network','none','--cpus','2','--user','2000:2000',
            '--entrypoint','/bin/sh','test-image','-uc',
            '\nmkdir -p /tmp/a /tmp/b && tar -C /tmp/a -xf -\ncd /tmp/a\ntrue']


@pytest.mark.skipif(not sys.platform.startswith('linux'),reason='Linux inherited sockets')
@pytest.mark.parametrize('which',['author','reviewer','empty','present','delayed','solver','ordinary',
                                  'different-flags','pull','lookalike','other-shell','redirect','plain-tty','no-stream','shell-pipe'])
def test_socket_policy(import_shell,which,tmp_path):
    import socket
    import threading
    role='author' if which not in ('reviewer','solver') else which
    env={'PATH':os.defpath,'LOOM_P19_ROLE':role}
    args=import_args()
    if which=='different-flags':args[3:5]=['--network=bridge']
    if which=='pull':args.insert(3,'--pull=never')
    if which=='lookalike':
        args[4]='bridge'
        args[-1]+='\n# --network none --entrypoint /bin/sh '
    if which=='other-shell':
        args[-4]='/bin/bash'
        args[-1]+='\n# --entrypoint /bin/sh '
    if which=='ordinary':args[-1]='printf hi'
    if which=='redirect':args[-1]='tar -C /tmp/a -xf - < input.tar'
    if which=='plain-tty':args[1]='-it'
    if which=='no-stream':args[1]='--interactive=false'
    if which=='shell-pipe':args[-1]='make_data | tar -C /tmp/a -xf -'
    check=which in ('author','reviewer','empty','pull')
    if which=='empty':args[-1]='tar -C /tmp -xf -'
    if check:
        # Keep the actual polling branch, with a no-op sleep for unit tests.
        (tmp_path/'sleep').write_text('#!/bin/sh\nexit 0\n')
        (tmp_path/'sleep').chmod(0o700)
        env['PATH']=str(tmp_path)+':'+os.defpath
    raw=b'first byte\x00second line\n'
    left,right=socket.socketpair()
    with left,right:
        writer=None
        if which in ('present','delayed'):
            env['READ_INPUT']='yes'
            def send():
                left.sendall(raw)
                left.shutdown(socket.SHUT_WR)
            if which=='delayed':
                writer=threading.Timer(.25,send)
                writer.start()
            else:send()
        result=sp.run([import_shell,*args],stdin=right,capture_output=True,env=env,timeout=8)
        if writer:writer.join()
    if check:
        assert result.returncode==64 and not result.stdout and b'No archive' in result.stderr
    else:
        assert result.returncode==39 and not result.stderr
        assert result.stdout==b'reached\n'+(raw if env.get('READ_INPUT') else b'')


@pytest.mark.parametrize('source',['pipe','file','devnull'])
def test_stream_sources(import_shell,tmp_path,source):
    env={'PATH':os.defpath,'LOOM_P19_ROLE':'author','READ_INPUT':'yes'}
    raw=b'\x00ABC\n\xff'
    with (tmp_path/'input').open('w+b') as f:
        f.write(raw)
        f.seek(0)
        kw={'input':raw}if source=='pipe' else {'stdin':f if source=='file'else sp.DEVNULL}
        result=sp.run([import_shell,*import_args()],capture_output=True,env=env,timeout=4,**kw)
    assert result.returncode==39 and not result.stderr
    assert result.stdout==b'reached\n'+(b'' if source=='devnull'else raw)


@pytest.mark.skipif(not sys.platform.startswith('linux'),reason='Linux inherited sockets')
@pytest.mark.parametrize('which', [
    'normal', 'reverse', 'reviewer', 'solo', 'stdin', 'pipe', 'redirect', 'heredoc',
    'file_arg', 'ordinary', 'solver', 'network', 'different_path', 'shell_pipe', 'host_redirect'
])
def test_waiting_cat_needs_a_stream(import_shell, tmp_path, which):
    import socket
    args=import_args()
    args.insert(3,'--pull=never')
    args[-2]='-ec'
    args[-1]='mkdir -p /tmp/a && cp -a /workspace/. /tmp/a/ && cat > /tmp/a/input.txt && cd /tmp/a && true'
    if which!='normal':args[1:3]=['--rm','-i']
    if which=='solo':args[-1]='cat >/tmp/input'
    if which=='redirect':args[-1]='cat > /tmp/a/input.txt < /seed/data'
    if which=='heredoc':args[-1]="cat > /tmp/a/input.txt <<'END'\ndata\nEND\n"
    if which=='file_arg':args[-1]='cat > /tmp/a/input.txt /seed/input'
    if which=='ordinary':args[-1]='echo cat > /tmp/output'
    if which=='network':args[5]='bridge'
    if which=='different_path':args[-1]='cat > relative.tmp'
    if which=='shell_pipe':args[-1]='emit | cat > /tmp/a/input.txt'
    if which=='host_redirect':args[-1]='cat < /seed/input > /tmp/a/input.txt'
    delay=tmp_path/'sleep'
    delay.write_text('#!/bin/sh\nexit 0\n')
    delay.chmod(0o700)
    env={'PATH':str(tmp_path)+':'+os.defpath,
         'LOOM_P19_ROLE':which if which in ('reviewer','solver') else 'author'}
    payload=b'abc\x00def\n'
    if which in ('stdin','pipe'):env['READ_INPUT']='yes'
    left,right=socket.socketpair()
    with left,right:
        if which=='stdin':
            left.sendall(payload)
            left.shutdown(socket.SHUT_WR)
        io={'input':payload} if which=='pipe' else {'stdin':right}
        result=sp.run([import_shell,*args],capture_output=True,env=env,timeout=5,**io)
    if which in ('normal','reverse','reviewer','solo'):
        assert result.returncode==64 and b'No input arrived for cat' in result.stderr
        assert not result.stdout
    else:
        assert result.returncode==39 and not result.stderr
        assert result.stdout==b'reached\n'+(payload if env.get('READ_INPUT') else b'')
