"""Generate a small, editable task. Never rewrite author-provided content."""
from pathlib import Path
import tempfile
import sys
import stat

from . import package,lanes

# Only exact, mechanically generated templates predating robust invalid-run and process accounting.
LEGACY_JUDGE={'5323198546e49afde7df8670347219145618cf3878063400e8592ee0ed1db228',
              'da514efe1ff09e9bb786c8c031bc06896c44a481699adbec77689623aa8ed653',
              'dcbff5e065e5fcefe1a9fafe0491c75ef8cde03551dea439a9d667694684122b'}


def scoring(text,kind):
    """Render a fresh judge only, leaving the original binary template byte-identical."""
    if kind=='binary':return text
    clause=r"'1\n' if passed==len(cases) else '0\n'"
    package.need(kind=='ratio' and text.count(clause)==1,'unexpected stock reward template')
    return text.replace(clause,"str(passed/len(cases))+'\\n'").replace('Isolated binary judge','Isolated ratio judge')


def sync_judge(pkg,dest):
    """Migrate unchanged stock scaffolds on the first prepare. Custom verifiers are never overwritten."""
    package.need(not dest.exists(),'a frozen or attempted version is immutable')
    judge=pkg/'tests/judge.py'
    if not judge.is_file():return False
    old=package.sha(judge)
    if old not in LEGACY_JUDGE:return False
    template=Path(__file__).parent/'template/tests/judge.py'
    import tomllib
    kind='binary'
    if (pkg/'task.toml').is_file():
        cfg=tomllib.loads((pkg/'task.toml').read_text())
        kind=lanes.by_name(cfg.get('task',{}).get('name'))
    data=scoring(template.read_text(),kind).encode()
    package.need(b'invalid_runs' in data and b'live_agent_processes' in data,'missing invalid-run guard')
    backup=pkg.parent/('prior-judge-'+old+'.py')
    package.need(backup.resolve()==backup,'unexpected backup path')
    if not backup.exists():
        with backup.open('xb') as f:f.write(judge.read_bytes())
    package.need(package.sha(backup)==old,'unexpected prior judge')
    with tempfile.NamedTemporaryFile(dir=pkg.parent,delete=False) as out:
        out.write(data)
    updated=Path(out.name)
    try:
        updated.chmod(stat.S_IMODE(judge.stat().st_mode) & 0o777)
        package.need(not dest.exists() and package.sha(judge)==old,'judge changed during migration')
        updated.replace(judge)
    finally:
        updated.unlink(missing_ok=True)
    print('P19 updated the original judge.py template before sealing to preserve invalid measurements. '
          'Please verify the final archive. Custom checks.py was left intact.',file=sys.stderr)
    return True

def init(pkg, line, info, version):
    from . import provenance
    origin=provenance.defaults(line,info)
    root = Path(__file__).parent/'template'
    for child in (pkg,pkg/'environment',pkg/'environment/workspace',pkg/'tests',pkg/'solution'):
        package.need(child.resolve()==child,'unexpected linked directory')
        if not child.exists():
            child.mkdir(parents=True)
            child.chmod(0o755)
    contents = {p.relative_to(root):p.read_text() for p in root.rglob('*') if p.is_file() and '__pycache__' not in p.parts and not p.name.endswith('.pyc')}
    from . import observer
    kind=lanes.judge(info['pipeline'])
    judge=Path('tests/judge.py')
    contents[judge]=scoring(contents[judge],kind)
    contents[Path('task.toml')] = f'''artifacts = [{{source="/workspace",exclude=[".git"]}}]

[task]
name = "terminal-bench/{line.name}"
version = "{version[1:]}.0.0"
description = "P19_REPLACE_ME"
authors = [{{ name = "Loom Maintainers", email = "noreply@example.invalid" }}]

[metadata]
author_name = "Loom Maintainers"
author_email = "noreply@example.invalid"
author_github = "newmoon-ai"
category = "Software"
subcategory = "Systems"
tags = ["{info['pipeline'][3:]}"]

[verifier]
user = "root"
timeout_sec = 3000.0
environment_mode = "shared"

[agent]
user = "2000:2000"
timeout_sec = {lanes.draft_agent_timeout(info['pipeline'])}.0

[environment]
build_timeout_sec = 1800.0
cpus = 2
memory_mb = 4096
storage_mb = 8192
gpus = 0

[loom]
category = "{info['pipeline']}"
judge = "{kind}"
repo = "{info['repo'].replace('__','/',1)}"
upstream_dockerfile_sha256 = "{info['dockerfile_sha256']}"
{origin}'''
    if info['pipeline']==observer.CATEGORY:
        contents[Path('task.toml')]=contents[Path('task.toml')].replace('exclude=[".git"]','exclude=[".git","./executable"]')
    for dest,text in contents.items():
        p=pkg/dest
        if p.resolve()!=p:
            raise ValueError('unexpected linked path')
        if not p.exists():
            p.parent.mkdir(parents=True,exist_ok=True)
            with p.open('x') as out:
                out.write(text)
            p.chmod(0o755 if dest.suffix=='.sh' else 0o644)
    print(pkg)
    print('Verify [loom] against the upstream source and actual workspace. Preserve the upstream language by default. Check bases and distinguish the toolchain from the language. No symlinks or special files in the submission.')
    print('Replace P19_REPLACE_ME in task.toml, instruction.md, LICENSE.md, solution/solve.sh and tests/checks.py. Read tests/checks.py for run/check. Dockerfile is generated during prepare.')
