"""Workspace integrity must survive a large Dockerfile without oversized shell arguments."""
import hashlib
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import package


def test_byte_budget():
    item='表'*30000
    assert list(package._run_groups([]))==[]
    assert list(package._run_groups([item,'ok',item]))==[item+'ok',item]
    assert list(package._run_groups(['x'*(127*1024),'!']))==['x'*(127*1024),'!']
    with pytest.raises(ValueError):
        list(package._run_groups(['x'*(127*1024+1)]))


def test_large_recipe(tmp_path,monkeypatch):
    # No Docker here. Use the actual POSIX shell and run the generated
    # checksum and permissions instructions against the fixture directory.
    root=tmp_path/'workspace'
    root.mkdir()
    for i in range(1200):
        p=root/("café 'a' " + '表'*35+f' {i:04d}')
        p.write_bytes(str(i).encode())
        p.chmod(0o755 if i%5 else 0o644)
    modes={p.name:p.stat().st_mode&0o777 for p in root.iterdir()}
    recipe=package.recipe(root,'0'*64)
    assert 'COPY workspace/ /workspace/' in recipe
    assert recipe.count("<<'CHECK_WORKSPACE'")>=2
    assert recipe.count('chmod 0755 -- ')==960
    after=recipe.split('COPY workspace/ /workspace/\n',1)[1].split('USER 2000:2000\n',1)[0]
    commands=after.split('RUN --network=none ')[1:]
    assert len(commands)>=4
    monkeypatch.chdir(tmp_path)
    for p in root.iterdir():
        p.chmod(0o644)
    def run(script):
        cmd=script.replace('/workspace','./workspace').replace('chown -R 2000:2000 ./workspace',':')
        assert len(script.encode())<131072
        return subprocess.run(['/bin/sh','-c',cmd],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    assert all(run(script).returncode==0 for script in commands)
    assert all(p.stat().st_mode&0o777==modes[p.name] for p in root.iterdir())
    sums=[s for s in commands if 'sha256sum ' in s]
    names=[line.split('  /workspace/',1)[1] for cmd in sums
           for line in cmd.split("<<'CHECK_WORKSPACE'\n")[1].split('\nCHECK_WORKSPACE')[0].splitlines()]
    assert names==sorted(modes)
    bad=root/names[-1]
    bad.write_text('different')
    assert run(sums[-1]).returncode!=0


def test_small_recipe(tmp_path):
    p=tmp_path/'tool'
    p.write_bytes(b'abc')
    p.chmod(0o755)
    text=package.recipe(tmp_path,'0'*64)
    block="sha256sum --strict -c <<'CHECK_WORKSPACE'\n"+hashlib.sha256(b'abc').hexdigest()+'  /workspace/tool\nCHECK_WORKSPACE\n'
    assert text.count(block)==1
    assert text.count("<<'CHECK_WORKSPACE'")==1
    assert '    chmod 0755 -- /workspace/tool; \\\n    find /workspace -type d' in text
