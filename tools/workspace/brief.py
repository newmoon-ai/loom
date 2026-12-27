"""Read-only writing feedback. This module never decides admission or a score."""
from pathlib import Path
import re
import tomllib


def _read(path):
    if (path.resolve()!=path or not path.is_file() or
            path.stat().st_size>262144 or path.stat().st_nlink!=1):
        return ''
    return path.read_text(encoding='utf-8')


def assess(text, category):
    words=len(text.split())
    reasons=[]
    # Typical lengths are only prompts for an editor to take a second look.
    if words>(180 if category=='01-bugfix' else 250):
        reasons.append('检查哪些内容已有公开依据，长协议只保留一份，题面指向入口')
    headings=list(re.finditer(r'(?im)^[ \t]{0,3}#{1,6}\s+([^\n]+)',text))
    blocks=sum(bool(re.search(r'\b(?:scoring|grading|evaluation|environment|submission|limits|rubric)\b',
                              h.group(1),re.I)) for h in headings)
    intro=re.sub(r'(?m)^#{1,6}[ \t]+[^\n]*','',text).lstrip()[:300]
    if re.search(r'(?i)\b(?:this (?:exercise|task|benchmark) is (?:a|an)|'
                 r'(?:reference\s+implementation|hidden\s+checks?)\s+and\s+(?:the\s+)?judge)\b',intro):
        reasons.append('从用户要解决的事开头，把重写背景压成一句，完整来源放在专门的文件中')
    if blocks>=2 or re.match(r'(?i)(?:you are (?:working )?in|your current working directory|the container (?:has|is))\b',intro):
        reasons.append('把用户要解决的事提到第一句，合并环境、提交和评分套话')
    if re.search(r'(?i)\b(?:the (?:grader|judge|evaluator)|hidden (?:behavioral )?(?:cases?|tests?|checks?)|'
                 r'(?:private|hidden|held[- ]out) (?:test )?(?:suite|grader|bundles?|fixtures?|inputs?)|'
                 r'(?:your|the|partial) score (?:is|will be|equals)|scored (?:as|by|on)|'
                 r'(?:points?|credit) (?:are |is )?awarded|(?:grader|scoring) (?:weights?|rubric|breakdown)|'
                 r'fail.to.pass|pass.to.pass|(?:f2p|p2p)[.:_-]\w+|tests?/checks\.py|/logs/verifier)\b',text):
        reasons.append('核查有无点名真实用例或描述判分器，改写成对用户结果的要求')
    if re.search(r'(?im)^\s*(?:#+\s*)?(?:implementation (?:steps|plan)|files? to (?:change|edit)|'
                 r'suggested (?:fix|patch)|root cause|step.by.step fix)\s*[:.\-]?\s*$',text) and category!='01-bugfix':
        reasons.append('把步骤和故障定位留给答题者，只写入口与用户要看到的行为')
    numbered=re.findall(r'(?m)^\s*(?:[-*+]|\d{1,2}[.)])\s+\S',text)
    if len(numbered)>=5 and re.search(r'(?i)\b(?:must|shall|required|ensure|cover|assert)\b',text):
        reasons.append('检查逐项验收清单能否用一次真实用法说明，保留无法从公开材料推出的条件')
    if re.search(r'\b(?:test_[a-zA-Z0-9_]{3,}|Test[A-Z]\w{3,})\b',text):
        reasons.append('核实具体测试名称是否为用户真实复现入口，删除内部用例提示')
    if category=='01-bugfix' and re.search(r'(?i)\b(?:root cause|implementation plan|files? to (?:change|edit)|step.by.step fix)\b',text):
        reasons.append('故障单只需讲实际症状、影响和期望，勿透露修法')
    return dict(words=words,reasons=reasons)


_SOLVE_LIMIT = re.compile(
    r'\b(?:you\s+have\s+(?:(?:up\s+to|at\s+most)\s+)?|'
    r'(?:(?:the|your)\s+)?(?:agent(?:\s+(?:phase|step))?|solve|answer|task)\s+'
    r'(?:(?:time\s+)?(?:limit|budget|timeout)\s*(?:is|:|=)\s*|'
    r'(?:is\s+limited\s+to|has|runs\s+for(?:\s+up\s+to)?)\s+))'
    r'(?P<value>an?|one|two|three|four|sixty|\d{1,6}(?:\.\d{1,3})?)[\s-]+'
    r'(?P<unit>hours?|hrs?|minutes?|mins?|seconds?|secs?)\b'
    r'(?!\s+(?:per|for\s+each|to\s+(?:build|compile|test|run|wait|process))\b)', re.I)


def solve_limit_differs(text,config):
    """Distinguish a solve budget from a product deadline or a verifier timeout."""
    agent=config.get('agent')
    budget=agent.get('timeout_sec') if isinstance(agent,dict) else None
    if type(budget) not in (int,float) or not 0<budget<float('inf'):
        return False
    words={'a':1,'an':1,'one':1,'two':2,'three':3,'four':4,'sixty':60}
    scale={'h':3600,'m':60,'s':1}
    for match in _SOLVE_LIMIT.finditer(text):
        raw=match['value'].lower()
        value=words[raw] if raw in words else float(raw)
        if abs(value*scale[match['unit'][0].lower()]-budget)>1e-6:
            return True
    return False


# Only inspect locally cited docs. Untrusted excerpts never enter the review prompt.
_DOC = re.compile(
    r'(?<![\w./:@%\\-])(?:/workspace/|\./)?'
    r'((?:[A-Za-z0-9_][\w.-]{0,80}/){0,6}'
    r'[A-Za-z0-9_][\w.-]{0,80}\.(?:md|rst|txt|adoc))'
    r'(?=$|[\s\]\x60)#,:;!?]|\.(?:\s|$))',re.I|re.ASCII)
_PLAN = re.compile(
    r'^[ \t]*(?:#{1,6}[ \t]+)?(?:implementation (?:steps|plan)|'
    r'files? to (?:change|edit)|suggested (?:fix|patch)|'
    r'root cause|step.by.step fix|hidden (?:tests|checks)|'
    r'(?:scoring|grading) (?:breakdown|rubric))[ \t]*[:.-]?[ \t]*$',re.I|re.M)
_TODO = re.compile(
    r'^[ \t]*(?:[-*+]|\d{1,2}[.)])[ \t]+(?:\[[ x]\][ \t]+)?'
    r'(?:(?:you|the solution)[ \t]+(?:must|shall)[ \t]+)?'
    r'(?:add|modify|edit|open|replace|assert|implement|test|verify|ensure|check)\b',
    re.I|re.M)


def cited_doc_advice(pkg, text):
    """Flag likely pasted checklists without making document length a policy."""
    root=pkg/'environment'/'workspace'
    seen=set()
    for match in _DOC.finditer(text):
        rel=match.group(1)
        if rel in seen:continue
        if len(seen)>=8:break
        seen.add(rel)
        try:
            path=root/rel
            # _DOC disallows dot segments and absolute paths. Reject intermediate links too.
            if any(d.is_symlink() for d in path.parents[:len(Path(rel).parts)+1]):continue
            doc=_read(path)
        except (OSError,ValueError,RuntimeError,RecursionError):
            continue
        if _PLAN.search(doc) or len(_TODO.findall(doc))>=4:
            return ['核对题面引用的工作区说明是否泄露修复位置或列成验收步骤。保留上游文档、必要协议和真实用法，只精简新写的提示']
    return []


def report(pkg,category=None):
    pkg=Path(pkg)
    try:
        text=_read(pkg/'instruction.md')
        if not text.strip():
            return {}
        try:
            config=tomllib.loads(_read(pkg/'task.toml'))
        except (ValueError,RecursionError):
            if not category:return {}
            config={}
        if not category:
            section=config.get('loom')
            category=section.get('category') if isinstance(section,dict) else None
        result=assess(text,category)
        result["reasons"].extend(cited_doc_advice(pkg,text))
        if solve_limit_differs(text,config):
            result['reasons'].append('题面所写作答时限可能与 task.toml 的 agent 配置不符。核实后去掉重复说明，保留产品行为和构建所需的时限')
        return result
    except (OSError,ValueError,RuntimeError,RecursionError):
        return {}


def notices(pkg,category=None):
    result=report(pkg,category)
    if not result.get('reasons'):return []
    return [f"题面编辑建议。instruction.md 约 {result['words']} 词。"+
            '。'.join(result['reasons'])+
            '。保留必需的公开约束和复现依据。只在未封存时酌情精简，文风和长度不构成退修依据。']
