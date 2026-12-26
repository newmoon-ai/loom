"""Locate private implementation overlap for a reviewer. No package is executed."""
from collections import defaultdict
from pathlib import Path
import ast
import os
import stat


def _bounded_files(root):
    """Stop at a fixed tree size. Do not descend into directory links."""
    left=8192
    for parent,dirs,names in os.walk(root,followlinks=False):
        left-=len(dirs)+len(names)
        if left<0:
            return
        dirs.sort()
        for name in sorted(names):
            yield Path(parent)/name


def _lines(root,limit=16777216):
    code={'.go','.rs','.c','.cc','.cpp','.cxx','.h','.hpp','.java','.js','.ts','.rb','.py','.sh',
          '.patch','.diff','.inc','.inl','.cs','.php','.kt','.swift','.txt','.src','.template'}
    if root.is_symlink() or not root.is_dir() or root.resolve()!=root.absolute():
        return
    for p in _bounded_files(root):
        if p.suffix.lower() not in code or p.is_symlink():
            continue
        if limit<19:
            return
        st=p.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_size>min(limit,2097152):
            continue
        limit-=st.st_size
        data=p.read_bytes()
        if b'\0' in data:
            continue
        rows=set()
        for row in data.splitlines():
            if not 19<=len(row)<=320:
                continue
            row=b' '.join(row.split())
            if p.suffix.lower() in ('.patch','.diff'):
                if not row.startswith(b'+') or row.startswith(b'+++'):
                    continue
                row=row[1:].strip()
            if len(row)>=19 and not row.startswith((b'#',b'/*',b'//',b'* ',b'from ',b'import ',b'package ')):
                rows.add(row)
        if rows:
            yield p.relative_to(root).as_posix(),rows


def implementation_overlap(pkg):
    """Report source pairs with substantial overlap beyond the public starter."""
    pkg=Path(pkg)
    try:
        by_line=defaultdict(set)
        solutions={}
        for name,rows in _lines(pkg/'solution',4194304):
            if len(by_line)>=60000:
                break
            if len(rows)<20 or len(rows)>60000:
                continue
            solutions[name]=rows
            for row in rows:
                by_line[row].add(name)
        if not by_line:
            return []
        pairs=[]
        comparisons=0
        for name,rows in _lines(pkg/'tests'):
            found=defaultdict(set)
            for row in rows:
                sources=by_line.get(row,())
                if len(sources)>8:
                    continue
                for source in sources:
                    found[source].add(row)
            for source,common in found.items():
                if len(common)>=20 and 3*len(common)>=min(len(rows),len(solutions[source])):
                    pairs.append((source,name,common,len(rows)))
                    comparisons+=len(common)
            if comparisons>=100000:
                break
        if not pairs:
            return []
        public=set()
        for _,rows in _lines(pkg/'environment/workspace',33554432):
            public.update(row for row in rows if row in by_line)
        result=[]
        for source,name,common,n in pairs:
            match=len(common-public)
            if match>=20 and 3*match>=min(n,len(solutions[source]-public)):
                result.append((source,name,match))
        return sorted(result,key=lambda r:(-r[2],r[0],r[1]))[:6]
    except (OSError,ValueError,RuntimeError):
        return []



def precheck_staging(code):
    """Return locations of shared staging reached by the verifier precheck."""
    if len(code)>2097152 or not any(word in code for word in ('prevalidate','preflight','precheck')):
        return []
    try:
        tree=ast.parse(code)
    except (SyntaxError,ValueError,RecursionError,OverflowError):
        return []
    funcs={f.name:f for f in tree.body if isinstance(f,(ast.FunctionDef,ast.AsyncFunctionDef))}
    todo=[k for k in funcs if k.lstrip('_') in ('prevalidate','preflight','precheck')]
    visited=set()
    lines=set()
    while todo:
        key=todo.pop()
        if key in visited:
            continue
        visited.add(key)
        for node in ast.walk(funcs[key]):
            if not isinstance(node,ast.Call):
                continue
            if isinstance(node.func,ast.Name) and node.func.id in funcs:
                todo.append(node.func.id)
            name=getattr(node.func,'attr',getattr(node.func,'id',''))
            if name in ('mkdtemp','TemporaryDirectory','NamedTemporaryFile','mkstemp'):
                for kw in node.keywords:
                    if kw.arg=='dir' and isinstance(kw.value,ast.Name) and kw.value.id.upper() in (
                            'PUB','PUBLIC','PUBLIC_DIR','STAGING','SHARED','SHARED_DIR','WS'):
                        lines.add(node.lineno)
    return sorted(lines)[:6]


def exposure_hints(pkg):
    """Give reviewers pointers only. Similarity and shared input files are often intentional."""
    messages=[]
    pairs=implementation_overlap(pkg)
    if pairs:
        messages.append('仅供复核。测试材料与参考实现含有较大段相同代码。扣除可见起点后，单组最多约 '+
                        str(pairs[0][2])+' 行。请检查预检、构建和运行各阶段，确认答卷的执行身份无法读取参考源码、'
                        '标准结果或修改判据。可核对目录权限及清理顺序。受保护的复用、正常输入和独立客户端可保留。')
    path=Path(pkg)/'tests/checks.py'
    try:
        st=path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_size>2097152 or path.resolve()!=path.absolute():
            return messages
        staged=precheck_staging(path.read_text(encoding='utf-8'))
    except (OSError,ValueError,RuntimeError):
        return messages
    if staged:
        messages.append('仅供复核。预检调用了可能共享的暂存目录，见 tests/checks.py 第 '+
                        '、'.join(map(str,staged))+' 行。请跟踪预检写出的内容在下一次作答程序启动时是否仍可读，'
                        '尤其是待计分的标准输出。预检私有结果应仅主控可见或提前清理。合法输入不受此限。')
    return messages
