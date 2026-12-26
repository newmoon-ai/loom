"""Select the verified Linux amd64 base independently from the upstream material."""
from pathlib import Path
import json
import tomllib
from . import runtime_overlay

ROOT=Path(__file__).resolve().parents[1]
GO=json.loads((ROOT/'p19-go-base.json').read_text())
GO_TAG=GO['repository']+':1.25.14-trixie'
EXTRA=ROOT/'p19-extra-bases.json'
SOURCES={'go':GO}
if EXTRA.is_file():SOURCES.update(json.loads(EXTRA.read_text()))
if 'python' in SOURCES:
    SOURCES.update({key:SOURCES['python'] for key in runtime_overlay.PINS})


def selected(pkg):
    cfg=tomllib.loads((pkg/'task.toml').read_text())
    key=cfg['loom'].get('toolchain','go')
    if key not in SOURCES:
        raise ValueError('unknown toolchain, choose from '+', '.join(sorted(SOURCES)))
    return key


def settings(key):
    source=SOURCES[key]
    repository=source['repository']
    digest=source['config']['digest']
    tag=GO_TAG if key=='go' else 'p19-public/'+repository.split('/')[-1]+':sha-'+digest[7:23]
    selected=dict(toolchain=key,pin=repository+'@'+source['index_or_manifest'],config=digest,
                alias=tag,arg='GO_BASE' if key=='go' else 'TOOLCHAIN_BASE')
    if key in runtime_overlay.PINS:
        selected['runtime']=runtime_overlay.stage(key)
    return selected


def stages(base):
    return [base,base['runtime']] if 'runtime' in base else [base]


def build_args(base):
    return {stage['arg']:stage['alias'] for stage in stages(base)}


def cli_args(base):
    return [part for k,v in build_args(base).items() for part in ('--build-arg',k+'='+v)]


def runtime_proof(base,public=False):
    if 'runtime' not in base:
        return None
    runtime=base['runtime']
    return dict(index=runtime['pin'],config=None if public else runtime['config'])


def header(key):
    if key=='go':
        return 'Go 1.25.14, Python 3, Git, GCC and Make',(
            'ENV HOME=/home/agent GOPATH=/home/agent/go GOTOOLCHAIN=local \\\n'
            '    GOWORK=off GOPROXY=off GOSUMDB=off GOTELEMETRY=off PYTHONDONTWRITEBYTECODE=1'
        ),'test "$(go env GOVERSION)" = go1.25.14'
    env='ENV HOME=/home/agent PYTHONDONTWRITEBYTECODE=1'
    if key in runtime_overlay.PINS:
        title,_,extra,check=runtime_overlay.layer(key)
        return title,env+(' '+extra if extra else ''),check
    if key=='rust':
        env+=' CARGO_HOME=/home/agent/.cargo CARGO_NET_OFFLINE=true RUSTUP_HOME=/usr/local/rustup'
        return 'Rust 1.100.1, Cargo, Python 3 and Git',env,'rustc --version | grep -F "rustc 1.100.1 "'
    if key=='ruby':
        return 'Ruby 3.3.14, Python 3 and Git',env,'ruby -e "exit(RUBY_VERSION == \x273.3.14\x27)"'
    if key=='python':
        return 'Python 3.13.18, development headers and Git',env,'python3 -c "import sys; assert sys.version_info[:3] == (3,13,18)"'
    raise ValueError('unsupported toolchain')
