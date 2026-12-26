"""Opt-in receiver restore in a new container's writable layer.

The station policy selects this before launch. The receipt is self-contained;
later readers never depend on the presence of that policy.
"""
import hashlib
import os
from pathlib import Path
import re

from . import layer_replay, private_scratch, receiver_output
from .package import need, read, sha

POLICY = Path(__file__).resolve().parents[1] / 'p19-station-receiver-layer.json'
VERSION = 'receiver-layer-v1'
STEP = 'restore-layer-clear'
ABSENT = r"""
set -eu
for x in /tests /solution; do test ! -e "$x" && test ! -L "$x" || exit 70; done
"""
CLEAR = ABSENT + layer_replay.CLEAR
# Recheck the filesystem immediately before the tar extraction, without
# repeating the destructive step. The existing upload checks emptiness.
BARRIER = ABSENT + r"""
test -f /.dockerenv
test -d /workspace
test ! -L /workspace
test "$(readlink -f /workspace)" = /workspace
test "$(stat -c %d /workspace)" = "$(stat -c %d /)"
awk '$5=="/" { roots++ } $5=="/workspace" || index($5,"/workspace/")==1 { submount++ }
END {exit (roots!=1 || submount)}' /proc/self/mountinfo
"""
EXEC = ['/usr/bin/env','-i','PATH=/usr/bin:/bin','LANG=C.UTF-8','/bin/sh','-ec']


def select(proof, arm, answer, task):
    if arm != 'submission' or not os.path.lexists(POLICY):
        return False
    layer_replay.private_file(POLICY, 512)
    data = read(POLICY)
    need(type(data) is dict and set(data) == {'version','readback','lanes'}
         and data['version'] == VERSION and type(data['lanes']) is list
         and all(type(v) is str and re.fullmatch('0[1-9]|10', v) for v in data['lanes'])
         and len(set(data['lanes'])) == len(data['lanes']) > 0
         and data['readback'] == sha(receiver_output.POLICY),
         'invalid layer receiver policy')
    if not receiver_output.enabled(proof, arm):
        return False
    name = proof.parent.name
    need(task == 'terminal-bench/' + name and re.fullmatch(r'p19-(0[1-9]|10)-[a-z0-9][a-z0-9._-]*', name)
         and answer and answer['dir'] == proof.parent/'answer/files/0'
         and re.fullmatch(r'[a-f0-9]{64}', answer['hash']), 'unbound layer submission')
    return name[4:6] in data['lanes'] and private_scratch.within_limit(answer['dir'])


def metadata(proof, cid, iid, digest):
    request = proof/'docker.request.json'
    layer_replay.private_file(request, 512)
    item = read(request)
    need(type(item) is dict and set(item)=={'label','image'}
         and item['image']==iid and type(item['label']) is str
         and re.fullmatch(r'io\.loom\.receiver=[a-f0-9]{32}', item['label'])
         and type(cid) is str and type(iid) is str and type(digest) is str
         and re.fullmatch('[a-f0-9]{64}', cid)
         and re.fullmatch('sha256:[a-f0-9]{64}', iid)
         and re.fullmatch('[a-f0-9]{64}', digest), 'invalid fresh receiver identity')
    key = sha(request)
    bind = '\n'.join((VERSION,key,cid,iid,digest))
    return dict(version=VERSION, request=key, container=cid, image=iid,
                workspace=digest, clear=hashlib.sha256(bind.encode()).hexdigest())


def clear(invoke, proof, cid, iid, digest, timeout):
    # Only the new container receives this command. A failed or partial
    # response must not trigger a retry or a second transfer.
    info = metadata(proof, cid, iid, digest)
    reply = invoke(['exec','--user','0:0','--workdir','/',cid,*EXEC,
                    CLEAR + 'printf "%s\\n" "$1"', 'clear',info['clear']],
                   log=proof/'docker.log', timeout=timeout, capture=True, transfer=STEP)
    need(reply == info['clear'].encode() + b'\n', 'missing empty layer confirmation')
    return info


def validate(proof, result):
    need(proof is not None and proof.name=='submission' and proof.resolve()==proof
         and result.get('workspace_layer')==metadata(proof,result.get('container',''),
             result.get('image',''),result.get('workspace_import',''))
         and not any(k in result for k in ('private_storage','private_logs','private_transfer',
                                           'storage_fixture','signable')),
         'invalid submission layer evidence')
