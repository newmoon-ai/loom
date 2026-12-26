"""Locate direct receipt-only decisions for a focused reviewer check.

These are reviewer prompts. An acknowledgment can be part of a legitimate
protocol. There is deliberately no judgement of the task or the solution here.
"""
import ast
import re
from pathlib import Path


_SENTINEL=re.compile(r'(?<![A-Z0-9])(?:PASS(?:ED)?|CASE_OK|TEST_OK)(?![A-Z0-9])')
_TRANSFORMS={'strip','lstrip','rstrip','splitlines','strip_prefix','decode','_lines','lines'}
_NAMES={'case','key','name','test','case_id','case_name','test_id','test_name','identifier','id'}


def _lookup(node,bindings):
    if isinstance(node,ast.Name):
        return bindings.get(node.id,node)
    return node


def _receipt_text(node,bindings):
    """Match literal acknowledgments, optionally formatted with a case label."""
    node=_lookup(node,bindings)
    def parts(n):
        if isinstance(n,ast.Constant) and type(n.value) in (str,bytes):
            return [n.value.decode('ascii','ignore') if isinstance(n.value,bytes) else n.value]
        if isinstance(n,ast.BinOp) and isinstance(n.op,ast.Add):
            return parts(n.left)+parts(n.right)
        if isinstance(n,ast.JoinedStr):
            return [part for b in n.values for part in parts(b)]
        if isinstance(n,ast.FormattedValue):return parts(n.value)
        if isinstance(n,ast.Name) and n.id in _NAMES:return ['<>']
        raise ValueError('not a simple receipt')
    try:return bool(_SENTINEL.search(''.join(parts(node))))
    except ValueError:return False


def _stream(node,bindings,depth=0):
    if depth>10:return None
    if isinstance(node,ast.Name) and node.id in bindings:
        return _stream(bindings[node.id],bindings,depth+1)
    if isinstance(node,ast.Attribute) and node.attr=='stdout' and isinstance(node.value,ast.Name):
        return node.value.id
    if isinstance(node,ast.Subscript):
        return _stream(node.value,bindings,depth+1)
    if isinstance(node,ast.Call):
        if isinstance(node.func,ast.Attribute) and node.func.attr in _TRANSFORMS:
            return _stream(node.func.value,bindings,depth+1)
        if isinstance(node.func,ast.Name) and node.func.id in ('_lines','lines') and len(node.args)==1:
            return _stream(node.args[0],bindings,depth+1)
    return None


def _success(node,bindings):
    node=_lookup(node,bindings)
    if not isinstance(node,ast.Compare) or len(node.ops)!=1 or not isinstance(node.ops[0],ast.Eq):
        return None
    a,b=node.left,node.comparators[0]
    for code,n in ((a,b),(b,a)):
        if (isinstance(code,ast.Attribute) and code.attr=='returncode' and isinstance(code.value,ast.Name)
                and isinstance(n,ast.Constant) and type(n.value) is int and n.value==0):
            return code.value.id
    return None


def _receipt(node,bindings):
    node=_lookup(node,bindings)
    if not isinstance(node,ast.Compare) or len(node.ops)!=1:return None
    a,b=node.left,node.comparators[0]
    if isinstance(node.ops[0],ast.Eq):sides=[(a,b),(b,a)]
    elif isinstance(node.ops[0],ast.In):sides=[(b,a)]
    else:return None
    for data,expected in sides:
        name=_stream(data,bindings)
        if name and _receipt_text(expected,bindings):return name
    return None


def locations(code):
    """Track local straight-line aliases only. Never import or execute the checker."""
    hits=set()
    for block in ast.walk(ast.parse(code)):
        body=getattr(block,'body',None)
        if not isinstance(body,list):continue
        bindings={}
        for statement in body:
            if isinstance(statement,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):continue
            if isinstance(statement,(ast.If,ast.While)):
                expr=statement.test
            elif isinstance(statement,(ast.Assign,ast.AnnAssign,ast.Return,ast.Expr)):
                expr=statement.value
            else:
                bindings.clear()
                continue
            if expr is not None:
                for cond in ast.walk(expr):
                    if not (isinstance(cond,ast.BoolOp) and isinstance(cond.op,ast.And) and len(cond.values)==2):continue
                    a,b=cond.values
                    for x,y in ((a,b),(b,a)):
                        proc=_success(x,bindings)
                        if proc and proc==_receipt(y,bindings):
                            hits.add(cond.lineno)
            if isinstance(statement,ast.Assign):
                for target in statement.targets:
                    if isinstance(target,ast.Name):bindings[target.id]=statement.value
            elif isinstance(statement,ast.AnnAssign) and isinstance(statement.target,ast.Name):
                if expr is not None:bindings[statement.target.id]=expr
                else:bindings.pop(statement.target.id,None)
    return sorted(hits)


def find(pkg):
    path=Path(pkg)/'tests/checks.py'
    try:
        if path.resolve()!=path or not path.is_file() or path.stat().st_size>1048576:return []
        return locations(path.read_text(encoding='utf-8'))
    except (SyntaxError,ValueError,OSError,RecursionError):
        return []


def describe(hits):
    return ('tests/checks.py 行 '+', '.join(map(str,hits[:8]))+
            ' 的判定同时使用退出码和成功标记。请实测仅回传调用者要求的逐项标记而不产生业务结果的对照。'
            '固定输出或提前退出可能漏掉此问题。核实业务结果是否有独立证据，记录完整判据下的实际得分。'
            '无真实业务核验、误扣合格实现、核心缺失仍满分或比例计分实质失真必须退修。'
            '有独立核验且仅非核心覆盖不足时记建议。'
            '如公开协议要求的正是原文标记，或另有独立实际结果检查，写明证据和对照结果。')


def initial(pkg,archive):
    hits=find(pkg)
    if not hits:return None
    return dict(lines=hits,archive=archive)


def reviewed(pkg,record,review,archive):
    """Prior reviews stay intact. Bind an explicit check to the initial review that requested it."""
    if record is None:return
    from .package import need
    from .trial import signature
    need(record==initial(pkg,archive),'receipt observation review is stale')
    signature(review,'OBSERVATION_REVIEW',archive)
    notes=[s.partition(' ')[2].strip() for s in review.splitlines() if s.startswith('OBSERVATION_EVIDENCE ')]
    need(len(notes)==1 and notes[0],'describe the observed behavior on OBSERVATION_EVIDENCE')
