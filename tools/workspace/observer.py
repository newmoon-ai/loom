"""An offline, execute-only observation binary for program reconstruction."""
import re
import struct
import tomllib

from pathlib import Path
from .package import need,sha

CATEGORY='04-program-rebuild'
ARTIFACTS=[dict(source='/workspace',exclude=['.git','./executable'])]
CLEAN='test -z "$(git status --porcelain --ignored)"'
OBSERVING='''test "$(git status --porcelain --ignored)" = "?? executable"
test -f executable; test ! -L executable
test "$(stat -c %u:%g:%a:%h executable)" = "0:0:111:1"
test -x executable; test ! -r executable; test ! -w executable'''
REMOVE='''# Discard the observation program before running any submitted build.
rm -rf --one-file-system -- /workspace/executable
test ! -e /workspace/executable && test ! -L /workspace/executable
'''


def enabled(pkg):
    cfg=pkg/'task.toml'
    if not cfg.is_file() or cfg.resolve()!=cfg:return False
    return tomllib.loads(cfg.read_text()).get('loom',{}).get('category')==CATEGORY


def location(root,name):
    if name=='environment/workspace/executable':
        return enabled(root)
    if name=='executable' and root.name=='workspace' and root.parent.name=='environment':
        return enabled(root.parent.parent)
    return False


def native(data):
    """Check amd64 ELF geometry, a runnable entry and stripped section metadata."""
    need(64<=len(data)<=64*1024**2 and data[:7]==b'\x7fELF\x02\x01\x01','expected an x86-64 ELF observation program')
    typ,machine,version,entry,ph,sh,_,ehsize,pes,pn,ses,sn,idx=struct.unpack_from('<HHIQQQIHHHHHH',data,16)
    need(typ in (2,3) and machine==62 and version==1 and entry and ehsize==64 and pes==56 and
         0<pn<1024 and ph>=64 and ph+pn*pes<=len(data) and ses==64 and 0<idx<sn and
         sh>=64 and sh+sn*ses<=len(data),'invalid ELF observation program')
    runnable=False
    for i in range(pn):
        kind,flags,offset,start,_,size,mem,_=struct.unpack_from('<IIQQQQQQ',data,ph+pes*i)
        if kind==1:
            need(size<=mem and offset+size<=len(data),'truncated ELF load segment')
            if flags&1 and start<=entry<start+size:runnable=True
    need(runnable,'unmapped entry point')
    def section(i):
        return struct.unpack_from('<IIQQQQIIQQ',data,sh+ses*i)
    strings=section(idx)
    names=data[strings[4]:strings[4]+strings[5]]
    need(strings[1]==3 and names and len(names)==strings[5] and names[-1:]==b'\0','missing ELF section names')
    for i in range(sn):
        pos,kind,_,_,offset,size,*_=section(i)
        need(pos<len(names) and (kind==8 or offset+size<=len(data)),'truncated ELF section')
        label=names[pos:names.index(b'\0',pos)]
        need(kind!=2 and not label.startswith((b'.debug',b'.zdebug',b'.gnu_debug',b'.symtab',b'.gdb_index')),
             'strip private debugging information and the symbol table')
    need(not re.search(rb'/(?:nvme|Users)/[A-Za-z0-9._-]+/',data),'remove absolute build paths with trimpath')


def validate(pkg,inv,cfg):
    if cfg['loom']['category']!=CATEGORY:return
    top='environment/workspace/'
    path=top+'executable'
    need(cfg['task']['name'].split('/')[-1].startswith('p19-04-') and cfg['artifacts']==ARTIFACTS,
         'exclude the root observation program when collecting a reconstruction')
    need(path in inv and inv[path][1]==0o755,'add the native observation program as workspace/executable (0755)')
    native((pkg/path).read_bytes())
    doc=0
    for key,(digest,mode) in inv.items():
        if not key.startswith(top) or key==path or digest=='d':continue
        rel=Path(key[len(top):])
        need(mode==0o644 and (rel.suffix.lower() in ('.md','.txt','.rst') or
             rel.name.upper() in ('README','LICENSE','COPYING','NOTICE')),'only public documentation belongs beside the observation program')
        text=(pkg/key).read_text(encoding='utf-8')
        need('\x00' not in text,'invalid documentation')
        doc+=int(bool(text.strip()))
    need(doc,'missing public usage documentation')
    from . import fixture_tree, fixture_seal
    expected=fixture_seal.guarded(fixture_tree.fingerprint(pkg/'tests'),observation=True)
    need((pkg/'tests/test.sh').read_bytes()==expected,'use the sealed 04 verifier launcher with observation cleanup')


def recipe(text,git):
    """Only documentation goes into Git. No readable copy of the binary in any solver layer."""
    key=git.get('observation_sha256')
    if not key:return text
    need(re.fullmatch('[a-f0-9]{64}',key),'missing binary identity')
    copy='COPY workspace/ /workspace/'
    need(text.count(copy)==1 and text.count('USER root\n')==1,'unexpected base Dockerfile')
    docs=('RUN --network=none --mount=type=bind,source=workspace,target=/starter '
          "set -eu; tar -C /starter --exclude='./executable' -cf /tmp/starter-docs.tar .; "
          'tar -C /workspace -xf /tmp/starter-docs.tar; rm /tmp/starter-docs.tar')
    install=('USER root\nCOPY --chown=0:0 --chmod=0111 workspace/executable /workspace/executable\n'
             "RUN --network=none set -eu; echo '"+key+"  /workspace/executable' | sha256sum --strict -c -; "
             'test "$(stat -c %u:%g:%a:%h executable)" = 0:0:111:1\n')
    return text.replace(copy,docs).replace('USER root\n',install)


def check_submission(work,reference_hash):
    """A submission may contain source and build scripts, never the trusted program."""
    need(not (work/'executable').exists() and not (work/'executable').is_symlink(),'unexpected submitted root executable')
    for item in work.rglob('*'):
        if item.is_file():
            need(sha(item)!=reference_hash,'observation program found in submission')
