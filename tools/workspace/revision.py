"""Read-only change summaries for optional self-tests, never a permit or a score."""
from collections import Counter
import hashlib
import math
import os
import re
import tomllib

from . import package
from .package import need,sha,read,digest


def inspect(line,version):
    """Use the verified copy from the original build. Never depend on a mutable draft."""
    need(re.fullmatch(r'v[1-9]\d*',version or ''),'expected a frozen source version')
    dest=line/'p19-source'/version
    need(dest.resolve()==dest,'linked evidence')
    build=dest/'build'
    root=build/'unpacked/pkg'
    seal=read(dest/'sealed.json')
    receipt=read(build/'build.json')
    archive=dest/'payload/task.tar'
    need(seal==dict(task=line.name,archive=sha(archive),receipt=sha(build/'build.json'))
         and receipt['task_name']=='terminal-bench/'+line.name
         and receipt['archive_sha256']==seal['archive'],'unbound release')
    inv=package.inventory(root)
    config=(root/'task.toml').read_bytes()
    need(receipt['inventory_sha256']==digest(inv) and
         inv['task.toml'][0]==hashlib.sha256(config).hexdigest(),'changed build inputs')
    return seal['archive'],inv,tomllib.loads(config.decode())


def document_delta(line,version,against,old,new):
    """Compare only the documents explicitly referenced by either frozen instruction."""
    from .review_hints import named_documents
    def references(tag,inventory):
        if 'instruction.md' not in inventory:return set()
        path=line/'p19-source'/tag/'build/unpacked/pkg/instruction.md'
        text=path.read_bytes()
        need(hashlib.sha256(text).hexdigest()==inventory['instruction.md'][0],'changed instruction')
        return set(named_documents(text.decode()))
    left=references(against,old)
    right=references(version,new)
    prefix='environment/workspace/'
    documents=[]
    for rel in sorted(left|right):
        before=old.get(prefix+rel)
        after=new.get(prefix+rel)
        if not (before or after):continue
        if not after:status='removed'
        elif not before:status='added'
        elif before[0]==after[0]:status='same'
        else:status='changed'
        documents.append(dict(path=rel,prior_reference=rel in left,current_reference=rel in right,
                              content=status))
    return documents


def compare(line,version,against):
    need(version!=against,'compare two different versions')
    before,old,left=inspect(line,against)
    after,new,right=inspect(line,version)
    changed=sorted(k for k in old.keys()|new.keys() if old.get(k)!=new.get(k))
    sections=Counter(s.split('/',1)[0] for s in changed)
    clocks=[]
    for config in (left,right):
        timeout=config['agent'].pop('timeout_sec',None)
        clocks.append(timeout if type(timeout) in (float,int) and math.isfinite(timeout) and timeout>0 else None)
    only_clock=(changed==['task.toml'] and old['task.toml'][1]==new['task.toml'][1] and
                None not in clocks and clocks[0]!=clocks[1] and digest(left)==digest(right))
    return dict(against=against,version=version,prior_archive=before,archive=after,
                referenced_documents=document_delta(line,version,against,old,new),
                differences=len(changed),sections=dict(sections),examples=changed[:12],
                agent_timeout_only=only_clock,agent_seconds=clocks,signable=False,reuse_trial=False)


def hint(line,version,binding):
    """A missing prior version or unusable history cannot block a fresh trial."""
    try:
        if not re.fullmatch(r'v[1-9]\d*',version) or version=='v1':return ''
        prior='v'+str(int(version[1:])-1)
        if not os.path.lexists(line/'p19-source'/prior/'sealed.json'):return ''
        result=compare(line,version,prior)
        need(result['archive']==binding['archive_sha256'],'other archive')
    except (OSError,ValueError,TypeError,KeyError,IndexError,OverflowError,UnicodeError):
        return '相邻版本无法确认差异，请核对本轮受影响行为。'
    header=f'{prior} 到 {version} 的冻结文件（含执行位）'
    if result['agent_timeout_only']:
        lo,hi=result['agent_seconds']
        body=(f'仅改变 agent.timeout_sec（{lo} 到 {hi} 秒）。'
              '复核时限影响。若旧自测用的变体、脚本和运行条件相同，请引用已有有效记录，勿整批重复。')
    elif not result['differences']:
        body='内容相同。核实修订目标，禁止为同一归档重跑模型。'
    else:
        body='变化 '+str(result['differences'])+' 处，涉及 '+', '.join(result['sections'])+'。'
        body+='按实际影响选自测，改动公共判据时覆盖全部受影响行为。'
    if 'instruction.md' in result['sections']:
        docs=[d['path'] for d in result['referenced_documents'] if d['current_reference'] and d['content']=='same']
        if docs:
            body+='题面有改动，仍引用的这些文档内容未变，包括 '+', '.join(docs[:6])+'。'
            body+='请核对公开操作、产生的文件与最终计分范围是否一致，无关文档无需修改。'
    return header+body+' 仅供自测排期。正式初审、对照、一次作答、复判与双签须全部绑定本版。'
