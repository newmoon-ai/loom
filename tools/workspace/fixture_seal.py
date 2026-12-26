"""Bind private inputs to an unchanged stock launcher, before sealing only."""
from pathlib import Path
import os
import re
import stat
import sys
import tempfile

from . import fixture_tree,package

BEFORE_GUARD='e7f011ebcc300857e1289dbe0c3559d02cd75cd80f6ae80f46d879b6350e1130'
HOOK='# Verify sealed test inputs here.\n'


def stock():
    return (Path(__file__).parent/'template/tests/test.sh').read_text()


def guarded(digest,*,observation=False):
    template=stock()
    if observation:
        from . import observer
        template=template.replace(HOOK,observer.REMOVE+HOOK)
    code=Path(fixture_tree.__file__).read_text()
    package.need(template.count(HOOK)==1 and '\nTEST_INPUTS\n' not in code,'unexpected test launcher template')
    block=("/usr/bin/python3 -IB - "+digest+" > /logs/verifier/verifier.log 2>&1 <<'TEST_INPUTS'\n"
           +code.rstrip()+"\nTEST_INPUTS\n")
    return template.replace(HOOK,block).encode()


def seal_inputs(pkg,dest):
    """Leave custom scripts and previous archives untouched, including copied source versions."""
    path=pkg/'tests/test.sh'
    package.need(not dest.exists() and path.resolve()==path,'unexpected launcher path or sealed version')
    from . import observer
    observation=observer.enabled(pkg)
    old=package.sha(path)
    original=path.read_bytes()
    if old!=BEFORE_GUARD and original!=stock().encode():
        prior=re.search(rb'^/usr/bin/python3 -IB - ([0-9a-f]{64}) ',original,re.M)
        if not prior or original!=guarded(prior[1].decode(),observation=observation):
            return False
    expected=fixture_tree.fingerprint(path.parent)
    data=guarded(expected,observation=observation)
    if original==data:
        return False
    backup=pkg.parent/('prior-launcher-'+old+'.sh')
    package.need(backup.resolve()==backup,'unexpected backup path')
    if not backup.exists():
        with backup.open('xb') as f:f.write(original)
    package.need(package.sha(backup)==old,'unexpected prior launcher')
    with tempfile.NamedTemporaryFile(dir=pkg.parent,delete=False) as out:
        out.write(data)
    updated=Path(out.name)
    try:
        updated.chmod(stat.S_IMODE(path.stat().st_mode) & 0o777)
        package.need(not dest.exists() and package.sha(path)==old and
                     fixture_tree.fingerprint(path.parent)==expected,'changed test input during binding')
        os.replace(updated,path)
    finally:
        updated.unlink(missing_ok=True)
    print('Bound the stock test.sh to the current private test files before sealing. '
          'Check the extracted final archive. Custom tests are unchanged.',file=sys.stderr)
    return True
