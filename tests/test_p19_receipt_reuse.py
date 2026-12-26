import errno
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_receipt_reuse as receipts


def digest(b):
    return hashlib.sha256(b).hexdigest()


def folder(tmp, key):
    d = tmp / key
    d.mkdir(mode=0o700)
    return d


def proof(d, name):
    return d / (digest(name.encode()) + '.json')


def seed(d, labels=('a/单元', 'b/task.tar', 'c', 'README.md')):
    tree = {}
    for key in labels:
        data = key.encode()
        entry = dict(size=len(data), sha256=digest(data), path=key, commit='a'*40)
        path = proof(d, key)
        path.write_text(json.dumps(entry, ensure_ascii=False))
        path.chmod(0o600)
        tree[key] = dict(Sha256=entry['sha256'], Size=entry['size'])
    return tree, digest(''.join(sorted(digest(f.read_bytes()) for f in d.iterdir())).encode())


def test_independent_sealed_copy_then_reuse(tmp_path):
    a, b, c = [folder(tmp_path, name) for name in 'abc']
    tree, pin = seed(a)
    for old, new in [(a,b),(b,c)]:
        for _ in range(2):
            assert receipts.carry_forward(old,new,tree,tree,{},[],pin) == 4
        for key in tree:
            x,y = proof(old,key),proof(new,key)
            assert x.read_bytes() == y.read_bytes()
            assert stat.S_IMODE(y.stat().st_mode) == 0o400
            assert x.samefile(y) == (old == b)
    for key in tree:
        assert stat.S_IMODE(proof(a,key).stat().st_mode) == 0o600
    for f in b.iterdir():
        f.unlink()
    assert all(proof(c,k).is_file() for k in tree)


def test_deltas_are_downloaded_separately(tmp_path):
    a,b = folder(tmp_path,'a'),folder(tmp_path,'b')
    tree,pin = seed(a)
    new = dict(tree)
    del new['c']
    new['b/task.tar'] = new['new'] = dict(Sha256=digest(b'new'),Size=3)
    assert receipts.carry_forward(a,b,tree,new,['new','b/task.tar'],['README.md'],pin) == 1
    assert list(b.iterdir()) == [proof(b,'a/单元')]


@pytest.mark.parametrize('bad', ['pin','prior','new','name','digest','size','unsafe','same','symlink'])
def test_fails_closed_before_carry(tmp_path, bad):
    a,b = folder(tmp_path,'a'),folder(tmp_path,'b')
    tree,pin = seed(a)
    new = dict(tree)
    target = b
    if bad == 'pin':
        pin = '0'*64
    elif bad == 'prior':
        proof(a,'README.md').write_text('{}')
    elif bad == 'new':
        new['other'] = dict(tree['c'])
    elif bad == 'name':
        p = proof(a,'c')
        rec = json.loads(p.read_bytes())
        rec['path'] = 'a/单元'
        p.write_text(json.dumps(rec))
        pin = digest(''.join(sorted(digest(f.read_bytes()) for f in a.iterdir())).encode())
    elif bad == 'digest':
        new['c'] = dict(tree['c'], Sha256='f'*64)
    elif bad == 'size':
        new['c'] = dict(tree['c'], Size=5)
    elif bad == 'unsafe':
        a.chmod(0o755)
    elif bad == 'same':
        target = a
    elif bad == 'symlink':
        p = proof(a,'c')
        p.unlink()
        p.symlink_to(proof(a,'a/单元'))
    with pytest.raises((ValueError, KeyError, OSError)):
        receipts.carry_forward(a,target,tree,new,['README.md'],[],pin)
    assert not list(b.iterdir())


def test_resume_cannot_mutate_an_existing_receipt(tmp_path):
    a,b = folder(tmp_path,'a'),folder(tmp_path,'b')
    tree,pin = seed(a,('c',))
    f = proof(b,'c')
    f.write_bytes(b'wrong')
    f.chmod(0o600)
    with pytest.raises(ValueError,match='already present'):
        receipts.carry_forward(a,b,tree,tree,{},[],pin)
    assert f.read_bytes() == b'wrong'


def test_cross_volume_copy_and_failed_publication(tmp_path,monkeypatch):
    a,b,c = [folder(tmp_path,k) for k in 'abc']
    tree,pin = seed(a,('c',))
    proof(a,'c').chmod(0o400)
    original = os.link

    def link(source, target, **kw):
        if source.parent == a:
            raise OSError(errno.EXDEV, 'different filesystem')
        if target.parent == c:
            raise OSError(errno.ENOSPC, 'full')
        return original(source,target,**kw)

    monkeypatch.setattr(os,'link',link)
    receipts.carry_forward(a,b,tree,tree,{},[],pin)
    assert proof(a,'c').read_bytes() == proof(b,'c').read_bytes()
    assert not proof(a,'c').samefile(proof(b,'c'))
    with pytest.raises(OSError):
        receipts.carry_forward(a,c,tree,tree,{},[],pin)
    assert not list(c.iterdir())
