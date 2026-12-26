"""Read the three ordinary files from a private example's verifier.

Only the station opts in. This transport cannot sign a result. The host chooses
the output names. A nonstandard layout keeps the existing Docker copy path.
"""
from pathlib import Path
import hashlib
import json
import os
import re
import selectors
import stat
import struct
import subprocess as sp
import time

from . import package
from .package import need


POLICY = Path(__file__).resolve().parents[1] / 'p19-station-example-logs.json'
VERSION = 'example-logs-v1'
NAMES = ('ctrf.json', 'reward.txt', 'verifier.log')
LIMIT = 1 << 20
HEADER = struct.Struct('>4sIII')
FOOTER = hashlib.sha256().digest_size
MAX_WIRE = HEADER.size + LIMIT + FOOTER


def enabled():
    if not os.path.lexists(POLICY):
        return False
    s = POLICY.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_uid == os.geteuid()
         and stat.S_IMODE(s.st_mode) == 0o600 and 0 < s.st_size <= 256
         and POLICY.resolve() == POLICY, 'invalid private log policy')
    need(package.read(POLICY) == {'version': VERSION}, 'unknown private log policy')
    return True


# The only variable input is data in the isolated container's own log tree.
# Read by descriptor, never through an answer-controlled path or interpreter.
SEND = r"""
import hashlib, os, stat, struct, sys
names = ('ctrf.json', 'reward.txt', 'verifier.log')
flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
def check(ok):
    if not ok:
        raise ValueError('invalid verifier log entry')
def other():
    sys.stdout.buffer.write(b'other\n')
    sys.exit(0)
def identity(s):
    return s.st_dev,s.st_ino,s.st_mode,s.st_nlink,s.st_size,s.st_mtime_ns,s.st_ctime_ns
def read(fd, name, before):
    f = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
    with os.fdopen(f, 'rb') as stream:
        check(identity(os.fstat(f)) == identity(before))
        data = stream.read(before.st_size + 1)
        check(len(data) == before.st_size and identity(os.fstat(f)) == identity(before))
    return data

parent = os.open('/logs', flags)
directory = os.open('verifier', flags, dir_fd=parent)
def info(name):
    return os.stat(name, dir_fd=directory, follow_symlinks=False)
if sorted(os.listdir(directory)) != list(names):
    other()
before = [info(name) for name in names]
check(all(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 for s in before))
if sum(s.st_size for s in before) > 1048576:
    other()
parts = [read(directory, n, s) for n,s in zip(names,before)]
check(sorted(os.listdir(directory)) == list(names))
check(all(identity(info(n)) == identity(s) for n,s in zip(names,before)))
body = struct.pack('>4sIII', b'LGP1', *map(len,parts)) + b''.join(parts)
sys.stdout.buffer.write(body + hashlib.sha256(body).digest())
"""


def _stream(cmd, timeout):
    deadline = time.monotonic() + timeout

    def remaining():
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise sp.TimeoutExpired(['docker', 'exec'], timeout)
        return seconds

    with sp.Popen(cmd, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.DEVNULL, bufsize=0) as child:
        try:
            wire = bytearray()
            with selectors.DefaultSelector() as selector:
                selector.register(child.stdout, selectors.EVENT_READ)
                while True:
                    if not selector.select(remaining()):
                        raise sp.TimeoutExpired(['docker', 'exec'], timeout)
                    data = os.read(child.stdout.fileno(), 65536)
                    if not data:
                        break
                    need(len(wire) + len(data) <= MAX_WIRE, 'oversize private logs')
                    wire.extend(data)
            need(child.wait(timeout=remaining()) == 0, 'private log command failed')
            return bytes(wire)
        finally:
            if child.poll() is None:
                child.kill()


def _decode(wire):
    if wire == b'other\n':
        return None
    need(HEADER.size + FOOTER <= len(wire) <= MAX_WIRE, 'bad private log length')
    magic, *sizes = HEADER.unpack_from(wire)
    need(magic == b'LGP1' and HEADER.size + sum(sizes) + FOOTER == len(wire)
         and hashlib.sha256(wire[:-FOOTER]).digest() == wire[-FOOTER:], 'bad private log frame')
    offset = HEADER.size
    out = {}
    for name, size in zip(NAMES, sizes):
        out[name] = wire[offset:offset+size]
        offset += size
    return out


def collect(cid, proof, timeout):
    """False means only an explicit alternate layout. Never retry a failed command."""
    need(re.fullmatch('[a-f0-9]{64}', cid) and proof.name == 'check'
         and proof.resolve(strict=True) == proof and proof.is_dir(), 'bad private log target')
    doc = package.read(proof.parent / 'diagnostic.json')
    need(doc.get('kind') == 'private-example' and doc.get('signable') is False,
         'only private examples may stream logs')
    dest = proof / 'verifier'
    need(not os.path.lexists(dest), 'private log output already exists')
    cmd = ['docker', 'exec', '--user', '0:0', '--workdir', '/', cid, '/usr/bin/env', '-i',
           'PATH=/usr/bin:/bin', 'LANG=C.UTF-8', '/usr/bin/python3', '-I', '-S', '-B', '-c', SEND]
    started = time.monotonic()
    rc = None
    try:
        logs = _decode(_stream(cmd, timeout))
        if logs is None:
            rc = 0
            return False
        # The host publishes the folder only after the complete frame has been checked.
        pending = proof / '.verifier-pending'
        pending.mkdir(mode=0o700)
        for name, data in logs.items():
            with (pending / name).open('xb') as f:
                f.write(data)
        need(not os.path.lexists(dest), 'private log destination changed')
        pending.rename(dest)
        rc = 0
        return True
    finally:
        with (proof / 'docker.steps.jsonl').open('a') as f:
            f.write(json.dumps(dict(step='private-read-logs', exit_code=rc,
                                    elapsed=round(time.monotonic()-started, 3))) + '\n')
