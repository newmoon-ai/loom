"""Non-gating sites for independent review of files visible to a submitted program."""
import ast
import re


def _name(call):
    return getattr(call.func,'attr',getattr(call.func,'id',''))


def shared_modes(calls):
    """Distinguish opening files/directories to other users from owner-only modes."""
    for call in calls:
        if _name(call) not in ('chmod','fchmod'):continue
        mode=next((k.value for k in call.keywords if k.arg=='mode'),None)
        if mode is None and call.args:
            mode=call.args[-1]
        if mode is None:continue
        options=(mode.body,mode.orelse) if isinstance(mode,ast.IfExp) else (mode,)
        if any(isinstance(v,ast.Constant) and type(v.value) is int and v.value & 0o005 for v in options):
            return True
    return False


def _private_code(value):
    for node in ast.walk(value):
        if not isinstance(node,(ast.Name,ast.Attribute)):continue
        word=node.id if isinstance(node,ast.Name) else node.attr
        if re.search(r'(?:^|_)(?:consumer|judge|probe|observer|driver|harness|oracle|checker|witness)(?:$|_)',word,re.I):
            return True
    return False


_PRIVATE_SOURCE=re.compile(r'_*(?:hidden|private)_(?:test_|client_|consumer_)?(?:source|template|code)',re.I)


def _source_aliases(tree):
    """Match one local assignment between a source helper and a staging call.

    Ignore rebinding, closures and unrelated variables in other functions. A hit
    is a place to check permissions, never a decision on the contents of a file.
    """
    aliases=set()
    for block in ast.walk(tree):
        if not isinstance(block,(ast.FunctionDef,ast.AsyncFunctionDef,ast.Module)):continue
        queue=list(block.body)
        assigned={}
        uses=[]
        reads=[]
        while queue:
            node=queue.pop()
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.Lambda)):continue
            if isinstance(node,ast.Name) and isinstance(node.ctx,(ast.Store,ast.Del)):
                assigned.setdefault(node.id,[]).append(node)
            if isinstance(node,ast.Name) and isinstance(node.ctx,ast.Load):
                reads.append(node)
            if isinstance(node,(ast.Assign,ast.AnnAssign)):
                target=node.target if isinstance(node,ast.AnnAssign) else node.targets[0]
                value=node.value
                if (isinstance(target,ast.Name) and isinstance(value,ast.Call)
                        and _PRIVATE_SOURCE.fullmatch(_name(value))):
                    uses.append(target)
            queue.extend(ast.iter_child_nodes(node))
        origin={t.id:t.lineno for t in uses if len(assigned.get(t.id,()))==1}
        aliases.update(r for r in reads if r.id in origin and origin[r.id]<r.lineno)
    return aliases


def staged_sources(code):
    """Find source writers to inspect. Do not equate read access to a client with a leak."""
    if 'write' not in code:return []
    try:nodes=list(ast.walk(ast.parse(code)))
    except (SyntaxError,ValueError,RecursionError):return []
    calls=[c for c in nodes if isinstance(c,ast.Call)]
    if not any(_name(c) in ('run','exec','check_call','check_output','Popen','spawn') for c in calls):
        return []
    if not (shared_modes(calls) or any(_name(c) in ('chown','lchown','fchown') for c in calls)):return []
    aliases=_source_aliases(nodes[0])
    def marked(arg):
        return arg in aliases or _private_code(arg) or (
            isinstance(arg,ast.Call) and
            _PRIVATE_SOURCE.fullmatch(_name(arg)))
    hits=set()
    for c in calls:
        if _name(c) in ('write_text','write_bytes') and c.args and marked(c.args[0]):
            hits.add(c.lineno)
    for context in nodes:
        if not isinstance(context,ast.With):continue
        for binding in context.items:
            opening=binding.context_expr
            if (not isinstance(opening,ast.Call) or _name(opening)!='open'
                    or not isinstance(binding.optional_vars,ast.Name)):continue
            if not any(isinstance(a,ast.Constant) and a.value in ('w','wb','x','xb','wt','xt')
                       for a in list(opening.args)+[k.value for k in opening.keywords if k.arg=='mode']):continue
            handle=binding.optional_vars.id
            for stmt in context.body:
                if not (isinstance(stmt,ast.Expr) and isinstance(stmt.value,ast.Call)):continue
                write=stmt.value
                if (isinstance(write.func,ast.Attribute) and write.func.attr=='write'
                        and isinstance(write.func.value,ast.Name) and write.func.value.id==handle
                        and write.args and marked(write.args[0])):
                    hits.add(write.lineno)
    return sorted(hits)


def labeled_result_paths(code):
    """Look for a helper that embeds a test label in an output filename passed to a program."""
    if not re.search(r'--out(?:put)?\b|[\'"]-o[\'"]',code):return []
    try:nodes=list(ast.walk(ast.parse(code)))
    except (SyntaxError,ValueError,RecursionError):return []
    calls=[c for c in nodes if isinstance(c,ast.Call)]
    if not any(_name(c) in ('run','check_call','check_output','Popen','spawn') for c in calls):return []
    out=set()
    for seq in nodes:
        if not isinstance(seq,(ast.List,ast.Tuple)):continue
        for flag,value in zip(seq.elts,seq.elts[1:]):
            if isinstance(flag,ast.Constant) and flag.value in ('--out','--output','-o'):
                if isinstance(value,ast.Name):out.add(value.id)
    if not out:return []
    labels=re.compile(r'^(?:case|test|rule|group|label|name|key|scenario|check)(?:_?(?:id|name|label|key))?$',re.I)
    helpers={}
    for fn in nodes:
        if not isinstance(fn,ast.FunctionDef):continue
        params=fn.args.posonlyargs+fn.args.args
        indexes={v.arg:i for i,v in enumerate(params) if labels.fullmatch(v.arg)}
        if not indexes:continue
        for stmt in fn.body:
            if not isinstance(stmt,ast.Return):continue
            expr=stmt.value
            if isinstance(expr,ast.Call) and _name(expr)=='join' and len(expr.args)>=2:leaf=expr.args[-1]
            elif isinstance(expr,ast.BinOp) and isinstance(expr.op,ast.Div):leaf=expr.right
            else:continue
            # Deliberately skip paths constructed by randomizers, hashes and indexing.
            parts=list(ast.walk(leaf))
            if any(isinstance(k,ast.Subscript) or isinstance(k,ast.Call)
                   and _name(k) not in ('replace','lower','upper','str','format') for k in parts):continue
            for item in parts:
                if isinstance(item,ast.Name) and item.id in indexes:
                    helpers.setdefault(fn.name,[]).append((indexes[item.id],stmt.lineno))
    hits=set()
    for stmt in nodes:
        if not (isinstance(stmt,ast.Assign) and isinstance(stmt.value,ast.Call)
                and isinstance(stmt.value.func,ast.Name)
                and any(isinstance(t,ast.Name) and t.id in out for t in stmt.targets)):continue
        for pos,line in helpers.get(stmt.value.func.id,[]):
            if pos>=len(stmt.value.args):continue
            arg=stmt.value.args[pos]
            if isinstance(arg,ast.Name) and labels.fullmatch(arg.id):hits.add(line)
    return sorted(hits)


def rust_doc_sources(code):
    """Location of a regex attempting to read a Rust include macro in documentation."""
    if 'include_str!' not in code or 'doctest' not in code.lower():return []
    try:tree=ast.parse(code)
    except (SyntaxError,ValueError,RecursionError):return []
    return sorted({c.lineno for c in ast.walk(tree) if isinstance(c,ast.Call)
                   and _name(c) in ('compile','match','findall','finditer','search','fullmatch')
                   and c.args and isinstance(c.args[0],ast.Constant) and isinstance(c.args[0].value,str)
                   and 'include_str!' in c.args[0].value})
