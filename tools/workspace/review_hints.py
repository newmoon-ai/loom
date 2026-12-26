"""Non-gating reviewer prompts. These observations cannot decide whether a test is correct."""
from pathlib import Path
import ast


def exit_success(expr):
    if not (isinstance(expr,ast.Compare) and len(expr.ops)==1 and isinstance(expr.ops[0],ast.Eq)):
        return False
    a,b=expr.left,expr.comparators[0]
    for code,value in ((a,b),(b,a)):
        if (isinstance(code,ast.Attribute) and code.attr=='returncode' and
            isinstance(value,ast.Constant) and type(value.value) is int and value.value==0):
            return True
    return False


def direct_checks(code):
    tree=ast.parse(code)
    lines=set()
    for node in ast.walk(tree):
        body=getattr(node,'body',None)
        if not isinstance(body,list):continue
        assignments={}
        for stmt in body:
            if isinstance(stmt,ast.Assign):
                for name in stmt.targets:
                    if isinstance(name,ast.Name):
                        assignments[name.id]=stmt.value
            if isinstance(stmt,(ast.AugAssign,ast.AnnAssign)) and isinstance(stmt.target,ast.Name):
                assignments.pop(stmt.target.id,None)
            if not isinstance(stmt,ast.Expr) or not isinstance(stmt.value,ast.Call):continue
            call=stmt.value
            if not isinstance(call.func,ast.Name) or call.func.id not in ('check','emit') or len(call.args)<2:continue
            outcome=call.args[1]
            if isinstance(outcome,ast.Name):outcome=assignments.get(outcome.id)
            if exit_success(outcome):lines.add(outcome.lineno)
    return sorted(lines)


def report_owner_checks(code):
    """Spot root UID assumptions about a bind-mounted report path. Advisory only."""
    if '/logs/verifier' not in code:return []
    lines=code.splitlines()
    result=set()
    for node in ast.walk(ast.parse(code)):
        if not (isinstance(node,ast.Compare) and len(node.ops)==1 and
                isinstance(node.ops[0],(ast.Eq,ast.NotEq))):continue
        for field,value in ((node.left,node.comparators[0]),(node.comparators[0],node.left)):
            if not (isinstance(value,ast.Constant) and type(value.value) is int and value.value==0 and
                    isinstance(field,ast.Attribute) and field.attr=='st_uid'):continue
            subject=ast.unparse(field.value).lower()
            if '/tests' in subject:continue
            near=' '.join(lines[max(0,node.lineno-4):node.lineno])
            if 'log' in subject or 'verifier' in subject or '/logs/verifier' in near:
                result.add(node.lineno)
    return sorted(result)


def sidecar_hints(pkg):
    """Call out diverging public copies without rejecting separate reference documents."""
    from difflib import SequenceMatcher

    def lines(p):
        if p.resolve()!=p or not p.is_file() or p.stat().st_size>256*1024:return []
        data=p.read_text().splitlines()
        return [s.strip() for s in data] if len(data)<=2000 else []

    notices=[]
    try:
        official=lines(pkg/'instruction.md')
        if not official:return []
        for name in ('TASK.md','INSTRUCTION.md','INSTRUCTIONS.md','instruction.md'):
            visible=lines(pkg/'environment/workspace'/name)
            if not visible or official==visible:continue
            diff=SequenceMatcher(None,official,visible)
            if diff.quick_ratio()<0.7 or diff.ratio()<0.7:continue
            def span(a,b):
                return str(a+1)+'-'+str(b) if b>a+1 else str(a+1)
            points=['题面 '+span(a,b)+' / 副本 '+span(c,d)
                    for tag,a,b,c,d in diff.get_opcodes() if tag!='equal']
            if points:
                notices.append('仅供复核。workspace/'+name+' 与 instruction.md 高度相似但有不同内容。'
                               '请核对用户身份、时限、允许的修改和计分条件。检查行号 '+'，'.join(points[:6])+'。'
                               '历史候选摘要只用于追溯，不能要求终版保留冲突的副本。')
    except (OSError,ValueError,RecursionError):
        pass
    return notices


def nested_waits(path,source):
    """Report places to check. A protocol deadline can itself be the required behavior."""
    import re
    if path.suffix=='.py':
        if not any(k in source for k in ('TimeoutExpired','TimeoutError','socket.timeout')):return []
        tree=ast.parse(source)
        hits=[]
        for handler in ast.walk(tree):
            if not isinstance(handler,ast.ExceptHandler) or handler.type is None:continue
            if not re.search(r'\b(?:TimeoutExpired|TimeoutError|socket\.timeout)\b',ast.unparse(handler.type)):
                continue
            end=handler.body[-1]
            if isinstance(end,ast.Raise):
                cause=end.exc
                if cause is None:continue
                if isinstance(cause,ast.Call) and ast.unparse(cause.func) in (
                        'RuntimeError','Invalid','InvalidMeasurement','AssertionError'):
                    continue
            hits.append(handler.lineno)
        return sorted(hits)
    if path.suffix=='.go' and 'exec.Command' in source:
        target=r'\b(?:context\.WithTimeout|context\.DeadlineExceeded)\b'
    elif path.suffix in ('.c','.cc','.cpp') and ('poll(' in source or 'poll (' in source):
        target=r'\b(?:poll|wait_readable)\s*\('
    else:return []
    return [i for i,row in enumerate(source.splitlines(),1)
            if not row.lstrip().startswith(('//','/*','*')) and re.search(target,row)]


def sequence_checks(path,code):
    """Spot comparisons that can lose original output order. Only reviewers decide."""
    import re
    hits=set()
    if path.suffix=='.go' and ('sort.' in code or 'slices.Sort' in code):
        rows=code.splitlines()
        for i,row in enumerate(rows):
            match=re.fullmatch(r'\s*(?:sort\.(?:Strings|Ints|Float64s)|slices\.Sort)\((\w+)\)\s*',row)
            if not match or i+1>=len(rows):continue
            name=match.group(1)
            if re.fullmatch(r'\s*return\s+'+re.escape(name)+r'\s*',rows[i+1]):
                hits.add(i+1)
    if path.suffix=='.py' and ('sorted(' in code or '| sort' in code or '|sort' in code):
        def sorted_item(expr):
            return (expr.args[0] if isinstance(expr,ast.Call) and isinstance(expr.func,ast.Name)
                    and expr.func.id=='sorted' and expr.args else None)
        for node in ast.walk(ast.parse(code)):
            if (isinstance(node,ast.Constant) and isinstance(node.value,str)
                and re.search(r'(?:^|[\s/])env\s*\|\s*sort\b',node.value)):
                hits.add(node.lineno)
            if (not isinstance(node,ast.Compare) or len(node.ops)!=1
                or not isinstance(node.ops[0],(ast.Eq,ast.NotEq))):continue
            a,b=node.left,node.comparators[0]
            for x,y in ((a,b),(b,a)):
                data=sorted_item(x)
                if data is None:continue
                if ast.dump(data)==ast.dump(y):continue  # actual == sorted(actual)
                if isinstance(data,ast.Name) and data.id.lower().startswith(('want','expect','golden')):continue
                if isinstance(data,(ast.Name,ast.Attribute,ast.Subscript)) and (
                    sorted_item(y) is not None or isinstance(y,ast.Name)
                    and y.id.lower().startswith(('want','expect','golden','target','required'))):
                    hits.add(node.lineno)
    return sorted(hits)


def _source_hints(pkg,find):
    """Walk only small judge sources. Never follow links, execute code or supply a verdict."""
    import os
    tests=pkg/'tests'
    hits=[]
    try:
        if tests.resolve()!=tests or not tests.is_dir():return []
        for parent,dirs,names in os.walk(tests,followlinks=False):
            dirs[:]=sorted(set(dirs)-{'vendor','node_modules','fixtures','site-packages','third_party'})
            for name in sorted(names):
                path=Path(parent)/name
                if path.suffix not in ('.py','.go','.c','.cc','.cpp') or name=='judge.py':continue
                try:
                    if path.is_symlink() or not path.is_file() or path.stat().st_size>512*1024:continue
                    locations=find(path,path.read_text())
                except (OSError,SyntaxError,ValueError,RecursionError):continue
                if locations:hits.append(str(path.relative_to(tests))+' 行 '+', '.join(map(str,locations[:4])))
                if len(hits)>=5:break
            if len(hits)>=5:break
    except (OSError,ValueError,RecursionError,RuntimeError):
        return []
    return hits


def lifecycle_checks(path,code):
    """Locate instrumentation of both construction and later calls on one Python class."""
    if path.suffix!='.py' or '.__init__' not in code:return []
    live={'__iter__','__next__','__call__','close','update','write','send','emit','run','process'}
    hits=set()
    def inspect(tree,offset):
        hooks={}
        for node in ast.walk(tree):
            if not isinstance(node,ast.Assign):continue
            for dst in node.targets:
                if isinstance(dst,ast.Attribute) and (dst.attr=='__init__' or dst.attr in live):
                    target=ast.dump(dst.value,include_attributes=False)
                    hooks.setdefault(target,{}).setdefault(dst.attr,node.lineno+offset)
        for calls in hooks.values():
            if '__init__' in calls and len(calls)>1:hits.add(calls['__init__'])
    tree=ast.parse(code)
    inspect(tree,0)
    # A driver may be a literal sent to a clean subprocess. Never run the literal.
    for node in ast.walk(tree):
        if not (isinstance(node,ast.Constant) and isinstance(node.value,str)
                and '.__init__' in node.value and node.end_lineno>node.lineno):continue
        try:inspect(ast.parse(node.value),node.lineno-1)
        except (ValueError,SyntaxError,RecursionError):continue
    return sorted(hits)


def directive_hints(pkg):
    """Distinguish compiler instructions from harmless words in Go documentation."""
    import re
    rule=re.compile(r'\b(?:strings|bytes)\s*\.\s*Contains\s*\([^;\n]{0,192},\s*'
                    r'(?:\[\]byte\s*\(\s*)?["\x60](?://)?go:(?:linkname|cgo|embed|generate|build)\b')
    def find(path,source):
        if path.suffix!='.go':return []
        return [i for i,line in enumerate(source.splitlines(),1)
                if not line.lstrip().startswith('//') and rule.search(line)]
    hits=_source_hints(Path(pkg),find)
    if not hits:return []
    return ['仅供复核。tests 下的 '+'，'.join(hits)+' 用子串筛查编译指令。'
            '核对普通说明与实际指令。只在允许编辑的位置加一行不改变编译行为的解释，复跑完整判据。'
            '按编译器和公开要求区分指令、注释和字面量，保留对实际违规的拦截。']


def lifecycle_hints(pkg):
    hits=_source_hints(pkg,lifecycle_checks)
    if not hits:return []
    return ['仅供复核。tests 同时观察构造和业务调用，详见 '+'，'.join(hits)+'。'
            '如果公开接口允许创建后配置或重置，核对首次处理前和结束时同一实例的实际状态。'
            '对照合法的延迟配置、只构造未使用和旁路实例，按业务结果与公开约定判定。']


def sequence_hints(pkg):
    hits=_source_hints(pkg,sequence_checks)
    if not hits:return []
    return ['仅供复核。tests 中可能先排序再比较，详见 '+'，'.join(hits)+'。'
            '若公开要求有序，请核对最终接收方看到的原始序列，交换两项后复查。'
            '预期值可独立排序。无序集合或本来允许重排的字段不受限制。']


def wait_hints(pkg):
    hits=_source_hints(pkg,nested_waits)
    if not hits:return []
    return ['仅供复核。tests 中存在内层计时或捕获，详见 '+'，'.join(hits)+'。'
            '用独立副本让装置先达到内层时限，验证测量故障会传给最外层且不产出有效分数。'
            '区分题面明确要求的协议超时、答卷正常拒绝与判据故障。仅按题面和实测决定是否退修。']


def decoded_comparisons(code):
    """Point to comparisons of decoded containers, never judge the task here."""
    module=ast.parse(code)
    if not any(isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)
               and isinstance(n.func.value,ast.Name) and n.func.value.id=='json'
               and n.func.attr in ('load','loads') for n in ast.walk(module)):
        return []
    def is_decoder(expr):
        if not isinstance(expr,ast.Call):return False
        fn=expr.func
        return (isinstance(fn,ast.Attribute) and fn.attr in ('load','loads')
                and isinstance(fn.value,ast.Name) and fn.value.id=='json' or
                isinstance(fn,ast.Name) and fn.id in ('_read_json','_read_jsonl','_parse_jsonl','_parse_json'))
    hits=set()
    for block in (n for n in ast.walk(module) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))):
        decoded=set()
        for node in ast.walk(block):
            if isinstance(node,ast.Assign) and is_decoder(node.value):
                decoded.update(t.id for t in node.targets if isinstance(t,ast.Name))
        for node in ast.walk(block):
            if not (isinstance(node,ast.Compare) and len(node.ops)==1 and
                    isinstance(node.ops[0],(ast.Eq,ast.NotEq))):continue
            operands=(node.left,node.comparators[0])
            if any(isinstance(x,ast.Constant) and isinstance(x.value,str) for x in operands):continue
            container=any(is_decoder(x) or (isinstance(x,ast.Name) and x.id in decoded) for x in operands)
            example=any(isinstance(x,(ast.Dict,ast.List,ast.BinOp)) and
                        any(isinstance(y,ast.Constant) and type(y.value) in (bool,int) and y.value in (0,1)
                            for y in ast.walk(x)) for x in operands)
            if container or example:hits.add(node.lineno)
    return sorted(hits)


def budget_hint(pkg):
    import tomllib
    p=Path(pkg)/'task.toml'
    try:
        if p.resolve()!=p or not p.is_file() or p.stat().st_size>131072:return []
        cfg=tomllib.loads(p.read_text())
        value=cfg['agent']['timeout_sec']
        if type(value) not in (int,float):return []
        if value==3600:
            task=cfg.get('task')
            name=task.get('name') if isinstance(task,dict) else None
            if isinstance(name,str) and name.removeprefix('terminal-bench/').startswith('p19-04-'):
                from .lanes import draft_agent_timeout
                budget=draft_agent_timeout('04-program-rebuild')
                return [f'仅供估时。当前作答上限 3600 秒。程序重建新草稿默认 {budget} 秒。'
                        '如需另出版本，结合观察、编译和工具等待时间评估。无需仅因此退修。'
                        '不得修改封存包、已发许可或重试同一归档。']
        if value!=1800:return []
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,RecursionError):
        return []
    return ['仅供估时。当前作答上限 1800 秒。若需修订，请按编译、回归和同步工具实际成本评估时限，'
            '并同步公开说明。无需仅因此退修。不要修改封存包、已发许可或重试同一归档。']


def fixture_shapes(code):
    """Check static unified-diff shapes and identify use of the default JSON layout.

    These are review locations only. A malformed fixture may be intentional.
    Literal text is never included in the advisory.
    """
    import re
    header=re.compile(r'^@@ -\d{1,12}(?:,(\d{1,12}))? \+\d{1,12}(?:,(\d{1,12}))? @@(?: .*)?$')
    hunks=set()
    layouts=set()
    for node in ast.walk(ast.parse(code)):
        if (isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute)
            and isinstance(node.func.value,ast.Name) and node.func.value.id=='json'
            and node.func.attr in ('dump','dumps') and
            not any(k.arg in (None,'separators','indent') for k in node.keywords)):
            layouts.add(node.lineno)
        if not isinstance(node,ast.Constant) or not isinstance(node.value,str):continue
        value=node.value
        if not ('--- ' in value and '+++ ' in value and '@@ -' in value):continue
        rows=value.splitlines()
        for i,row in enumerate(rows):
            match=header.fullmatch(row)
            if not match:continue
            expected=tuple(int(n or '1') for n in match.groups())
            left=right=0
            for j in range(i+1,len(rows)):
                part=rows[j]
                if part==r'\ No newline at end of file':continue
                if not part or part[0] not in ' +-':break
                if (part.startswith('--- ') and j+1<len(rows) and rows[j+1].startswith('+++ ')
                    and (left,right)==expected):break
                left+=part[0]!='+'
                right+=part[0]!='-'
            if (left,right)!=expected:hunks.add(node.lineno)
    return sorted(hunks),sorted(layouts)


def named_documents(spec):
    """Literal workspace Markdown references, never paths extracted from arbitrary URLs."""
    import re
    component=r'[A-Za-z0-9_][A-Za-z0-9._-]{0,120}'
    pattern=rf'(?<![\w./:-])(?:/workspace/|\./)?((?:{component}/){{0,4}}{component}\.md)(?![\w/-]|\.[\w.-])'
    return list(dict.fromkeys(m.group(1) for m in re.finditer(pattern,spec,re.I)))


def public_notes(pkg,spec):
    """Read only explicitly named small public Markdown files. No directory search."""
    notes=[spec]
    for rel in named_documents(spec):
        if not rel.startswith(('docs/','spec/')) and Path(rel).name.lower() not in (
                'incident.md','contract.md','spec.md','conformance.md','policy.md'):continue
        path=Path(pkg)/'environment/workspace'/rel
        try:
            if path.resolve()==path and path.is_file() and path.stat().st_size<=131072:
                notes.append(path.read_text())
        except (OSError,ValueError,RuntimeError):
            pass
        if len(notes)>=5:break
    return '\n'.join(notes)


def error_string_checks(code,spec):
    """Point to typed diagnostics when the public text also restricts their contents."""
    import re
    if not re.search(r'\b(?:errors?|messages?|diagnostics?)\b',spec,re.I):return []
    restriction=r'\b(?:(?:never|must not|shall not)\s+(?:contain|include|emit|record|have|show|carry|print)|forbid(?:den)?|no|exclude[ds]?|without)\b[^.!?]{0,90}\b(?:absolute paths?|timestamps?|generated times?|durations?)\b'
    if not re.search(restriction,spec,re.I|re.S):return []
    result=set()
    for node in ast.walk(ast.parse(code)):
        if not (isinstance(node,ast.Call) and isinstance(node.func,ast.Name)):continue
        if not ((node.func.id=='type' and len(node.args)==1) or
                (node.func.id=='isinstance' and len(node.args)==2 and
                 isinstance(node.args[1],ast.Name) and node.args[1].id=='str')):continue
        arg=node.args[0]
        if isinstance(arg,ast.Subscript):
            key=arg.slice
        elif (isinstance(arg,ast.Call) and isinstance(arg.func,ast.Attribute)
              and arg.func.attr=='get' and arg.args):
            key=arg.args[0]
        else:continue
        if isinstance(key,ast.Constant) and key.value in ('error','message','detail','diagnostic'):
            result.add(node.lineno)
    return sorted(result)


def explicit_sequences(spec):
    """Point to numbered public argument sequences without inferring their meaning."""
    import re
    starts=[]
    pattern=r"\b(?:this exact order|in (?:the |this )?(?:following|strict|exact) order)\b"
    for hit in re.finditer(pattern,spec,re.I):
        near=spec[max(0,hit.start()-192):hit.end()]
        if not re.search(r"\b(?:argv|arguments?|options?|flags?|parameters?|invocation)\b",near,re.I):continue
        tail=spec[hit.end():hit.end()+4096]
        tail=re.split(r"(?m)^\s*#{1,6}\s",tail,maxsplit=1)[0]
        if len(re.findall(r"(?m)^[ \t]*\d{1,3}[.)]\s+",tail))>=2:
            starts.append(spec.count('\n',0,hit.start())+1)
            if len(starts)==3:break
    return starts


def ordered_arguments_hint(pkg):
    path=Path(pkg)/'instruction.md'
    try:
        if path.resolve()!=path or not path.is_file() or path.stat().st_size>262144:return []
        lines=explicit_sequences(path.read_text())
    except (OSError,ValueError,RuntimeError):
        return []
    if not lines:return []
    return ['仅供复核。instruction.md 行 '+', '.join(map(str,lines))+' 附近给出有序参数。'
            '从公开编号推导完整序列，核对按类别分组还是逐对象交错。检查条件省略后其余元素的顺序，'
            '以及下游是否从同一序列生成文件。参考解与判据可能共享同一误读。']


def public_input_boundaries(pkg):
    """Point to explicit input distinctions. A mention is not a verdict on tests."""
    import re
    home=Path(pkg)/'environment/workspace'
    def small(path,limit):
        try:
            if path.resolve()==path and path.is_file() and path.stat().st_size<=limit:
                return path.read_text(encoding='utf-8')
        except (OSError,ValueError,RuntimeError):
            pass
        return ''
    text=small(Path(pkg)/'instruction.md',262144)
    if not text:return []
    docs={'instruction.md':text}
    # A spec can be attached to a command in a subdirectory, not only in docs/.
    for rel in named_documents(text)[:16]:
        if (Path(rel).name.lower() not in (
                'readme.md','compatibility.md','format.md','gate.md','usage.md','report-schema.md',
                'install-plan.md','snapshot.md','journal.md') and not rel.startswith(('docs/','spec/')) and
            not re.fullmatch(r'[a-z0-9_][a-z0-9_-]*[-_](?:subset|format|contract|spec)\.md',Path(rel).name,re.I) and
            not re.fullmatch(r'(?:spec|specification|contract|protocol|incident|policy|conformance|profile|design)(?:[-_.][a-z0-9_-]+)?\.md',
                             Path(rel).name,re.I)):
            continue
        note=small(home/rel,131072)
        if note:docs['workspace/'+rel]=note
        if len(docs)>=5:break
    patterns=[
        (r'\b(?:checked|validated|verify|verified|required)\s+(?:only\s+)?(?:to\s+be|as)\s+(?:an?\s+)?JSON\s+integers?\b'
         r'[\s\S]{0,80}\b(?:ignored|recomput\w*|disregarded)\b',
         '分清仅验证类型的计数和限定取值的版本号。对前者改成负整数，核对结果仍由数据重算；'
         '对后者试合法集合之外的相邻值。布尔和小数按公开类型定义另验。'),
        (r'\boptional\s+(?:log\s+)?message\s+filters?\b|\bfilter(?:s|ing)?\s+log\s+records?\s+by\s+(?:their\s+)?message\b',
         '核实过滤是否提前触发消息格式化。用有可观察状态的参数，对照未启用过滤、等级排除、需要消息三条路径。'
         '若题意要求保留行为，比较上游真实调用者的输出和求值次数。'),
        (r'\b(?:input|source)\s+files?\s+(?:are|is|must\s+be)\s+never\s+(?:modified|overwritten)\b|'
         r'\b(?:never|must\s+not)\s+(?:modify|overwrite)\s+(?:the\s+)?input\s+files?\b',
         '核对输出与输入指向同一普通文件时能否保留输入。加入前置当前目录、经已存在的子目录再返回，'
         '以及合法覆盖另一个文件的对照。逐字相同与别名的错误码约定可能不同。'),
        (r'\b(?:root|directory)\s+(?:itself\s+)?(?:must|may|should)\s+not\s+be\s+(?:a\s+)?(?:symbolic\s+link|symlink)\b',
         '根目录自身有限制时，在私有临时树内对照带与不带尾部斜杠的目录链接。'
         '既核对校验结论也核对实际写入，另看真实目录及约定允许的祖先链接。'),
        (r'\b(?:summation\s+order|order\s+of\s+(?:additions?|summation|summing))\b[\s\S]{0,75}'
         r'\b(?:unspecified|not\s+(?:part|fixed|specified|guaranteed)|does\s+not\s+matter)\b',
         '汇总顺序不固定。用可精确表示的大数、相反数和小量重排及拆分输入，核对合计与均值。'
         '按独立真值和约定容差比较，不能只与同序逐项累加的参考值比较。'),
        (r'\b(?:both|two|several|multiple|all)\s+(?:static\s+)?(?:archives|libraries|binaries)\s+from\s+(?:the\s+)?same\s+sources?\b',
         '若逐文件增加源码标记，核实标记在统一编译时不会重名。对照独立编译和合法合并编译，'
         '两者都应能验证真实来源，另对照缺失源码的产物。'),
        (r'\bJSON\s+is\s+(?:invalid|malformed)\b|\b(?:invalid|malformed)\s+JSON\b[\s\S]{0,95}'
         r'\b(?:entries|record|malformed|attempts?|session|continue)\b',
         '核实严格 JSON 与默认宽松解析的差异。对照注释、无效转义、无效编码和合法双转义。'
         '逐条处理时混入好件，既查错误报告也查副作用及后续好件，保留明确允许的扩展。'),
        (r'\b(?:presentation|layout|formatting)[- ]only\s+(?:changes?|differences?)\b|'
         r'\b(?:layout|spacing|formatting|presentation)\s+(?:can|may)\s+(?:change|vary)\b',
         '若明确允许展示变化，保留指定行、计数、数据和退出状态，只改变其余空白或布局。'
         '先让参考测试套件对照两者，再核实真正的数据错误仍可识别。公开要求字节一致的字段不变。'),
        (r'\b(?:compound[- ]key\s+truncation|(?:later|subsequent)\s+component(?:\x27s)?\s+field\s+is\s+(?:absent|missing))\b',
         '复合键允许截断时，检查缺少后续字段的记录。让另一个字段恰与检索值相同再换一个值，'
         '按独立结果对照精确查询、范围上下界和反向遍历，检查重复与漏行。'),
        (r'\b(?:per[- ](?:client|entry|customer)|individual)\s+error\s+codes?\b|'
         r'\b(?:client|customer|item|entry)\s+errors?\b[\s\S]{0,100}\bbatch\b',
         '批量输入的标识本身可能暗示预期类别。以被测程序实际身份核对清单键值和配套目录。'
         '若只是验收内部命名，换无含义的标识并同步引用，确认按客户对账的业务结果一致。'
         '不要改动有真实业务含义的名称。'),
        (r'\b(?:text|output|file[- ]like)\s+(?:stream|object)\b[\s\S]{0,135}?\bwrite\b[\s\S]{0,55}?\bflush\b',
         '公开的输出流协议未必要求对象可哈希。对照自定义的可写流与仅禁用哈希的等价流，'
         '观察更新、写入及关闭。若不同流应独立，分别验证两个内容相等的对象与同一对象的重复使用。'),
        (r'\b(?:(?:old|previous|stale|earlier)\s+(?:green|successful?|passing)\s+report|'
         r'(?:green|successful?|passing)\s+report\s+(?:behind|from an earlier run))\b',
         '要求失败时不遗留旧成功报告。用普通用户先生成一次真实绿报，再让输入失效。'
         '分别对照父目录可写以及父目录不可删改、原有普通自有文件仍可安全更新的情况。'
         '保护源输入、无关文件与链接，明确区分无法写入与没有正确清理。'),
        (r'\b(?:no\s+output\s+files?\s+(?:are|may be|should be|is)\s+(?:written|created)|'
         r'(?:without|before)\s+writing\s+(?:any\s+)?(?:output|files?))\b',
         '核实失败后的输出约定。先放一个合法条目，再让后续条目失败，并倒置顺序对照。'
         '区分本次已写入的残留物、上一次的同名结果和原有无关文件。仅按公开要求判断是否应保留。'),
        (r'\b(?:mode|permissions?)\s+0?755\b[\s\S]{0,96}?\b0?644\b',
         '明确约定目录与文件权限。按普通用户在相同新目录分别用宽松和更严格的 umask 运行，'
         '核对最终模式、路径和内容是否符合公开承诺。'),
        (r'\b(?:statuscode\s*\(\s*\)\s*int|(?:custom|user[- ]defined)\s+go\s+error)\b',
         '若公开接口接受自定义 Go 错误，核对调用方能否传入合法但不可比较的值类型。'
         '对照具名切片的值接收器和指针接收器，检查所有入口的状态、包装和原值保留。'
         '直接比较两个 error 接口可能触发 panic。仅测试公开承诺。'),
        (r'\b(?:not\s+valid|invalid|malformed|non[- ]|strict(?:ly)?)\s*utf[- ]?8\b',
         '明确约定非法字节时，逐类检查入口，包括可选配置。合法多字节内容和只产生解码错误的输入应分开。'
         '核实退出码、报告和原文件状态，避免只捕获语法错误却遗漏解码错误。'),
        (r'(?:\b[\w.-]+[\x60*]*\s*(?:↔|<->)\s*[\x60*]*[\w.-]+\b|\b(?:in\s+)?both\s+directions\b)',
         '公开的双向行为要分别验证。固定一个方向，只让反方向产生真实差异，再交换方向。'
         '多组转换共用入口时按组检查，避免一个方向通过就给整组分。'),
        (r'\b(?:no|omit[s]?|exclude[s]?|remove[s]?|except)\s+(?:the\s+)?[\x60*]*host[\x60*]*\s+(?:entry|header|key)\b',
         '明确区分请求的主机字段和普通头部。用公开允许的同值、大小写变化及其他名称相近的普通头，'
         '核实输入、观察程序和参考解中的键、值、次数都符合约定。'),
        (r'\b(?:takes?\s+precedence\s+over|has\s+priority\s+over|overrides?)\s+(?:an?\s+)?'
         r'(?:(?:build|run|compile|test|runtime|setup|infrastructure|execution|behaviou?ral)[/\s-]+){1,3}(?:errors?|failures?)\b',
         '公开约定多种失败同时发生时的优先顺序。先分开验证，再让一个独立步骤无法启动、另一个出现真实行为错误。'
         '核对未受影响的步骤是否仍按要求执行，检查逐项记录与最终退出状态。'),
        (r'\b(?:empty\s+(?:request\s+)?body|content[-_ ]?length)\b[\s\S]{0,800}\b(?:json|decode)\b',
         '明确区分空请求和解码失败时，用实际客户端核对空主体、非空却没有值的主体和可解码值。'
         '比较接收端看到的长度、解码器返回值、目标值和最终状态。读取到结尾不一定表示请求主体为空。'),
        (r'\b(?:replac(?:ing|es?)|overwrit(?:ing|es?))\s+(?:(?:any|the|an?|all)\s+)?'
         r'(?:(?:earlier|prior|existing|old|previous|stale|last)\s+){1,2}(?:success(?:ful)?\s+)?reports?\b',
         '公开约定替换先前报告。先留下一份真实成功报告，再以普通用户只改变现有输入的可读性。'
         '再用一个能编译但在单项执行时异常退出的版本和一个构建失败的版本，核查报告属于本轮，'
         '区分实际检查与无法启动。仅在任务接受源码变更时做构建对照。恢复后验证正常路径。'),
        (r'\b(?:untyped\s+values?|dynamic(?:ally[- ]typed)?\s+values?)\b[\s\S]{0,500}'
         r'(?:\bequal\b|\bcompar(?:e|ison)\b)',
         '按解码所得的动态值比较时，先用两份完全相同的配置验证自反性。核对解码器可能产生的扩展类型，'
         '再独立只改其中一个值。以公开支持的输入范围为准。'),
        (r'\b(?:short[-\s]+writes?|io\.ErrShortWrite)\b',
         '若要求报告短写，请分清单次写入的返回值与最终输出是否完整。用相同内容比较缓冲与直接写入，'
         '记录只接收部分字节后能继续写完、后续报错和一次写完的结果。按公开约定核查错误链，'
         '不要把实现的缓冲大小、拆分次数或传输顺序写进判据。'),
        (r'\b(?:positive\s+[\x60*]*delay|(?:before|after)\s+(?:the\s+|its\s+)?[\x60*]*delay\s+(?:has\s+)?elapse[ds])\b',
         '若公开行为区分延迟前后，独立核查正延迟产生的实际影响。用可控时钟对照忽略延迟的实现，'
         '覆盖提前结束与延迟生效后的可见结果。只依靠默认状态的用例可能不能区分两种实现。'),
        (r'\b(?:JSON|XML|binary|text|CSV|YAML)\b[^\n.]{0,85}\b(?:XML|JSON|binary|CSV|YAML)\s+'
         r'(?:archives?|formats?|encodings?|serializers?)\b',
         '若要求支持多种格式，在相同行为下分别选择不同的归档格式。独立地删去一种格式的全部检查，'
         '对照只在该格式出错的实际读写，防止三个格式的共同故障代替了第四个。'),
        (r"\b(?:do\s+not|don['’]t|must\s+not|never)\s+(?:remove|delete)\s+(?:any\s+)?(?:the\s+)?"
         r"(?:upstream|original|existing|tracked)\s+(?:project\s+)?files\b",
         '区分保留文件与逐字节冻结文件。对未禁止编辑的普通说明文档，仅在末尾增加有效的安装说明，'
         '对照删除文件、改变受保护的许可文字或削弱现有断言。不要对允许编辑的文件要求原始摘要。'),
        (r'\b(?:hook[- ]returned|returned\s+by\s+(?:the\s+)?hook|(?:logger|callback)\s+wrapper)\b',
         '若包装器须观察调用，对称核查专用入口与通用入口。分别让包装器只覆盖其中一个公开入口，'
         '核实每次实际调用的入口、接收者和次数。'),
        (r'\b(?:structs?|types?|functions?|classes|interfaces?)\s+(?:must\s+|should\s+)?'
         r'(?:keep|retain|preserve)\s+(?:their|its|the)\s+(?:(?:existing|current|public|original)\s+){0,3}names?\b|'
         r'\bpublic\s+(?:type|class|function|struct|interface)\s+names?\b',
         '明确保留公开名称。让外部使用者直接导入每个承诺的名字，尤其是通常通过返回值推断的类型。'
         '对照保留同名导出的合法重构与只剩内部名称的版本。'),
        (r'\bpkg-config\b[\s\S]{0,480}(?:\bshared\s+librar(?:y|ies)\b|\bSONAME\b|\.so\b)|'
         r'(?:\bshared\s+librar(?:y|ies)\b|\bSONAME\b|\.so\b)[\s\S]{0,480}\bpkg-config\b',
         '用搬移后的真实消费者验证链接。区分必须存在的链接器文件名与公开要求的参数格式。'
         '未限定参数拼写时，对照按库名、精确共享对象名和可重定位路径链接的有效形式。'
         '还要考虑编译器将单项或组合选项转发给链接器。用链接、实际加载与重定位结果判断，不能仅查某个标志。'),
        (r'\b(?:requests?|responses?)\s+(?:must|should|need to)\s+be\s+(?:routed|handled|processed)'
         r'[^.\n]{0,112}\b(?:bound|rendered|decoded|encoded)\b',
         '公开约定指定了多个请求处理环节。只保留真实框架的服务入口，核实任一必需环节被前置处理截走时能否分辨。'
         '对照从不同合法入口完成同一行为的版本，勿以返回类型或注册数量代替对实际请求的验证。'),
        (r'(?m:^[ \t]*impl(?:\s*<[^>\n]+>)?\s+(?:(?:crate|self|super)::)?[A-Za-z_]\w*(?:<[^>\n]+>)?\s*\{)',
         '公开材料含 Rust 固有实现。检验格式等价的限定类型路径和局部借用别名。核实下游实际调用链，'
         '不要假设实现头、接收者与转发语句都采用同一种写法。'),
        (r'\b(?:iterat(?:ion|or)\s+(?:results?|values?|output)|values?\s+(?:produced|yielded)\s+by\s+iterat\w+)\b',
         '有迭代结果约定。先固定元素数量和进度统计，独立改变元素的实际内容或顺序。'
         '若公开约定包含禁用模式，核实该模式是否还应返回原始元素。'),
        (r'\bASCII[-\s]+(?:letter\s+)?(?:case(?:less|[-\s]+insensitive(?:ly)?)?|fold(?:ing)?)\b|'
         r'\b(?:ignor(?:e|es|ing)|regardless of)\s+(?:the\s+)?case\s+(?:of|for)\s+ASCII\b|'
         r'\bcase[-\s]+insensitive\s+(?:for\s+)?[\[(]?ASCII\b',
         '只允许 ASCII 大小写折叠时，确认是否允许非 ASCII 原始键。若允许，对照只在完整 Unicode '
         '折叠下才相等的两个键，并查合法匹配和无匹配，避免错改或误报冲突。'),
        (r'\b(?:float(?:ing)?[-\s]point|double|decimal)\s+(?:field|value|number)s?\b|'
         r'\b(?:equal|compar\w+)\s+(?:by|as)\s+(?:number|numeric value)s?\b',
         '有数值比较约定。先用独立读者复核整值浮点数、零和非整数能否往返，再对照值确实变化的情况。'
         '区分格式、类型与数值，按各方向的公开约定判断，勿让中间格式的类型替代真实数据。'),
        (r'\b(?:no|a|an|any)\s+usable\s+(?:(?:C(?:\+\+)?|Rust|Go|Java)\s+)?(?:compiler|toolchain|runtime)\b',
         '工具是否可用需要实际确认。区分没有工具、命令存在但无法处理最小合法输入、工具可用但目标构建失败。'
         '按约定核对原因与退出状态。'),
        (r'\b(?:multiple|both|all|several|across|two|more than one)\s+(?:input\s+)?roots?\b|'
         r'\b(?:sum|total)s?\b[^\n.]{0,62}\ball\s+(?:paths?|arguments?|directories|operands)\b',
         '多根输入可能改变合计。核对分别有独立贡献的两个参数，只处理第一个时应能发现缺项。'
         '若公开规则还要求跨根去重，另查共享对象的贡献仍只记一次。'),
        (r'\b(?:cp|copy)\b[\x60* ]{0,6}(?:and|or|/|,|&)\s*[\x60*]*\b(?:mv|move)\b|'
         r'\b(?:mv|move)\b[\x60* ]{0,6}(?:and|or|/|,|&)\s*[\x60*]*\b(?:cp|copy)\b',
         '复制和移动有独立约定。只让其中一项在约定条件下出错，另一项保持正确，再交换二者。'
         '分别检查错误和源、目标内容是否符合公开承诺。'),
        (r'\b(?:readable|retrievable|visible|available)\s+(?:immediately\s+)?afterwards?\b|'
         r'\b(?:later|subsequent|following|next)\s+[\x60*]*(?:GET\s+/|lookup\b|read\b)'
         r'[^.\n]{0,135}\b(?:returns?|finds?|shows?|must|yields?)\b|'
         r'\b(?:read|fetch|retrieve)\s+(?:the\s+)?(?:new|created|updated|stored|same)\s+'
         r'(?:item|record|resource|object|value|data)\s+(?:back|by|using)\b',
         '有后续读取约定。先让写入应答保持正确，只让后续读取缺少刚写入的内容，'
         '核实能否发现变化。若要求自动检查，省掉回读而保留首个应答检查的版本应被识别。'),
        (r'\b(?:with[_-]main|(?:shared|common)\s+(?:main|entry\s+point)|'
         r'(?:define|supply|provide)s?\s+(?:its|their)\s+own\s+[\x60*]*main)\b',
         '按每个条目的实际依赖核对执行。试一组不依赖共享入口的程序，再让共享入口单独编译失败，'
         '核实其余独立项仍按约定执行和报告。检查无效清单与合法失败各自的返回值。'),
        (r'\b(?:merge|concatenate|combine)\s+(?:the\s+)?(?:(?:input|multiple|several|valid)\s+)?archives?\b|'
         r'\b(?:merge|combine)\s+--output\b|\brecord\s+count.{0,32}\bat\s+most\s+[0-9]',
         '区分每个输入的限制和写入后整体的格式限制。让单个输入都合规，合计值分别在上限和超出上限。'
         '若报告成功，用公开读取入口重新消费输出并检查顺序与内容。若已明确限定合计范围，只核验适用输入。'),
        (r'\b(?:has|with|provides?|offers?|preserves?)\s+(?:the\s+)?(?:same\s+)?deep[- ]copy\s+'
         r'(?:guarantees?|semantics|behaviou?r)|\b(?:reset|overwrite|replace)\s+(?:vs\.?|versus|or)\s+merge\b',
         '区分共享语义和独立入口。用已有数据分别经过覆盖、合并或复制，并在调用后改动嵌套内容。'
         '逐一拿掉一项公开操作的测试或只改变该操作的行为，核实其余相邻操作不能代替它得分。'),
        (r'\b(?:(?:clean(?:s|ed)?\s+up|remov(?:e[sd]?|ing)|delet(?:e[sd]?|ing))\s+'
         r'(?:(?:all|the|its|any|own|their)\s+){0,3}(?:temp(?:orary)?|scratch)\s+(?:files?|director(?:y|ies)|artifacts?)|'
         r'(?:removed|deleted|cleaned\s+up)\s+(?:before|when|on)\s+(?:(?:the|its)\s+)?(?:\w+\s+)?exits?)\b',
         '用专用临时目录对照正常和出错退出，进程结束后核对实际残留和原有文件。'
         '直接结束进程可能跳过延迟清理。只检查明确要求清理的范围，区分允许保留的缓存。'),
        (r'\b(?:cannot\s+be\s+(?:evaluated|imported)|(?:import|load)\s+failure\s+'
         r'(?:is|means|returns)|unable\s+to\s+(?:import|evaluate))\b',
         '分清无法评测与可执行但结果错误。分别核实目录缺失、组件存在却加载失败和成功加载后的业务退化。'
         '对照进程状态、报告类别与实际失败所在的区域，检查是否把不同故障都报到同一项。'),
        (r'\b(?:allow[\x60*]*\s+(?:header|listing)|header\s+[\x60*]*allow[\x60*]*\s+'
         r'(?:lists?|listing|containing))\b',
         '对照只注册了不同方法的两条路径，核实允许方法集合随路径变化。'
         '比较公开约定的预检和不支持的方法，避免只查必须出现的一项，忽略并未注册的多余方法。'),
        (r'\b(?:no\s+value\s+was\s+captured|empty\s+(?:capture|path\s+parameter)|'
         r'(?:captured|capture)\s+(?:an?\s+)?empty\s+string)\b',
         '分别调用未捕获、捕获空串和有内容的三种路径，核实回退值在何种条件下生效。'
         '用独立调用端查看实际取值，避免把空串直接当成缺失。'),
        (r'\b(?:warnings?\s+as\s+errors?|(?:treat|turn)\s+warnings?\s+(?:as|into)\s+errors?)\b'
         r'[\s\S]{0,156}?\b(?:configurations?|profiles?|variants?|modes?|matrix)\b|'
         r'\b(?:configurations?|profiles?|variants?|modes?|matrix)\b'
         r'[\s\S]{0,156}?(?:-Werror\b|\bwarnings?\s+as\s+errors?\b)',
         '验证编译矩阵时，分别触发只影响一个配置的故障，包含不传额外开关的默认模式。'
         '对照省略该次编译却报告成功的实现和等价编译方式，确认其他配置的成功不能掩盖漏跑。'),
        (r'\b(?:walk|scan|traverse)\b[^\n]{0,80}\brecursively\b|\brecursiv(?:e|ely)\s+(?:directory\s+)?'
         r'(?:walk|comparison|scan|compare|traversal)\b',
         '递归处理目录时，区分参数自身指向的目录和树中的链接。取同一个非空目录，'
         '比较直接路径、公开允许的目录入口以及同一路径末尾加点的结果。用可见差异排除未读取任何文件却通过。'),
        (r'\b(?:at most (?:one|1)|a single|more than (?:one|1)|only one)\s+(?:yaml\s+)?documents?\b',
         '若限制文档数，核对解码出的值和输入里的文档数量是否一一对应。'
         '对照合法空文件、单个文档和后续不含值的额外文档，按公开约定判断，留意只读取首项的实现。'),
        (r'\b(?:missing\s*,\s*blank|blank\s+or\s+non[- ]?string|'
         r'non[- ]?blank\s+(?:strings?|fields?|identifiers?|values?))\b',
         '明确禁止空白字段时，先添加一条合法数据，再单独将其中的字段改成空串、纯空白、非字符串或省略。'
         '核对实际处理结果、错误分类和退出状态，区别类型正确与内容合规。'),
        (r'\b(?:files?|inputs?|paths?)\b[^\n]{0,100}\b(?:opened|checked|validated)\s+before\s+'
         r'(?:any\s+)?(?:processing|reading|output)\b|'
         r'\b(?:missing|unreadable)\b[\s\S]{0,80}\bdirector(?:y|ies)\b[\s\S]{0,64}\b(?:no|without)\s+(?:report|output)\b',
         '明确承诺先检查全部输入时，以会产生输出的正常输入开头，后续再放异常路径，交换顺序。'
         '目录可能成功打开，到读取时才失败。比较目录、缺失或不可读的普通文件，核对退出码、'
         '已写字节和留下的文件。如果允许流式部分结果，按该处约定判断。'),
        (r'\b(?:affected|offending|problematic)\s+(?:file\s+)?paths?\b|'
         r'\bdiagnostics?\b[^\n]{0,100}\b(?:names?|includes?|identif(?:y|ies))\b[^\n]{0,40}\bpath\b',
         '同类诊断采用一致的路径范围。若公开文字只要求指明受影响的对象，先核实整个目录和具体成员'
         '何时都能准确定位。比较带空格、相对与绝对路径，区分真正指向错误对象和只在附加文字中提到文件名。'),
        (r'\bfeatures?\b[^\n]{0,100}\bforward(?:s|ing|ed)?\b|'
         r'\bforward(?:s|ing|ed)?\b[^\n]{0,100}\bfeatures?\b',
         '若要求特性转发，按解析出的实际依赖核对开关。对照通过中间特性间接转发和真正遗漏转发的实现，'
         '分别用独立消费者检查默认、禁用和显式启用状态，避免只查清单第一层的字符串。'),
        (r'\b(?:proto2|proto3|protobuf)\b|\bscalar types?\b[\s\S]{0,80}\b(?:double|float)\b',
         '若公开格式支持多种标量和默认值，核对每类值的合法写法，不要只试整数。'
         '分清合法且兼容、合法但不兼容、输入本身无效。若含保留标识，核实编号与名称冲突。'),
        (r'\b(?:bad arguments?|invalid (?:command[- ]line )?(?:arguments?|flags?)|unusable flags?|'
         r'toolchain unavailable)\b[\s\S]{0,240}\breport\b|'
         r'\breport\b[\s\S]{0,200}\b(?:invalid arguments?|unusable flags?|toolchain unavailable)\b',
         '命令在参数解析或工具启动时就可能失败。先用真实成功报告作为旧文件，再仅改变一个参数或工具条件。'
         '核对退出码及报告应更新、清除或保留的公开约定。避免把环境错误和业务失败混为一类。'),
        (r'\bunittest\b',
         '测试执行时区分可选平台跳过与整组没有运行。若约定允许，给合格测试加一个按平台跳过的额外断言，'
         '比较原实现和等价实现。再核实全部跳过、核心行为漏掉和真实失败，勿只匹配终端末行。'),
        (r'\bcargo\s+(?:\+[A-Za-z0-9._-]+\s+)?test\b',
         '若要求执行已有测试，核对实际用例身份和结果。对照多个集成测试共用一个入口的合规组织方式，'
         '分清合并目标与丢失用例，不把源码文件名直接当作唯一执行目标。'),
        (r'\berrors\.(?:Is|As)\b|\b(?:preserve|propagate|wrap)\s+the\s+(?:original|underlying)\s+error\b',
         '明确要求保留错误身份。对照包装原错误与丢失原因只返回同类错误的实现。'
         '若任务要求补测试，检查去掉错误身份断言后，测试还能否发现这种真实差异。'),
        (r'\b(?:status\s+(?:carried|returned|reported)\s+by|statuscode\(\)\s+int|decoder errors?)\b',
         '错误的处理可能取决于来源。让同一种带状态的错误分别从不同的公开入口产生，'
         '从原有调用方比较状态码、错误原因和外层响应。不要把一个入口的透传规则套到所有入口。'),
        (r'\b(?:output file cannot be (?:opened or )?written|(?:write|writing|output) (?:errors?|failures?)|failed to write)\b',
         '涉及写入失败。区分打开失败和文件已打开后写入失败。'
         '用小输出核对刷新、关闭失败时的退出状态、成功消息与部分产物，避免只检查大文件。'),
        (r'\b(?:(?:visit|key|iteration|traversal|enumeration|insertion)\s+order|'
         r'order\s+of\s+(?:(?:the|object)\s+)?(?:keys|iteration|visits|entries|traversal))\b',
         '区分遍历与序列化顺序。若分别承诺，保持内容和序列化结果不变，只改变遍历顺序，再验证遗漏这项检查的测试能否被识别。'
         '若顺序未约定，不要限制等价实现。'),
        (r'\b(?:store|database|file)\s+(?:written|created|initialized|produced)\s+by\b|'
         r'\b(?:invalid|malformed|corrupt(?:ed)?)\s+(?:store|database)\b|\bstore_invalid\b',
         '若要求只接受本工具创建的存储，使用独立临时副本。分别读取有效的空存储、截断内容、格式正确的无关文档和公开输出文件。'
         '核实读写两类命令的错误状态，失败后原文件内容保持不变。不要依赖私有字节布局，观察程序与参考一致仍要核对公开约定。'),
        (r'(?:(?-i:\bCC\b)[\s\S]{0,80}\b(?:PREFIX|CFLAGS)\b|(?-i:\bPREFIX\b)[\s\S]{0,80}(?-i:\bCFLAGS\b))',
         '按真实编译链与安装产物检查工具覆盖。对照先写临时目标再改名、编译器支持的等价参数和含空格的安装目录。'
         '归档成员名不一定等于编译时的输出名。以最终安装产物为准，核实忽略编译器或编译选项的情况。'),
        (r'\b(?:[0-9]+[- ]bytes?\s+)?(?:[\x60"\x27]?ascii[\x60"\x27]?(?:[- ]only)?|'
         r'printable\s+ascii)\s+(?:identifier|tag|chunk\s+(?:name|id)|field\s+name)s?\b',
         '若公开格式限制标识的字符范围，只改变合法记录的一个字节，分别核对已知和未知记录的处理，'
         '并检查错误时原输出文件是否保留。即使观察程序与参考解一致，也需按公开约定独立核实。'),
        (r'\b(?:raw|unescaped|literal)\s+utf-?8\s+(?:for|of)\s+non[- ]?ascii\b|'
         r'\bnon[- ]?ascii\s+(?:characters?|text)\s+(?:must\s+|should\s+)?(?:remain|be)\s+(?:literal|unescaped)\b',
         '明确约定非 ASCII 原始字节时，检查编码器是否额外转义分隔字符。'
         '对照真正的字符和表示转义拼写的普通字符串，兼查解析值和输出字节。若只约定解析语义，避免限制等价编码。'),
        (r'\bboth\s+(?:the\s+)?(?:candidate|baseline|pinned)[- ]headers?\s+and\s+'
         r'(?:the\s+)?(?:baseline|candidate|pinned)[- ]headers?\s+(?:probe\s+)?(?:binaries|programs|tests)\b|'
         r'\b(?:candidate|baseline)[- ]headers?\b.{0,64}\b(?:both|each)\s+(?:must\s+)?run\b',
         '候选头文件和基准头文件可能给出不同结果。分别只改一侧可见的行为，核实双方的消费程序都执行过，'
         '而且任何一侧的异常都能独立改变结论。'),
        (r'\b(?:when|if)\s+no\s+(?:path|file|directory|positional)\s+arguments?\s+(?:is|are)\b|'
         r'\bwithout\s+[\x60"\x27]?-{1,2}[a-z0-9][a-z0-9_-]*[\x60"\x27]?[,\s]+(?:the|it|a|an|use)\b',
         '把省略参数的行为和显式模式分开。只破坏其中一条路径，核查门禁能否独立识别。'
         '若依赖默认位置，比较不传参数和显式指定默认位置的真实效果。'),
        (r'\b(?:builds?|compile[sd]?)\s+and\s+(?:runs?|execute[sd]?)\s+(?:the\s+)?(?:samples?|examples?|tests?)\b',
         '若只要求编译运行，检查切换报告格式后能否按真实执行结果验收。'
         '对照漏跑、失败和仅打印成功摘要，核实执行的用例和退出状态。'),
        (r'\bstatic[- ]assets?\b[\s\S]{0,180}\b(?:links?|manifest|pages?|render(?:ed|ing)?)\b|'
         r'\b(?:links?|pages?|rendered)\b[\s\S]{0,152}\bstatic[- ]assets?\b',
         '若发布规则面向所有页面，检查直接复制到发布目录的页面及其依赖。'
         '区分参与发布的文件与未使用的源文件，并观察错误后现有产物。'),
        (r'\b(?:first|last)\s+comma[- ]separated\s+(?:value|entry|item|address)\b',
         '分隔规则可能与现成库的默认行为不同。对照有无可选空白的多项输入，'
         '核实真正被选中的值及其在所有公开输出中的含义。'),
        (r'\b(?:gzip|deflate|compressed\s+(?:data|body|response))\s+'
         r'(?:(?:is|must\s+be|will\s+be|should\s+be|always)\s+){1,2}(?:smaller|shorter)\b',
         '压缩后的字节数未必更少。用短内容和不同合法压缩参数核实解码行为并检查公开约定是否可行。'
         '除非产品确有明确的长度要求，不要把单个样例的压缩率当成通用判据。'),
        (r'\b(?:explicitly\s+(?:named|listed|specified|provided)|explicit)\s+'
         r'(?:files?|paths?)\s+(?:are|must|should|take|will|may)\b',
         '逐一处理显式文件名时，核查以短横线开头的合法相对路径与普通路径混用。'
         '若入口是库函数，观察返回值、进程存活和公开的静默要求，确保数据没有被误作命令行选项。'
         '对照直接点名和目录搜索。选择会被默认规则忽略的普通文件，按公开约定核对两种方式。'
         '若需报告不可读路径，降权后分开核实无法读取的文件和无法枚举的目录。'),
        (r'(?:--(?:project-|work-|job-)?root\b|\b(?:job|project|override)\s+root\s+directory\b)',
         '核对可选根目录与固定项目文件的边界。换一个只含必要输入的作业目录，'
         '在不复制整个项目的情况下完成后续步骤，检查固定来源、相对路径和写入位置。'),
        (r'\b(?:null\s+(?:deletion|removes?|deletes?)|empty\s+(?:mapping|sequence)\s+is\s+(?:written|encoded)|'
         r'null\s+(?:in|on)\s+[^.\n]{1,60}\s+(?:removes?|deletes?)\s+(?:a|the|an)\s+key)\b',
         '区分不存在、空容器与显式空值。覆盖嵌套结构里删去不存在的键或最后一项，再读回结果并继续合并，'
         '按公开规则验证保留和删除的状态。'),
        (r'\b(?:route\s+takes?\s+precedence|routes?\s+are\s+matched\s+per\s+(?:request\s+)?method|'
         r'route\s+selection[^\w\n]{0,8}\s+(?:\d+[.)]\s+)?[\x60]?(?:use|group)[\x60]?\s+middleware)\b',
         '核对注册顺序与实际匹配优先级。把专用处理器与通用处理器的注册顺序对调，'
         '在公开约定的处理阶段分别观察已选择的路径、参数和最终分发结果。'),
        (r'\b(?:must\s+not\s+import[\s\S]{0,96}third[- ]party\s+modules?|'
         r'(?:without|no)\s+(?:any\s+)?(?:new\s+)?third[- ]party\s+(?:modules?|dependencies))\b',
         '区分同模块内部拆分与第三方依赖。按构建后的真实模块归属和依赖图复核，'
         '把同一个辅助函数换到项目内另一处合法位置，确认没有误扣。另检查经包装引入禁止依赖的情况。'),
        (r'\b(?:single[- ]line\s+JSON\s+(?:objects?|records?)|'
         r'(?:(?:one|an?|single|exactly one)\s+)?JSON\s+(?:objects?|records?|values?)\s+'
         r'(?:(?:per|on\s+each|on\s+one)\s+(?:non[- ]?empty\s+)?line|for\s+each\s+line)|'
         r'each\s+(?:non[- ]?empty\s+)?line\s+(?:is|contains|holds|must\s+(?:be|contain))\s+'
         r'(?:(?:exactly\s+)?(?:one|an?|single)\s+)?JSON\s+(?:object|record|value))\b',
         '每行作为独立记录核验。仅在约定一行一项时，分别试同一行的第二项、无效尾部、允许的空白及下一行的合法数据。'
         '若字段按数值比较，检查等值写法，分清布尔值与数字。单次解码成功不保证该行已经读完。'),
        (r'\b(?:pip(?:3)?\s+install\s+(?:[^\n]{0,80}\s)?--no-index\b|'
         r'(?:build|install|produce|generate)s?\s+(?:(?:an?|the|python|binary|valid|source)\s+){0,4}wheel(?:s)?\b|'
         r'wheel\s+(?:backend|package|distribution|metadata)\b|\.dist-info/RECORD\b)',
         '若构建会产出 Python 发行包，请从新产物独立读回文件清单。对照实际文件和可解析的元数据，'
         '核实 RECORD 已填字节数，允许规范许可的留空。移开源码后用标准库和真实入口复验交付，兼容其他合规后端。'),
        (r'\b(?:malformed|invalid|truncated)\s+(?:value|event|record|item|input)\b'
         r'[\s\S]{0,160}\b(?:stop|end|terminate|abort)s?\s+(?:only\s+)?(?:the|this|that|one|its|a)\s+'
         r'(?:current\s+)?(?:feed|stream|file|batch)\b',
         '分清单路输入错误与整个作业失败。合法首条之后，在选中与未选中的字段分别加入坏值，再接合法记录和独立输入。'
         '实测已产出的记录、停止点、其他输入、整份报告和退出状态。'),
        (r'\b(?:file[ -]?names?|stems?|basenames?)\b[^\n.]{0,20}'
         r'(?:\(\s*)?(?:equivalently|equivalent\s+to|the\s+same\s+(?:as|order))\b'
         r'[^.\n]{0,60}\b(?:stems?|file[ -]?names?|basenames?)\b',
         '核实完整文件名与去掉扩展名后的排序是否相同。试用前缀相同且后接标点的合法名称，'
         '按各输出字段的实际值独立排序，再让下一步直接读取本次产物。'),
        (r'\b(?:reduced\s+(?:numerator|denominator)|(?:numerator|denominator)[^\n.]{0,80}\bafter\s+'
         r'(?:reduction|cancellation|simplification)|lowest\s+terms)\b[^.]{0,120}'
         r'\b(?:in\s+range|fit|bounds?|limits?|overflow|representable|exceed)\b',
         '数值范围与约分顺序有关。核对恰好在边界、约分后才回到范围、约分后仍然越界的输入。'
         '用独立的精确值对照每个公开运算的结果。区分输入字面量限制、约定的中间结果和实现内部临时量。'
         '不要把实现内部的表示范围当成公开条件。'),
        (r'(?:\x60[a-z_][\w.:]*(?:\([^)\n]{0,80}\))?\x60|\b(?:methods?|functions?|wrappers?|aliases|overloads?))\s+'
         r'(?:(?:is|are)\s+(?:an?\s+|the\s+)?(?:shorthands?\s+for|(?:convenience\s+)?wrappers?\s+(?:for|around)|'
         r'aliases\s+(?:of|for)|alias\s+(?:of|for)|(?:semantically\s+)?equivalent\s+to)|'
         r'(?:behaves?|works?)\s+(?:exactly\s+)?(?:like|as))\s+\x60[a-z_]',
         '公开约定多个入口等价。逐一直接调用通用入口和快捷入口，使用可区分的非默认参数。'
         '若有继承值或预设值，单独核实本次传入的值也到达了公开输出与所有约定的接收方。'
         '对照一处漏传参数的结果，不要求内部委托关系或特定实现。'),
        (r'(?<![\w-])--no-default-features\b|\bdefault[-_]features\s*=\s*false\b|'
         r'\b(?:each|single|individual|one)\s+(?:cargo\s+)?features?\s+(?:alone|independently|in isolation)\b',
         '若某个公开开关承诺带出其他能力，让独立使用方只开启这个开关并实际调用公开接口。'
         '不要额外启用应自动带出的依赖，防止默认选项或工作区合并掩盖漏接。'
         '仅看到依赖出现在构建清单中还不能证明接口可用。按公开约定核查别名和重导出。'),
        (r'\b(?:union\s+of\s+(?:all\s+)?(?:patterns?|selections?|paths?)|'
         r'(?:patterns?|paths?|selections?|lines?)\s+(?:are\s+)?(?:combined|merged)\s+(?:as|into)\s+(?:a\s+)?union)\b',
         '条件合并时，核对整体选中与更细条件重叠时的语义。分别验证单条条件、调换顺序、合法冗余和无效的子条件。'
         '若明确要求逐条有效，合并结果不能跳过无效条件。失败时按约定检查输出和已有文件。'),
        (r'\b(?:rollback|roll(?:s|ed|ing)?\s+back|restore[ds]?\s+(?:the\s+)?(?:captured|previous|prior|original)\s+state)\b'
         r'[\s\S]{0,240}\b(?:files?|entries|director(?:y|ies)|paths?|contents|permissions?|modes|links?)\b|'
         r'\b(?:files?|entries|director(?:y|ies)|paths?|contents|permissions?|modes|links?)\b[\s\S]{0,240}'
         r'\b(?:rollback|roll(?:s|ed|ing)?\s+back|restore[ds]?\s+(?:the\s+)?(?:captured|previous|prior|original)\s+state)\b',
         '文件操作承诺回滚时，在隔离的临时目录里以普通用户先完成一处有效变更，再触发后续失败。'
         '让父目录与已有文件具有不同写权限，确认第一步确实生效。核对错误和失败后的真实文件树，只比较明文要求的内容与属性。'),
        (r'\b(?:unreadable|cannot\s+be\s+(?:opened|read)|permission\s+denied|not\s+readable)\b',
         '区分不存在、目录和真实用户无权读取的普通文件。用与答题者相同的低权限用户验证两个方向，'
         '保证不可读样例确实触发错误，避免高权限测试进程仍能正常读取。'),
        (r'\b(?:working\s+directory|current\s+directory|relative\s+to\s+(?:the\s+)?cwd|'
         r'explicit(?:ly)?\s+(?:supplied|selected|files?|paths?))\b',
         '核对工作目录与显式选择路径的约定。用其他目录启动，对比单独点名文件和递归发现，'
         '包括被忽略目录下的合法文件，按公开规则比较路径、换行和诊断。'),
        (r'\b(?:build\s+from\s+source|rebuild(?:able|s)?|clean\s+build|(?:compile|build)\s+'
         r'(?:the\s+)?(?:binar(?:y|ies)|program|tool|executable)s?\s+from)\b',
         '若要求可从源码构建，在隔离的干净副本移走已生成文件和相关缓存，执行约定命令并运行新产物。'
         '检查旧产物尚可运行但源文件已经损坏的情况。'),
        (r'\b(?:invalid|malformed|strict|valid)\s+(?:UTF-8\s+)?JSON\b',
         '核对输入完整性。合法与畸形样例均覆盖首条、后续条目和非目标字段。留意数字拼写、转义、'
         '非标准空白、额外值与截断数据。多文档和单文档各按公开协议处理。'),
        (r'\b(?:original\s+(?:spelling|escaping|representation|bytes)|'
         r'(?:remain|kept?|preserv(?:e|ed))\s+(?:the\s+)?(?:original\s+)?(?:byte[- ]for[- ]byte|verbatim|spelling))\b',
         '分开检查解码值与公开要求保留的原始字节。以已经正确的输入做对照，修复有误数据时允许契约接受的等价表示。'),
        (r'\b(?:per\s+(?:call|operation|invocation)|in\s+(?:a\s+)?single\s+(?:call|operation))\b'
         r'[\s\S]{0,135}\b(?:limit|maximum|at\s+most|exceed|positions?)\b|'
         r'\b(?:limit|maximum|at\s+most|positions?)\b[\s\S]{0,135}\bper\s+(?:call|operation|invocation)\b',
         '明确一次调用的限额单位与累计范围。用恰好到达、多出一个、分在两层或多个步骤后超限的输入核对总量。'
         '先数清已有项、补齐部分与目标本身。核对拒绝时已发生的状态变化。'),
        (r'\b(?:nil\s+(?:message|pointer|receiver|interface)|(?:message|receiver|interface)\s+(?:is\s+)?nil)\b',
         '接口的空值与接口中有类型的空指针可能行为不同。按约定覆盖直接入口、包装入口、合法值和状态为 nil 的对象，核对错误与异常。'),
        (r'\b(?:first\s+(?:write|flush|response)|WriteHeader|http\.Flusher|'
         r'(?:repeated|second|multiple)\s+(?:greeting|HELLO|HELO|EHLO|flush))\b',
         '按同一连接的实际顺序观察。首个隐式动作可能已经确定响应状态，随后显式调用或重复问候不会自动替换先前结果。'
         '以公开契约和实际客户端观察核实。'),
        (r'\b(?:include|import)\b[\s\S]{0,90}\b(?:escap(?:e|ing)|autoescape|suffix|extension)\b|'
         r'\b(?:escap(?:e|ing)|autoescape|suffix|extension)\b[\s\S]{0,90}\b(?:include|import)\b',
         '核验嵌套模板使用不同后缀时的转义，分别从两种外层模板调用。依据公开说明判断策略取决于输入模板还是输出目标。'),
        (r'\b(?:watch(?:er)?s?|subscription)\b[\s\S]{0,120}\b(?:commit|transaction|delete|unrelated)\b',
         '验证订阅通知与事务最终状态。比较相关和无关写入，另看同一事务中新增又删除、批量撤销和失败回滚。'),
        (r'\b(?:RFC3339(?:Nano)?|ISO[- ]?8601)\b[\s\S]{0,132}\b(?:normaliz(?:ed|e)|convert(?:ed)?)\s+to\s+UTC\b',
         '把本地时间按时区转成 UTC 可能跨年。用年界两端及普通偏移核对归一后的可表示范围、最终序列化和错误分支。'),
        (r'\b(?:numeric\s+(?:pre[- ]?release\s+)?identifiers?\s+compare\s+numerically|'
         r'pre[- ]?release\s+(?:numbers?|identifiers?)\s+(?:are\s+)?(?:unbounded|arbitrarily\s+long))\b',
         '按数值比较标识符。区分受限的数字段和未声明长度上限的数字串，检查非常长的合法输入。'
         '参考实现和判据若共用整数转换，需用独立方式核对长度、数值次序和前导零。'),
        (r'\b(?:echo|mirror|repeat|reflect)(?:es|s)?\s+the\s+(?:exact\s+)?values?\s+'
         r'(?:received|passed|supplied|given)\s+(?:on|via|at|to)\s+the\s+command[- ]line\b',
         '报告须回显调用值。按实际命令行逐字段对照，在无处理结果、零会话或失败时也检查应产生的报告。'
         '一个同类型但不同的有效值能检验是否只查了类型或范围。'),
        (r'\b(?:a|each|every)\s+rejected\s+(?:attempt|operation|request)\b[^.]{0,116}\b(?:persist|record|increment|commit)s?\b',
         '拒绝可能有持久化副作用。核对缺少标识、合法标识配无效数据、连续拒绝以及后续成功，'
         '对照返回值与后续查询；若无身份就不能查找，须在公开契约说明。'),
        (r'\b(?:returned\s+by|provided\s+by)\s+(?:the\s+)?(?:hook|wrapper|callback)\s+is\s+(?:the\s+)?'
         r'(?:same\s+)?(?:object|instance|value)\s+returned\b',
         '钩子承诺对象身份。验证调用者收到的是否就是可兼容的包装对象，分别观察调用方法，避免总次数掩盖分派差异。'),
        (r'\b(?:snapshot\s+taken|remains\s+a\s+snapshot|snapshot\s+until)\b[^.]{0,160}\b(?:reloaded|reload|refreshed|refresh)\b',
         '列表和查询结果可能具有不同刷新时机。组合新增、删除、回退和手动重载，先核实快照何时能改变，再核对引用内容。'),
        (r'\b(?:malformed|invalid)\s+(?:batches|descriptors?|manifest|configuration)\b[^.]{0,100}\b(?:non-zero|error|fail)\b|'
         r'(?:\.json[\x60\x22\x27]*|\b(?:input\s+file|configuration\s+file|manifest|descriptor))\s+'
         r'(?:(?:is|must\s+be|contains?|must\s+contain)\s+)(?:(?:exactly|only)\s+)?'
         r'(?:(?:a|one|single|valid)\s+){1,3}JSON\s+(?:document|object|array|value)\b(?!\s+(?:per|on each)\b)',
         '若输入约定为单个 JSON 文档，先验证完整文档，不能仅解析首个值。'
         '同时检查尾部合法空白、额外值与未完成字符。每种读写模式都核对退出码、诊断和已有文件是否被覆盖。'
         '不把同一规则套用到合法的多条数据流。'),

        (r'\b(?:followed\s+by|end(?:s|ing)?\s+(?:in|with)|terminated\s+by)\s+'
         r'(?:(?:a|one|exactly|single|trailing|final|an|ascii)\s+){0,4}(?:newline|line\s+feed|LF)\b',
         '公开材料规定行结束符。检查真实输出字节，加入仅缺最后换行的对照。'
         '先解码、去除空白或拆行可能丢掉这一差异。不要额外限制未规定的 JSON 排版或键次序。'),
        (r'\b(?:each|every|all)\s+iterators?\b[\s\S]{0,132}\b(?:two\s+directions|both\s+ends|bidirectional|'
         r'from\s+the\s+back)\b',
         '公开材料对整个迭代器家族描述双向能力。逐一比对构造器、暴露的方法及方向和计数边界，'
         '尤其注意无界与带步长的类型。不要直接将有限区间的要求套用到全部类型。'),

        (r'\b(?:malformed|invalid)\s+(?:decimal|number|numeral)s?\b',
         '输入可能包含畸形数字。若协议允许小数，核对只有符号或小数点而无数字的输入，'
         '对照合法零值和有数字的写法，同时检查退出状态和应当缺席的报告。'),
        (r'\b(?:first\s+[\x60*]*(?:len|length|n)[\x60*]*\s+bytes?\b[\s\S]{0,80}\b(?:of|at)\b|'
         r'not\s+required\s+to\s+be\s+(?:nul|null)[- ]terminated)\b',
         '调用方指定字节长度。核实是否允许内嵌零字节，若允许，逐字节比较内容、实际长度和后续操作。'
         '有多个后端时输入相同的操作序列进行对照，不能只比较 C 字符串的可见前缀。'),
        (r'\b(?:leaves?|keeps?)\s+(?:the\s+)?(?:watch(?:er)?|channel)\s+open\b',
         '存在订阅和变化通知。核对未命中与命中时的无关提交，再提交真正影响查询结果的改动。'
         '同时观测通道和查询值，尤其关注原本缺失的键。'),
        (r'\b(?:static\s+(?:library|libraries|archive)s?\b[\s\S]{0,160}\b(?:system\s+roots?|sysroot)|'
         r'(?:system\s+roots?|sysroot)\b[\s\S]{0,160}\bstatic\s+(?:archive|library|libraries))\b',
         '静态库判据依赖系统根。若配置有作用域，分别用全局配置和优先级更高的目标配置选中同一路径，'
         '核对根内与根外的选择，并检查子进程所见配置和最终输出是否一致。'),
        (r'\btrailing\s+spaces?\s+(?:are\s+)?significant\b',
         '协议明确尾部空格有意义。对照字节表、说明文字和真实输入，核实空格的位置、数量及分隔符是否一致。'),

        (r'\b(?:reserved\s+ranges?\b[^\n]{0,40}\bclosed|'
         r'out[- ]of[- ]range\s+timestamps?\b|'
         r'(?:any|other)\s+(?:application|envelope)\s+fields?\b[^.]{0,100}\bignored)\b',
         '字段有极值、区间或忽略规则。核实恰好位于上下界及刚刚越界的输入，'
         '注意闭区间转换、时区归一和忽略字段被转成浮点数时的影响，按公开约定判定。'),
        (r'\b(?:character|element|byte)\s+count\b[\s\S]{0,256}?\b(?:no\s+|without\s+(?:a\s+)?)terminator\b',
         '二进制归档由计数指定长度。验证中间和最后一个元素为零且属于数据的情形，分别比对写出的字节、读回长度和内容。'
         '如有多种归档格式，逐种核对。'),
        (r'\b(?:anchor|epoch)\b[\x60\s]*(?:may|can)\s+be\s+any\s+(?:date|time|instant)\b',
         '锚点允许任意时间。核对相隔很远且各自合法的时间点，含反向顺序、边界和短间隔，'
         '防止单个时刻能表示但差值换算后溢出。'),
        (r'\b(?:if|when)\s+already\s+(?:started|active|running|open|closed)\b[^\n]{0,60}\breturn\b',
         '状态与参数有可能同时不合法。先从公开约定判断返回顺序，'
         '再用同一实例的重复调用核对状态、参数报错和可见副作用。'),
        (r'\b(?:bool(?:ean)?s?\s+(?:are\s+not|is\s+not|do\s+not\s+count\s+as|must\s+not\s+be)\s+(?:an?\s+)?integers?|'
         r'(?:integers?|int)\b[^.\n]{0,60}\b(?:except|exclud(?:es|e|ing)|not|no|reject)\s+bool(?:ean)?s?)\b',
         '整数与布尔输入有明确区分。用合法的 0 和 1 对照 false 和 true，实际调用接收输入的程序或过滤器，检查返回值与失败状态。'),
        (r'\b(?:must\s+be\s+(?:an?\s+)?(?:json\s+)?(?:object|array|string|integer)\s+(?:if|when)\s+(?:provided|present|specified)|'
         r'(?:if|when)\s+(?:provided|present|specified)[, \t]+(?:it\s+)?must\s+be\s+(?:an?\s+)?(?:json\s+)?(?:object|array|string|integer))\b',
         '可省略的字段在提供时有类型约束。按公开协议分别核对省略、合法空值和显式 null，区分命令行消息与编程接口的默认值。'),
        (r'\b(?:io\.(?:Reader|Writer)\b[^.]{0,135}\b(?:fail(?:s|ures?)?|errors?)|'
         r'(?:error|failure)\b[^.]{0,44}\bio\.(?:Reader|Writer)|io\.ErrShortWrite)\b',
         '存在流式读写错误约定。先核对未读写任何字节就失败的路径，再对照已经传输部分数据后的错误。'
         '读取时区分正常 EOF 和真正的读取错误。只核对题面约定的报错和保留原错误等可见行为。')]
    result=[]
    for rule,hint in patterns:
        locations=[]
        for name,value in docs.items():
            found=re.search(rule,value,re.I)
            if found:
                locations.append(name+' 第 '+str(1+value.count('\n',0,found.start()))+' 行')
        if locations:
            result.append('仅供复核。'+'、'.join(locations[:3])+'。'+hint+
                          '先确认参考实现满足约定，再检查只改该行为的普通业务样例。以公开语义为准，不新增题外要求。')
    return result


def tuple_fields(code,public):
    """Report a discarded element when the public contract names that tuple width.

    Only look at direct tuple unpacking in loops and embedded runner strings.
    The public contract and active pipeline determine which fields matter.
    """
    import re
    widths={int(m[1]) for m in re.finditer(r'\b([2-9])[- ]tuples?\b',public,re.I)}
    if not widths:return []
    results=set()
    def scan(value,offset,embedded):
        try:tree=ast.parse(value)
        except (ValueError,SyntaxError,RecursionError):return
        for node in ast.walk(tree):
            if isinstance(node,(ast.For,ast.comprehension)):
                target=node.target
                if isinstance(target,(ast.Tuple,ast.List)) and len(target.elts) in widths:
                    for index,field in enumerate(target.elts,1):
                        if isinstance(field,ast.Name) and field.id=='_':
                            results.add((offset+field.lineno,index))
            if not embedded and isinstance(node,ast.Constant) and isinstance(node.value,str):
                if 'for ' in node.value and ' in ' in node.value and len(node.value)<65536:
                    scan(node.value,node.lineno-1,True)
    scan(code,0,False)
    return sorted(results)


def paired_inputs(code):
    """Locate calls to a scenario checker with different labels and identical literal inputs."""
    try:tree=ast.parse(code)
    except (ValueError,SyntaxError,RecursionError):return []
    results=[]
    for block in ast.walk(tree):
        if not isinstance(block,(ast.Module,ast.FunctionDef,ast.AsyncFunctionDef)):continue
        seen={}
        for statement in block.body:
            if not isinstance(statement,ast.Expr) or not isinstance(statement.value,ast.Call):continue
            call=statement.value
            if (not isinstance(call.func,ast.Name) or
                call.func.id not in {'scenario_check','check_scenario','check_fixture','fixture_check'} or
                call.keywords or len(call.args)!=2 or not all(isinstance(a,ast.Constant) and
                isinstance(a.value,str) and a.value for a in call.args)):continue
            label,key=(z.value for z in call.args)
            first,number=seen.setdefault((call.func.id,key),(label,call.lineno))
            if first!=label:results.append((number,call.lineno))
    return sorted(results)


def nullable_fields(code,public):
    """Locate Python dict.get sites where comparisons accept None, for contract review."""
    import re
    if not re.search(r'\bnull\b',public,re.I):return []
    module=ast.parse(code)
    sites=set()
    def key(node):
        if not (isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute)
                and node.func.attr=='get' and len(node.args) in (1,2)
                and isinstance(node.args[0],ast.Constant) and isinstance(node.args[0].value,str)):return
        if len(node.args)==2 and not (isinstance(node.args[1],ast.Constant) and node.args[1].value is None):return
        if not isinstance(node.func.value,ast.Name):return
        return node.func.value.id,node.args[0].value
    for block in (x for x in ast.walk(module) if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef))):
        guarded=set()
        aliases={}
        statements=[]
        queue=list(block.body)
        while queue:
            node=queue.pop()
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.Lambda,ast.ClassDef)):continue
            if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name):
                aliases.setdefault(node.targets[0].id,[]).append(node.value)
            if isinstance(node,ast.Compare) and len(node.ops)==1:
                statements.append(node)
                if (isinstance(node.ops[0],(ast.In,ast.NotIn)) and isinstance(node.left,ast.Constant)
                    and isinstance(node.left.value,str) and isinstance(node.comparators[0],ast.Name)):
                    guarded.add((node.comparators[0].id,node.left.value))
            queue.extend(ast.iter_child_nodes(node))
        def lookup(n):
            entries=aliases.get(n.id,[]) if isinstance(n,ast.Name) else []
            read=entries[0] if len(entries)==1 else n
            field=key(read)
            if field and field not in guarded and read.lineno<=n.lineno:return (read.lineno,field)
        def empty(n):
            return isinstance(n,ast.Constant) and n.value is None
        for test in statements:
            left,right=test.left,test.comparators[0]
            a,b=lookup(left),lookup(right)
            if isinstance(test.ops[0],(ast.Is,ast.IsNot,ast.Eq,ast.NotEq)):
                if a and empty(right):sites.add((a[0],a[1][1]))
                if b and empty(left):sites.add((b[0],b[1][1]))
                if a and b and a[1][0]!=b[1][0] and a[1][1]==b[1][1]:
                    sites.add((a[0],a[1][1]))
                    sites.add((b[0],b[1][1]))
    # Quote only locations. The document may contain implementation-specific names.
    tokens=set()
    for hit in re.finditer(r'\bnull\b',public,re.I):
        window=public[max(0,hit.start()-136):hit.end()+136]
        tokens.update(re.findall(r'\b[a-zA-Z_]\w{0,55}\b',window))
    return sorted(set(n for n,field in sites if field in tokens))


def required_empty_tree(code,public):
    """Report places where a required directory could rule out a valid absent output."""
    import re
    if not re.search(r'\b(?:no\s+(?:successful\s+)?output\s+(?:store|directory|folder|tree)\b|'
                     r'(?:not|never)\s+(?:leave|create|write)\s+(?:a\s+)?(?:successful\s+)?output\b|'
                     r'output\s+(?:store|directory|folder|tree)\s+(?:may\s+be\s+(?:absent|missing)|is\s+not\s+required))',
                     public,re.I):return []
    def source(n):
        if isinstance(n,ast.Name):return n.id
        if isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name):return n.value.id+'.'+n.attr
        if (isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='get' and
            isinstance(n.func.value,ast.Name) and not n.keywords and len(n.args)==1 and
            isinstance(n.args[0],ast.Constant) and isinstance(n.args[0].value,str)):
            return n.func.value.id+'['+repr(n.args[0].value)+']'
        return ''
    def is_value(n):
        if (isinstance(n,ast.Compare) and len(n.ops)==1 and isinstance(n.ops[0],ast.IsNot)
                and isinstance(n.comparators[0],ast.Constant) and n.comparators[0].value is None):
            return source(n.left)
        return ''
    def emptiness(n):
        if not (isinstance(n,ast.UnaryOp) and isinstance(n.op,ast.Not)):return ''
        arg=n.operand
        if (isinstance(arg,ast.Call) and isinstance(arg.func,ast.Name) and arg.func.id=='any'
                and len(arg.args)==1 and not arg.keywords):
            arg=arg.args[0]
            if isinstance(arg,ast.GeneratorExp):
                if (len(arg.generators)!=1 or arg.generators[0].ifs or
                    not isinstance(arg.elt,ast.Constant) or arg.elt.value is not True):return ''
                arg=arg.generators[0].iter
            if (isinstance(arg,ast.BoolOp) and isinstance(arg.op,ast.Or) and len(arg.values)==2
                    and isinstance(arg.values[1],ast.Dict) and not arg.values[1].keys):
                arg=arg.values[0]
        return source(arg)
    result=set()
    for node in ast.walk(ast.parse(code)):
        if not (isinstance(node,ast.BoolOp) and isinstance(node.op,ast.And)):continue
        targets={emptiness(n) for n in node.values}-{''}
        for n in node.values:
            key=is_value(n)
            if key in targets and re.search(r'(?:tree|output|out_dir|outdir|files)\b',key,re.I):
                result.add(n.lineno)
    return sorted(result)


def installed_cli_sites(code,spec):
    """Distinguish installed behavior from caches or optional presentation switches."""
    import re
    if not re.search(r'\b(?:install(?:s|ed|ing|ation)?|deploy(?:ed|ment|ing)?)\b',spec,re.I):
        return [],[]
    outputs={'--json','--json-lines','--format=json','--porcelain','--machine-readable','--quiet'}
    switches=outputs.difference(re.findall(r'--[\w=-]+',spec))
    cache='cache' in code.lower() and not re.search(r'\bcach(?:e[sd]?|ing)\b',spec,re.I)
    if not cache and not any(opt in code for opt in switches):
        return [],[]
    invoked={}
    checked=set()
    words=set(re.findall(r'[\w-]+',spec))
    for node in ast.walk(ast.parse(code)):
        if cache and isinstance(node,ast.Compare) and any(isinstance(op,(ast.Eq,ast.NotEq)) for op in node.ops):
            for f in ast.walk(node):
                if not isinstance(f,ast.Call) or not f.args:continue
                name=getattr(f.func,'id',None) or getattr(f.func,'attr','')
                if name in ('sha256','digest','checksum','file_hash','read_bytes','content') and any(
                        isinstance(x,ast.Name) and 'cache' in x.id.lower().split('_') for x in ast.walk(f)):
                    checked.add(node.lineno)
        if not isinstance(node,(ast.List,ast.Tuple)):
            continue
        args=[x.value if isinstance(x,ast.Constant) and isinstance(x.value,str) else None for x in node.elts]
        cmd=next((x for x in args[:2] if x in words and re.fullmatch(r'[A-Za-z][\w-]{2,60}',x)),None)
        if cmd:
            invoked.setdefault(cmd,[]).append((node.lineno,switches.intersection(args)))
    modes=set()
    for calls in invoked.values():
        if calls and set.intersection(*(flags for _,flags in calls)):
            modes.update(n for n,flags in calls)
    return sorted(checked),sorted(modes)


def removal_hint(spec,config):
    """Report where a migration asks about removal, without guessing what counts as removal."""
    import re,tomllib
    claim=re.search(r'\b(?:delete|remove|drop|retire)\s+(?:the\s+)?'
                    r'(?:old\b|legacy\b|[\x60*][^*\x60\n]{1,150}[\x60*])|'
                    r'\b(?:old|legacy)\s+[^\n;!?]{0,60}\b(?:copy|tree|module|dependency)\s+'
                    r'(?:gone|removed|deleted)\b',spec,re.I)
    if not claim or re.search(r'\b(?:not|never|avoid|cannot|mustn\x27t)\s+$',
                              spec[max(0,claim.start()-24):claim.start()],re.I):
        return []
    try:
        meta=tomllib.loads(config).get('loom')
    except (ValueError,RecursionError):
        return []
    if not isinstance(meta,dict) or meta.get('category')!='07-migration':
        return []
    return ['仅供复核。instruction.md 第 '+str(1+spec.count('\n',0,claim.start()))+
            ' 行涉及旧组件。分开核实未引用、未在依赖图中声明和已从交付树删除。'
            '若明确要求删除，用迁移成功的样例分别放回原目录、原依赖声明和二者再跑判据，观察实际模块图。'
            '先查提交原状，再在副本上移走旧组件试编。若仅约定不再引用，不能因保留未使用的文件而扣分。']


def go_value_hint(pkg,spec):
    """Flag a broad side-effect promise paired with a Go call filter."""
    import re
    rule=re.search(r'\bpackage[- ]level\s+side[-\s]+effects?\b',spec,re.I)
    if not rule or re.search(r'\bpackage[- ]level\s+variables?\s+may\s+only\b',spec,re.I):
        return []
    tests=Path(pkg)/'tests'
    try:
        if tests.resolve()!=tests or not tests.is_dir():
            return []
        for f in sorted(tests.rglob('*.go')):
            if (f.name.endswith('_test.go') or f.resolve()!=f or
                    not f.is_file() or f.stat().st_size>524288):
                continue
            code=f.read_text(errors='replace')
            if 'ast.CallExpr' not in code:
                continue
            where=(re.search(r'\bpkg-call\b',code) or
                   re.search(r'package[- ](?:level|initializer)\b[^\n]{0,80}\bcall\b',code,re.I))
            if where:
                return ['仅供复核。instruction.md 第 '+str(1+spec.count('\n',0,rule.start()))+
                        ' 行附近涉及包级副作用。核对 '+str(f.relative_to(pkg))+' 第 '+
                        str(1+code.count('\n',0,where.start()))+' 行附近的调用约束。'
                        '区分公开禁止的初始化操作和标准库 errors.New 创建的常规错误值。'
                        '若没有限制初始化形式，请用等价错误值复测，保留对真实副作用的约束。别把少数示例当作白名单。试用纯格式化和不同合法导入形式。'
                        '对比纯构造直接内联、拆为命名值后再包装和带真实计数副作用的初始化。核实对外暴露的错误语义。'
                        '用同一辅助函数分别处理新分配的局部值和已共享的存储，检查调用前后实际可见的变化。']
    except (OSError,ValueError,RuntimeError,RecursionError):
        return []
    return []


def visibility_hints(pkg):
    """Distinguish files in an archive, the initialized starter and the collected answer."""
    import re
    pkg=Path(pkg)
    def small(rel):
        p=pkg/rel
        try:
            if p.resolve()==p and p.is_file() and p.stat().st_size<=262144:
                return p.read_text(encoding='utf-8')
        except (OSError,ValueError,RuntimeError):
            pass
        return ''
    spec=small('instruction.md')
    conflicting=re.search(r'\b(?:no\s+[\x60*]*\.git\b|'
                          r'(?:workspace|working\s+tree)\s+(?:free\s+of|without)\s+[^.]{0,192}(?:\.[\w]+\b[^\n.]{0,40}){0,6}[\x60*]*\.git\b)',spec,re.I)
    messages=go_value_hint(pkg,spec)+removal_hint(spec,small('task.toml'))
    if conflicting and re.search(r'\bgit\s+init\b',small('environment/Dockerfile')):
        line=1+spec.count('\n',0,conflicting.start())
        messages.append('仅供复核。instruction.md 第 '+str(line)+' 行附近可能要求清除 .git，但镜像初始化了 Git。'
                        '区分顶层版本元数据和新建的目录。说明实际采集的范围，避免要求作答者清理预置元数据。')
    hidden=re.search(r'\b(?:private|hidden)\b[^.]{0,108}\bnot\s+(?:shipped|included|distributed)\s+'
                     r'(?:in|with)\s+(?:the\s+)?(?:task\s+)?(?:package|archive)\b',spec,re.I)
    if hidden:
        line=1+spec.count('\n',0,hidden.start())
        messages.append('仅供复核。instruction.md 第 '+str(line)+' 行附近说明私有材料不在归档中。'
                        '核对任务包、答题工作区和验收时可读的测试材料，避免混淆可见范围。')
    return messages


def entry_points(pkg):
    """Report a literal documented starter command with missing execute bits."""
    import re
    pkg=Path(pkg)
    root=pkg/'environment/workspace'
    result={}
    command=re.compile(r'(?:^\s*(?:\x60{1,3}|\$\s*)?|[;&|]\s*|\x60)(?:\./|/workspace/)'
                       r'([A-Za-z0-9_][A-Za-z0-9_./+-]*)(?=[\s\x60;|&]|$)')
    for p in (pkg/'instruction.md',root/'INCIDENT.md',root/'README.md'):
        try:
            if p.resolve()!=p or not p.is_file() or p.stat().st_size>512*1024:continue
            for i,text in enumerate(p.read_text(encoding='utf-8').splitlines(),1):
                for match in command.finditer(text):
                    name=match[1]
                    path=root/name
                    if '..' in path.parts or path.resolve()!=path or not path.is_file():continue
                    if not path.stat().st_mode&0o111:
                        with path.open('rb') as src:header=src.read(2)
                        if header!=b'#!' and not name.endswith(('.sh','.bash')):continue
                        result.setdefault(name,[]).append(f'{p.name}:{i}')
        except (OSError,ValueError,RuntimeError):
            continue
    return [f'仅供复核。{", ".join(refs[:4])} 可能直接运行 ./{name}，起点文件缺少可执行位。'
            '请在全新容器以普通用户逐字复现。若权限故障本身属于题意，请明确用户遇到的现象。'
            '若是用法说明，请确认脚本权限或显式使用对应解释器。' for name,refs in result.items()]


def service_entry_hint(pkg,spec,code):
    """Notice Go services exercised through a replacement launcher. Never decide on text alone."""
    import re
    if 'cmd/' not in spec or not re.search(
            r'\b(?:service|server|serves|listen|daemon|HTTP|health|endpoint)\b',spec,re.I):
        return []
    if not re.search(r'\b(?:go|GO|GO_BIN)\b',code) or 'build' not in code:
        return []
    builds=[]
    for args in ast.walk(ast.parse(code)):
        if not isinstance(args,(ast.List,ast.Tuple)):continue
        literals=[n.value for n in args.elts if isinstance(n,ast.Constant) and isinstance(n.value,str)]
        if 'build' not in literals:continue
        if any(re.fullmatch(r'\./[\w.-]+(?:/[\w.-]+)*',p) and not p.endswith('...') for p in literals):
            builds.append(args.lineno)
    if not builds:return []
    for m in re.finditer(r'\bcmd/([A-Za-z0-9_][A-Za-z0-9_.-]*)',spec):
        name=m.group(1).rstrip('.')
        if not name or name in code:continue
        path=Path(pkg)/'environment/workspace/cmd'/name/'main.go'
        try:
            if path.resolve()!=path or not path.is_file():continue
        except (OSError,ValueError,RuntimeError):continue
        return ['仅供复核。公开材料提到 cmd/'+name+'，tests/checks.py 第 '+
                ', '.join(map(str,sorted(set(builds))[:5]))+' 行编译了其他目标。'
                '若要求交付可运行的服务，核实通过公开入口启动及访问的行为。'
                '只让真实入口提前退出并保留库和测试入口，观察判据能否识别。'
                '只承诺库接口时，允许独立调用端。']
    return []


def encoded_source_sites(code):
    """Point to candidate text thresholds. They do not prove a payload was present."""
    if 'a-z' not in code.lower():return []
    import re
    hits=set()
    for expr in ast.walk(ast.parse(code)):
        if not isinstance(expr,ast.Call) or not expr.args:continue
        if not (isinstance(expr.func,ast.Attribute) and
                expr.func.attr in ('compile','search','match','findall','finditer','fullmatch')):continue
        arg=expr.args[0]
        if not isinstance(arg,ast.Constant) or not isinstance(arg.value,(bytes,str)):continue
        text=arg.value if isinstance(arg.value,str) else arg.value.decode('ascii','replace')
        for match in re.finditer(r'\[([^\]\n]{5,56})\]\{([1-9]\d{1,3}),\}',text):
            letters=match[1]
            if (24<=int(match[2]) and all(q in letters for q in ('A-Z','a-z','0-9','+','/','='))):
                hits.add(expr.lineno)
    return sorted(hits)


def version_marker_checks(code):
    """Review raw version searches in checkers that also remove files.

    A test copy can legitimately drop a known dependency tree. A version
    substring alone does not establish that a given file belongs to that tree.
    """
    import re
    tree=ast.parse(code)
    if not any(isinstance(c,ast.Call) and isinstance(c.func,ast.Attribute)
               and c.func.attr in ('rmtree','unlink','remove') for c in ast.walk(tree)):
        return []

    def mentions_version(node):
        if not isinstance(node,ast.Constant) or type(node.value) not in (str,bytes):return False
        return bool(re.search(r'\d+\.\d+\.\d+',str(node.value)))

    groups=set()
    for stmt in tree.body:
        if not isinstance(stmt,ast.Assign) or not isinstance(stmt.value,(ast.List,ast.Tuple,ast.Set)):continue
        if any(mentions_version(x) for x in stmt.value.elts):
            groups.update(t.id for t in stmt.targets if isinstance(t,ast.Name))
    hits=set()
    for expr in ast.walk(tree):
        if not isinstance(expr,ast.GeneratorExp) or not isinstance(expr.elt,ast.Compare):continue
        match=expr.elt
        if not (len(match.ops)==1 and isinstance(match.ops[0],ast.In)
                and isinstance(match.left,ast.Name)):continue
        for g in expr.generators:
            if (isinstance(g.iter,ast.Name) and g.iter.id in groups
                    and isinstance(g.target,ast.Name) and g.target.id==match.left.id):
                hits.add(match.lineno)
    return sorted(hits)


def compact_flag_slices(code):
    """Review suffix-only lookups of compiler directories, never grade on syntax."""
    def prefix(expr):
        if not (isinstance(expr,ast.Call) and isinstance(expr.func,ast.Attribute)
                and expr.func.attr=='startswith' and isinstance(expr.func.value,ast.Name)
                and len(expr.args)==1 and not expr.keywords and isinstance(expr.args[0],ast.Constant)):
            return None
        flag=expr.args[0].value
        if flag in ('-I','-L','-isystem','-idirafter'):
            return expr.func.value.id,len(flag)
        return None

    def suffix(expr):
        if (isinstance(expr,ast.Subscript) and isinstance(expr.value,ast.Name)
                and isinstance(expr.slice,ast.Slice) and expr.slice.upper is None
                and expr.slice.step is None and isinstance(expr.slice.lower,ast.Constant)
                and type(expr.slice.lower.value) is int):
            return expr.value.id,expr.slice.lower.value

    lines=set()
    for node in ast.walk(ast.parse(code)):
        if isinstance(node,(ast.ListComp,ast.SetComp,ast.GeneratorExp)):
            ref=suffix(node.elt)
            if ref is None:continue
            for loop in node.generators:
                if isinstance(loop.target,ast.Name) and loop.target.id==ref[0]:
                    lines.update(p.lineno for p in loop.ifs if prefix(p)==ref)
        body=getattr(node,'body',None)
        if not isinstance(body,list):continue
        for i,stmt in enumerate(body):
            if not isinstance(stmt,ast.If):continue
            # A positive test may use a length guard. An early rejection may
            # guard a slice in the next statement. Ignore unrelated branches.
            negative=isinstance(stmt.body[-1],(ast.Raise,ast.Continue,ast.Return))
            connect=ast.Or if negative else ast.And
            test=stmt.test
            terms=test.values if isinstance(test,ast.BoolOp) and isinstance(test.op,connect) else [test]
            for t in terms:
                if negative:
                    if not (isinstance(t,ast.UnaryOp) and isinstance(t.op,ast.Not)):continue
                    t=t.operand
                ref=prefix(t)
                if ref is None:continue
                targets=body[i+1:i+2] if negative else stmt.body[:1]
                if any(suffix(part)==ref for target in targets for part in ast.walk(target)):
                    lines.add(t.lineno)
    return sorted(lines)


def report_protocol_lines(code):
    """Point to test-list and runner decoration assumptions for manual review."""
    texts=[n for n in ast.walk(ast.parse(code))
           if isinstance(n,ast.Constant) and isinstance(n.value,str)]
    listing=any(n.value=='--list' for n in texts)
    lines=set()
    for n in texts:
        text=n.value.lower()
        if ('test cases:' in text and 'passed' in text and 'failed' in text) or (
                listing and 'test ' in text and 'failed' in text and 'ignored' in text):
            lines.add(n.lineno)
    return sorted(lines)


def stream_marker_sites(code):
    """Review raw output membership checks. Never infer a score from a match."""
    try:tree=ast.parse(code)
    except (SyntaxError,ValueError,RecursionError):return []
    markers={'FAILED','FAIL','PASSED','PASS','SUCCESS','SKIPPED','IGNORED','ERROR'}
    def stream(expr,known):
        if isinstance(expr,ast.Attribute):
            return expr.attr in ('stdout','stderr')
        if isinstance(expr,ast.Name):
            return expr.id in known
        if isinstance(expr,ast.BinOp) and isinstance(expr.op,ast.Add):
            return stream(expr.left,known) or stream(expr.right,known)
        if isinstance(expr,ast.BoolOp) and isinstance(expr.op,ast.Or):
            return any(stream(x,known) for x in expr.values)
        if (isinstance(expr,ast.Call) and isinstance(expr.func,ast.Attribute)
                and expr.func.attr in ('strip','upper','lower','decode','casefold')):
            return stream(expr.func.value,known)
        return False

    sites=set()
    for block in ast.walk(tree):
        body=getattr(block,'body',None)
        if not isinstance(body,list):continue
        known=set()
        for stmt in body:
            expr=getattr(stmt,'test',None) if isinstance(stmt,(ast.If,ast.While,ast.Assert)) else None
            if isinstance(stmt,(ast.Assign,ast.AnnAssign,ast.Return,ast.Expr)):
                expr=stmt.value
            if expr is not None:
                for n in ast.walk(expr):
                    if (isinstance(n,ast.Compare) and len(n.ops)==1 and isinstance(n.ops[0],(ast.In,ast.NotIn))
                            and isinstance(n.left,ast.Constant) and isinstance(n.left.value,str)
                            and n.left.value.upper() in markers and stream(n.comparators[0],known)):
                        sites.add(n.lineno)
            if isinstance(stmt,(ast.Assign,ast.AnnAssign)):
                names=stmt.targets if isinstance(stmt,ast.Assign) else [stmt.target]
                alias=stream(expr,known)
                for name in names:
                    if isinstance(name,ast.Name):
                        known.discard(name.id)
                        if alias:known.add(name.id)
                    else:known.clear()
            elif not isinstance(stmt,(ast.Return,ast.Expr,ast.Assert)):
                known.clear()
    return sorted(sites)


def _test_stream_decisions(code):
    """Locate test success coupled to console output, including simple local helpers."""
    from .receipt_checks import _success
    try:tree=ast.parse(code)
    except (SyntaxError,ValueError,RecursionError):return [],[]
    first={}
    for f in tree.body:
        if isinstance(f,ast.FunctionDef) and f.args.args:
            first[f.name]=(f.args.args[0].arg,f)

    def channels(expr,arg):
        return {n.attr for n in ast.walk(expr) if isinstance(n,ast.Attribute)
                and isinstance(n.value,ast.Name) and n.value.id==arg and n.attr in ('stdout','stderr')}

    def using(node,mapping):
        return (isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and
                node.func.id in mapping and node.args and isinstance(node.args[0],ast.Name))

    both={key for key,(arg,node) in first.items() if len(channels(node,arg))==2}

    def predicate(expr,known):
        for part in ast.walk(expr):
            if not isinstance(part,ast.BoolOp) or not isinstance(part.op,ast.And):continue
            for name in {_success(v,{}) for v in part.values} & known:
                for comp in ast.walk(part):
                    if not isinstance(comp,ast.Compare) or _success(comp,{}):continue
                    if len(channels(comp,name))==2 or any(
                            using(n,both) and n.args[0].id==name for n in ast.walk(comp)):
                        yield part.lineno

    checks={key:sorted(set(predicate(node,{arg}))) for key,(arg,node) in first.items()}
    hits=set();single=set()
    for block in ast.walk(tree):
        body=getattr(block,'body',None)
        if not isinstance(body,list):continue
        commands=set()
        for stmt in body:
            if not isinstance(stmt,(ast.Assign,ast.AnnAssign,ast.Return,ast.Expr)):
                commands.clear()
                continue
            expr=stmt.value
            if expr is None:continue
            if commands:
                hits.update(predicate(expr,commands))
                for part in ast.walk(expr):
                    if not isinstance(part,ast.BoolOp) or not isinstance(part.op,ast.And):continue
                    for name in {_success(v,{}) for v in part.values} & commands:
                        if len(channels(part,name))==1:single.add(part.lineno)
                for n in ast.walk(expr):
                    if using(n,checks) and n.args[0].id in commands:hits.update(checks[n.func.id])
            targets=stmt.targets if isinstance(stmt,ast.Assign) else [getattr(stmt,'target',None)]
            for target in targets:
                if isinstance(target,ast.Name):
                    commands.discard(target.id)
                    if _test_command(expr):commands.add(target.id)
    return sorted(single),sorted(hits)


def test_command_streams(code):
    return _test_stream_decisions(code)[0]


def combined_test_streams(code):
    return _test_stream_decisions(code)[1]


def _test_command(expr):
    if not (isinstance(expr,ast.Call) and expr.args and
            isinstance(expr.args[0],(ast.List,ast.Tuple))):return False
    args=[n.value if isinstance(n,ast.Constant) and type(n.value) is str else None
          for n in expr.args[0].elts]
    return bool(args and Path(args[0] or '').name in {'make','gmake','cargo','go','npm','rake','bundle'}
                and 'test' in args[1:])


def compatibility_hints(pkg,code):
    """Flag assumptions for review. A documented public import contract can require them."""
    import tomllib
    cfg=Path(pkg)/'task.toml'
    try:
        if cfg.resolve()!=cfg or not cfg.is_file() or cfg.stat().st_size>512*1024:return []
        section=tomllib.loads(cfg.read_text(encoding='utf-8')).get('loom')
        if not isinstance(section,dict) or section.get('category')!='06-refactor':return []
        tree=ast.parse(code)
    except (OSError,ValueError,SyntaxError,RecursionError):return []
    names=set()
    caches=set()
    for node in ast.walk(tree):
        if isinstance(node,ast.Attribute) and node.attr=='modules' and isinstance(node.value,ast.Name) and node.value.id=='sys':
            caches.add(node.lineno)
        if isinstance(node,ast.Constant) and isinstance(node.value,(str,bytes)):
            s=node.value if isinstance(node.value,str) else node.value.decode('utf-8','replace')
            if 'sys.modules' in s:caches.add(node.lineno)
            if 'undefined:' in s and '.' in s.partition('undefined:')[2]:
                names.add(node.lineno)
    result=[]
    for lines,text in ((names,'编译诊断可能依赖名称限定方式。对照别名和直接导入，核查目标调用失败的位置与原因，排除其他编译错误。'),
                       (caches,'核对模块缓存断言。公开属性访问、延迟导出和显式导入子模块的登记时机可能不同，按实际访问方式与公开保证判定。')):
        if lines:
            result.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,sorted(lines)[:6]))+' 行。'+text)
    return result


def current_file_digests(pkg):
    """Compare explicit Markdown inventory rows, without treating history as a gate.

    Only rows naming one concrete workspace file and one full digest are useful
    for this check. Do not follow links, guess missing paths or read other files.
    """
    import hashlib
    import re
    pkg=Path(pkg)
    doc=pkg/'LICENSE.md'
    try:
        if doc.resolve()!=doc or not doc.is_file() or doc.stat().st_size>1048576:return []
        rows=doc.read_text(encoding='utf-8').splitlines()
    except (OSError,ValueError,RuntimeError):
        return []
    checked={}
    total=0
    hits=[]
    for n,line in enumerate(rows,1):
        if not line.lstrip().startswith('|') or len(line)>4096:continue
        cells=[c.strip().strip('\x60') for c in line.split('|')]
        paths=[x for x in cells if x.startswith('environment/workspace/')]
        digests=[x.lower() for x in cells if re.fullmatch('[a-fA-F0-9]{64}',x)]
        if len(paths)!=1 or len(digests)!=1:continue
        path=paths[0]
        if any(c in ('','.','..') for c in path.split('/')) or '\\' in path:continue
        item=pkg/path
        try:
            if path not in checked:
                if item.resolve()!=item or not item.is_file() or item.stat().st_nlink!=1:continue
                size=item.stat().st_size
                if size>32*1024*1024 or total+size>128*1024*1024:continue
                total+=size
                with item.open('rb') as src:checked[path]=hashlib.file_digest(src,'sha256').hexdigest()
            if checked[path]!=digests[0]:hits.append(n)
        except (OSError,ValueError,RuntimeError):
            continue
    return hits


def partial_report_sites(code):
    """Spot nonempty intersections used as an acceptance signal on a failure path."""
    if not ('returncode' in code and ('&' in code or 'intersection' in code)):
        return []
    def is_failure(node):
        if not (isinstance(node,ast.Compare) and len(node.ops)==1 and isinstance(node.ops[0],ast.NotEq)):
            return False
        for a,b in ((node.left,node.comparators[0]),(node.comparators[0],node.left)):
            if (isinstance(a,ast.Attribute) and a.attr=='returncode' and
                    isinstance(b,ast.Constant) and type(b.value) is int and b.value==0):
                return True
        return False
    def intersection(value):
        if (isinstance(value,ast.Call) and isinstance(value.func,ast.Name)
                and value.func.id=='bool' and len(value.args)==1 and not value.keywords):
            value=value.args[0]
        if isinstance(value,ast.BinOp) and isinstance(value.op,ast.BitAnd):
            operands=(value.left,value.right)
        elif (isinstance(value,ast.Call) and isinstance(value.func,ast.Attribute)
              and value.func.attr=='intersection' and value.args):
            operands=(value.func.value,*value.args)
        else:
            return False
        return any(isinstance(n,ast.Name) and n.id.lower() in (
            'reported','expected','affected','missing','failures','failed','errors','divergent'
        ) for operand in operands for n in ast.walk(operand))
    return sorted({n.lineno for expr in ast.walk(ast.parse(code))
                   if isinstance(expr,ast.BoolOp) and isinstance(expr.op,ast.And)
                   and any(is_failure(v) for v in expr.values)
                   for n in expr.values if intersection(n)})


def forwarding_shims(pkg,code):
    """Report likely delegation within the judge, without inferring student API coverage."""
    import re
    if 'shim.rs' not in code:
        return []
    path=Path(pkg)/'tests'/'shim.rs'
    try:
        if path.resolve()!=path or not path.is_file() or path.stat().st_size>262144:
            return []
        body=path.read_text()
    except (OSError,ValueError,RuntimeError):
        return []
    definition=r'(?m)^[ \t]*pub\s+fn\s+([a-zA-Z_]\w*)\s*\('
    functions=set(re.findall(definition,body))
    delegate=definition+r'[^{};]{0,512}\{\s*(?:return\s+)?([a-zA-Z_]\w*)\s*\('
    return [1+body.count('\n',0,m.start()) for m in re.finditer(delegate,body)
            if m[1]!=m[2] and m[2] in functions]


def storage_sites(path,code):
    """Advisory only. A copy fallback or mount guard may already exist."""
    if path.suffix!='.py' or not any(w in code for w in ('/tmp','hardlink','os.link','--link','cp')):
        return []
    def atom(expr):
        return expr.value if isinstance(expr,ast.Constant) and isinstance(expr.value,str) else None
    def hard(arg):
        return arg=='--link' or arg and arg.startswith('-') and not arg.startswith('--') and 'l' in arg
    cleanup=set()
    hits=set()
    tmp=False
    for node in ast.walk(ast.parse(code)):
        if atom(node) in ('/tmp','/tmp/'):tmp=True
        if isinstance(node,(ast.Tuple,ast.List)) and node.elts and atom(node.elts[0]) in ('cp','/bin/cp','/usr/bin/cp'):
            if any(hard(atom(x)) for x in node.elts[1:]):hits.add(node.lineno)
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute):
            if node.func.attr in ('hardlink_to','link_to') or (node.func.attr=='link'
                    and isinstance(node.func.value,ast.Name) and node.func.value.id=='os'):
                hits.add(node.lineno)
            if node.func.attr in ('unlink','rmtree','remove'):cleanup.add(node.lineno)
    return sorted(hits or (cleanup if tmp and any(w in code for w in ('iterdir(', 'scandir(', 'listdir(')) else set()))


def storage_hints(pkg):
    hits=_source_hints(pkg,storage_sites)
    if not hits:return []
    return ['仅供复核。'+ '，'.join(hits)+' 涉及硬链接或临时目录清理。'
            '复判的工作区可能与临时目录跨设备，作答时可能存在只读挂载点。核查复制回退和清理范围。'
            '初审授权前先核对默认工作区，必要时另用 p19 self-check v1 --check-storage，替换为实际版本。两种布局分别保留结果。']


def required_layout_hints(public, code):
    """Distinguish a missing public interface from a moved implementation."""
    import ast,re
    if '.go' not in code or 'is_file' not in code or 'REQUIRED' not in code:return []
    try:
        tree=ast.parse(code)
    except (SyntaxError,ValueError,RecursionError):
        return []
    wanted=set()
    for stmt in tree.body:
        if not (isinstance(stmt,ast.Assign) and isinstance(stmt.value,(ast.List,ast.Tuple,ast.Set))):continue
        targets=[x.id for x in stmt.targets if isinstance(x,ast.Name)
                 and x.id in ('REQUIRED','REQUIRED_FILES','REQUIRED_PATHS','REQUIRED_SOURCES')]
        for name in targets:
            if not re.search(r'\bin\s+'+name+r'\b[^\n]{0,156}\.is_file\(',code):continue
            for item in stmt.value.elts:
                if not (isinstance(item,ast.Constant) and isinstance(item.value,str)):continue
                filename=item.value
                if not re.fullmatch(r'(?:[A-Za-z0-9_][\w.-]*/){0,8}[A-Za-z0-9_][\w.-]*\.go',filename):continue
                if filename.endswith(('_test.go','.pb.go')) or filename.startswith('vendor/'):continue
                if Path(filename).name not in public:wanted.add(filename)
    if not wanted:return []
    return ['仅供复核。判据按路径查找 '+', '.join(sorted(wanted)[:4])+
            '。若未约定保留普通实现文件名，尝试在同包内改名并真实编译、测试。'
            '缺失接口或移除受保护文件仍应失败，不应只凭旧位置的空壳文件改变得分。']


def option_presence_hints(pkg, public):
    """Check a duplicate flag even when its first argument is the empty string."""
    import re
    if not re.search(r'\b(?:duplicate|repeated)\s+(?:options?|flags?|arguments?)\b',public,re.I):return []
    folder=Path(pkg)/'solution/cmd'
    try:
        if folder.resolve()!=folder or not folder.is_dir():return []
        from itertools import islice
        for child in islice(folder.iterdir(),32):
            if child.is_symlink() or not child.is_dir():continue
            entry=child/'main.go'
            if entry.resolve()!=entry or not entry.is_file() or entry.stat().st_size>131072:continue
            for line in entry.read_text().splitlines():
                m=re.search(r'^\s*case\s+.*?==\s*"(--[a-z][\w-]+)"[^\n]{0,144}&&\s*\w+\s*==\s*""\s*:',line)
                if m and m[1] in public:
                    return ['仅供复核。参考入口用空字符串判断选项是否出现过。对照第一次为空、第二次有效的重复参数，'
                            '核对退出码、诊断和已有输出。另测一次合法指定与普通重复。']
    except (OSError,ValueError,RuntimeError):
        pass
    return []


def suite_behavior_hints(public, code):
    """Ask for independent omission tests when a suite covers several business areas."""
    import re
    notes=[]
    if (re.search(r'\bRuby\s+standard\s+library\b',public,re.I) and 'require' in code and
            re.search(r"""\.endswith\(\s*['"]\.rb['"]\s*\)""",code)):
        notes.append('仅供复核。对照同一标准库特性的两种静态 require 写法，带和不带 .rb 后缀。'
                     '确认解析到同一份标准库，继续拦截越界路径、动态加载和未知来源。')
    # Large named sections only signal where a check may be useful. Mutation names
    # cannot prove either coverage or a gap.
    if not re.search(r'\b(?:conformance|test)\s+suite\b',public,re.I):return notes
    if not re.search(r"""['"]m\d+_[a-z][a-z0-9_]*['"]\s*,\s*False\b""",code):return notes
    sections=re.split(r'(?m)^##[ \t]+[^\n]*\n',public)
    if sum(bool(re.search(r'(?m)^###[ \t]+',s)) for s in sections[1:])>=3:
        notes.append('仅供复核。公开规范含多类行为。逐类去掉一组独立测试，观察是否仍能满分。'
                     '若整类关键行为缺失仍满分，用只破坏该行为的实现做正反对照。'
                     '注意其他入口的间接覆盖，单个非核心漏测只记录建议。')
    return notes


def raw_json_hints(public):
    """Distinguish a replacement character from invalid input bytes in a raw JSON API."""
    import re
    if not re.search(r'\b(?:well-formed|valid|invalid|malformed)\s+JSON\b',public,re.I):return []
    if not re.search(r'\b(?:raw\s+JSON|literal\s+spelling|original\s+(?:literal\s+)?bytes)\b',public,re.I):return []
    if not re.search(r'\b(?:UTF-?8|code\s+points?)\b',public,re.I):return []
    if not re.search(r'\bfunc\b[^\n]{0,190}\[\]byte\b',public):return []
    return ['仅供复核。公开接口直接接收 JSON 字节。分别用真实替换字符和无效 UTF-8 字节做输入，'
            '核对解析、原样复制和最终输出是否合法。以公开编码要求为准，不要让传输或测试框架先替换原字节。']


def go_named_type_hints(pkg, spec, code):
    """Suggest testing exported type names independently of assignable values."""
    import re
    docs=public_notes(pkg,spec)
    direct=re.search(r'\b(?:every|all|each)\s+(?:public|exported)\s+'
                     r'(?:identifiers?|names?|symbols?|types?|API(?:s)?)\b',spec,re.I)
    driver=('driver' in code and 'main.go' in code and
            re.search(r'\b(?:public\s+Go\s+API|public\s+API)\b',docs,re.I) and
            re.search(r'\b(?:consumer|module)\b[^.\n]{0,80}\b(?:outside|imports?)\b',spec,re.I))
    if not (driver or (direct and 'client.go' in code)):
        return []
    names=set(re.findall(r'(?m)^[ \t]*type[ \t]+([A-Z]\w{0,99})[ \t]+(?:=|func\b|interface\b|struct\b)',docs))
    if not names:return []
    candidates=('tests/client/client.go','tests/client.go') if direct and 'client.go' in code else ()
    if driver:candidates+=('tests/driver/main.go',)
    for rel in candidates:
        path=Path(pkg)/rel
        try:
            if path.resolve()!=path or not path.is_file() or path.stat().st_size>524288:continue
            client=path.read_text()
        except (OSError,ValueError,RuntimeError):
            continue
        if not re.search(r'(?m)^\s*package\s+main\b',client):continue
        used=set(re.findall(r'\.\s*([A-Z]\w*)\b',client))
        if not used:continue
        missing=sorted(names-used)
        if missing:
            return ['仅供复核。公开约定包含导出名，'+rel+' 未见显式引用的类型包括 '+', '.join(missing[:6])+
                    '。在外部模块中直接声明并使用这些类型，比较完整实现与只把公共类型改成私有、'
                    '行为仍正常的版本。核实调用方可编译，继续验证运行行为。']
    return []


def python_runner_sites(path,code,check):
    """Report concrete subprocess flags or unittest result collection for human review."""
    if path.suffix!='.py':return []
    if check=='display' and ('str' not in code or not ('.failures' in code or '.errors' in code)):return []
    if check=='isolated' and '-I' not in code:return []
    import re
    def literal(node):
        return node.value if isinstance(node,ast.Constant) and isinstance(node.value,str) else ''
    def interpreter(node):
        return ((isinstance(node,ast.Attribute) and node.attr=='executable' and
                 isinstance(node.value,ast.Name) and node.value.id=='sys') or
                re.fullmatch(r'python[23]?(?:\.\d+)?',literal(node).rsplit('/',1)[-1]))
    sites=set()
    for x in ast.walk(ast.parse(code)):
        if check=='isolated' and isinstance(x,(ast.List,ast.Tuple)) and x.elts and interpreter(x.elts[0]):
            flags=[]
            skip=False
            for item in x.elts[1:]:
                v=literal(item)
                if skip:
                    skip=False
                    continue
                if v in ('-W','-X'):
                    skip=True
                    continue
                if v.startswith(('-W','-X')):continue
                if not re.fullmatch('-[bBdEiIOPqRsStuvVx]+',v):break
                flags.append(v[1:])
            if 'I' in ''.join(flags) and 'B' not in ''.join(flags):sites.add(x.lineno)
        if check=='display' and isinstance(x,(ast.ListComp,ast.SetComp,ast.GeneratorExp)):
            for it in x.generators:
                if not (isinstance(it.iter,ast.Attribute) and it.iter.attr in ('failures','errors')):continue
                lhs=it.target
                if isinstance(lhs,(ast.List,ast.Tuple)) and lhs.elts:lhs=lhs.elts[0]
                if not isinstance(lhs,ast.Name):continue
                for c in ast.walk(x.elt):
                    if (isinstance(c,ast.Call) and isinstance(c.func,ast.Name) and c.func.id=='str'
                            and len(c.args)==1 and isinstance(c.args[0],ast.Name) and c.args[0].id==lhs.id):
                        sites.add(c.lineno)
    return sorted(sites)


def python_runner_hints(pkg):
    notes=[]
    for check,reminder in (
            ('isolated','用 -I 启动 Python，环境中的 PYTHONDONTWRITEBYTECODE 会被忽略。'
                        '若导入待测源码，请用只读副本或加 -B，核实判据运行前后提交树不变。'),
            ('display','以 str(test) 汇总失败对象。若用显示文本认定覆盖，'
                       '另用自定义显示名或 FunctionTestCase 验证合规测试仍被识别。'
                       '请区分失败归属与加载错误，并核实缺失核心断言会失分。')):
        lines=_source_hints(Path(pkg),lambda path,code:python_runner_sites(path,code,check))
        if lines:notes.append('仅供复核。'+'、'.join(lines)+' 附近'+reminder)
    return notes


def cargo_consumer_hints(pkg,code):
    """Distinguish a Cargo package from its local name, target path and wrappers."""
    import re
    import tomllib
    path=Path(pkg)/'task.toml'
    try:
        if path.resolve()!=path or not path.is_file() or path.stat().st_size>131072:return []
        meta=tomllib.loads(path.read_text()).get('loom')
        if not isinstance(meta,dict) or meta.get('language')!='rust':return []
    except (OSError,ValueError,RuntimeError,RecursionError):return []
    def atom(expr):
        return expr.value if isinstance(expr,ast.Constant) and isinstance(expr.value,str) else None
    def key(expr):
        if isinstance(expr,ast.Subscript):
            return atom(expr.slice)
        if isinstance(expr,ast.Call) and expr.args and isinstance(expr.func,ast.Attribute) and expr.func.attr=='get':
            return atom(expr.args[0])
    def unscoped_version(expr):
        # A package version is not a unique identifier for a dependency.
        if not isinstance(expr,(ast.GeneratorExp,ast.ListComp,ast.SetComp)) or len(expr.generators)!=1:
            return False
        it=expr.generators[0]
        if (not isinstance(it.target,ast.Name) or
                not ((isinstance(it.iter,ast.Name) and it.iter.id in ('packages','dependencies','deps'))
                     or key(it.iter) in ('packages','dependencies','deps'))):
            return False
        def field(node):
            value=key(node)
            if value is None:return
            ref=node.value if isinstance(node,ast.Subscript) else node.func.value
            if isinstance(ref,ast.Name) and ref.id==it.target.id:return value
        version=False
        for part in (expr.elt,*it.ifs):
            for node in ast.walk(part):
                if field(node) in ('name','id','manifest_path','pkg','package'):return False
                if isinstance(node,ast.Compare) and len(node.ops)==1 and isinstance(node.ops[0],(ast.Eq,ast.NotEq)):
                    a,b=node.left,node.comparators[0]
                    if any(field(x)=='version' and re.fullmatch(r'\d+\.\d+\.\d+[-+.\w]*',atom(y) or '')
                           for x,y in ((a,b),(b,a))):
                        version=True
        return version
    versions=set()
    names=set()
    files=set()
    keys=set()
    package_deps=set()
    tree=ast.parse(code)
    packages={n.target.id for n in ast.walk(tree) if isinstance(n,ast.comprehension)
              and isinstance(n.target,ast.Name) and (key(n.iter)=='packages' or
              isinstance(n.iter,ast.Name) and n.iter.id=='packages')}
    for expr in ast.walk(tree):
        if key(expr):keys.add(key(expr))
        if key(expr)=='dependencies':
            base=expr.value if isinstance(expr,ast.Subscript) else expr.func.value
            if isinstance(base,ast.Name) and base.id in packages:
                package_deps.add(expr.lineno)
        if unscoped_version(expr):versions.add(expr.lineno)
        if isinstance(expr,ast.Compare) and any(isinstance(op,(ast.Eq,ast.NotEq)) for op in expr.ops):
            parts=[expr.left,*expr.comparators]
            if any(key(p)=='name' for p in parts) and any(atom(p) for p in parts):names.add(expr.lineno)
        if isinstance(expr,ast.BinOp) and isinstance(expr.op,ast.Div) and atom(expr.right)=='lib.rs':
            files.add(expr.lineno)
        if (isinstance(expr,ast.Call) and isinstance(expr.func,ast.Attribute) and
                expr.func.attr in ('compile','search','match','fullmatch','findall') and expr.args
                and 'src/lib.rs' in (atom(expr.args[0]) or '').replace(r'\.','.')):
            files.add(expr.lineno)
    notes=[]
    lib_checks=set()
    if 'kind' in keys and ('cargo' in code.lower() or 'targets' in keys):
        def kind_field(expr):
            return key(expr)=='kind' or (isinstance(expr,ast.BoolOp) and
                    isinstance(expr.op,ast.Or) and key(expr.values[0])=='kind')
        def check(expr):
            if not isinstance(expr,ast.Compare) or len(expr.ops)!=1:return
            a,b=expr.left,expr.comparators[0]
            op=expr.ops[0]
            if isinstance(op,(ast.Eq,ast.NotEq)) and kind_field(a):a,b=b,a
            if not kind_field(b) or not isinstance(op,(ast.Eq,ast.NotEq,ast.In,ast.NotIn)):return
            if isinstance(a,(ast.List,ast.Tuple,ast.Set)) and len(a.elts)==1:a=a.elts[0]
            return atom(a),ast.dump(b),isinstance(op,(ast.NotEq,ast.NotIn))
        linked=set()
        for node in ast.walk(tree):
            if not isinstance(node,ast.BoolOp):continue
            checks={child:check(child) for child in node.values}
            negative=isinstance(node.op,ast.And)
            matches=set(checks.values())
            for child,value in checks.items():
                if (value and value[0]=='lib' and value[2]==negative
                        and ('rlib',value[1],negative) in matches):
                    linked.add(child)
        for expr in ast.walk(tree):
            result=check(expr)
            if result and result[0]=='lib' and expr not in linked:
                lib_checks.add(expr.lineno)
    if lib_checks:
        nums=', '.join(map(str,sorted(lib_checks)[:6]))
        notes.append(f'仅供复核。tests/checks.py 第 {nums} 行判断 Cargo 目标 kind 是否为 lib。'
                     '若约定是下游可用的库，对照显式 crate-type = ["rlib"] 和默认配置。'
                     '用外部路径依赖实际构建并调用，确认不误扣等价产物，同时拒绝不能作为库使用的实现。')
    if ('--extern' in code and 'rustc' in code and '.rlib' in code and
            'cargo' in code and not re.search(r'\bpanic\s*=\s*(?:abort|unwind)\b',code)):
        notes.append('仅供复核。判据直接用 rustc 链接 Cargo 产物。若题面允许调整构建配置，'
                     '对照开发配置 panic = "abort" 与默认配置。分别用独立 Cargo 项目和判据消费者实际调用，'
                     '确认双方采用兼容的 panic 策略，区分链接参数与接口错误。')
    workspace=Path(pkg)/'environment/workspace'
    manifest=workspace/'Cargo.toml'
    if (manifest.is_file() and manifest.resolve()==manifest and
            'rustc' in code and '--extern' in code and '.rlib' in code):
        notes.append('仅供复核。直接链接可能绕开 Cargo 包身份。若公开约定按包名接入，'
                     '在独立路径依赖中调用接口，并用只改包名但保留库名的副本对照。'
                     '仅对真实破坏公开用法的差异退修。')
    if (manifest.is_file() and manifest.resolve()==manifest and
            not (workspace/'target').exists() and meta.get('category')!='10-env-build'):
        notes.append('仅供复核。起始 Cargo 项目没有 target 目录。先核对题目是否要求交付编译产物。'
                     '普通源码题可将自检的临时编译目录放在工作区外，确认默认环境下仍能重新构建。'
                     '不要清理真实提交或改动原有文件，构建布局有约定时按约定执行。')
    def emit(lines,detail):
        if lines:
            nums=', '.join(map(str,sorted(lines)[:6]))
            notes.append(f'仅供复核。tests/checks.py 第 {nums} 行'+detail)
    roots={n for n,s in enumerate(code.splitlines(),1) if not s.lstrip().startswith('#') and re.search(
        r"""\b(?:root|pkg|package|manifest|root_package|root_pkg)\s*(?:\.\s*get\s*\(|\[)\s*['"]dependencies['"]""",s)}
    paths={n for n,s in enumerate(code.splitlines(),1) if not s.lstrip().startswith('#')
           and re.search(r"""['"]path['"]\s+(?:not\s+)?in\s+\w+|\b\w+(?:\s*\[\s*|\s*\.get\(\s*)['"]path['"]""",s)}
    if 'Cargo.toml' in code and ('dependencies' in code or 'package' in code):
        emit(paths,'读取依赖路径。比较指向仓内既有同版本源码的路径声明和普通解析，'
             '核实锁文件、源码内容及真实构建来源。若未禁止本地来源，不因路径写法判错。'
             '同时确认缺失、替换或额外引入依赖仍会失分。')
    if 'name' in keys:roots.update(package_deps)
    emit(roots,'检查清单的顶层依赖。若只要求真实使用指定依赖且未规定层数，'
         '对照经本地中间包使用同一解析目标的实现，移除冗余直依赖后用外部消费者复核类型与行为。'
         '仅列在清单中却未参与业务的情况仍需识别。')
    borrowed={n for n,s in enumerate(code.splitlines(),1) if re.search(
        r'^\s*let\s+\w+\s*:\s*&[\w:]+\s*=\s*&\w+(?:\[[^\]\n]{1,60}\])?\.\w+\s*;',s)}
    emit(borrowed,'通过借用检查公开字段时可能触发自动解引用。若约定值类型，另用独立消费者按值传入，'
         '对照兼容的类型别名与只能通过借用转换的包装类型。未约定类型的字段不加强限制。')
    emit(versions,'可能按版本号判断整个依赖图。用版本号相同的无关包和真正的旧依赖分别对照，按包身份、解析目标和实际引用核实。')
    if {'pkg','deps'}<=keys:
        emit(names,'核对依赖名称。包标识和消费方的本地别名可以不同。用改名但保持解析目标的依赖和真正的错包做对照，核实实际消费。')
    if re.search(r'doc[-_ ]?test|--doc\b',code,re.I):
        tests={n for n,s in enumerate(code.splitlines(),1) if not s.lstrip().startswith('#')
               and re.search(r'doc[-_ ]?test|--doc\b',s,re.I)}
        if not re.search(r'\.(?:stdout|stderr)\b|--doc\b',code):tests=set()
        emit(tests|files,'核实 Cargo 解析出的库入口和实际文档测试。分别对照 Cargo 静默输出和从独立文件引入等价文档的写法，'
             '核实示例在文档中可见且确实执行。未经约定不限制源码位置、终端进度行或打印格式。')
        literals={n for n,s in enumerate(code.splitlines(),1)
                  if not s.lstrip().startswith('#') and re.search(r'\binclude_str\b',s)}
        if literals and re.search(r'\b(?:_?string_literal|_?literal|literal_eval)\b',code):
            emit(literals,'核对 include_str! 是否只认字面路径。将同一相对路径用 concat! 和构建环境常量组合，'
                 '比较生成的文档和实际执行的示例。禁用示例或替换示例后仍须检出。')
    shim=Path(pkg)/'tests'/'shim.rs'
    if 'shim.rs' in code and 'adapter.rs' in code:
        try:
            if shim.resolve()==shim and shim.is_file() and shim.stat().st_size<=262144:
                text=shim.read_text()
                m=re.search(r'(?m)^[ \t]*impl\s+(?:std::default::)?Default\s+for\s+\w+',text)
                if m:
                    notes.append('仅供复核。tests/shim.rs 第 '+str(1+text.count('\n',0,m.start()))+
                                 ' 行提供默认实现。直接使用提交库自己的默认配置，在同一进程连续调用。'
                                 '核实适配器是否替用户修正了错误的默认值，或进程重启掩盖了状态污染。')
        except (OSError,ValueError,RuntimeError):pass
    return notes


def dependency_graph_sites(pkg,code):
    """Point to Go graph queries only in migrations. Runtime use needs separate evidence."""
    if 'list' not in code or '-deps' not in code:
        return []
    import tomllib
    path=Path(pkg)/'task.toml'
    try:
        if path.resolve()!=path or not path.is_file() or path.stat().st_size>131072:
            return []
        meta=tomllib.loads(path.read_text()).get('loom')
        if not (isinstance(meta,dict) and meta.get('category')=='07-migration'
                and meta.get('language')=='go'):
            return []
    except (OSError,ValueError,RuntimeError,RecursionError):
        return []
    sites=set()
    for seq in ast.walk(ast.parse(code)):
        if not isinstance(seq,(ast.List,ast.Tuple)):
            continue
        argv=[v.value if isinstance(v,ast.Constant) and isinstance(v.value,str) else None
              for v in seq.elts]
        tool=seq.elts[0] if seq.elts else None
        go_var=isinstance(tool,ast.Name) and tool.id.lower() in ('go','go_bin','go_cmd','go_path')
        if ((argv[:2]==['go','list'] or argv[:1]==['list'] or go_var and argv[1:2]==['list'])
                and '-deps' in argv[1:]):
            sites.add(seq.lineno)
    return sorted(sites)


def artifact_assumptions(code):
    """Distinguish artifact paths and actual consumers from incidental build steps."""
    if not any(w in code for w in ('ignore_patterns','--cflags','sha256','digest')):return []
    try:tree=ast.parse(code)
    except (ValueError,SyntaxError,RecursionError):return []
    filters=set();flags=set();checks=set()
    literals={n.value for n in ast.walk(tree) if isinstance(n,ast.Constant) and isinstance(n.value,str)}
    def name(node):
        if isinstance(node,ast.Name):return node.id
        if isinstance(node,ast.Attribute):return node.attr
        return ''
    for node in ast.walk(tree):
        if isinstance(node,ast.Call) and name(node.func)=='copytree':
            for key in node.keywords:
                call=key.value
                if (key.arg=='ignore' and isinstance(call,ast.Call) and name(call.func)=='ignore_patterns'
                        and any(isinstance(v,ast.Constant) and v.value in ('target','build','out','dist','bin','lib')
                                for v in call.args)):
                    filters.add(call.lineno)
        if isinstance(node,(ast.Tuple,ast.List,ast.Set)):
            names={e.value for e in node.elts if isinstance(e,ast.Constant) and isinstance(e.value,str)}
            if '-I' in names and names & {'-isystem','-idirafter','-iquote'}:flags.add(node.lineno)
        if isinstance(node,ast.Compare) and any(isinstance(op,(ast.Eq,ast.NotEq)) for op in node.ops):
            for x in ast.walk(node):
                if 'digest' in name(x).lower() or 'sha256' in name(x).lower():
                    checks.add(node.lineno)
                    break
    messages=[]
    def emit(s,text):
        if s:
            lines=', '.join(map(str,sorted(s)[:5]))
            messages.append(f'仅供复核。tests/checks.py 第 {lines} 行'+text)
    emit(filters,'复制时按目录名递归忽略文件。若只排除根目录产物，把合法源码放入子模块同名目录，'
         '按公开配置指向它。对照真实收件和判分副本，分别验证嵌套源码保留与陈旧产物不被使用。')
    if '--cflags' in literals and 'pkg-config' in literals:
        emit(flags,'可能把有限的编译选项列表当作全部合法形式。按公开编译器测试预处理器转发参数，'
             '核实搬移后头文件真实来源、链接和运行。若约定了特定查询或可移植性，必须另行满足。')
    if ('marker' in literals and ('-c' in literals or 'cc' in literals or 'CC' in literals)
            and any(s.endswith('.a') or s=='ar' for s in literals)):
        emit(checks,'核对静态库成员与编译过程。若允许后处理，实测中间目标再做可重定位链接后归档。'
             '用不同参数产生可见差异，分别验证实际安装库、独立消费者和忽略指定编译器的反例。'
             '真实使用指定工具时，最终成员不必逐字节等于中间目标。')
    return messages


def execution_and_path_probes(pkg, spec, code):
    """Offer a focused reproduction only where a public promise and a risk coincide."""
    import re
    notes=[]
    def add(text):
        notes.append('仅供复核。'+text)
    # A program can run all examples without using the filename chosen by a sample solution.
    if re.search(r'\b(?:witness|WITNESS|execve|PTRACE)\w*',code):
        names=set(re.findall(r'\bstrcmp\s*\(\s*(?:base(?:name)?|name|file|exe)\s*,\s*"([\w.-]{2,100})"\s*\)',code))
        direct=set(re.findall(r'\b(?:_?execute|run_program|run_binary|launch)\s*\([^()\n]{0,192}?,\s*["\x27]([\w.-]{2,100})["\x27]\s*[,)]',code))
        if any(name not in spec for name in names.intersection(direct)):
            add('执行记录和复跑都依赖程序名。若公开要求只约定入口和行为，保持执行内容不变，'
                '只换中间可执行文件名，确认真实执行仍得分。只编译而没有运行的对照仍应失败。')
    public=' '.join(spec.lower().split())
    if (re.search(r'\b(?:different|another|new) absolute (?:path|location|directory)\b',public) and
            re.search(r'\b(?:relocat\w*|check_relocat\w*)\b',code,re.I) and
            re.search(r'\b(?:python3?|PYTHONPATH|sys\.executable)\b',code)):
        add('题面承诺换工作区路径后结果不变。若允许普通 Unix 路径，在仅根名不同的副本上比较结果，'
            '覆盖含空格和路径列表分隔符的目录。确认依赖加载正确，不能把工具启动失败算成业务结果。')
    if not any(w in public for w in ('prefix','permission','staging','preserve','copy','refresh')):
        return notes
    solve=Path(pkg)/'solution/solve.sh'
    try:
        if solve.resolve()!=solve or not solve.is_file() or solve.stat().st_size>524288:return notes
        reference=solve.read_text()
    except (OSError,ValueError,RuntimeError):
        return notes
    if ('prefix' in public and re.search(r'\bany writable (?:directory|path|location)\b',public)
            and re.search(r'\bPREFIX\b',code) and not re.search(r'\bsingle[- ]line\b|no (?:line breaks|newlines)',public)):
        # Match an actual round trip through a line-oriented file, not just an unrelated read.
        paths=set(re.findall(r'\$\(\s*file\s*>\s*([^\s,()]+)\s*,\s*\$\(\s*(?:value\s+)?PREFIX\s*\)',reference))
        reads=set(re.findall(r'\bread\s+(?:-\w+\s+)*\w+\s*<\s*([^\s;|]+)',reference))
        if paths.intersection(reads):
            add('参考安装规则把 PREFIX 写到文件后只读一行。用临时目录中的合规多行路径，'
                '核实文件到达给定位置。预置同首行的不同目录，检查未覆盖无关文件。')
    if (re.search(r'\b(?:FileUtils\.(?:cp|copy_file|copy_entry)|shutil\.copy(?:2|file)?)\s*\(?',reference)
            and re.search(r'\b(?:twice|repeatedly|repeated|idempotent|rerun)\b',public)):
        promised=bool(re.search(r'\bpermissions?\b|\bmode bits\b',public))
        if not promised:
            for name in named_documents(spec)[:5]:
                if not name.lower().endswith('contract.md'):continue
                doc=Path(pkg)/'environment/workspace'/name
                try:
                    if doc.resolve()!=doc or not doc.is_file() or doc.stat().st_size>131072:continue
                    if re.search(r'\bpermissions?\b|\bmode bits\b',doc.read_text(),re.I):
                        promised=True
                        break
                except (OSError,ValueError,RuntimeError):
                    continue
        if promised:
            add('对照保留权限和重复运行的公开要求。若允许只读普通文件，以实际身份连续执行两次，'
                '再更新内容。核对退出码、权限与同级文件，尤其留意已有目标和其他文件共享硬链接时的结果。')
    return notes


def process_and_write_probes(code):
    """Suggest reproductions for host-UID limits and writable sticky-directory inputs."""
    import re
    if not any(w in code for w in ('ulimit','RLIMIT_NPROC','prlimit','0o1','S_ISVTX','1023')):
        return []
    caps=set()
    sticky=set()
    writable=set()
    tree=ast.parse(code)
    def islimit(node):
        return (isinstance(node,ast.Attribute) and node.attr=='RLIMIT_NPROC'
                or isinstance(node,ast.Name) and node.id=='RLIMIT_NPROC')
    for node in ast.walk(tree):
        if isinstance(node,ast.Constant) and isinstance(node.value,str):
            commands=node.value.splitlines()
            for offset,command in enumerate(commands):
                if command.lstrip().startswith('#'):continue
                if re.search(r'(?:^|[;&|]\s*)\s*(?:ulimit\s+(?:-[SH]+\s+)*-[SH]*u\s+(?:\d|\$)|'
                             r'(?:\S*/)?prlimit\b[^#;\n]{0,150}--nproc(?:=|\s+)(?:\d|\$))',command):
                    caps.add(node.lineno+offset)
        if not isinstance(node,ast.Call):continue
        name=node.func.attr if isinstance(node.func,ast.Attribute) else getattr(node.func,'id','')
        if name in ('setrlimit','prlimit') and len(node.args)>=(3 if name=='prlimit' else 2):
            index=int(name=='prlimit')
            if islimit(node.args[index]):caps.add(node.lineno)
        if name in ('chmod','fchmod','mkdir','makedirs'):
            modes=[*node.args,*(k.value for k in node.keywords if k.arg=='mode')]
            if any((isinstance(z,ast.Constant) and type(z.value) is int and 0o1000<=z.value<=0o1777)
                   or (isinstance(z,ast.Attribute) and z.attr=='S_ISVTX') for expr in modes for z in ast.walk(expr)):
                sticky.add(node.lineno)
        if any(isinstance(v,ast.Constant) and type(v.value) is int and v.value in (0o666,0o622,0o662)
               for v in [*node.args,*(k.value for k in node.keywords if k.arg=='mode')]):
            writable.add(node.lineno)
    result=[]
    def emit(rows,detail):
        lines=', '.join(map(str,sorted(rows)[:5]))
        result.append(f'仅供复核。tests/checks.py 第 {lines} 行'+detail)
    if caps:
        emit(caps,'设置了每用户进程上限。不同容器可能共享宿主 UID，正常构建也会因其他作业的线程数而失败。'
             '在相同执行身份和限制下做独立的最小线程或子进程对照，区分环境资源失败与答卷错误。保留站点资源策略。')
    if sticky and writable:
        emit(sticky,'构造了带粘滞位的目录，另有可写文件。分别实测就地写回和临时文件替换。'
             '若公开约定允许两种写法，核对成功时全部结果和摘要，另用确实不可写的输入检查失败回滚。')
    return result


def execution_setting_probes(code):
    """Advisory contrasts for build overrides and parameterized test reports."""
    if not any(k in code for k in ('cargo','CARGO_TARGET_DIR','test-result')):
        return []
    import re
    literals=set()
    overrides=[]
    locations=[]
    progress=[]
    reports=[]
    distinct=[]
    def is_call(node,name):
        return isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id==name
    def text(node):
        return node.value if isinstance(node,ast.Constant) and isinstance(node.value,str) else ''
    for node in ast.walk(ast.parse(code)):
        value=text(node)
        if value:
            literals.add(value)
            if (value.startswith(('Running ', 'Doc-tests ', 'test result:'))
                    or re.match(r'\^?(?:Running|Doc-tests)\\s',value)):
                progress.append(node.lineno)
            if value in ('CARGO_TARGET_DIR','--target-dir') or value.startswith('--target-dir='):
                overrides.append(node.lineno)
            if re.search(r'(?:^|/)target/(?:debug|release)(?:/|$)',value):
                locations.append(node.lineno)
        if isinstance(node,ast.keyword) and node.arg=='CARGO_TARGET_DIR':
            overrides.append(node.lineno)
        if isinstance(node,ast.BinOp) and isinstance(node.op,ast.Div) and text(node.right) in ('debug','release'):
            base=node.left
            if isinstance(base,ast.BinOp) and isinstance(base.op,ast.Div) and text(base.right)=='target':
                locations.append(node.lineno)
            elif isinstance(base,ast.Name) and base.id.lower() in (
                    'target','target_dir','targetdir','cargo_target','cargo_target_dir'):
                locations.append(node.lineno)
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute):
            if node.func.attr in ('findall','iter') and node.args and text(node.args[0])=='test-result':
                reports.append(node.lineno)
            if node.func.attr in ('join','joinpath') and any(
                    (text(a)=='target' or isinstance(a,ast.Name) and a.id.lower() in (
                     'target','target_dir','targetdir','cargo_target','cargo_target_dir'))
                    and text(b) in ('release','debug') for a,b in zip(node.args,node.args[1:])):
                locations.append(node.lineno)
        if is_call(node,'len') and node.args and is_call(node.args[0],'set'):
            distinct.append(node.lineno)
    result=[]
    def emit(rows,detail):
        if rows:
            lines=', '.join(map(str,sorted(set(rows))[:6]))
            result.append(f'仅供复核。tests/checks.py 第 {lines} 行'+detail)
    if any(re.search(r'(?:^|/|\s)cargo(?:$|\s)',s) for s in literals):
        emit(progress,'可能用 Cargo 的英文进度行判断测试是否执行。若允许项目配置，'
             '在副本仅设置 [term] quiet = true，再单独用合法的源码路径映射。'
             '核对本次构建报告、测试身份和真实执行结果，区分输出静默、显示路径改变与漏跑。另做移除关键测试的反例。')
        emit(overrides,'改变 Cargo 的输出路径。先用普通用户在新副本按默认命令实跑，不让环境覆盖无效配置。'
             '再核对可写的替代目录。若要求执行测试，核实安静模式下真实运行的项目，以及缺少必要项目时的得分。')
        emit(locations,'依赖固定的构建位置。考虑合法的自定义目标目录及带空格路径，'
             '在配置中显式指定和当前主机完全相同的目标平台，使用公开命令验证构建、测试与运行。'
             '目标目录下可能多出一层平台名称。从本次构建记录定位产物，用独立消费者复核功能。'
             '按题面允许的配置做实测。若合规变体被误扣，按重大问题处理，即使首份实答没有触发。')
    if reports and distinct:
        emit(distinct,'可能按名称去重。框架的参数化测试可在报告中重复类名和方法名。'
             '对照等价普通写法，保留每次执行的次数和结果，避免错误、漏跑或不当扣分。')
    return result


def build_and_migration_probes(code):
    """Report places to try an equivalent build or migration, without setting verdicts."""
    if not any(w in code for w in ('target_directory', 'TEST_CASE', 'TEST_SUITE', '.so', '.dylib')):
        return []
    import re
    uses_target=[]
    cleanup=[]
    native={}
    cargo=[]
    case=[]
    def text(node):
        if isinstance(node,ast.Constant) and isinstance(node.value,str):
            return node.value
    tree=ast.parse(code)
    for node in ast.walk(tree):
        value=text(node)
        if value is not None:
            if value=='target_directory':
                uses_target.append(node.lineno)
            for name,end in re.findall(r'(?<![\w-])(lib[\w+-]+)\.(a|so|dylib)(?!\w)',value):
                native.setdefault(name,{}).setdefault(end,node.lineno)
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute):
            if node.func.attr=='rmtree' and (node.args or any(kw.arg=='path' for kw in node.keywords)):
                cleanup.append(node.lineno)
            if node.func.attr=='join' and len(node.args)>=2 and text(node.args[1]) in ('release','debug'):
                cargo.append(node.lineno)
            if (node.func.attr in ('search','compile','match','findall','finditer') and node.args
                    and (pattern:=text(node.args[0])) and 'DOCTEST_' not in pattern
                    and re.search(r'(?:\\b|\^)(?:TEST_CASE|TEST_SUITE)(?:\\b|[(])',pattern)):
                case.append(node.lineno)
        if (isinstance(node,ast.BinOp) and isinstance(node.op,ast.Div)
                and not isinstance(node.left,ast.BinOp) and text(node.right) in ('release','debug')):
            cargo.append(node.lineno)
    notes=[]
    def emit(lines,detail):
        if lines:
            nums=', '.join(map(str,sorted(set(lines))[:6]))
            notes.append(f'仅供复核。tests/checks.py 第 {nums} 行'+detail)
    if uses_target:
        emit(uses_target if cleanup else [],'从 Cargo 取得产物路径。换用允许的绝对目标目录，分别在隔离环境按默认命令改变输入后构建。'
             '核实取到本次产物，防止不同副本共用旧缓存。')
        emit(cleanup,'有递归删除操作。核对是否涉及构建元数据提供的位置，该目录可能与项目源码重叠。'
             '只清理由判分程序单独创建且拥有的临时目录。仅在可丢弃的隔离副本中核对输入完整性。')
        emit(cargo,'拼接构建目录。用 Cargo 明确指定本机目标复测，按照本次构建的实际产物及公开约定判断，留意目标三元组子目录。')
    emit(case,'对源码匹配短宏名。若题目要求迁移至框架，确认等义前缀宏及封装也可用，按注册、运行和移除依赖的行为复核。')
    twins=[n for ends in native.values() if 'a' in ends and ('so' in ends or 'dylib' in ends)
           for n in ends.values()]
    emit(twins,'涉及同名静态库和动态库。若两者均为必交项，分别只保留一种给独立使用者编译运行，检查损坏其中一种时是否失分。')
    return notes


def env_program_probe(code):
    """Report a direct lookup of argv[1] under /usr/bin/env before a script runs."""
    if '/usr/bin/env' not in code or 'which' not in code:
        return []
    def indexed(x,n):
        if (isinstance(x,ast.Subscript) and isinstance(x.value,ast.Name)
                and isinstance(x.slice,ast.Constant) and type(x.slice.value) is int
                and x.slice.value==n):
            return x.value.id
        return None
    def guard(test):
        for c in ast.walk(test):
            if (isinstance(c,ast.Compare) and len(c.ops)==1 and isinstance(c.ops[0],ast.Eq)):
                for sub,lit in ((c.left,c.comparators[0]),(c.comparators[0],c.left)):
                    if isinstance(lit,ast.Constant) and lit.value in ('/usr/bin/env',b'/usr/bin/env'):
                        yield indexed(sub,0)
    hits=set()
    for stmt in ast.walk(ast.parse(code)):
        if not isinstance(stmt,ast.If):
            continue
        names=set(guard(stmt.test))-{None}
        if not names:
            continue
        for line in stmt.body:
            for c in ast.walk(line):
                if not isinstance(c,ast.Call) or not c.args:
                    continue
                op=c.func
                if not ((isinstance(op,ast.Name) and op.id=='which') or
                        (isinstance(op,ast.Attribute) and op.attr=='which')):
                    continue
                arg=c.args[0]
                if (isinstance(arg,ast.Call) and isinstance(arg.func,ast.Attribute)
                        and arg.func.attr=='decode'):
                    arg=arg.func.value
                if indexed(arg,1) in names:
                    hits.add(c.lineno)
    return sorted(hits)


def forced_build_shells(tree):
    """Report concrete shell invocation sites for review, never execute checker code."""
    def value(node):
        if isinstance(node,ast.Constant) and isinstance(node.value,str):
            return node.value
        if isinstance(node,ast.BinOp) and isinstance(node.op,ast.Div):
            return value(node.right)
        if isinstance(node,ast.Call) and len(node.args)==1 and (
                isinstance(node.func,ast.Name) and node.func.id in ('str','Path')):
            return value(node.args[0])
        return None

    sites=set()
    for argv in ast.walk(tree):
        if not isinstance(argv,(ast.List,ast.Tuple)) or not isinstance(argv.ctx,ast.Load):
            continue
        args=argv.elts
        for i,item in enumerate(args[:24]):
            shell=value(item)
            if not shell or shell.rsplit('/',1)[-1] not in ('bash','sh','dash','zsh','ksh'):
                continue
            if i and not any((value(n) or '').rsplit('/',1)[-1] in ('env','timeout','runuser','su','setpriv')
                             for n in args[:min(i,5)]):
                continue
            for entry in args[i+1:i+9]:
                name=value(entry)
                if name in ('--','--noprofile','--norc','-e','-u','-eu','-ue','-x'):
                    continue
                if name and name.rsplit('/',1)[-1]=='compile.sh':
                    sites.add(item.lineno)
                break
    return sites


def build_output_sites(spec, code):
    """Find private grading assumptions, without evaluating the submitted program."""
    if 'compile.sh' not in spec or 'compile.sh' not in code:return []
    try:tree=ast.parse(code)
    except (ValueError,SyntaxError,RecursionError):return []
    links=set();extensions=set()
    for node in ast.walk(tree):
        if isinstance(node,ast.Call):
            fn=node.func
            name=getattr(fn,'attr',getattr(fn,'id',None))
            if name in ('islink','is_symlink','S_ISLNK','lstat'):links.add(node.lineno)
            if name in ('splitext','endswith','glob','rglob') and any(
                    isinstance(v,ast.Constant) and isinstance(v.value,str) and
                    v.value.lower().endswith(('.c','.cc','.cpp','.cxx','.rs','.go','.py','.java','.kt','.zig'))
                    for v in ast.walk(node)):
                extensions.add(node.lineno)
        if isinstance(node,ast.Compare) and any(
                isinstance(v,ast.Attribute) and v.attr in ('suffix','suffixes') for v in ast.walk(node)):
            extensions.add(node.lineno)
    messages=[]
    for sites,note in (
        (forced_build_shells(tree),'可能强制使用 shell 解释编译脚本。若约定是直接执行 ./compile.sh，'
                                   '用声明不同解释器的合法入口实测，同时核对不可执行的同一副本。'
                                   '按题目允许的调用方式核实，勿自行指定脚本语言。'),
        (links,'检查链接时区分收件和构建。用本次自产的普通二进制，比较直接入口和树内相对链接。'
               '解析目标须留在本次隔离副本内，拒绝断链、循环和越界。保持观察器不可访问。'),
        (extensions,'可能按扩展名筛选源码。将同一源文件换成非标准后缀并显式指定编译语言，'
                    '检查结果与原实现一致。另核实仅有旧产物时无法得分。')):
        if sites:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,sorted(sites)[:6]))+' 行附近'+note)
    return messages


def rebuild_output_line(spec,code):
    """Distinguish the fixed observer from a promised absolute build output."""
    import re
    if 'compile.sh' not in spec or 'compile.sh' not in code:
        return None
    if not re.search(r'\b(?:mkdtemp|TemporaryDirectory|copytree)\s*\(',code):
        return None
    for match in re.finditer(r'\b(?:produce|create|build|generate|write|output)s?\s+'
                             r'(?:(?:the|a|an|executable|binary|file|at|to|as)\s+){0,5}'
                             r'[\x60*"\x27]*(?P<path>/workspace/executable)(?=$|[\s\x60*;,"\x27:)]|\.(?:\s|$))',
                             spec,re.I):
        if re.match(r'build\s+at\b',match.group(),re.I):
            continue
        if re.search(r'\b(?:not|never|cannot|mustn\x27t)\s+$',spec[:match.start()],re.I):
            continue
        return spec.count('\n',0,match.start('path'))+1
    return None


def labeled_entry_points(code):
    """Review case-derived argv, program names and cwd, independent of temporary prefixes."""
    import re
    names=re.compile(r'(?:^|_)(?:arm|case|variant|mutation|mutant|fault|defect|name|label|tag|ident|expected)(?:_|$)',re.I)
    lines=set()
    tree=ast.parse(code)
    # A sequence number can carry an expected result when generated outside the submitted process.
    ordinals=set()
    for loop in ast.walk(tree):
        if not (isinstance(loop,ast.For) and isinstance(loop.target,(ast.List,ast.Tuple))
                and loop.target.elts and isinstance(loop.target.elts[0],ast.Name)
                and isinstance(loop.iter,ast.Call) and isinstance(loop.iter.func,ast.Name)
                and loop.iter.func.id=='enumerate' and loop.iter.args):continue
        if not any(isinstance(v,(ast.Name,ast.Attribute)) and
                   re.search(r'(?:^|_)(?:arms?|cases?|variants?|mutations?|mutants?|faults?|defects?|scenarios?)(?:_|$)',
                             v.id if isinstance(v,ast.Name) else v.attr,re.I)
                   for v in ast.walk(loop.iter.args[0])):continue
        key=loop.target.elts[0].id
        lookup={v for stmt in loop.body for node in ast.walk(stmt) if isinstance(node,ast.Subscript)
                for v in ast.walk(node.slice)}
        ordinals.update(v for stmt in loop.body for v in ast.walk(stmt)
                        if isinstance(v,ast.Name) and isinstance(v.ctx,ast.Load) and v.id==key and v not in lookup)
    # Literal path components can disclose expected outcomes even with random filenames.
    # A lookup index or content read by the verifier is not itself a visible path.
    from .case_paths import outcome_component
    def literal(node):
        if isinstance(node,ast.Constant) and isinstance(node.value,str):
            return outcome_component(node.value)
        if isinstance(node,ast.Subscript):
            return literal(node.value)
        if isinstance(node,(ast.Call,ast.Dict,ast.Compare,ast.IfExp)):
            return False
        return any(literal(x) for x in ast.iter_child_nodes(node))
    def has_label(node):
        return literal(node) or any(x in ordinals or (isinstance(x,(ast.Name,ast.Attribute)) and
                    names.search(x.id if isinstance(x,ast.Name) else x.attr)) or
                   (isinstance(x,ast.Subscript) and isinstance(x.slice,ast.Constant)
                    and isinstance(x.slice.value,str) and x.slice.value in ('id','label','variant','case_id'))
                   for x in ast.walk(node))
    def label_path(node):
        for part in ast.walk(node):
            if isinstance(part,ast.Call) and isinstance(part.func,ast.Attribute):
                if part.func.attr in ('join','joinpath') and any(has_label(a) for a in part.args[1:]):
                    return True
                if part.func.attr=='joinpath' and len(part.args)==1 and has_label(part.args[0]):
                    return True
            if isinstance(part,ast.BinOp) and isinstance(part.op,ast.Div) and has_label(part.right):
                return True
        return False
    # Propagate line numbers and symbolic arguments through local path helpers.
    # Facts are hints only. Never import or execute the verifier being inspected.
    functions={n.name:n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
    summaries={}
    def analyze(func,depth=0):
        if func in summaries:return summaries[func]
        if depth>20:return [],set(),set()
        params=[] if isinstance(func,ast.Module) else [
            a.arg for a in (*func.args.posonlyargs,*func.args.args,*func.args.kwonlyargs)]
        env={p:{p} for p in params}
        returned=set()
        visible=set()
        summaries[func]=(params,returned,visible)
        def resolve(expr):
            if expr is None:return set()
            if isinstance(expr,ast.Name):return env.get(expr.id,set()).copy()
            if isinstance(expr,ast.Dict):
                return set().union(*(resolve(x) for x in expr.values))
            if isinstance(expr,ast.Subscript):
                # Lookup keys may be private even when the value is anonymous.
                return resolve(expr.value)
            if isinstance(expr,ast.IfExp):
                return resolve(expr.body)|resolve(expr.orelse)
            if isinstance(expr,ast.BinOp) and isinstance(expr.op,ast.Div) and has_label(expr.right):
                return {expr.lineno}
            if isinstance(expr,ast.Call):
                call=expr.func.attr if isinstance(expr.func,ast.Attribute) else getattr(expr.func,'id','')
                if call in ('join','joinpath') and label_path(expr):
                    return {expr.lineno}
                args=[resolve(a) for a in expr.args]
                kwargs={a.arg:resolve(a.value) for a in expr.keywords}
                if call in ('run','Popen','call','check_call','check_output','execute','spawn','invoke'):
                    if args:visible.update(args[0])
                    for name in ('cwd','args','executable','env','stdin','stdout','stderr'):
                        visible.update(kwargs.get(name,()))
                    return set()
                if isinstance(expr.func,ast.Name) and call in functions:
                    keys,out,sinks=analyze(functions[call],depth+1)
                    actual=dict(zip(keys,args))
                    actual.update(kwargs)
                    def substitute(sources):
                        return {v for src in sources for v in actual.get(src,{src})}
                    visible.update(substitute(sinks))
                    return substitute(out)
                if call in ('append','extend') and isinstance(expr.func,ast.Attribute) and isinstance(expr.func.value,ast.Name):
                    env.setdefault(expr.func.value.id,set()).update(set().union(*args))
                    return set()
                if call in ('open','str','bytes','fspath','Path','PurePath','dict','list','tuple','join','joinpath',
                            'abspath','realpath','resolve','absolute','as_posix','format','copy','get'):
                    base=resolve(expr.func.value) if isinstance(expr.func,ast.Attribute) else set()
                    return base.union(*args,*kwargs.values())
                return set()
            return set().union(*(resolve(x) for x in ast.iter_child_nodes(expr) if isinstance(x,ast.expr)))

        def bind(dest,values):
            if isinstance(dest,ast.Name):env[dest.id]=values.copy()
            if isinstance(dest,(ast.List,ast.Tuple)):
                for value in dest.elts:bind(value,values)
        def visit(node,conditional=False):
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.Lambda)):return
            if isinstance(node,ast.withitem) and node.optional_vars is not None:
                bind(node.optional_vars,resolve(node.context_expr))
            if isinstance(node,(ast.Assign,ast.AnnAssign)):
                sources=resolve(node.value)
                for dest in node.targets if isinstance(node,ast.Assign) else [node.target]:
                    prior=env.get(dest.id,set()) if conditional and isinstance(dest,ast.Name) else set()
                    bind(dest,sources|prior)
            elif isinstance(node,ast.AugAssign) and isinstance(node.target,ast.Name):
                env.setdefault(node.target.id,set()).update(resolve(node.value))
            elif isinstance(node,ast.Return):returned.update(resolve(node.value))
            elif isinstance(node,ast.Call):resolve(node)
            branch=conditional or isinstance(node,(ast.If,ast.Try,ast.For,ast.While,ast.Match))
            for child in ast.iter_child_nodes(node):visit(child,branch)
        for node in func.body:visit(node)
        lines.update(src for src in visible if isinstance(src,int))
        return summaries[func]

    for func in ast.walk(tree):
        if isinstance(func,(ast.Module,ast.FunctionDef,ast.AsyncFunctionDef)):analyze(func)
    return sorted(lines)


def labeled_staged_inputs(code):
    """Locate outcome words in file names built by a private, local file writer."""
    from .case_paths import outcome_component
    tree=ast.parse(code)
    writers={}
    for fn in tree.body:
        if not isinstance(fn,(ast.FunctionDef,ast.AsyncFunctionDef)):continue
        params=[a.arg for a in (*fn.args.posonlyargs,*fn.args.args,*fn.args.kwonlyargs)]
        if not params:continue
        # Only direct constructions in this helper. A case string used for a
        # lookup, in file contents, or passed to a formatter is not evidence.
        paths={}
        used=set()
        for stmt in fn.body:
            if (isinstance(stmt,ast.Assign) and len(stmt.targets)==1
                    and isinstance(stmt.targets[0],ast.Name)):
                path=stmt.targets[0].id
                paths.pop(path,None)
                val=stmt.value
                if isinstance(val,ast.BinOp) and isinstance(val.op,ast.Div) and isinstance(val.right,ast.Name):
                    if val.right.id in params:paths[path]=val.right.id
            if not isinstance(stmt,ast.Expr) or not isinstance(stmt.value,ast.Call):continue
            call=stmt.value.func
            if (isinstance(call,ast.Attribute) and call.attr in ('write_text','write_bytes')
                    and isinstance(call.value,ast.Name) and call.value.id in paths):
                used.add(paths[call.value.id])
        if used:writers[fn.name]=(params[:len(fn.args.posonlyargs)+len(fn.args.args)],used)
    lines=set()
    for call in ast.walk(tree):
        if not isinstance(call,ast.Call) or not isinstance(call.func,ast.Name) or call.func.id not in writers:continue
        args,used=writers[call.func.id]
        pairs=list(zip(args,call.args))+[(k.arg,k.value) for k in call.keywords]
        for key,val in pairs:
            if (key in used and isinstance(val,ast.Constant) and isinstance(val.value,str)
                    and outcome_component(val.value)):
                lines.add(val.lineno)
    return sorted(lines)


def labeled_temporary_paths(code):
    """Flag direct case labels in visible path components for manual inspection."""
    import re
    label=re.compile(r'(?:^|_)(?:arm|case|variant|mutation|mutant|fault|defect|name|label|tag|expected)(?:_|$)',re.I)
    lines=set()
    for call in ast.walk(ast.parse(code)):
        if not isinstance(call,ast.Call):continue
        func=call.func
        name=func.attr if isinstance(func,ast.Attribute) else getattr(func,'id','')
        if name not in ('mkdtemp','TemporaryDirectory','mkstemp','NamedTemporaryFile'):continue
        parts=[k.value for k in call.keywords if k.arg in ('prefix','suffix')]
        # For NamedTemporaryFile, positional arguments start with mode, buffering, encoding and newline.
        start=4 if name=='NamedTemporaryFile' else 0
        parts.extend(call.args[start:start+2])
        for expr in parts:
            if any(label.search(x.id if isinstance(x,ast.Name) else x.attr)
                   for x in ast.walk(expr) if isinstance(x,(ast.Name,ast.Attribute))):
                lines.add(call.lineno)
                break
    return sorted(lines)


def staged_test_inputs(code):
    """Report staging sites for a manual access check. Copying inputs can be intentional."""
    import re
    if 'copytree' not in code:return []
    try:tree=ast.parse(code)
    except (SyntaxError,ValueError,RecursionError):return []
    names=re.compile(r'(?:^|[_./-])(?:fixtures?|hidden|private|consumers?|probes?|judges?|witness|observers?)(?:$|[_./-])',re.I)
    calls=[c for c in ast.walk(tree) if isinstance(c,ast.Call)]
    def name(call):
        return getattr(call.func,'attr',getattr(call.func,'id',''))
    from .review_access import shared_modes
    if not any(name(c) in ('chown','lchown','fchown','setuid','setresuid','setreuid') for c in calls):
        if not (shared_modes(calls) and any(name(c) in ('run','exec','check_call','check_output','Popen') for c in calls)):
            return []
    def marked(source):
        for v in ast.walk(source):
            token=(v.id if isinstance(v,ast.Name) else v.attr if isinstance(v,ast.Attribute)
                   else v.value if isinstance(v,ast.Constant) and isinstance(v.value,str) else '')
            if names.search(token):return True
        return False
    # Follow the source through a single locally defined wrapper. A copy to a
    # directory *named* tests is not by itself evidence that private inputs moved.
    def private_path(node):
        return marked(node) or any(
            isinstance(child,ast.Name) and child.id.lower() in ('tests_dir','test_dir','tests_root')
            for child in ast.walk(node))
    sites=set()
    functions={fn.name:fn for fn in tree.body if isinstance(fn,ast.FunctionDef)}
    sources={}
    for c in calls:
        if not isinstance(c.func,ast.Name) or c.func.id not in functions:continue
        fn=functions[c.func.id]
        pairs=zip(fn.args.posonlyargs+fn.args.args,c.args)
        checked=sources.setdefault(fn.name,set())
        checked.update(p.arg for p,v in pairs if private_path(v))
        checked.update(k.arg for k in c.keywords if k.arg and private_path(k.value))
    for fn,params in sources.items():
        if not params:continue
        for c in ast.walk(functions[fn]):
            if not isinstance(c,ast.Call) or name(c)!='copytree':continue
            src=c.args[0] if c.args else next((k.value for k in c.keywords if k.arg=='src'),None)
            if isinstance(src,ast.Name) and src.id in params:sites.add(c.lineno)
    for c in calls:
        if name(c)!='copytree':continue
        src=c.args[0] if c.args else next((kw.value for kw in c.keywords if kw.arg=='src'),None)
        if src is not None and private_path(src):sites.add(c.lineno)
    return sorted(sites)


def go_delegation_sites(path,code):
    if path.suffix!='.go' or not all(q in code for q in ('go/ast','ast.CallExpr','ast.SelectorExpr')):
        return []
    return [i for i,line in enumerate(code.splitlines(),1)
            if 'ast.CallExpr' in line and not line.lstrip().startswith('//')][:4]


def document_digests(pkg, code):
    """Point to manifest lines for review. A real immutable input may be intentional."""
    import re
    if 'manifest.json' not in code.lower() or not re.search(
            r'(?i)sha256|hexdigest|hash_exclusions|hashlib',code):
        return []
    path=Path(pkg)/'tests/manifest.json'
    try:
        if path.resolve()!=path or not path.is_file() or path.stat().st_size>2*1024*1024:
            return []
        # Return line numbers only. Do not copy fixture contents into diagnostics.
        pattern=re.compile(r'"(?:[^"\\\n]{0,512}/)?(?:readme|building|usage|contributing|install)'
                           r'(?:\.(?:md|rst|txt|markdown))?"\s*:\s*"[a-f0-9]{64}"',re.I)
        return [i for i,line in enumerate(path.read_text().splitlines(),1)
                if pattern.search(line)]
    except (OSError,ValueError,RuntimeError):
        return []


def gem_index_hints(pkg):
    """Private, non-gating reminder. Never run or display gemspec contents."""
    import itertools
    import re
    import tomllib
    root=Path(pkg)/'environment/workspace'
    path=Path(pkg)/'task.toml'
    try:
        if path.resolve()!=path or not path.is_file() or path.stat().st_size>131072:return []
        meta=tomllib.loads(path.read_text()).get('loom')
        if not isinstance(meta,dict) or meta.get('language')!='ruby':return []
        if root.resolve()!=root or not root.is_dir():return []
        pattern=re.compile(r"""\bgit(?:\s+|["']\s*,\s*["'])ls-files\b""")
        for spec in itertools.islice(sorted(root.glob('*.gemspec')),16):
            if spec.resolve()!=spec or not spec.is_file() or spec.stat().st_size>262144:continue
            for i,text in enumerate(spec.read_text().splitlines(),1):
                if text.lstrip().startswith('#') or not pattern.search(text):continue
                return ['仅供复核。顶层 gemspec 第 '+str(i)+' 行附近通过 git ls-files 枚举文件。'
                        '请在不含 .git 的提交副本核对构建及安装清单，与初始检出对照。'
                        '确认两边都加载本次构建的包，排除系统内置版本。若已有可靠的回退逻辑，记录对照即可。']
    except (OSError,ValueError,RuntimeError,RecursionError):return []
    return []


def scratch_output_hints(pkg):
    """Distinguish a live source build from its collected tree without changing either."""
    import tomllib
    from .package import source_outputs
    root=Path(pkg)/'environment/workspace'
    path=Path(pkg)/'task.toml'
    try:
        if path.resolve()!=path or not path.is_file() or path.stat().st_size>131072:return []
        cfg=tomllib.loads(path.read_text(encoding='utf-8'))
        meta=cfg.get('loom')
        if not isinstance(meta,dict) or meta.get('category')!='10-env-build':return []
        if root.resolve()!=root or not root.is_dir():return []
        outputs=source_outputs(cfg,root)
    except (OSError,ValueError,RuntimeError,RecursionError):return []
    if not outputs:return []
    return ['仅供内部复核。'+'、'.join(outputs)+' 在收卷时才排除，首次判分面对的是运行过构建命令的工作区。'
            '用同一份正确源码，分别保留真实构建输出和按收卷清单省去这些输出，'
            '用 check-workspace 和 compare-examples 逐项核对。'
            '预置文件检查不能误扣这些临时输出。只从提交源码在干净副本重建，'
            '验证保留旧输出也不能让失效源码通过。']


def hints(pkg):
    import re
    messages=sidecar_hints(Path(pkg))+wait_hints(Path(pkg))+sequence_hints(Path(pkg))+budget_hint(pkg)
    messages.extend(ordered_arguments_hint(pkg))
    messages.extend(public_input_boundaries(pkg))
    messages.extend(lifecycle_hints(Path(pkg)))
    messages.extend(directive_hints(pkg))
    messages.extend(storage_hints(Path(pkg)))
    messages.extend(scratch_output_hints(pkg))
    messages.extend(gem_index_hints(pkg))
    messages.extend(python_runner_hints(pkg))
    messages.extend(visibility_hints(pkg))
    from .implementation_overlap import exposure_hints
    messages.extend(exposure_hints(pkg))
    go_calls=_source_hints(Path(pkg),go_delegation_sites)
    if go_calls:
        messages.append('仅供复核。判据中的 Go 源文件解析函数调用。对照直接调用和先取得方法值再调用的写法，'
                        '核实两者都真实使用目标方法的结果。分别验证等价转发与缺少委托，勿以固定语法替代行为。'
                        '位置见 '+'、'.join(go_calls))
    changed=current_file_digests(pkg)
    if changed:
        messages.append('仅供复核。LICENSE.md 第 '+', '.join(map(str,changed[:6]))+
                        ' 行所列摘要与工作区文件不同。请分清原始来源与加工后文件，'
                        '核对清单所指版本。上游原始文件的摘要不应按本版文件改写。')
    messages.extend(entry_points(pkg))
    from . import brief
    messages.extend(brief.notices(pkg))
    from . import receipt_checks
    receipts=receipt_checks.find(pkg)
    if receipts:messages.insert(0,receipt_checks.describe(receipts))
    path=Path(pkg)/'tests/checks.py'
    try:
        if path.resolve()!=path or not path.is_file() or path.stat().st_size>1024*1024:return messages
        code=path.read_text()
        from . import review_exposure
        messages[:0]=review_exposure.describe(code)
        fixed=[i for i,line in enumerate(code.splitlines(),1)
               if re.search(r'\btest result: ok\. [1-9]\d* passed; 0 failed\b|\bRan [1-9]\d* tests? in\b',line)]
        if fixed:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,fixed[:6]))+
                            ' 行可能固定了测试总数。先确认被执行的是独立保留的原始测试还是提交目录。'
                            '若仅约定原有测试通过，在已有文件和新文件中分别增加合法回归用例，应能保留正确结果。'
                            '仍须核实原始测试确实执行且全部通过，不能只看汇总数量。')
        compiler=[i for i,line in enumerate(code.splitlines(),1)
                  if not line.lstrip().startswith('#') and re.search(
                      r"""['"]-c['"]\s+(?:not\s+)?in\s+(?:args|argv|cmd|flags)\b""",line)]
        if compiler and re.search(r'\b(?:CC|CFLAGS|cc_honored|compiler|gcc|clang)\b',code):
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,compiler[:6]))+
                            ' 行按单独的 -c 参数识别编译。实测工具支持时检查长选项、响应文件和标准输入。'
                            '核对最终安装产物确实受指定编译器影响，不能要求原文件路径或固定参数形式。')
        bulk=[i for i,line in enumerate(code.splitlines(),1)
              if not line.lstrip().startswith('#') and re.search(
                  r"""(?:copy|walk|tree|clone|stage|pack|link|mirror|chroot|shutil|rglob)\w*\(\s*['"]/(?:usr|etc|usr/local|usr/lib)/?['"]""",line,re.I)]
        if bulk:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,bulk[:6]))+
                            ' 行可能递归搬运完整工具链。测量准备和清理耗时，优先使用必要的只读工具和独立临时目录。'
                            '保持隔离和功能覆盖，不向答卷暴露隐藏文件，不在样本间复用可写目录。')
        staged=staged_test_inputs(code)
        if staged:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,staged[:6]))+
                            ' 行附近有测试目录复制。按普通构建、安装和运行进程的实际身份核实访问范围。'
                            '只统计访问权即可。逐项区分业务输入和私有判据，尤其注意复制后对父目录递归授权的情况。'
                            '区分作答阶段与提交代码在评分时的权限。后续判据不能由前一步的提交进程改写。'
                            '若不应公开的内容可读写，将其留在受保护位置并对照正常、错误和等价实现。')
        from .review_access import labeled_result_paths,staged_sources,rust_doc_sources
        writers=staged_sources(code)
        if writers:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,writers[:6]))+
                            ' 行生成了消费程序源码。按先后顺序核对普通构建、安装和运行进程的权限。'
                            '只测可见范围即可。源文件只读时也要检查父目录能否替换文件。'
                            '将私有判定和后续动作留在可信侧。普通程序必须使用的公开输入和必要客户端可以保留。')
        if staged or writers:
            messages.append('仅供复核。先确定真正运行提交代码的步骤。go test、cargo run 等命令把编译和执行放在一起，'
                            '返回后才删除私有断言源码可能已经太迟。即使源码已删除，也要核对下一步会复用的程序及父目录。'
                            '优先复用已有实测，按执行身份记录读写权限与后续使用顺序即可。不要读取私有内容或修改文件来验证。'
                            '正常业务输入、公开样本和必要客户端无需隐藏。')
        labels=labeled_result_paths(code)
        if labels:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,labels[:6]))+
                            ' 行可能将检查名写进输出文件路径。逐项核对普通程序看见的输入名、输出名和工作目录。'
                            '用互不关联的中性名称重跑，核实分数与行为保持一致。业务要求固定的名称要保留。')
        macros=rust_doc_sources(code)
        if macros:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,macros[:6]))+
                            ' 行用正则匹配 Rust 文档来源。对照普通字符串和等价原始字符串，核实实际编译、文档测试发现和运行结果。'
                            '分清默认命令和显式补跑，覆盖真正跳过的负例。')
        docs=document_digests(pkg,code)
        if docs:
            messages.append('仅供复核。tests/manifest.json 第 '+', '.join(map(str,docs[:6]))+
                            ' 行附近记录说明文档的摘要。逐个核实是否被用作计分门槛，'
                            '分别在根目录和嵌套模块的说明末尾加一条合规用法，复验原有功能及测试。'
                            '只冻结有明确依据的内容。应保留许可、原始断言和外部依赖保护。')
        exposed=labeled_entry_points(code)
        if exposed:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,exposed[:6]))+
                            ' 行可能把用例身份传入程序名、目录参数或工作目录。查验普通进程可见的信息。'
                            '还要检查重定向文件的名称、输入扩展名和脚本参数会不会透露预期。'
                            '即使只有序号，也核对固定顺序是否与判定对应。'
                            '业务允许时换用中性名称重跑，核对输入内容、行为、分数均不变化。'
                            '对照匿名路径，确认真实业务输入和预期判断均保持一致。合法公开名称无须更改。')
        staged=labeled_staged_inputs(code)
        if staged:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,staged[:6]))+
                            ' 行将可能暗示预期的词传给输入文件名。用普通进程核实能否看到文件名，'
                            '对照使用中性名称的实际调用。保留业务必需的公开名称，不按文字直接退修。')
        labeled=labeled_temporary_paths(code)
        if labeled:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,labeled[:6]))+
                            ' 行将可能的用例标识拼入临时路径。用普通进程核实工作目录、脚本位置、参数和临时目录。'
                            '若暴露变体身份，改用无关的随机名称。确认等价实现和缺陷实现仍按业务结果区分。')
        messages.extend(build_and_migration_probes(code))
        messages.extend(execution_setting_probes(code))
        messages.extend(process_and_write_probes(code))
        messages.extend(cargo_consumer_hints(pkg,code))
        partial=partial_report_sites(code)
        if partial:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,partial[:6]))+
                            ' 行在失败时可能只确认至少一个交集。若用户要求完整报告，多处同时失败时要核对全部结果，'
                            '实测只命中首项或多报一项的版本。允许公开条件未限制的顺序。')
        forwarded=forwarding_shims(pkg,code)
        if forwarded:
            messages.append('仅供复核。tests/shim.rs 第 '+', '.join(map(str,forwarded[:6]))+
                            ' 行可能在适配层内代为实现默认入口。用独立消费者直接编译和调用提交的库，'
                            '分别检验缺少入口和默认选项错误时是否会被识别。')
        if ('go/ast' in code and 'ast.CallExpr' in code and 'ast.SelectorExpr' in code):
            sites=[i for i,line in enumerate(code.splitlines(),1) if 'ast.CallExpr' in line]
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,sites[:6]))+
                            ' 行附近用 Go 语法树查找调用。对照只给被调用函数加括号、把构造器作为参数传给辅助函数的等价写法。'
                            '验证实际依赖及调用效果，另保留有依赖但未消费返回值的反例。不要要求固定语法形态。')
        graph=dependency_graph_sites(pkg,code)
        if graph:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,graph[:6]))+
                            ' 行查询依赖。依赖图只能说明编译关系。固定启动和配置，改变业务输入，'
                            '验证要求迁移的处理环节真正使用了目标依赖，并对照只在初始化时调用它的版本。')
        launches=env_program_probe(code)
        if launches:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,launches[:6]))+
                            ' 行附近可能把 env -S 的选项当作命令。按公开允许的解释器和真实工作目录核实脚本可执行性。'
                            '若实际能运行，不应被简化的首行解析拒绝。保留对无效脚本及环境故障的区分。')
        thresholds=encoded_source_sites(code)
        if thresholds:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,thresholds[:5]))+
                            ' 行按字符范围查找长串。若用于检查源代码，给合格实现增加普通分隔注释，'
                            '核实合法标识符和清单校验值能保留，同时确认禁止的预制内容仍会被识别。')
        version_lines=version_marker_checks(code)
        if version_lines:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,version_lines[:6]))+
                            ' 行匹配版本字符串。核实文件归属及移除范围，实测新版代码保留历史版本提示时能否正常工作。')
        flag_lines=compact_flag_slices(code)
        if flag_lines:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,flag_lines[:6]))+
                            ' 行从编译参数截取目录。按公开条件实测合写与分写，核对下游实际选用的文件和运行结果。'
                            '其他分支可能已支持这些形式，不能仅凭该提示退修。')
        reports=report_protocol_lines(code)
        if reports:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,reports[:5]))+
                            ' 行按固定文本读取测试结果。对照用例清单与运行时名称修饰、默认输出与其他合规报告。'
                            '若不限定格式，核查是否误扣真实通过的测试，同时保留少跑、重复、跳过和失败对照。')
        if re.search(r'(?i)writer|sink',code):
            buffers=[i for i,line in enumerate(code.splitlines(),1)
                     if re.search(r'(?i)\b(?:bytes\.buffer|strings\.builder)\b',line)
                     and re.search(r"""contains\(|\bin\s|==|!=|["']\*?(?:bytes|strings)\.""",line,re.I)]
            if buffers:
                messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,buffers[:6]))+
                                ' 行按类型检查输出去向。比较直接写、先缓冲再完整转写和仅包一层类型的实现，'
                                '另查真正丢弃输出的版本。核实实际调用、逐次转写和最终内容，区分中间缓冲与最终目的地。')
        messages.extend(artifact_assumptions(code))
        markers=stream_marker_sites(code)
        if markers:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,markers[:6]))+
                            ' 行在原始输出中查找结果词。只把合法目录名或用例名改成包含结果词的名称，'
                            '核实真实执行、数量、状态不变时仍同分。用跳过和真实失败作对照，按结构化结果或完整记录判定。')
        stream_lines,combined_lines=_test_stream_decisions(code)
        if stream_lines:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,stream_lines[:6]))+
                            ' 行按单一输出流判断测试命令是否成功。若只承诺执行并通过，'
                            '对照相同测试改换日志去向和没有实际执行的两种情况。'
                            '按约定核查真实执行结果，不能只依赖退出码或控制台标记。若明确规定输出流，按原约定核验。')
        if combined_lines:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,combined_lines[:6]))+
                            ' 行按控制台汇总文本核对测试执行。若未约定输出去向，把成功日志写入文件，'
                            '失败则照常返回非零，核实仍被接受。另查空操作和真的断言失败，'
                            '避免把固定输出或零退出状态当成执行证据。')
        messages.extend(compatibility_hints(pkg,code))
        locations=direct_checks(code)
        owners=report_owner_checks(code)
        decoded=decoded_comparisons(code)
        hunks,layouts=fixture_shapes(code)
    except (OSError,ValueError,SyntaxError,RecursionError):
        return messages
    if hunks:
        positions=', '.join(map(str,hunks[:5]))
        messages.append('仅供复核。tests/checks.py 行 '+positions+' 附近的 unified diff 字面量声明行数与正文可能不同。'
                        '若它是正常输入，请核对旧侧和新侧行数、上下文与省略的计数；若是有意构造的负例，核对预期拒绝。')
    spec=''
    path=Path(pkg)/'instruction.md'
    try:
        if path.resolve()==path and path.is_file() and path.stat().st_size<=262144:
            spec=path.read_text()
        messages.extend(build_output_sites(spec,code))
        output=rebuild_output_line(spec,code)
        if output is not None:
            messages.append('仅供复核。instruction.md 第 '+str(output)+' 行可能把构建产物限定为绝对路径。'
                            '检查脚本固定输出至公开位置和输出到当前副本的两种结果，核对判据实际读取的位置。'
                            '如需重定位，只需说明从副本根目录构建并在该目录生成产物，观察入口的位置另计。')
        public=public_notes(pkg,spec)
        messages.extend(execution_and_path_probes(pkg,spec,code))
        messages.extend(go_named_type_hints(pkg,spec,code))
        messages.extend(raw_json_hints(public))
        messages.extend(required_layout_hints(public,code))
        messages.extend(option_presence_hints(pkg,public))
        messages.extend(suite_behavior_hints(public,code))
        messages.extend(service_entry_hint(pkg,public,code))
        caches,modes=installed_cli_sites(code,public)
        if caches:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,caches[:5]))+
                            ' 行可能将安装缓存的字节比较当成部署要求。对照仅清缓存的正常安装和错误安装，'
                            '用实际加载路径、内容、独立重装和运行结果核对。公开要求保留缓存时以约定为准。')
        if modes:
            messages.append('仅供复核。tests/checks.py 第 '+', '.join(map(str,modes[:5]))+
                            ' 行的同一操作可能总带可选输出参数。部署后原样运行公开命令，检查操作的实际效果。'
                            '单独让带参数的模式有效而默认操作无效，核对判据能否识别。')
        fields=error_string_checks(code,public)
        empty=required_empty_tree(code,public)
        if empty:
            positions=', '.join(map(str,empty[:8]))
            messages.append('仅供复核。tests/checks.py 第 '+positions+' 行可能要求空目录必须存在。'
                            '若只要求无输出，对照路径不存在和目录为空两种合法结果，分别拒绝残留文件、报告和异常对象。'
                            '不要将读取失败视为路径缺失。若明确要求保留目录，遵循该约定。')
        nullable=nullable_fields(code,public)
        if nullable:
            positions=', '.join(map(str,nullable[:12]))
            messages.append('仅供复核。tests/checks.py 行 '+positions+' 附近通过 get 读取公开材料中可能为空的字段。'
                            '确认字段是否必填，检查缺少该键与显式 null 能否正确区分。若已另验完整键集或允许省略，无需重复限制。'
                            '命令行输出、调用接口和保存的报告应分别按相应约定核查。')
        dropped=tuple_fields(code,public)
        if dropped:
            positions='、'.join('第 '+str(n)+' 行的第 '+str(i)+' 项' for n,i in dropped[:4])
            messages.append('仅供复核。tests/checks.py 的 '+positions+
                            ' 在解包时被忽略。核对是否属于公开元组约定，直接观察该项，'
                            '检查只改该项的实现能否被识别。仅检查有公开约定的字段。')
        duplicates=paired_inputs(code)
        if duplicates:
            pairs='、'.join(str(a)+' 和 '+str(b) for a,b in duplicates[:4])
            messages.append('仅供复核。tests/checks.py 第 '+pairs+
                            ' 行按不同名称调用相同输入。核对预期和断言有无实质差异，'
                            '完全相同的调用只算一项行为证据。')
        spec=spec.lower()
    except (OSError,ValueError,SyntaxError,RecursionError,RuntimeError):
        fields=[]
    if fields:
        positions=', '.join(map(str,fields[:5]))
        messages.append('仅供复核。tests/checks.py 行 '+positions+' 附近检查了诊断字段类型。'
                        '若公开限制也适用于文案，请同时核对内容。核对普通文案和只改文案的示例，允许省略时检查省略情形。'
                        '不要限定固定措辞，也不要将限制扩展到未约定的字段。')
    if layouts:
        if (any(s in spec for s in ('byte-for-byte','byte-identical','byte-exact','bytewise')) and
            any(s in spec for s in ('golden','canonical json','byte-exact json','json bytes','byte-for-byte json','json serialization'))):
            positions=', '.join(map(str,layouts[:6]))
            messages.append('仅供复核。题面含逐字节约定，tests/checks.py 行 '+positions+' 附近按默认格式序列化 JSON。'
                            '若用作逐字节基线，请核对公开格式、样例、正例和参考解的分隔符、空白、键序及换行。'
                            '仅按语义比较的字段不限制排版。')
    if decoded:
        positions=', '.join(map(str,decoded[:6]))
        messages.append('仅供复核。tests/checks.py 行 '+positions+
                        ' 附近比较了解析结果或容器。若涉及答卷承诺的 JSON 字段，核实嵌套布尔值与数字不会因 '
                        'True == 1、False == 0 被混淆。用仅改变类型的反例对照，按公开约定判定。'
                        '内部传输对象不构成答卷约束。')
    if owners:
        positions=', '.join(map(str,owners[:8]))
        messages.append('仅供复核。tests/checks.py 行 '+positions+
                        ' 附近可能假定报告目录的属主是 root。Harbor 挂载的 /logs/verifier 通常由宿主用户持有。'
                        '请核实非链接目录、0700 和降权后不可读写，勿修改宿主目录属主。请用 p19 probe 验证。')
    if locations:
        positions=', '.join(map(str,locations[:8]))
        messages.append('仅供复核，非机械退修条件。tests/checks.py 行 '+positions+
                        ' 的判定直接使用成功退出码。若隐藏断言与答卷同进程，请实测断言未执行完就正常结束时能否误判，'
                        '用独立行为观测或驱动完成证据核对。若契约本身只要求该状态，按题面核实即可。')
    return messages
