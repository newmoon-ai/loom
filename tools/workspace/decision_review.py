"""Find statements worth rereading in private review evidence. Never assign a verdict."""
from hashlib import sha256
import json
from pathlib import Path
import re
import stat


_SEVERITY=re.compile(
    r'non[- ]?block|not (?:a )?block|out of scope|advisory|suggestion|minor (?:gap|issue|risk)|'
    r'仅作建议|非阻(?:断|塞)|不阻(?:断|塞)|不退修|不改变.{0,6}(?:结论|判定)|不改[，。]|降级|可放行',re.I)
_EFFECTS=(
    ('qualified_loss',re.compile(
        r'误杀|误拒|误扣|误伤|错杀|误拦|合法.{0,16}(?:零分|拒绝|判错)|'
        r'false[- ](?:rejection|negative|reject)|rejects? (?:a |an )?(?:pure|legal|equivalent|valid)|'
        r'(?:base64|hex|编码).{0,30}(?:threshold|阈值).{0,96}(?:legal|valid|legitimate|正常|合规)|'
        r'over.?reject|over.?strict|zero (?:credit|score)|still reject',re.I)),
    ('reference_conflict',re.compile(
        r'(?:参考解|参考实现|观察程序|基准程序).{0,52}(?:仍|也|误报|不符|冲突|错误|偏差)|'
        r'(?:reference|oracle|observer).{0,55}(?:also fails|still fails|mismatch|disagrees|incorrectly)',re.I)),
    ('possible_omission',re.compile(
        r'漏判|漏测|漏检|仍(?:能|拿|为|得|获|可|会)*满分|still (?:pass|score)|'
        r'would (?:accept|grant|miss|pass)|未检查|没有验证|未覆盖',re.I)),
)


def positions(text):
    """Point to nearby risk and severity lines. No commands, excerpts or generated paths."""
    tags=[]
    minor=[]
    for number,line in enumerate(text.splitlines(),1):
        if _SEVERITY.search(line):minor.append(number)
        for key,rx in _EFFECTS:
            if rx.search(line):tags.append((number,key))
    from bisect import bisect_left
    out=[]
    for number,key in tags:
        i=bisect_left(minor,number)
        close=min(minor[max(i-1,0):i+1],key=lambda n:abs(n-number),default=None)
        if close is not None and abs(close-number)<=7:
            out.append(dict(kind=key,line=number,decision_line=close))
    return out


def _bytes(path):
    if path.resolve()!=path:return None
    s=path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_size>2**21:return None
    return path.read_bytes()


def inspect(root,row):
    """Use only the trial review and signed final review of this exact archive."""
    tag=row['archive']
    if not re.fullmatch('[a-f0-9]{64}',tag):return []
    try:
        line=Path(root)/row['path']
        if not line.resolve().is_relative_to(root) or line.resolve()!=line:return []
        ready=(_bytes(line/'READY') or b'').decode().strip()
        match=re.fullmatch(r'i([1-9]\d{0,6}) '+tag,ready)
        if not match:return []
        final=int(match[1])
        permit=json.loads(_bytes(line/'author-trials'/(tag+'.permit.json')) or b'{}')
        initial=permit.get('round')
        if not (permit.get('archive_sha256')==tag and type(initial) is int and 0<initial<final):return []
        result=[]
        for n in (initial,final):
            data=_bytes(line/'review'/f'i{n}-findings.md')
            if not data:continue
            digest=sha256(data).hexdigest()
            if n==initial and permit.get('review_sha256')!=digest:continue
            marks=positions(data.decode('utf-8'))
            if marks:
                result.append(dict(task=row['task'],archive=tag,round=n,report_sha256=digest,
                                   flags=marks,advisory=True))
        return result
    except (OSError,ValueError,TypeError,AttributeError,RuntimeError,RecursionError):return []
