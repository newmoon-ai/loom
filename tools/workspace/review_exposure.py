"""Point reviewers to ownership changes and label-bearing inputs in Python test drivers."""
import ast
import re
from itertools import islice
from .review_access import _name

_HANDOFF=re.compile(r'(?:^|_)(?:chown|own|agent|writable|grant|handoff)(?:_|$)',re.I)
_DRIVER=re.compile(r'(?:^|[/_.-])(?:sealed|pristine|hidden|probe|consumer|suite|verifytests|harness|oracle|contract|observer|assert(?:ion)?s?|check(?:s|er)?|tests?|runner|driver)(?:$|[/_.-])',re.I)
_SOURCE=re.compile(r'\.(?:rs|go|rb|py|c|cc|cpp|h|java|ts|js|cs)$',re.I)
_LABEL=re.compile(r'^(?:test|check|case|fixture|scenario|name|label|variant|campaign)(?:_?(?:id|name|label|key))?$|^item_label$',re.I)
_NEGATIVE=re.compile(r'(?:^|[./_-])(?:missing|absent|invalid|unreadable|reject|failed|failure|success|broken|malformed|unsupported|errors?)(?:$|[./_-])',re.I)
_ROOT=re.compile(r'_*(?:(?:private|hidden|frozen)_)?(?:test|tests|fixture|fixtures|oracle)(?:_dir|_root|_path)?|here',re.I)


def _literal(node):
    if isinstance(node,ast.Constant) and isinstance(node.value,str) and len(node.value)<160:
        return node.value
    return ''


def _identifier(node):
    if isinstance(node,ast.Name):return node.id
    if isinstance(node,ast.Attribute):return node.attr
    return ''


def _expression(node):
    return {_literal(x) or _identifier(x) for x in islice(ast.walk(node),256)}-{''}


def _leaf(node):
    if isinstance(node,ast.BinOp) and isinstance(node.op,ast.Div):return node.right
    if isinstance(node,ast.Call) and _name(node) in ('join','joinpath') and node.args:return node.args[-1]


def _owner_changed(call):
    if _name(call) not in ('chown','lchown','fchown') or len(call.args)<2:
        return False
    uid=call.args[1]
    if isinstance(uid,ast.Constant) and uid.value in (0,-1,None,'root'):
        return False
    return not (isinstance(uid,ast.UnaryOp) and isinstance(uid.op,ast.USub)
                and isinstance(uid.operand,ast.Constant) and uid.operand.value==1)


def _manifest_matches(nodes,calls):
    """Match identifiers passed into a manifest with labels in private expectations."""
    rows={}
    for c in calls:
        if not re.search(r'(?:^|_)(?:manifest|batch|cases)(?:_|$)',_name(c),re.I):
            continue
        for seq in c.args:
            if not isinstance(seq,(ast.List,ast.Tuple)):
                continue
            for row in seq.elts:
                if isinstance(row,(ast.List,ast.Tuple)) and row.elts:
                    key=_literal(row.elts[0])
                    if key:
                        rows[key]=row.lineno
    if len(rows)<2:
        return []
    matches={}
    for node in nodes:
        if not isinstance(node,ast.Dict):
            continue
        for key,value in zip(node.keys,node.values):
            token=_literal(key)
            if token not in rows or not isinstance(value,(ast.List,ast.Tuple)):
                continue
            suffix=re.split(r'[-./_]',token)[-1].lower()
            if len(suffix)>=3 and any(_literal(v).lower()==suffix for v in value.elts):
                matches[suffix]=rows[token]
    return list(matches.values()) if len(matches)>=2 else []


def locations(code):
    """Report places to check, never a judgment about whether data is private."""
    if len(code)>1048576:return {}
    try:tree=ast.parse(code)
    except (SyntaxError,ValueError,RecursionError):return {}
    nodes=list(islice(ast.walk(tree),100001))
    if len(nodes)>100000:return {}
    calls=[x for x in nodes if isinstance(x,ast.Call)]
    runs=[c for c in calls if _name(c) in ('run','check_call','check_output','Popen','spawn','execv','execve')]
    if not runs:return {}
    literals=[x for x in nodes if _literal(x)]
    hits={}
    def add(flag,lineno):
        hits.setdefault(flag,set()).add(lineno)
    for line in _manifest_matches(nodes,calls):add('manifest',line)
    owners=[c for c in calls if _owner_changed(c)]
    copies=[c for c in calls if _name(c) in ('copy','copyfile','copy2','copytree','write_text','write_bytes')]
    if owners and copies:
        owner_set=set(owners)
        files=[x for x in literals if _SOURCE.search(x.value) and _DRIVER.search(x.value)
               and x.value.isprintable() and not x.value.startswith(('_','.'))]
        # An interpreter, dependency or output directory may legitimately change owner.
        # Look for a test client in an ownership call or near a copy into the same tree.
        transfers=[c for c in calls if (c in owner_set or (_name(c) not in ('chown','lchown','fchown') and _HANDOFF.search(_name(c)))) and c.args and
                   any(_DRIVER.search(word) for word in _expression(c.args[0]))]
        stages=[c for c in copies if _name(c).startswith('copy') and len(c.args)>=2
                and any(_SOURCE.search(word) and _DRIVER.search(word) or
                        re.search(r'(?:^|[/.])(?:verify|hidden|private)_?tests?$',word,re.I)
                        for word in _expression(c.args[1]))]
        private=[x for x in files if '/' not in x.value and re.search(r'(?:^|[/_.-])(?:pristine|hidden|sealed)(?:$|[/_.-])',x.value,re.I)]
        if transfers or stages or private:
            for site in transfers+stages+private:add('client',site.lineno)
            for site in owners:add('ownership',site.lineno)
    error_paths=[]
    for c in runs:
        if not c.args:continue
        argv=c.args[0]
        if isinstance(argv,(ast.List,ast.Tuple)):
            driver=any(_DRIVER.search(word) for word in _expression(argv))
            for arg in argv.elts[1:]:
                v=arg.args[0] if isinstance(arg,ast.Call) and _name(arg)=='str' and len(arg.args)==1 else arg
                if isinstance(v,ast.Name) and _LABEL.fullmatch(v.id):
                    if v.id not in ('name','fixture','test','case','check') or driver:
                        add('argument',v.lineno)
    for x in nodes:
        leaf=_leaf(x)
        if leaf is None:continue
        if not (_NEGATIVE.search(_literal(leaf)) or isinstance(leaf,(ast.Subscript,ast.Name))):continue
        parent=x.args[:-1] if isinstance(x,ast.Call)else [x.left]
        if any(_ROOT.fullmatch(word)for part in parent for word in _expression(part)):continue
        if _NEGATIVE.search(_literal(leaf)):
            error_paths.append((x.lineno,_literal(leaf)))
        if isinstance(leaf,ast.Subscript) and _LABEL.fullmatch(_literal(leaf.slice)) and _LABEL.fullmatch(_identifier(leaf.value)):
            add('path',x.lineno)
        if isinstance(leaf,ast.Name) and _LABEL.fullmatch(leaf.id):
            if (isinstance(x,ast.Call) and any(_NEGATIVE.search(_literal(a)) for a in x.args[:-1])
                    or leaf.id.lower().endswith(('_id','_label','_name'))):
                add('path',x.lineno)
    if len({word for _,word in error_paths})>1:
        for line,_ in error_paths:add('path',line)
    serializers=[c for c in calls if _name(c) in ('dumps','dump','encode') and c.args and
                 re.search(r'(?:^|_)(?:request|payload|batch|cases)(?:_|$)',_identifier(c.args[0]),re.I)]
    if serializers and any(_NEGATIVE.search(x.value) for x in literals):
        for d in nodes:
            if not isinstance(d,ast.Dict):continue
            if any(_LABEL.fullmatch(_literal(k)) and _LABEL.fullmatch(_identifier(v)) for k,v in zip(d.keys,d.values)):
                add('request',d.lineno)
    return {k:sorted(v)for k,v in hits.items()}


def describe(code):
    """Give the reviewer line numbers, never label contents or a verdict."""
    hits=locations(code)
    messages=[]
    def lines(*keys):
        return ', '.join(map(str,sorted({n for k in keys for n in hits.get(k,())})[:6]))
    if hits.get('client'):
        messages.append('仅供复核。tests/checks.py 第 '+lines('client')+' 行附近放入了测试代码，'
                        '第 '+lines('ownership')+' 行附近变更了属主。请按实际编译、安装或运行用户，'
                        '检查是否能读写私有检查程序或替换其父目录。区分公开接口与私有判据。')
    labels=lines('manifest','argument','path','request')
    if labels:
        messages.append('仅供复核。tests/checks.py 第 '+labels+' 行附近可能将判分线索传入被测程序。'
                        '核对运行时能看到的参数、路径和清单标识是否直接给出预期结果。'
                        '区分真实的业务约定和仅用于评分的标签，必要时换成中性标识再验证。')
    return messages
