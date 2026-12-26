"""Fingerprint the regular files consumed by the private test runner."""
from pathlib import Path
import hashlib
import os
import stat
import sys


def fingerprint(root):
    root=Path(root)
    if root.resolve(strict=True)!=root or not root.is_dir():
        raise ValueError('ordinary tests directory required')
    h=hashlib.sha256()
    def visit(path):
        for item in sorted(path.iterdir(),key=lambda entry:os.fsencode(entry.name)):
            meta=item.lstat()
            if stat.S_ISDIR(meta.st_mode):
                visit(item)
                continue
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink!=1:
                raise ValueError('non-regular or linked test file')
            name=item.relative_to(root).as_posix()
            if name=='test.sh':
                continue
            data=hashlib.sha256()
            with item.open('rb') as src:
                for chunk in iter(lambda:src.read(1024*1024),b''):
                    data.update(chunk)
            h.update(os.fsencode(name)+b'\0')
            h.update(b'x' if meta.st_mode & 0o111 else b'-')
            h.update(data.digest())
    visit(root)
    return h.hexdigest()


if __name__=='__main__':
    if fingerprint(Path.cwd())!=sys.argv[1]:
        raise SystemExit('private test files differ from the sealed inventory')
