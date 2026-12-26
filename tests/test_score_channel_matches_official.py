"""我们的分数通道检查必须**和官方那条等价**，不许更宽。

为什么用测试钉住：2026-11-28 实测，我们那条正则写成 `(?:\\$R\\b|/logs/verifier)` ——
变量形式也放过 —— 而官方那条（`tools/official/tb_official.py` 的 `VERIFIER_LOCK`）
**不解析变量**，只认 `chmod 0700` 后面紧跟的字面 `/logs/verifier`。

后果：一个四臂全过、我们这道闸门也全绿的**已交付**包（08/tony9402__baekjoon）
在转成官方布局之后被判 `score-channel FAIL no chmod 0700 /logs/verifier`。
保护其实在（`R=/logs/verifier` 然后 `chmod 0700 "$R"`），只是那条正则看不见它。
而且我们那条提示的措辞写着「官方 Harbor 也查这条」—— **比官方宽，却声称覆盖了官方。**

这是「同一件事在两处有两种口径，于是有人按其中一处做、再被另一处判掉」那一族问题
（常设规则 24、26 的同族）。这个测试把两条正则放在同一批样本上比，必须逐条同意。
"""
import ast
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _official_lock():
    spec = importlib.util.spec_from_file_location(
        "tb_official", os.path.join(ROOT, "tools", "official", "tb_official.py"))
    tb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tb)
    return tb.VERIFIER_LOCK


def _ours():
    """把 check_delivery.py 里那条正则抽出来 —— 抽不到就是它被改走了形，也该失败。"""
    body = open(os.path.join(ROOT, "core", "tools", "check_delivery.py"),
                encoding="utf-8").read()
    m = re.search(r"_LOCK = re\.compile\(\s*(.*?)\)\n_lock_literal", body, re.S)
    assert m, "check_delivery.py 里找不到 _LOCK 的定义（它被改名或改写了？）"
    # ast.literal_eval 而不是 eval：它只认字面量。相邻字符串的隐式拼接由解析器处理，
    # 所以这条分几行写的正则照样解得出来 —— 但要**包一层括号**，
    # 否则续行的缩进会让它报 IndentationError（源码里那几行是缩进过的）。
    return re.compile(ast.literal_eval("(" + m.group(1).strip().rstrip(",") + ")"))


SAMPLES = [
    # (判据片段, 官方该不该认)
    ('chmod 0700 /logs/verifier', True),
    ('chmod 0700 "/logs/verifier"', True),
    ('/usr/bin/chmod 0700 /logs/verifier 2>/dev/null || true', True),
    ('chmod 0700 /logs/verifier/', True),
    ('chmod -R go-rwx /logs/verifier', True),
    ('install -d -m 700 /logs/verifier', True),
    ('os.chmod("/logs/verifier", 0o700)', True),
    # 变量形式：官方看不见 —— 我们也必须看不见，否则就是「比官方宽」
    ('R=/logs/verifier\nchmod 0700 "$R"', False),
    ('R=/logs/verifier\n/usr/bin/chmod 0700 "$R" 2>/dev/null || true', False),
    ('chmod 0700 "${VDIR}"', False),
    # 压根没锁
    ('chmod 0700 /run/out', False),
    ('mkdir -p /logs/verifier', False),
]


def test_our_pattern_agrees_with_the_official_one():
    off, ours = _official_lock(), _ours()
    disagree = []
    for code, _want in SAMPLES:
        a, b = bool(off.search(code)), bool(ours.search(code))
        if a != b:
            disagree.append("%r 官方=%s 我们=%s" % (code[:46], a, b))
    assert not disagree, "两条正则不同意：\n  " + "\n  ".join(disagree)


def test_the_variable_form_is_not_accepted():
    """这一条单独立出来，因为它就是那次事故的形状。"""
    ours = _ours()
    assert not ours.search('R=/logs/verifier\nchmod 0700 "$R"')
    assert ours.search('chmod 0700 /logs/verifier')


def test_the_shared_template_uses_the_literal_form():
    """模板是十类共用的 —— 它写错一次，每个包都栽同一条。"""
    t = open(os.path.join(ROOT, "core", "delivery", "templates", "tests", "test.sh"),
             encoding="utf-8").read()
    assert _official_lock().search(t), "共用模板里的锁分数通道那一行不是字面路径形式"


def test_heredoc_rule_matches_official():
    """`solution-heredoc` 也要和官方同口径（同一个正则、同一个 20 行上限）。

    这是第三次发现「我们的格式闸门比官方宽」：分数通道、`[task].description`、长 heredoc。
    前两次都让一个「我们全绿」的包在官方那一关挂掉，所以这里把阈值和正则一起钉住。
    由 03/opsengine__cpulimit-smoke 的审计指出（`solve.sh:23` 起 39 行 heredoc）。
    """
    import re as _re
    cd = open(os.path.join(ROOT, "core", "tools", "check_delivery.py"), encoding="utf-8").read()
    tb_src = open(os.path.join(ROOT, "tools", "official", "tb_official.py"), encoding="utf-8").read()
    m_ours = _re.search(r"^_HEREDOC = re\.compile\((.*)\)$", cd, _re.M)
    m_off = _re.search(r"^HEREDOC = re\.compile\((.*)\)$", tb_src, _re.M)
    assert m_ours and m_off, "两边的 HEREDOC 正则至少有一个找不到了"
    import ast as _ast
    ours = _ast.literal_eval(m_ours.group(1))
    off = _ast.literal_eval(m_off.group(1))
    assert ours == off, "正则不一致：\n  我们 %r\n  官方 %r" % (ours, off)
    assert "_j - _i - 1 > 20" in cd, "我们这边的 20 行上限不在了"
    assert "j - i - 1 > 20" in tb_src, "官方那边的 20 行上限不在了（口径变了要同步）"


def _our_code_fn():
    body = open(os.path.join(ROOT, "core", "tools", "check_delivery.py"), encoding="utf-8").read()
    m = re.search(r"^def _official_code\(root\):\n(?:    .*\n|\n)+", body, re.M)
    assert m, "check_delivery.py 里找不到 _official_code"
    ns = {"os": os, "re": re}
    exec(m.group(0), ns)
    return ns["_official_code"]


def test_both_read_the_same_files(tmp_path):
    """正则对齐了、喂给正则的文件没对齐，照样是两种口径（清进程写在 tests/judge.py 里的那次假 FAIL）。"""
    spec = importlib.util.spec_from_file_location(
        "tb_official", os.path.join(ROOT, "tools", "official", "tb_official.py"))
    tb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tb)
    files = {
        "test.sh": "#!/bin/bash\nchmod 0700 /logs/verifier   # 锁\npython3 /tests/judge.py\n",
        "judge.py": 'import os\nfor p in os.listdir("/proc"):  # 清进程\n    pass\n',
        "hidden/helper": "pkill -9 -u nobody\n",
        "hidden/data.json": "pkill -9 -u nobody\n",
        "hidden/blob.py": "x = 1\n" * 400000,
    }
    for rel, txt in files.items():
        f = tmp_path / "tests" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(txt)
    (tmp_path / "tests" / "bin").write_bytes(b"\xff\xfe\x00pkill -9 -u x")
    root = tmp_path / "tests"
    official = tb._code_lines(p for p in sorted(root.rglob("*")) if p.is_file() and p.suffix in ("", ".sh", ".py")
                              and p.stat().st_size < 2000000)
    ours = _our_code_fn()(str(root))
    assert sorted(ours.split("\n")) == sorted(official.split("\n"))
    assert tb.REAP.search(ours) and tb.VERIFIER_LOCK.search(ours)
    assert "清进程" not in ours and "x = 1" not in ours


def test_our_reap_regex_agrees_with_the_official_one():
    spec = importlib.util.spec_from_file_location(
        "tb_official", os.path.join(ROOT, "tools", "official", "tb_official.py"))
    tb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tb)
    body = open(os.path.join(ROOT, "core", "tools", "check_delivery.py"), encoding="utf-8").read()
    m = re.search(r"_REAP = re\.compile\(\s*(.*?)\)\nok\(", body, re.S)
    assert m
    ours = re.compile(ast.literal_eval("(" + m.group(1).strip().rstrip(",") + ")"))
    for x in ("pkill -9 -u nobody", "pkill -KILL -U 65534", "killall -9 -u nobody", "kill -9 -1", "kill -KILL -1",
              "for p in /proc/[0-9]*; do", 'os.listdir("/proc")', "os.listdir( '/proc' )", 'Path("/proc").iterdir()',
              "Path('/proc').glob('*')", "pkill -9 -f server", "kill -9 $PID", "os.listdir('/tmp')", "pkill nobody", ""):
        assert bool(ours.search(x)) == bool(tb.REAP.search(x)), x
