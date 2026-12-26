"""Nonsigning diagnostics on commands actually reported by the private verifier."""
from __future__ import annotations

import os
from pathlib import Path
import re
import stat
import sys


_MAX_BYTES = 16 << 20
_MAX_LINES = 100_000
_TOKEN = re.compile(r"""'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*["]""")
_IDENTIFIER = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{4,159}')
_OUTCOME = re.compile(
    r'(?:^|[_.-])(?:invalid|malformed|reject(?:s|ed)?|fatal|corrupt(?:ed)?|bad|fail(?:s|ed)?|'
    r'err(?=[-_][a-z0-9])|should[-_]fail|should[-_]pass|expected[-_]error|'
    r'write[-_]error|must[-_]reject|expect[-_]reject)(?=$|[_.-])', re.I)
_PREFIXES = ('report-', 'input-', 'output-', 'case-', 'scenario-', 'run-', 'test-')


def outcome_component(value):
    """Match whole tokens in filename components, including static path literals."""
    return any(_OUTCOME.search(part) for part in value.split('/') if part)


def _command(line):
    """Read only flat string arguments from the logger's repr, never any result text."""
    if not line.startswith(b'run ['):
        return ()
    s = line[:16384].decode('utf-8', 'replace')
    offset = 5
    argv = []
    for _ in range(128):
        m = _TOKEN.match(s, offset)
        if not m or len(m[0]) > 4096:
            return ()
        # Repr escaping never has to be decoded to recognize plain UTF-8 paths.
        argv.append(m[0][1:-1])
        offset = m.end()
        if s.startswith('] exit ', offset):
            return argv
        if not s.startswith(',', offset):
            return ()
        offset += 1
        while offset < len(s) and s[offset] == ' ':
            offset += 1
    return ()


def _path_categories(argv, names):
    exact = outcome = False
    for value in argv:
        if value.startswith('-') and '=' in value:
            value = value.partition('=')[2]
        # Dispatchers can receive the entire private identifier as a single argument.
        if len(value) <= 160 and value in names:
            exact = True
        # Never inspect text, inline programs or addresses as though they were paths.
        if '/' not in value and _IDENTIFIER.fullmatch(value) and '.' in value:
            # A bare filename may be relative to the working directory.
            outcome |= outcome_component(value)
        if (len(value) > 1024 or '/' not in value or '://' in value or
                not re.fullmatch(r'[-\w/+.@, ]+', value) or value.count('/') > 64):
            continue
        outcome |= outcome_component(value)
        for part in value.split('/'):
            if not part:
                continue
            for token in (part, part.rpartition('.')[0]):
                if token in names or any(token.startswith(k) and token[len(k):] in names for k in _PREFIXES):
                    exact = True
    return exact, outcome


def inspect_command_log(log: Path, results):
    """Counts are lower bounds. No captured command, user text, or path leaves the reader."""
    names = {r['name'] for r in results if _IDENTIFIER.fullmatch(r['name']) and
             any(c in r['name'] for c in '.-_')}
    groups = {'exact': [], 'outcome': []}
    counts = dict.fromkeys(groups, 0)
    st = log.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or log.resolve() != log.absolute():
        raise ValueError('not a private regular log')
    fd = os.open(log, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        if not os.path.samestat(st, os.fstat(stream.fileno())):
            raise ValueError('different log')
        data = stream.read(_MAX_BYTES + 1)
    truncated = len(data) > _MAX_BYTES
    calls = 0
    start = 0
    for i in range(1, _MAX_LINES + 1):
        if start >= min(_MAX_BYTES, len(data)):
            break
        end = data.find(b'\n', start)
        if end == -1:
            end = len(data)
        argv = _command(data[start:min(end,start+16384)])
        start = end + 1
        if not argv:
            continue
        calls += 1
        for key, seen in zip(('exact', 'outcome'), _path_categories(argv, names)):
            if seen:
                counts[key] += 1
                if len(groups[key]) < 5:
                    groups[key].append(i)
    return dict(calls=calls, **counts, lines=groups, truncated=truncated or start < len(data))


def advise(directory, observation):
    """Private, optional hint only. Keeps the control results and all release evidence intact."""
    try:
        found = inspect_command_log(directory/'verifier'/'verifier.log', observation['test_results'])
    except (OSError, ValueError, RuntimeError, TypeError, KeyError):
        return
    if not (found['exact'] or found['outcome']):
        return
    numbers = sorted(set(found['lines']['exact'] + found['lines']['outcome']))
    print('仅供初审。参考解 verifier.log 第 '+', '.join(map(str,numbers))+
          f" 行等处，所读启动参数有 {found['exact']} 次路径名或独立参数与判分项相同，"
          f"{found['outcome']} 次路径带有可能暗示预期的词。"
          '核实被测进程或导入的库是否可见，公开参数和业务路径应保留。将其他名称换成无关标识复测，'
          '检查输入字节与行为不变。仅凭文字重合不能判定泄露。',file=sys.stderr,flush=True)
