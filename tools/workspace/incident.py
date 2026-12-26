"""Review the public issue independently of timing, test counts and model scores."""
import re
import tomllib

from .package import need,rendered_instruction
from .review_hints import named_documents

# Only high-confidence wording is a mechanical block. Layout, terminology and
# reproducible external symptoms are assessed in the independent initial review.
CHECKS=(
    (r'\b(?:two|three|four|five|six|seven|eight|nine|ten|[1-9]\d*)\s+'
     r'(?:(?:unrelated|independent|separate|distinct|known|related|behavioral|library|concurrency|small)\s+){0,3}'
     r'(?:bugs?|defects?|regressions?)\b','defect count'),
    (r'(?i:\b(?:fix|modify|edit|change|patch|repair|replace)\s+(?:the\s+)?(?:file\s+)?)'
     r'[\x60"\x27]?(?:[\w.+-]+/)*[\w.-]+\.(?:py|go|rs|rb|cpp|hpp|c|h|js|ts)(?::\d+)?\b',
     'repair path'),
    (r'(?i:\b(?:the\s+)?(?:bug|defect|root cause|fault)\s+(?:is|lies)\s+in\s+)'
     r'(?:the\s+)?(?:function\s+|method\s+|[\x60"\x27][\w.]+(?:\(|\.))','repair location'),
    (r'\bhidden\s+(?:tests?|checks?|judge|cases?)\s+(?:call|check|exercise|use|compare|require)s?\s+'
     r'(?:the\s+)?(?:exact\s+)?[\x60"\x27]','hidden case details'),
    (r'(?m)^[ \t#*]*(?:(?:exact|expected|required|corrected)\s+(?:stdout|output|response)'
     r'\s+(?:after (?:the )?(?:fix|repair|patch)|once (?:fixed|repaired))|'
     r'(?:fixed|post-fix|corrected) (?:stdout|output|response))[:* \t]*\r?\n\s*'
     r'(?:\x60{3}|~{3})','full post-repair output'),
    (r'\b(?:split(?:ting)?\s+(?:on|by)\s+whitespace|split\(\))[\s\S]{0,280}?'
     r'\b(?:form(?:s)?\s+a\s+set|(?:put|store|collect)\s+(?:the\s+)?\w+\s+(?:in|into)\s+a\s+set)'
     r'[\s\S]{0,125}?\b(?:join(?:ed)?\s+in\s+sorted\s+order|sort\s+(?:the\s+)?\w+\s+and\s+join)\b',
     'stepwise repair recipe'),
)


def issues(pkg):
    cfg=tomllib.loads((pkg/'task.toml').read_text(encoding='utf-8'))
    if cfg['loom']['category']!='01-bugfix':return []
    body=rendered_instruction(pkg)
    material={'instruction.md':body,'task.description':cfg['task'].get('description','')}
    for name in named_documents(body):
        leaf=name.rsplit('/',1)[-1]
        named=re.fullmatch(r'(?:incidents?|repro(?:duction)?s?|issues?|bug[-_]?reports?|'
                           r'failure[-_]?reports?)(?:[-_].*)?\.md',leaf,re.I)
        companion=re.search(r'(?:^|/)(?:repro(?:duction)?s?|incidents?|issues?)/'
                            r'(?:README|REPORT|NOTES)\.md$',name,re.I)
        if not (named or companion):continue
        path=pkg/'environment/workspace'/name
        need(path.resolve()==path and path.is_file(),'missing public incident report '+name)
        material[name]=path.read_text(encoding='utf-8')
    results=[]
    for src,text in material.items():
        for regex,label in CHECKS:
            match=re.search(regex,text,re.I)
            if match:
                results.append(f'{src}:{text.count(chr(10),0,match.start())+1} {label}')
    return results


def check(pkg):
    found=issues(pkg)
    need(not found,'REVISE: describe observed symptoms and keep public criteria, remove hints: '+', '.join(found))


def reviewed(pkg,review,digest):
    """Require a hash-specific acknowledgement, in addition to the signed trial request."""
    cfg=tomllib.loads((pkg/'task.toml').read_text(encoding='utf-8'))
    if cfg['loom']['category']!='01-bugfix':return
    check(pkg)
    from .trial import signature
    signature(review,'INCIDENT_REVIEW',digest)
