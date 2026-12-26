from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace.review_hints import direct_checks,hints


@pytest.mark.parametrize("op", ["must produce", "should write", "must generate", "creates", "must output", "should build"])
def test_absolute_rebuild_output_warns_only_at_output_instructions(tmp_path,op):
    tests=tmp_path/'tests';tests.mkdir()
    f=tests/'checks.py'
    code="import tempfile\nd=tempfile.mkdtemp()\nrun(['./compile.sh'],cwd=d)\n"
    f.write_text(code)
    brief=tmp_path/'instruction.md'
    opening='Observe /workspace/executable.\nRun ./compile.sh from a clean copy.\n'
    contract=opening+'The script '+op+'\n`/workspace/executable`.'
    brief.write_text(contract)
    def notices():
        return [s for s in hints(tmp_path) if '构建产物' in s and '绝对路径' in s]
    first=notices()
    assert len(first)==1 and '第 4 行' in first[0] and '仅供复核' in first[0]
    assert brief.read_text()==contract and f.read_text()==code
    for other in (opening+'Produce ./executable.', opening+'Run /workspace/executable.',
                  opening+'A working build at /workspace/executable is available.',
                  opening+'must produce /workspace/executable.old',
                  opening+'must produce /workspace/executable/other',
                  opening+'must not write /workspace/executable'):
        brief.write_text(other)
        assert not notices()
    brief.write_text(contract)
    f.write_text("run(['./compile.sh'],cwd='/workspace')\n")
    assert not notices()


def test_go_side_effects_and_initializer_forms_are_reviewed_separately(tmp_path):
    p=tmp_path/'instruction.md'
    p.write_text("Fix the defect.\nDo not add package-level side\neffects.")
    tests=tmp_path/'tests'/'helper'
    tests.mkdir(parents=True)
    f=tests/'main.go'
    code='package main\n// ast.CallExpr\n// report pkg-call\n'
    f.write_text(code)
    def notes():
        return [s for s in hints(tmp_path) if '常规错误值' in s]
    first=notes()
    assert len(first)==1 and '仅供复核' in first[0]
    assert 'instruction.md 第 2 行' in first[0] and 'tests/helper/main.go 第 3 行' in first[0]
    assert '命名值后再包装' in first[0] and '真实计数副作用' in first[0]
    assert '新分配的局部值和已共享的存储' in first[0]
    assert f.read_text()==code
    for other in (code.replace('pkg-call','other'),code.replace('ast.CallExpr','ast.File')):
        f.write_text(other)
        assert not notes()
    f.write_text(code)
    p.write_text("No package-level side effects. Package-level variables may only be constants.")
    assert not notes()
    p.write_text("Package-level failures are failures.")
    assert not notes()
    p.write_text("Avoid package-level side effects.")
    f.rename(f.with_name("main_test.go"))
    assert not notes()
    f.symlink_to(f.with_name("main_test.go"))
    assert not notes()


@pytest.mark.parametrize("lookup",["shutil.which(parts[1].decode('utf8'))","which(parts[1])"])
def test_env_script_launch_observation_does_not_change_archive(tmp_path,lookup):
    from workspace.review_hints import env_program_probe
    code="if parts[0] == b'/usr/bin/env':\n    if not "+lookup+":\n        reject()\n"
    d=tmp_path/'tests';d.mkdir()
    f=d/'checks.py';f.write_text(code)
    assert env_program_probe(code)==[2]
    assert env_program_probe(code.replace("parts[0] == b'/usr/bin/env'","'/usr/bin/env' == parts[0]"))==[2]
    notes=[s for s in hints(tmp_path) if 'env -S' in s]
    assert len(notes)==1 and '第 2 行' in notes[0] and '仅供复核' in notes[0]
    assert f.read_text()==code
    for other in (code.replace('parts[1]','parts[2]'),code.replace('parts[1]','arg[1]'),
                  code.replace('which','exists'),code.replace('env','bash'),
                  code.replace('==','!='),code.replace('parts[1]','command')):
        assert env_program_probe(other)==[]


@pytest.mark.parametrize("snippet,fragment,wrong",[
    ("p = os.path.join(meta.get('target_directory'), 'release', 'libx.rlib')",
     '目标三元组', 'target_directory'),
    ("p = Path(meta['target_directory']) / 'debug' / 'app'", '目标三元组', 'debug'),
    (r"if re.search(r'\bTEST_CASE(_TEMPLATE)?\b', src): pass", '等义前缀宏', 'search'),
    (r"rx = re.compile(r'\bTEST_SUITE\b')", '等义前缀宏', 'TEST_SUITE'),
    ("files = ['dist/libz.a', 'dist/libz.so.1']", '同名静态库和动态库','libz.a'),
    ("files = ['libfa.dylib','libfa.a']", '同名静态库和动态库','libfa.a'),
])
def test_build_migration_notes_are_advisory(tmp_path,snippet,fragment,wrong):
    from workspace.review_hints import build_and_migration_probes
    d=tmp_path/'tests';d.mkdir()
    f=d/'checks.py'
    raw='\n'+snippet+'\n'
    f.write_text(raw)
    notes=[m for m in hints(tmp_path) if fragment in m]
    assert len(notes)==1 and '第 2 行' in notes[0] and '仅供复核' in notes[0]
    assert f.read_text()==raw
    assert not build_and_migration_probes(raw.replace(wrong,'unrelated'))
    assert not build_and_migration_probes('# '+snippet)
    f.unlink()
    real=tmp_path/'file';real.write_text(raw)
    f.symlink_to(real)
    assert not any(fragment in m for m in hints(tmp_path))


def test_build_migration_controls():
    from workspace.review_hints import build_and_migration_probes
    assert not build_and_migration_probes("p=Path(meta['target_directory']) / triple / 'release'")
    assert not build_and_migration_probes("x=['liba.a','libb.so','.a','.so','liba.software']")
    assert not build_and_migration_probes(r"rx=re.compile(r'\b(?:DOCTEST_)?TEST_CASE\b')")


def test_return_status_hint_is_local_and_non_gating(tmp_path):
    code="""def evaluate(run, check):
    for name in names:
        proc = run([binary,name])
        passed = proc.returncode == 0
        detail = proc.stdout
        check(name, passed, detail)
    check('other', 0 == proc.returncode)
    check('value',proc.returncode == 0 and proc.stdout == expected)
"""
    assert direct_checks(code)==[4,7]
    t=tmp_path/'tests';t.mkdir()
    f=t/'checks.py';f.write_text(code)
    before=f.read_bytes()
    assert '4, 7' in hints(tmp_path)[0] and f.read_bytes()==before
    assert {p.name for p in t.iterdir()}=={'checks.py'}


def test_hint_does_not_infer_across_branches_or_extended_checks():
    code="""def check_one():
    ok = result.returncode == 0
    ok = ok and confirmed
    emit(name, ok)
    if verbose:
        passed=run(cmd).returncode == 0
    check(name, passed)
    check(name, result.returncode==1)
    check(name, result.returncode==False)
"""
    assert direct_checks(code)==[]


def test_hints_are_optional_for_other_languages_or_formats(tmp_path):
    assert hints(tmp_path)==[]
    (tmp_path/'tests').mkdir()
    f=tmp_path/'tests/checks.py'
    f.write_text('broken syntax=(')
    assert hints(tmp_path)==[]
    f.write_text("raise RuntimeError('not executed')")
    assert hints(tmp_path)==[]


def test_report_owner_check_is_separate_from_private_tests(tmp_path):
    root=tmp_path/'tests';root.mkdir()
    f=root/'checks.py'
    f.write_text("""LOGS = '/logs/verifier'
assert os.stat('/tests').st_uid == 0
logs = os.stat(LOGS)
assert logs.st_uid == 0
v = Path("/logs/verifier")
vst = v.stat()
if vst.st_uid != 0: raise ValueError()
st = os.stat('/logs/verifier')
check('logs', 0 == st.st_uid)
assert st.st_uid != 2000
""")
    [message]=hints(tmp_path)
    assert '4, 7, 9' in message and 'p19 probe' in message
    f.write_text("""logs = Path('/logs/verifier')
assert os.stat('/tests').st_uid == 0
assert logs.stat().st_uid != 2000
""")
    assert hints(tmp_path)==[]


def test_visible_copy_with_stale_user_and_timeout_warns_without_blocking(tmp_path):
    ws=tmp_path/'environment/workspace'
    ws.mkdir(parents=True)
    file=ws/'TASK.md'
    text=''.join('Instruction %d\n'%n for n in range(10))+'Run as uid 2000\nBudget 3000 seconds\n'
    (tmp_path/'instruction.md').write_text(text)
    file.write_text(text.replace('2000','65534').replace('3000','1800'))
    initial=file.read_text()
    [hint]=hints(tmp_path)
    assert 'TASK.md' in hint and '11-12' in hint and file.read_text()==initial
    file.write_text(text)
    assert hints(tmp_path)==[]
    file.write_text('Read this independent glossary.\n')
    assert hints(tmp_path)==[]
    file.unlink()
    file.symlink_to(tmp_path/'instruction.md')
    assert hints(tmp_path)==[]


def test_nested_timer_prompts_on_child_sources_only(tmp_path):
    judge=tmp_path/'tests'/'judge'
    judge.mkdir(parents=True)
    (judge/'main.go').write_text('ctx, cancel := context.WithTimeout(ctx, d)\nexec.CommandContext(ctx, cmd)\n')
    (judge/'proxy.c').write_text('while (poll(&item, 1, duration) < 0) { return; }\n')
    (judge/'server.py').write_text('try: read()\nexcept socket.timeout: return_wrong = True\n')
    (judge/'driver.py').write_text('try: run()\nexcept subprocess.TimeoutExpired: raise Fail("client")\n')
    (judge/'test.py').write_text('try: run()\nexcept TimeoutError: raise RuntimeError("invalid")\n')
    (judge/'safe.py').write_text('try: run()\nexcept TimeoutError: raise\n')
    (judge/'skip.py').symlink_to(judge/'driver.py')
    (judge/'bad.py').write_text('except TimeoutError: pass\n')
    (judge/'fixtures').mkdir()
    (judge/'fixtures/unused.py').write_bytes((judge/'driver.py').read_bytes())
    [msg]=hints(tmp_path)
    for name in ('main.go','proxy.c','server.py','driver.py','协议超时','装置'):assert name in msg
    for name in ('test.py','skip.py','bad.py','safe.py','unused.py'):assert name not in msg


def test_nested_timer_hints_ignore_unrelated_timeouts(tmp_path):
    t=tmp_path/'tests';t.mkdir()
    (t/'client.go').write_text('client := &http.Client{Timeout: time.Second}\n')
    (t/'handler.go').write_text('ctx,cancel := context.WithTimeout(parent,time.Second)\n')
    (t/'watch.py').write_text('wait(timeout=45)\n')
    assert hints(tmp_path)==[]


def test_json_advice_points_to_real_comparisons_not_string_checks(tmp_path):
    from workspace.review_hints import decoded_comparisons
    code="""import json
def compare(answer,expected):
    data=json.loads(answer)
    if data == 'missing':
        return False
    if data != expected:
        return False
    return data['report'] == {'counts': [0,1]}
def another(value):
    return json.loads(value)=={'ok':True}
"""
    assert decoded_comparisons(code)==[6,8,10]
    assert decoded_comparisons("def f(x): return x == [0,1]")==[]
    folder=tmp_path/'tests';folder.mkdir()
    f=folder/'checks.py';f.write_text(code)
    [hint]=hints(tmp_path)
    assert '6, 8, 10' in hint and 'JSON' in hint and f.read_text()==code


@pytest.mark.parametrize('form',[
    "[x[2:] for x in args if x.startswith('-I')]",
    "{item[2:] for item in flags if item.startswith('-L')}",
    "(opt[8:] for opt in args if opt.startswith('-isystem'))",
    "[flag[10:] for flag in argv if flag.startswith('-idirafter')]",
])
def test_compiler_option_hint_is_advisory_only(tmp_path,form):
    from workspace.review_hints import compact_flag_slices
    code='flags=[]\npaths='+form+'\n'
    assert compact_flag_slices(code)==[2]
    d=tmp_path/'tests';d.mkdir()
    f=d/'checks.py';f.write_text(code)
    messages=[msg for msg in hints(tmp_path) if '编译参数' in msg]
    assert len(messages)==1 and '第 2 行' in messages[0]
    assert '分写' in messages[0] and '仅供复核' in messages[0] and '下游' in messages[0]
    assert f.read_text()==code


@pytest.mark.parametrize('code',[
    "[x[1:] for x in options if x.startswith('-I')]",
    "[x[2:] for x in options if x.startswith('-D')]",
    "[x[2:] for x in options if y.startswith('-I')]",
    "[x[2:] for x in options if not x.startswith('-L')]",
    "[x for x in options if x.startswith('-I')]",
    "[x[2:] for x in options if x.startswith(prefix)]",
    "# [x[2:] for x in options if x.startswith('-I')]",
])
def test_other_comprehensions_have_no_compiler_hint(code):
    from workspace.review_hints import compact_flag_slices
    assert compact_flag_slices(code)==[]


@pytest.mark.parametrize('code,lines',[
    ("for arg in tokens:\n    if arg.startswith('-I') and len(arg)>2:\n        d=arg[2:]",[2]),
    ("if not name.startswith('-L') or len(name)==2:\n    raise ValueError\nuse(name[2:])",[1]),
    ("if opt.startswith('-L'):\n    result.append(opt[2:])",[1]),
    ("if x.startswith('-I'):\n    d=other[2:]",[]),
    ("if x.startswith('-I'):\n    use(x)\nd=x[2:]",[]),
    ("if x.startswith('-D'):\n    use(x[2:])",[]),
    ("if x.startswith('-I'):\n    use(x[1:])",[]),
    ("if not x.startswith('-I'):\n    reject()\nuse(x[2:])",[]),
    ("if x == '-I':\n    use(next(tokens))",[]),
])
def test_compiler_option_statements(code,lines):
    from workspace.review_hints import compact_flag_slices
    assert compact_flag_slices(code)==lines


def test_notice_workspace_digests_are_advisory_scoped_and_exact(tmp_path):
    import hashlib
    from workspace.review_hints import current_file_digests
    d=tmp_path/'environment/workspace'
    d.mkdir(parents=True)
    data=b'file with exact line endings\r\n'
    (d/'library.pc.in').write_bytes(data)
    other=tmp_path/'other'
    other.write_text('outside')
    (d/'link').symlink_to(other)
    (d/'dir').symlink_to(tmp_path,target_is_directory=True)
    h=hashlib.sha256(data).hexdigest()
    bad='a'*64
    def row(path,ref=bad):
        return '| \x60environment/workspace/'+path+'\x60 | upstream | \x60'+ref+'\x60 |'
    lines=[row('library.pc.in',h.upper()),row('library.pc.in'),row('library.pc.in')+' '+h+' |',
           row('missing'),row('link'),row('dir/other'),row('../../other'),row('/library.pc.in'),
           row('library.pc.in',bad[:40]),row('library.pc.in')+' environment/workspace/missing |',
           row('library.pc.in').replace('environment/workspace','original/workspace')]
    f=tmp_path/'LICENSE.md';s='\n'.join(lines)
    f.write_text(s)
    assert current_file_digests(tmp_path)==[2]
    [msg]=hints(tmp_path)
    assert 'LICENSE.md 第 2 行' in msg and '仅供复核' in msg and '原始' in msg
    assert f.read_text()==s and (d/'library.pc.in').read_bytes()==data
    f.unlink()
    other.write_text(s)
    f.symlink_to(other)
    assert current_file_digests(tmp_path)==[]


def test_version_detection_is_a_prompt_not_a_rejection(tmp_path):
    from workspace.review_hints import version_marker_checks
    code="""HISTORY=(b"old = '2.7.1'", b"code = 20701")
def is_legacy(buf):
    return any(s in buf for s in HISTORY)
def drop(path):
    path.unlink()
"""
    d=tmp_path/'tests';d.mkdir()
    f=d/'checks.py';f.write_text(code)
    assert version_marker_checks(code)==[3]
    assert any('第 3 行' in m and '版本字符串' in m and '仅供复核' in m for m in hints(tmp_path))
    assert f.read_text()==code
    for other in (code.replace('unlink','exists'),code.replace('2.7.1','invalid'),
                  code.replace('s in buf','s == buf'),code.replace('s in buf','z in buf'),
                  code.replace('in HISTORY','in tests')):
        assert version_marker_checks(other)==[]


def test_old_agent_budget_is_advisory_and_never_edited(tmp_path):
    p=tmp_path/'task.toml'
    past='[verifier]\ntimeout_sec=3600\n[agent]\ntimeout_sec=1800.0\n'
    p.write_text(past)
    [hint]=hints(tmp_path)
    assert '1800' in hint and '无需' in hint and p.read_text()==past
    for other in (past.replace('1800','3600'),'[verifier]\ntimeout_sec=1800','invalid'):
        p.write_text(other)
        assert not hints(tmp_path) and p.read_text()==other


@pytest.mark.parametrize('name',('terminal-bench/p19-04-sample','p19-04-sample'))
def test_rebuild_limit_is_advisory_for_historical_drafts(tmp_path,name):
    f=tmp_path/'task.toml'
    old=f'[task]\nname="{name}"\n[agent]\ntimeout_sec=3600.0\n'
    f.write_text(old)
    [hint]=hints(tmp_path)
    assert '7200' in hint and '无需仅因此退修' in hint and '不得修改封存包' in hint
    assert f.read_text()==old
    for other in (old.replace('3600','7200'),old.replace('3600','5400'),
                  old.replace('04-','05-'),old.replace('04-','040-'),
                  old.replace(name,'misc/p19-04-invalid'),old.replace(f'"{name}"','4'),
                  'task=4\n[agent]\ntimeout_sec=3600','[task]\nname="p19-04-x"'):
        f.write_text(other)
        assert not hints(tmp_path) and f.read_text()==other


def test_encoded_diff_literals_point_to_count_mismatch_only(tmp_path):
    from workspace.review_hints import fixture_shapes
    pair='--- a/f\n+++ b/f\n'
    examples=[
        pair+'@@ -1 +1,2 @@\n a\n+b\n',
        pair+'@@ -1 +1,2 @@\n a\n b\n',
        pair+'@@ -1,2 +1,2 @@\n a\n b\n',
        pair+'@@ -1,2 +1,2 @@\n--- text\n+++ text\n rest\n',
        pair+'@@ -0,0 +1 @@\r\n+item\r\n\\ No newline at end of file\r\n',
        pair+'@@ -1 +1 @@\n-a\n+b\n@@ -8,0 +9 @@\n+c\n',
        pair+'@@ -1 +1 @@\n a\n'+pair+'@@ -1 +1 @@\n-b\n+c\n',
        pair+'@@ -2,2 +4,2 @@\n a\n',
        pair+'@@ malformed @@\n-b\n+c\n']
    source='\n'.join('data='+repr(value) for value in examples)
    assert fixture_shapes(source)==([2,8],[])
    (tmp_path/'tests').mkdir()
    (tmp_path/'tests/checks.py').write_text(source)
    notes=hints(tmp_path)
    assert any('unified diff' in h and '2, 8' in h and '负例' in h for h in notes)
    assert all('--- a/f' not in h for h in notes)


def test_json_layout_checks_are_advisory_for_byte_contracts_only(tmp_path):
    from workspace.review_hints import fixture_shapes
    code="data=json.dumps(payload)\nprint(json.dumps(payload,separators=(',',':')))\njson.dump(value,fp,**kwargs)"
    assert fixture_shapes(code)==([],[1])
    spec=tmp_path/'instruction.md'
    (tmp_path/'tests').mkdir()
    p=tmp_path/'tests/checks.py'
    p.write_text(code)
    spec.write_text('The JSON data will be compared as objects.')
    assert not any('默认格式' in h for h in hints(tmp_path))
    spec.write_text('Input paths compare byte-for-byte, JSON values compare as objects.')
    assert not any('默认格式' in h for h in hints(tmp_path))
    spec.write_text('Compare the golden files byte-for-byte, including whitespace.')
    assert any('默认格式' in h and '行 1 ' in h for h in hints(tmp_path))
    assert p.read_text()==code


def test_original_order_hint_ignores_checks_that_retain_order():
    from workspace.review_hints import sequence_checks
    code="""assert sorted(listed) == expected
assert got == sorted(got)
assert sorted(want) == rows
assert sorted(records) == sorted(expected)
assert sorted(ledger.rows) != target
args=['/bin/sh','-c','env | sort']
assert sorted(data) == data
assert sorted(log[0]) == required_order
"""
    assert sequence_checks(Path('checks.py'),code)==[1,4,5,6,8]
    assert sequence_checks(Path('other.go'),code)==[]


def test_returning_sorted_rows_hints_only_on_collected_sequence():
    from workspace.review_hints import sequence_checks
    code="""sort.Strings(ids)
return ids
slices.Sort(v)
return v
sort.Strings(ids)
return listing
// sort.Strings(rows)
return rows
"""
    assert sequence_checks(Path('feed_ext_test.go'),code)==[1,3]


def test_sequence_locations_never_gate_or_change_package(tmp_path):
    t=tmp_path/'tests';t.mkdir()
    p=t/'checks.py';p.write_text("assert sorted(res) == want")
    q=t/'driver.go';q.write_text("sort.Ints(idx)\nreturn idx\n")
    (t/'bad.py').write_text('if sorted(')
    (t/'linked.go').symlink_to(q)
    (t/'vendor').mkdir()
    (t/'vendor/other.go').write_text(q.read_text())
    observed=[h for h in hints(tmp_path) if '先排序再比较' in h]
    assert len(observed)==1
    hint=observed[0]
    assert 'checks.py 行 1' in hint and 'driver.go 行 1' in hint
    assert '仅供复核' in hint and '无序集合' in hint
    assert 'linked' not in hint and 'other' not in hint
    assert p.read_text()=="assert sorted(res) == want"


def test_unsorted_child_view_uses_fixture_only(tmp_path):
    t=tmp_path/'tests';t.mkdir()
    p=t/'checks.py'
    p.write_text("argv=['/usr/bin/env']")
    assert not sequence_notes(tmp_path)
    p.write_text("argv=['/bin/sh','-c','/usr/bin/env|sort']")
    assert len(sequence_notes(tmp_path))==1


def sequence_notes(path):
    return [h for h in hints(path) if '先排序再比较' in h]


def test_restricted_diagnostic_locations_are_private_and_non_gating(tmp_path):
    pkg=tmp_path.resolve()
    (pkg/'tests').mkdir()
    f=pkg/'tests/checks.py'
    f.write_text("if type(row['error']) is not str: return_value=False\n"
                 "ok=isinstance(r.get('message'),str)\n"
                 "x=type(row['private_field'])\n"
                 "desc='internal-example-text'\n")
    spec=pkg/'instruction.md'
    select=lambda:[m for m in hints(pkg) if '诊断字段类型' in m]
    assert not select()
    for simple in ('Optional error message.','No absolute paths in output.','Timestamps are valid in errors.'):
        spec.write_text(simple)
        assert not select()
    for text in ('Errors never contain absolute paths or timestamps.',
                 'The report must not include generated times. An error string is optional.',
                 'Diagnostics without absolute paths.'):
        spec.write_text(text)
        messages=select()
        assert len(messages)==1
        note=messages[0]
        assert '1, 2 附近' in note and '仅供复核' in note and '允许省略' in note
        assert 'private_field' not in note and 'internal-example-text' not in note
    f.write_text("x = isinstance(row.get('other'), str)\n")
    assert not select()
    f.write_text("isinstance(row.get('error'), str)\n")
    spec.write_text('Errors never contain absolute paths.'+'x'*262144)
    assert not select()
    spec.unlink()
    spec.symlink_to(f)
    assert not select()


def test_restricted_diagnostic_only_uses_explicit_small_public_docs(tmp_path):
    pkg=tmp_path.resolve()
    docs=pkg/'environment/workspace/docs'
    docs.mkdir(parents=True)
    (pkg/'tests').mkdir()
    (pkg/'tests/checks.py').write_text("ok=isinstance(error.get('detail'),str)")
    spec=pkg/'instruction.md'
    doc=docs/'Qc-contract.md'
    text='Error detail is free text. No timestamps, absolute paths or locale-dependent values.'
    doc.write_text(text)
    select=lambda:[m for m in hints(pkg) if '诊断字段类型' in m]
    for s in ('An error on a batch never seen, from a different absolute path.',
              'See ../docs/Qc-contract.md','See /private/docs/Qc-contract.md',
              'See /workspace/docs/Qc-contract.md.bak','See docs/../docs/Qc-contract.md'):
        spec.write_text(s)
        assert not select()
    for s in ('See /workspace/docs/Qc-contract.md for errors', 'See docs/Qc-contract.md'):
        spec.write_text(s)
        assert len(select())==1
    other=pkg/'outside.md'
    other.write_text(text)
    doc.unlink()
    doc.symlink_to(other)
    assert not select()
    doc.unlink()
    doc.write_text(text+'z'*131072)
    assert not select()


def test_numbered_argv_rule_with_unrelated_checks_and_conditional_items(tmp_path):
    from workspace.review_hints import explicit_sequences
    spec=('# Build\n\nThe arguments are, in this exact order:\n\n'
          '1. The source.\n2. Every option unless already present.\n3. Targets.\n')
    assert explicit_sequences(spec)==[3]
    assert explicit_sequences('For argv use the flags in strict order:\n1) --first\n2) --next')==[1]
    path=tmp_path/'instruction.md'
    path.write_text(spec)
    msgs=hints(tmp_path)
    assert len(msgs)==1 and '行 3 ' in msgs[0] and '按类别分组还是逐对象交错' in msgs[0]
    assert '条件省略' in msgs[0] and '共享同一误读' in msgs[0] and path.read_text()==spec
    assert list(tmp_path.iterdir())==[path]


def test_numbered_argv_hint_respects_boundaries_and_limits(tmp_path):
    from workspace.review_hints import explicit_sequences,ordered_arguments_hint
    numbers='\n1. left\n2. right\n'
    assert explicit_sequences('Flags may appear in any order'+numbers)==[]
    assert explicit_sequences('Arguments in the following order:\n1. one\n## unrelated\n'+numbers)==[]
    assert explicit_sequences('The files are in this exact order:'+numbers)==[]
    assert explicit_sequences('Flags in the following order:'+('-'*4100)+numbers)==[]
    spec='Flags in exact order:'+numbers
    assert len(explicit_sequences(spec*20))==3
    path=tmp_path/'instruction.md'
    path.write_text(spec+('x'*262144))
    assert not ordered_arguments_hint(tmp_path)
    path.write_bytes(b'\xff')
    assert not ordered_arguments_hint(tmp_path)
    path.unlink()
    real=tmp_path/'real.md'
    real.write_text(spec)
    path.symlink_to(real)
    assert not ordered_arguments_hint(tmp_path)


@pytest.mark.parametrize('wording', [
    'Cents must be an integer number (booleans are not integers here).',
    'Use true integers, excluding bool.',
    'Use integers (not booleans).',
    'A boolean is not an integer.',
])
def test_check_integer_inputs_in_a_nested_public_spec(tmp_path,wording):
    pkg=tmp_path.resolve()
    doc=pkg/'environment/workspace/tools/demo/SPEC.md'
    doc.parent.mkdir(parents=True)
    doc.write_text('# Filter\n\n'+wording)
    f=pkg/'instruction.md'
    f.write_text('Read '+chr(96)+'tools/demo/SPEC.md'+chr(96)+' for filter inputs.')
    messages=[m for m in hints(pkg) if '布尔输入' in m]
    assert len(messages)==1 and 'tools/demo/SPEC.md 第 3 行' in messages[0]
    assert '0 和 1' in messages[0] and '仅供复核' in messages[0]
    assert doc.read_text().endswith(wording) and not (pkg/'tests').exists()


@pytest.mark.parametrize('wording', [
    'Context is optional and must be an object when present.',
    'If present, it must be a JSON object.',
    'The field must be an integer if provided.',
])
def test_absent_and_null_differ_in_a_public_request(tmp_path,wording):
    f=tmp_path.resolve()/'instruction.md'
    f.write_text('Interface\n'+wording)
    messages=[m for m in hints(f.parent) if '显式 null' in m]
    assert len(messages)==1 and 'instruction.md 第 2 行' in messages[0]
    assert '仅供复核' in messages[0]


def test_type_hints_require_relevant_public_material(tmp_path):
    from workspace.review_hints import public_input_boundaries
    pkg=tmp_path.resolve()
    doc=pkg/'environment/workspace/app/CONTRACT.md'
    doc.parent.mkdir(parents=True)
    text='Booleans are not integers.'
    doc.write_text(text)
    f=pkg/'instruction.md'
    for ref in ('Booleans and integers are allowed.', 'See http://domain/app/CONTRACT.md',
                'See ../app/CONTRACT.md', 'See /private/app/CONTRACT.md',
                'See app/CONTRACT.md.other', 'See app/NOTES.md', 'Context is optional, including null.'):
        f.write_text(ref)
        assert not public_input_boundaries(pkg)
    f.write_text('See app/CONTRACT.md.')
    assert public_input_boundaries(pkg)
    doc.write_text(text+'z'*131072)
    assert not public_input_boundaries(pkg)
    doc.unlink()
    target=pkg/'private.md'
    target.write_text(text)
    doc.symlink_to(target)
    assert not public_input_boundaries(pkg)
    f.unlink()
    assert not public_input_boundaries(pkg)


@pytest.mark.parametrize('wording', [
    'An io.Reader that returns no data and an error must preserve the error.',
    'For an io.Writer that can fail, the application must return an error.',
    'A short write (io.ErrShortWrite) must also be reported.',
    'Report an error from an io.Reader.',
])
def test_hint_distinguishes_io_failure_from_clean_eof(tmp_path,wording):
    f=tmp_path.resolve()/'instruction.md'
    f.write_text('Instructions\n'+wording)
    messages=[m for m in hints(f.parent) if '流式读写' in m]
    assert len(messages)==1 and 'instruction.md 第 2 行' in messages[0]
    assert '任何字节' in messages[0] and '正常 EOF' in messages[0] and '仅供复核' in messages[0]
    for unrelated in ['Use io.Reader for input. On a syntax error, return 2.',
                      'Use io.Writer to log all entries.', 'Returns a count on success.']:
        f.write_text(unrelated)
        assert not any('流式读写' in m for m in hints(f.parent))


@pytest.mark.parametrize('kind',['06-refactor','05-spec-to-repo'])
def test_compatibility_hints(tmp_path,kind):
    (tmp_path/'task.toml').write_text('[loom]\ncategory='+repr(kind)+'\n')
    t=tmp_path/'tests';t.mkdir()
    f=t/'checks.py'
    s=("raise AssertionError('not executed')\n"
       "pattern=rb'undefined: [a-z]+\\.Build'\n"
       "statement='list(sys.modules)'\n"
       "loaded=sys.modules.get('child')\n")
    f.write_text(s)
    seen=[z for z in hints(tmp_path) if '编译诊断可能' in z or '核对模块缓存' in z]
    assert f.read_text()==s
    if kind=='06-refactor':
        assert len(seen)==2 and all('仅供复核' in z for z in seen)
        assert '第 2 行' in seen[0] and '第 3, 4 行' in seen[1]
    else:assert not seen


def test_compatibility_hints_ignore_unrelated_configs_and_comments(tmp_path):
    from workspace.review_hints import compatibility_hints
    config=tmp_path/'task.toml'
    for text in ['[broken','loom=123','[loom]\ncategory="06-refactor"']:
        config.write_text(text)
        assert not compatibility_hints(tmp_path,'# sys.modules\nx="undefined: Build"')
        assert not compatibility_hints(tmp_path,'syntax error:')
    config.unlink()
    real=tmp_path/'real'
    real.write_text('[loom]\ncategory="06-refactor"')
    config.symlink_to(real)
    assert not compatibility_hints(tmp_path,'x=sys.modules')


@pytest.mark.parametrize('content,expected',[
    ('Apply the union of all patterns.','整体选中'),
    ('Multiple lines are combined as a union.','整体选中'),
    ('The explicit paths are merged into a union.','整体选中'),
    ('On failure restore the original state of all files.','父目录与已有文件'),
    ('If a step fails, restores the captured state (removing entries).','父目录与已有文件'),
    ('Directory contents must roll back.','父目录与已有文件'),
    ('An in-memory counter supports rollback.',''),
    ('A file stores the set union of attributes.',''),
    ('Invalid paths are ignored.',''),
])
def test_combined_public_inputs(tmp_path,content,expected):
    from workspace.review_hints import public_input_boundaries
    work=tmp_path/'environment/workspace'
    work.mkdir(parents=True)
    spec=work/'SPEC.md'
    spec.write_text('# Details\n\n'+content)
    brief=tmp_path/'instruction.md'
    brief.write_text('Read SPEC.md and implement the requested feature.')
    def matches():
        return [s for s in public_input_boundaries(tmp_path) if '整体选中' in s or '父目录与已有文件' in s]
    if expected:
        notes=matches()
        assert len(notes)==1 and expected in notes[0]
        assert '仅供复核' in notes[0] and 'SPEC.md 第 3 行' in notes[0]
    else:assert not matches()
    brief.write_text('Implement the requested feature.')
    assert not matches() and spec.read_text()=='# Details\n\n'+content


@pytest.mark.parametrize('title',[
    'cargo build --no-default-features --features small',
    'downstream = { version = "1", default-features = false }',
    'Support each feature in isolation.',
])
def test_configuration_must_match_the_public_consumer(tmp_path,title):
    from workspace.review_hints import public_input_boundaries
    f=tmp_path/'instruction.md'
    f.write_text('Compile using\n'+title)
    seen=[z for z in public_input_boundaries(tmp_path) if '额外启用' in z]
    assert len(seen)==1 and 'instruction.md 第 2 行' in seen[0] and '仅供复核' in seen[0]
    f.write_text('Default features are supported. --no-default-features2 is a filename.')
    assert not [z for z in public_input_boundaries(tmp_path) if '额外启用' in z]


@pytest.mark.parametrize('command,result,flag',[
    ("['make','test']","0 == p.returncode and SUCCESS in (p.stdout or b'')",True),
    ("['/bin/gmake','-s','test']","p.returncode==0 and p.stderr.strip()==b'PASS'",True),
    ("['cargo','test']","p.returncode==0 and p.stderr and p.stdout",False),
    ("['make','all']","p.returncode==0 and SUCCESS in p.stdout",False),
    ("['go','test']","p.returncode==0 and SUCCESS in q.stdout",False),
    ("['go','test']","q.returncode==0 and SUCCESS in p.stdout",False),
    ("['go','test']","p.returncode==0 and files_ok",False),
])
def test_test_command_stream_is_a_review_hint_only(tmp_path,command,result,flag):
    from workspace import receipt_checks
    from workspace.review_hints import test_command_streams
    code=f"def verify():\n    p=run({command})\n    return {result}\n"
    assert test_command_streams(code)==([3] if flag else [])
    checks=tmp_path/'tests/checks.py'
    checks.parent.mkdir()
    checks.write_text(code)
    before=receipt_checks.find(tmp_path)
    assert any('单一输出流' in msg for msg in hints(tmp_path))==flag
    assert receipt_checks.find(tmp_path)==before and checks.read_text()==code


def test_overwritten_command_and_different_scope_do_not_leak():
    from workspace.review_hints import test_command_streams
    mark='ok = p.returncode == 0 and p.stdout'
    assert test_command_streams("p=run(['make','test'])\np=work()\n"+mark)==[]
    assert test_command_streams("p=run(['make','test'])\ndef other():\n    "+mark)==[]
    assert test_command_streams('broken(')==[]


@pytest.mark.parametrize('content,expected',[
    ('\x60suite.json\x60 is a JSON object:',True),
    ('The manifest must contain exactly one JSON document.',True),
    ('The configuration file contains a single JSON object.',True),
    ('"inbox.json" must be a valid JSON array.',True),
    ('An invalid descriptor is a configuration error.',True),
    ('events.jsonl is a JSON object per line.',False),
    ('events.json contains one JSON object per line.',False),
    ('events.json is a JSON array on each line.',False),
    ('Emit one JSON object per record.',False),
    ('Each message is a JSON object.',False),
    ('manifest.json is a JSON Lines file.',False),
])
def test_single_json_document_uses_cited_contract(tmp_path,content,expected):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace/docs'
    d.mkdir(parents=True)
    spec=d/'FORMAT.md'
    spec.write_text('# Details\n\n'+content)
    brief=tmp_path/'instruction.md'
    brief.write_text('Read docs/FORMAT.md for the input format.')
    before=receipt_checks.find(tmp_path)
    notes=[s for s in hints(tmp_path) if '完整文档' in s]
    if expected:
        assert len(notes)==1 and 'FORMAT.md 第 3 行' in notes[0]
        assert '仅供复核' in notes[0] and '多条数据流' in notes[0]
    else:assert not notes
    assert receipt_checks.find(tmp_path)==before
    brief.write_text('Implement the requested feature.')
    assert not any('完整文档' in s for s in hints(tmp_path))


@pytest.mark.parametrize('content,expected',[
    ('\x60Info\x60 and \x60Warn\x60 are shorthand for \x60Log\x60.',True),
    ('\x60open()\x60 is a convenience wrapper around \x60open_with(mode)\x60.',True),
    ('The methods are semantically equivalent to \x60write\x60.',True),
    ('\x60fetch\x60 is an alias of \x60request\x60.',True),
    ('\x60A.send(x)\x60 behaves exactly like \x60B.send(x)\x60.',True),
    ('\x60get\x60 is not equivalent to \x60set\x60.',False),
    ('\x60fetch\x60 may be implemented by the helper \x60request\x60.',False),
    ('Naming styles are shorthand for section headers.',False),
    ('The functions need not be aliases of \x60request\x60.',False),
])
def test_public_call_equivalence(tmp_path,content,expected):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace'
    d.mkdir(parents=True)
    spec=d/'SPEC.md'
    spec.write_text('# Library\n\n'+content)
    brief=tmp_path/'instruction.md'
    brief.write_text('The public contract is in SPEC.md.')
    before=receipt_checks.find(tmp_path)
    notes=[s for s in hints(tmp_path) if '逐一直接调用' in s]
    if expected:
        assert len(notes)==1 and 'SPEC.md 第 3 行' in notes[0]
        assert '仅供复核' in notes[0] and '不要求内部委托' in notes[0]
    else:assert not notes
    assert receipt_checks.find(tmp_path)==before
    brief.write_text('Implement the requested feature.')
    assert not any('逐一直接调用' in s for s in hints(tmp_path))


@pytest.mark.parametrize('content,expected',[
    ('The reduced numerator and reduced denominator must each be in range.',True),
    ('The denominator after reduction must fit in the requested field.',True),
    ('A value in lowest terms must be representable.',True),
    ('Draw a plot of the reduced data in range.',False),
    ('Use the reduced denominator to compute a decimal expansion.',False),
    ('Print in lowest terms. Filenames must fit in 64 bytes.',False),
    ('When there is an overflow, report an error.',False),
])
def test_public_reduction_order(tmp_path,content,expected):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace/tool'
    d.mkdir(parents=True)
    spec=d/'PROTOCOL.md'
    spec.write_text('# Arithmetic\n\n'+content)
    brief=tmp_path/'instruction.md'
    brief.write_text('The public contract is in tool/PROTOCOL.md.')
    before=receipt_checks.find(tmp_path)
    notes=[s for s in hints(tmp_path) if '约分后才回到范围' in s]
    if expected:
        assert len(notes)==1 and 'PROTOCOL.md 第 3 行' in notes[0]
        assert '仅供复核' in notes[0] and '内部临时量' in notes[0]
    else:assert not notes
    assert receipt_checks.find(tmp_path)==before
    brief.write_text('Implement the requested feature.')
    assert not any('约分后才回到范围' in s for s in hints(tmp_path))


@pytest.mark.parametrize('claim',[
    'Use ascending byte order of the file name (equivalently of the stem).',
    'Order by stems, the same order as the corresponding filenames.',
    'The basename is equivalent to the stem.',
])
def test_distinct_sort_keys_in_public_spec_are_reviewed(tmp_path,claim):
    from workspace.review_hints import public_input_boundaries
    f=tmp_path/'instruction.md'
    f.write_text('Read the contract in /workspace/release/PROFILE.md before you begin.')
    d=tmp_path/'environment'/'workspace'/'release'
    d.mkdir(parents=True)
    spec=d/'PROFILE.md'
    spec.write_text('Rows must be sorted.\n'+claim+'\n')
    notes=[s for s in public_input_boundaries(tmp_path) if '去掉扩展名' in s]
    assert len(notes)==1 and '第 2 行' in notes[0] and '仅供复核' in notes[0]
    assert spec.read_text()=='Rows must be sorted.\n'+claim+'\n'
    f.write_text('Convert then inspect the result.')
    assert not public_input_boundaries(tmp_path)
    f.write_text('Sort files by file name. Describe the equivalent schema for the stems.')
    assert not public_input_boundaries(tmp_path)
    f.write_text('Sort inputs by file name and outputs by stem.')
    assert not public_input_boundaries(tmp_path)
    assert sorted(('batch.xml','batch-1.xml'))[0]=='batch-1.xml'
    assert sorted(('batch','batch-1'))[0]=='batch'


@pytest.mark.parametrize('args',["['go','list','-deps','.']", "('list','-json','-deps','./app')","[GO,'list','-json','-deps','./service']"])
def test_migration_build_graph_is_not_runtime_evidence(tmp_path,args):
    from workspace.review_hints import dependency_graph_sites
    path=tmp_path/'task.toml'
    cfg='[loom]\ncategory="07-migration"\nlanguage="go"\n'
    path.write_text(cfg)
    checks=tmp_path/'tests'/'checks.py'
    checks.parent.mkdir()
    code='def deps(run):\n    return run('+args+')\n'
    checks.write_text(code)
    assert dependency_graph_sites(tmp_path,code)==[2]
    notes=[s for s in hints(tmp_path) if '依赖图只能说明' in s]
    assert len(notes)==1 and '第 2 行' in notes[0] and '仅供复核' in notes[0]
    assert checks.read_text()==code and path.read_text()==cfg
    for other in (code.replace('list','build'),code.replace('-deps','-m'),"run(['pip','list','-deps'])"):
        assert not dependency_graph_sites(tmp_path,other)
    for data in (cfg.replace('07-migration','08-ci-gates'),cfg.replace('go"','rust"'),'[invalid','loom=2'):
        path.write_text(data)
        assert not dependency_graph_sites(tmp_path,code)
    path.rename(tmp_path/'other')
    path.symlink_to(tmp_path/'other')
    assert not dependency_graph_sites(tmp_path,code)


def test_invalid_stream_records_keep_scope(tmp_path):
    from workspace.review_hints import public_input_boundaries
    f=tmp_path/'instruction.md'
    f.write_text('The input format is described in /workspace/feeds/CONTRACT.md.')
    folder=tmp_path/'environment'/'workspace'/'feeds'
    folder.mkdir(parents=True)
    spec=folder/'CONTRACT.md'
    text='Events\nA malformed value, or a truncated record,\nalso stops the feed.'
    spec.write_text(text)
    tips=[s for s in public_input_boundaries(tmp_path) if '单路输入错误' in s]
    assert len(tips)==1 and '第 2 行' in tips[0] and '仅供复核' in tips[0]
    assert spec.read_text()==text
    spec.write_text('An invalid output path stops the whole application.')
    assert not any('单路输入错误' in s for s in public_input_boundaries(tmp_path))


def test_public_facade_wrapping_another_facade_is_not_actual_use(tmp_path):
    from workspace.review_hints import forwarding_shims
    folder=tmp_path/'tests'; folder.mkdir()
    code="SHIM='/tests/shim.rs'\n"
    (folder/'checks.py').write_text(code)
    path=folder/'shim.rs'
    src=('\npub fn query(s: &str) -> bool {\n query_with(s, 1)\n}\n'
         'pub fn query_with(s: &str, n: usize) -> bool { worker(s,n) }\n')
    path.write_text(src)
    assert forwarding_shims(tmp_path,code)==[2]
    messages=[s for s in hints(tmp_path) if '适配层内' in s]
    assert len(messages)==1 and 'tests/shim.rs 第 2 行' in messages[0] and '仅供复核' in messages[0]
    assert path.read_text()==src and not forwarding_shims(tmp_path,'')
    for s in (src.replace('query_with(s, 1)','bridge(s, 1)'),
              src.replace('query_with(s, 1)','query(s)'),
              src.replace('query_with(s, 1)','user::query_with(s, 1)'),
              src.replace('pub fn query(', 'fn query(')):
        path.write_text(s)
        assert not forwarding_shims(tmp_path,code)
    path.write_text(src)
    path.rename(folder/'orig.rs')
    path.symlink_to(folder/'orig.rs')
    assert not forwarding_shims(tmp_path,code)


@pytest.mark.parametrize('exp',[
    'bool(reported & set(affected))',
    'reported.intersection(affected)',
    'bool(set(failures).intersection(expected))',
])
def test_review_failure_branch_coverage_without_prescribing_order(tmp_path,exp):
    from workspace.review_hints import partial_report_sites
    d=tmp_path/'tests';d.mkdir()
    f=d/'checks.py'
    s='def check(result):\n    return result.returncode != 0 and '+exp+', message\n'
    f.write_text(s)
    assert partial_report_sites(s)==[2]
    assert partial_report_sites(s.replace('result.returncode != 0','0 != result.returncode'))==[2]
    notes=[m for m in hints(tmp_path) if '至少一个交集' in m]
    assert len(notes)==1 and '第 2 行' in notes[0] and '仅供复核' in notes[0]
    assert f.read_text()==s
    for other in ('reported == set(affected)','reported >= expected','bool(mode & mask)',
                  'set(affected).issubset(reported)', 'bool(reported)'):
        assert partial_report_sites(s.replace(exp,other))==[]
    assert not partial_report_sites(s.replace('!=','=='))
    assert not partial_report_sites(s.replace(' and ',' or '))


@pytest.mark.parametrize('content,expected',[
    ('JSON records are single-line JSON objects.',True),
    ('Read one JSON object per line.',True),
    ('Emit a JSON value on each nonempty line.',True),
    ('Each line must contain exactly one JSON object.',True),
    ('Each non-empty line is a JSON record.',True),
    ('Read the manifest as a single JSON object.',False),
    ('Each file contains one JSON object.',False),
    ('Multiple JSON values in the same line are allowed.',False),
    ('Read one JSON object per file and one value per line.',False),
    ('One text item per line. Each record is a CSV field.',False),
])
def test_one_json_value_per_record_in_public_contract(tmp_path,content,expected):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace/ci'
    d.mkdir(parents=True)
    (d/'CONTRACT.md').write_text('# Gate\n\n'+content)
    brief=tmp_path/'instruction.md'
    brief.write_text('Inspect output according to ' + chr(96)+'ci/CONTRACT.md'+chr(96)+'.')
    before=receipt_checks.find(tmp_path)
    notes=[m for m in hints(tmp_path) if '每行作为独立记录' in m]
    assert len(notes)==int(expected)
    if expected:
        assert all(w in notes[0] for w in ('仅供复核','CONTRACT.md 第 3 行','第二项','等值写法','布尔'))
    assert receipt_checks.find(tmp_path)==before
    brief.write_text('Please implement the feature.')
    assert not any('每行作为独立记录' in m for m in hints(tmp_path))


@pytest.mark.parametrize('content,expected',[
    ('python -m pip install --no-index /workspace',True),
    ('pip3 install --no-deps --no-index .',True),
    ('Build a valid wheel from the current source checkout.',True),
    ('Validate wheel metadata during the install.',True),
    ('Read demo-1.0.dist-info/RECORD',True),
    ('It has no preinstalled setuptools/wheel/build.',False),
    ('The cache includes one record per line.',False),
    ('pip install -r requirements.txt',False),
    ('Validate the release workflow and the wheelhouse name.',False),
])
def test_wheel_readback_for_packaging_only(tmp_path,content,expected):
    from workspace import receipt_checks
    (tmp_path/'instruction.md').write_text('Distribution\n'+content)
    before=receipt_checks.find(tmp_path)
    notes=[m for m in hints(tmp_path) if '从新产物独立读回文件清单' in m]
    assert len(notes)==int(expected)
    if expected:
        assert all(word in notes[0] for word in ('仅供复核','第 2 行','RECORD','留空','标准库'))
    assert receipt_checks.find(tmp_path)==before


@pytest.mark.parametrize('content,label,expected',[
    ('Use --root for job paths.', '可选根目录',True),
    ('Use --rooted and /var/run for logs.', '可选根目录',False),
    ('A null in the next source removes the key.', '空容器',True),
    ('Layered mappings with null deletion.', '空容器',True),
    ('An empty mapping is written as {}.', '空容器',True),
    ('An empty file is ignored. A null value is an error.', '空容器',False),
    ('A method-specific route takes\nprecedence over other entries.', '实际匹配优先级',True),
    ('2. route selection;\n3. Use middleware', '实际匹配优先级',True),
    ('For this route call the handler with a timeout.', '实际匹配优先级',False),
    ('The package must not import the root or any third-party module.', '真实模块归属',True),
    ('Avoid changing third-party examples.', '真实模块归属',False),
])
def test_review_public_behavior_in_separate_consumer(tmp_path,content,label,expected):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace'
    d.mkdir(parents=True)
    (d/'SPEC.md').write_text('# Details\n\n'+content)
    brief=tmp_path/'instruction.md'
    brief.write_text('Read SPEC.md and implement the requested behavior.')
    before=receipt_checks.find(tmp_path)
    notes=[m for m in hints(tmp_path) if label in m]
    assert len(notes)==int(expected)
    if expected:assert '仅供复核' in notes[0] and 'SPEC.md 第 3 行' in notes[0]
    assert receipt_checks.find(tmp_path)==before
    brief.write_text('Implement the behavior.')
    assert not any(label in m for m in hints(tmp_path))


@pytest.mark.parametrize('content,label,expected',[
    ('Use the first comma-separated entry of the header.', '分隔规则',True),
    ('Keep the last comma separated value.', '分隔规则',True),
    ('Read a comma-separated list.', '分隔规则',False),
    ('For a non-empty body, gzip is smaller\nthan the plain body.', '压缩后的字节数',True),
    ('The compressed body must be shorter than the original.', '压缩后的字节数',True),
    ('gzip is accepted. Disable compression for smaller replies.', '压缩后的字节数',False),
    ('Explicitly named files are always checked.', '合法相对路径与普通路径',True),
    ('All explicit paths must work.', '合法相对路径与普通路径',True),
    ('Force an explicit timeout for each task.', '合法相对路径与普通路径',False),
])
def test_review_public_paths_and_transforms(tmp_path,content,label,expected):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace/docs'
    d.mkdir(parents=True)
    (d/'access-log.md').write_text('# Details\n\n'+content)
    brief=tmp_path/'instruction.md'
    brief.write_text('The gateway should follow docs/access-log.md.')
    before=receipt_checks.find(tmp_path)
    notes=[m for m in hints(tmp_path) if label in m]
    assert len(notes)==int(expected)
    if expected:assert '仅供复核' in notes[0] and 'access-log.md 第 3 行' in notes[0]
    assert receipt_checks.find(tmp_path)==before
    brief.write_text('Produce the log.')
    assert not any(label in m for m in hints(tmp_path))


@pytest.mark.parametrize('content,label,expected',[
    ('When no path argument is given, search here.', '省略参数的行为',True),
    ('Without \x60-b\x60, the total changes.', '省略参数的行为',True),
    ('Test without a network connection.', '省略参数的行为',False),
    ('This builds and runs the sample.', '切换报告格式',True),
    ('Compile and execute tests on Linux.', '切换报告格式',True),
    ('Run a formatter before building.', '切换报告格式',False),
    ('Rendered pages, links and static-asset closure.', '直接复制到发布目录',True),
    ('Static assets are listed in the manifest.', '直接复制到发布目录',True),
    ('Files may use static typing.', '直接复制到发布目录',False),
])
def test_review_public_behavior_variants(tmp_path,content,label,expected):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace/ci'
    d.mkdir(parents=True)
    (d/'CONTRACT.md').write_text('# Details\n\n'+content)
    brief=tmp_path/'instruction.md'
    brief.write_text('The gateway should follow ci/CONTRACT.md.')
    before=receipt_checks.find(tmp_path)
    notes=[m for m in hints(tmp_path) if label in m]
    assert len(notes)==int(expected)
    if expected:assert '仅供复核' in notes[0] and 'CONTRACT.md 第 3 行' in notes[0]
    assert receipt_checks.find(tmp_path)==before
    brief.write_text('Produce the log.')
    assert not any(label in m for m in hints(tmp_path))


@pytest.mark.parametrize('source,flag',[
    ("p=r'test cases: (.+) passed (.+) failed'",True),
    ("args=['--list']\nstatus=r'^test (.+) (ok|FAILED|ignored)'",True),
    ("status='test case failed or ignored'",False),
    ("print('test cases: read the guide')",False),
    ("args=['--list']\nstatus='failed'",False),
])
def test_hints_for_ornamented_runner_results(tmp_path,source,flag):
    from workspace import receipt_checks
    (tmp_path/'tests').mkdir()
    (tmp_path/'tests/checks.py').write_text(source)
    before=receipt_checks.find(tmp_path)
    found=[x for x in hints(tmp_path) if '运行时名称修饰' in x]
    assert len(found)==int(flag)
    assert receipt_checks.find(tmp_path)==before


@pytest.mark.parametrize('content,label,expected',[
    ('Raw UTF-8 for non-ASCII text.', '编码器是否额外转义',True),
    ('Non ASCII characters must remain literal.', '编码器是否额外转义',True),
    ('The file is valid UTF-8.', '编码器是否额外转义',False),
    ('Use raw UTF-8 for input.', '编码器是否额外转义',False),
    ('Both the candidate-header and baseline-header probe binaries run.', '候选头文件和基准头文件',True),
    ('Both pinned headers and candidate headers must be present.', '候选头文件和基准头文件',False),
    ('Candidate header probes must each run.', '候选头文件和基准头文件',True),
])
def test_review_public_encodings_and_paired_consumers(tmp_path,content,label,expected):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace/docs'
    d.mkdir(parents=True)
    (d/'RECOVERY.md').write_text('# Details\n\n'+content)
    brief=tmp_path/'instruction.md'
    brief.write_text('The recovery output follows docs/RECOVERY.md.')
    before=receipt_checks.find(tmp_path)
    notes=[m for m in hints(tmp_path) if label in m]
    assert len(notes)==int(expected)
    if expected:assert '仅供复核' in notes[0] and 'RECOVERY.md 第 3 行' in notes[0]
    assert receipt_checks.find(tmp_path)==before
    brief.write_text('Produce the log.')
    assert not any(label in m for m in hints(tmp_path))


@pytest.mark.parametrize('code,yes',[
    ('lib.Meter.__init__ = init\nlib.Meter.update = tick',True),
    ('lib.Meter.__init__ = init\nother.Meter.close = close',False),
    ('Meter.__init__ = init',False),
    ('class Meter:\n    def __init__(self): pass\n    def update(self): pass',False),
    ('DRIVER = r"""\nMeter.__init__=begin\nMeter.close=end\n"""',True),
    ('DRIVER = """\nMeter.__init__=begin\nsyntax error\n"""',False),
])
def test_review_tracks_real_lifecycle_without_executing_code(tmp_path,code,yes):
    from workspace import receipt_checks
    tests=tmp_path/'tests'
    tests.mkdir()
    f=tests/'drivers.py'
    forbidden=tmp_path/'side-effect'
    f.write_text(code+'\nopen('+repr(str(forbidden))+',"w")\n')
    before=receipt_checks.find(tmp_path)
    found=[x for x in hints(tmp_path) if '首次处理前和结束时' in x]
    assert len(found)==int(yes)
    if found:assert '仅供复核' in found[0] and 'drivers.py 行 ' in found[0]
    assert not forbidden.exists()
    assert receipt_checks.find(tmp_path)==before
    f.rename(tests/'drivers.txt')
    assert not any('首次处理前和结束时' in x for x in hints(tmp_path))


@pytest.mark.parametrize('content,expected',[
    ('Each chunk has a 4-byte ASCII identifier.',True),
    ('Use ASCII-only field names.',True),
    ('Identifiers are printed in the ASCII table.',False),
    ('Unknown chunks may be skipped.',False),
])
def test_review_declared_format_from_named_subset(tmp_path,content,expected):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace'
    d.mkdir(parents=True)
    (d/'WAVE-SUBSET.md').write_text('# Details\n\n'+content)
    brief=tmp_path/'instruction.md'
    brief.write_text('The public format follows WAVE-SUBSET.md.')
    before=receipt_checks.find(tmp_path)
    notes=[m for m in hints(tmp_path) if '仅供复核' in m and '标识的字符范围' in m]
    assert len(notes)==int(expected)
    if expected:assert 'WAVE-SUBSET.md 第 3 行' in notes[0]
    assert receipt_checks.find(tmp_path)==before
    brief.write_text('See an unrelated note.')
    assert not any('标识的字符范围' in m for m in hints(tmp_path))

@pytest.mark.parametrize('code,shim,rust,want',[
    ('for d in m.get("deps", []): ok=d.get("name")=="a" and d.get("pkg")==ident',False,True,'本地别名'),
    ('ok=d["deps"][0]["name"]!="a" and d["pkg"]==i',False,True,'本地别名'),
    ('ok=d["name"]=="a"',False,True,None),
    ('ok=d["deps"][0]["name"]=="a" and d["pkg"]==i',False,False,None),
    ('doctest=path/"src"/"lib.rs"',False,True,'实际文档测试'),
    ('doctest=re.compile(r"src/lib\\.rs -")',False,True,'实际文档测试'),
    ('doctest=manifest["src_path"]',False,True,None),
    ('msg="doctest from src/lib.rs"',False,True,None),
    ('sources=["shim.rs","adapter.rs"]',True,True,'提交库自己的默认配置'),
    ('sources=["shim.rs"]',True,True,None),
    ('sources=["shim.rs","adapter.rs"]',True,False,None),
])
def test_review_cargo_consumption(tmp_path,code,shim,rust,want):
    from workspace import receipt_checks
    from workspace.review_hints import cargo_consumer_hints
    tests=tmp_path/'tests'
    tests.mkdir()
    (tmp_path/'task.toml').write_text('[loom]\nlanguage="'+('rust' if rust else 'go')+'"\n')
    (tests/'checks.py').write_text(code)
    if shim:(tests/'shim.rs').write_text('impl Default for TestOptions {}\n')
    before=receipt_checks.find(tmp_path)
    found=cargo_consumer_hints(tmp_path,code)
    if want:
        assert len(found)==1 and want in found[0] and '仅供复核' in found[0]
        assert found[0] in hints(tmp_path)
    else:assert not found
    assert receipt_checks.find(tmp_path)==before
    (tmp_path/'task.toml').write_text('bad =')
    assert not cargo_consumer_hints(tmp_path,code)

@pytest.mark.parametrize('spec,focus',[
    ('Use errors.Is to find the original error.', '明确要求保留错误身份'),
    ('The errors.As check must work.', '明确要求保留错误身份'),
    ('Use the status carried by a decoder error.', '错误的处理可能取决于来源'),
    ('The output file cannot be opened or written.', '文件已打开后写入失败'),
    ('Honor CC, CFLAGS and PREFIX.', '先写临时目标再改名'),
])
def test_review_failure_origins_and_real_build_artifacts(tmp_path,spec,focus):
    from workspace import receipt_checks
    docs=tmp_path/'environment/workspace/docs'
    docs.mkdir(parents=True)
    (docs/'cli.md').write_text('Summary\n'+spec)
    brief=tmp_path/'instruction.md'
    brief.write_text('The command follows docs/cli.md.')
    before=receipt_checks.find(tmp_path)
    assert any('workspace/docs/cli.md 第 2 行' in x and '仅供复核' in x and focus in x for x in hints(tmp_path))
    assert before==receipt_checks.find(tmp_path)
    brief.write_text('Print the count of errors. Use the cc prefix in names.')
    assert not any(focus in x for x in hints(tmp_path))

@pytest.mark.parametrize('rel,claim,note',[
    ('api/COMPATIBILITY.md','The scalar types include double and float.', '合法且兼容'),
    ('api/COMPATIBILITY.md','Check proto2 defaults.', '合法且兼容'),
    ('ci/README.md','Unusable flags, missing\ntoolchain. The report must be clean.', '参数解析或工具启动'),
    ('cli/PROTOCOL.md','Update the report for invalid arguments.', '参数解析或工具启动'),
    ('tests/CONTRACT.md','Use unittest on Linux.', '整组没有运行'),
    ('docs/cli.md','Run cargo +stable test --offline.', '分清合并目标'),
])
def test_review_declared_data_and_execution_contract(tmp_path,rel,claim,note):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace'/rel
    d.parent.mkdir(parents=True)
    d.write_text('Protocol\n'+claim)
    f=tmp_path/'instruction.md'
    f.write_text('Follow '+rel+'.')
    before=receipt_checks.find(tmp_path)
    assert any('workspace/'+rel+' 第 2 行' in t and '仅供复核' in t and note in t for t in hints(tmp_path))
    assert before==receipt_checks.find(tmp_path)
    f.write_text('Analyze the report. The output should be a float.')
    assert not any(note in t for t in hints(tmp_path))
    f.write_text('Read https://example.invalid/'+rel+' online.')
    assert not any(note in t for t in hints(tmp_path))

@pytest.mark.parametrize('rel,claim,note',[
    ('release/PROFILE.md','Start with E_IO followed by the affected path.', '一致的路径范围'),
    ('cli/CONTRACT.md','The diagnostic must identify the offending path.', '一致的路径范围'),
    ('docs/spec.md','Existing features std and serde are forwarded.', '中间特性间接转发'),
    ('docs/cli.md','Forward both Cargo features to this dependency.', '中间特性间接转发'),
])
def test_review_diagnostic_identity_and_feature_forwarding(tmp_path,rel,claim,note):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace'/rel
    d.parent.mkdir(parents=True)
    d.write_text('Protocol\n'+claim)
    f=tmp_path/'instruction.md'
    f.write_text('Follow '+rel+'.')
    before=receipt_checks.find(tmp_path)
    assert any('workspace/'+rel+' 第 2 行' in t and '仅供复核' in t and note in t for t in hints(tmp_path))
    assert before==receipt_checks.find(tmp_path)
    f.write_text('Forward messages to the report. List each path.')
    assert not any(note in t for t in hints(tmp_path))

@pytest.mark.parametrize('claim',[
    'Files named on the command line are opened before any processing.',
    'A missing,\nunreadable or directory path exits 2 with no report.',
    'All inputs must be validated before output.',
])
def test_review_declared_input_preflight_from_named_format(tmp_path,claim):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace'
    d.mkdir(parents=True)
    file=d/'FORMAT.md'
    file.write_text('Read the streams.\n'+claim)
    f=tmp_path/'instruction.md'
    f.write_text('See the contract in /workspace/FORMAT.md.')
    before=receipt_checks.find(tmp_path)
    assert any('workspace/FORMAT.md 第 2 行' in t and '仅供复核' in t and '先检查全部输入' in t for t in hints(tmp_path))
    assert before==receipt_checks.find(tmp_path)
    f.write_text('Report each input as it arrives. Partial results are expected.')
    assert not any('先检查全部输入' in t for t in hints(tmp_path))
    f.write_text('See https://example.invalid/FORMAT.md')
    assert not any('先检查全部输入' in t for t in hints(tmp_path))
    f.write_text('See /workspace/FORMAT.md')
    file.rename(d/'not-a-spec')
    file.symlink_to(d/'not-a-spec')
    assert not any('先检查全部输入' in t for t in hints(tmp_path))

@pytest.mark.parametrize('rel,claim,note',[
    ('tools/CONTRACT.md','Walk both trees recursively.', '树中的链接'),
    ('REPORT-SCHEMA.md','At most one YAML document per file.', '额外文档'),
    ('ci/uri/GATE.md','Missing, blank or non-string identifiers.', '禁止空白字段'),
    ('install-plan.md','A single document is expected.', '额外文档'),
    ('USAGE.md','All entries must be non-blank strings.', '禁止空白字段'),
    ('SNAPSHOT.md','Only one document is allowed.', '额外文档'),
    ('JOURNAL.md','Check that nonblank fields are present.', '禁止空白字段'),
])
def test_review_declared_data_boundaries_and_roots(tmp_path,rel,claim,note):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace'/rel
    d.parent.mkdir(parents=True)
    d.write_text('Source\n'+claim)
    f=tmp_path/'instruction.md'
    f.write_text('See '+rel+'.')
    before=receipt_checks.find(tmp_path)
    assert any('workspace/'+rel+' 第 2 行' in t and '仅供复核' in t and note in t for t in hints(tmp_path))
    assert before==receipt_checks.find(tmp_path)
    f.write_text('Scan the directory. Documents may include blank lines.')
    assert not any(note in t for t in hints(tmp_path))
    f.write_text('See https://example.invalid/'+rel)
    assert not any(note in t for t in hints(tmp_path))
    f.write_text('See '+rel+'.')
    d.rename(d.with_suffix('.orig'))
    d.symlink_to(d.with_suffix('.orig'))
    assert not any(note in t for t in hints(tmp_path))

@pytest.mark.parametrize('claim',[
    'Delete \x60legacy/\x60 and remove it from \x60go.mod\x60.',
    'Please remove the old dependency.', 'Drop the\nold harness.', 'Retire the legacy facade.',
    'Remove the \x60legacy-ratio\x60 dependency and its tree.',
    'I want the old 1.2.3 copy gone from the repository.',
])
def test_migration_removal_contrasts_are_advisory(tmp_path,claim):
    from workspace import receipt_checks
    meta=tmp_path/'task.toml'
    p=tmp_path/'instruction.md'
    p.write_text('The graph still lists the old package.\n'+claim)
    meta.write_text('[loom]\ncategory="07-migration"\n')
    def tips():
        return [s for s in hints(tmp_path) if '放回原目录' in s]
    first=receipt_checks.find(tmp_path)
    assert len(tips())==1 and '仅供复核。instruction.md 第 2 行' in tips()[0]
    assert '若仅约定不再引用' in tips()[0] and '原依赖声明' in tips()[0]
    assert first==receipt_checks.find(tmp_path)
    for text in ('Remove stale records.', 'Never remove the old module.', 'Do not delete the old module.'):
        p.write_text(text)
        assert not tips()
    p.write_text(claim)
    for body in ('[loom]\ncategory="06-refactor"', 'invalid', 'loom=0'):
        meta.write_text(body)
        assert not tips()
    meta.write_text('[loom]\ncategory="07-migration"')
    meta.rename(tmp_path/'other')
    meta.symlink_to('other')
    assert not tips()


def test_explicit_files_are_not_directory_discovery(tmp_path):
    p=tmp_path/'instruction.md'
    p.write_text('Directory searches follow defaults.\nExplicitly named files are always checked.')
    def tips():
        return [s for s in hints(tmp_path) if '对照直接点名和目录搜索' in s]
    assert len(tips())==1 and 'instruction.md 第 2 行' in tips()[0]
    assert '无法枚举的目录' in tips()[0] and '命令行选项' in tips()[0]
    p.write_text('Directory searches follow defaults.')
    assert not tips()

def test_public_deployment_contract_and_optional_mode(tmp_path):
    from workspace import receipt_checks
    from workspace.review_hints import installed_cli_sites
    spec='Install the package. Run bin/reports generate DIR, then deploy the installation.'
    code=("same = checksum(download_cache) == checksum(archive)\n"
          "run(tool, ['generate', directory, '--json'])\n"
          "run([tool, 'generate', output, '--force', '--json'])\n")
    folder=tmp_path/'tests'
    folder.mkdir()
    f=folder/'checks.py'
    f.write_text(code)
    (tmp_path/'instruction.md').write_text(spec)
    before=receipt_checks.find(tmp_path)
    assert installed_cli_sites(code,spec)==([1],[2,3])
    notes=hints(tmp_path)
    assert any('第 1 行' in msg and '安装缓存' in msg for msg in notes)
    assert any('第 2, 3 行' in msg and '可选输出参数' in msg for msg in notes)
    assert f.read_text()==code and before==receipt_checks.find(tmp_path)
    assert installed_cli_sites(code,spec+' Keep the cache. Use --json.')==([],[])
    assert installed_cli_sites(code,'Generate an index.')==([],[])
    assert installed_cli_sites(code.replace('generate','unrelated'),spec)==([1],[])
    assert installed_cli_sites(code.replace('download_cache','checksumfile'),spec)==([],[2,3])
    assert installed_cli_sites(code.replace('--json','--quiet',1),spec)==([1],[])
    assert installed_cli_sites(code+"run(['generate', output])",spec)==([1],[])
    assert installed_cli_sites("run(['generate', None, '--quiet'])",spec)==([],[1])
    assert installed_cli_sites("print('--json')",spec)==([],[])
    f.write_text(code+'not valid python ?')
    assert not any('可选输出参数' in msg for msg in hints(tmp_path))

@pytest.mark.parametrize('code,flag',[
    ("any(isinstance(p, dict) and p.get('version') == '1.2.3' for p in packages)", True),
    ("{x['id'] for x in packages if x['version'] == '1.2.3'}", False),
    ("[x for x in meta['packages'] if '1.2.3-beta' == x['version']]", True),
    ("any(p.get('version')=='1.2.3' for p in packages if p['name']=='runner')", False),
    ("any(p.get('version')=='1.2.3' for p in runs)", False),
    ("any(q.get('version')=='1.2.3' for p in packages)", False),
    ("any(p.get('version')=='latest' for p in dependencies)", False),
    ("any(x.get('version')=='2.3.4' for x in meta.get('dependencies',[]))", True),
])
def test_review_graph_version_without_package_identity(tmp_path,code,flag):
    from workspace import receipt_checks
    d=tmp_path/'tests'
    d.mkdir()
    t=tmp_path/'task.toml'
    t.write_text('[loom]\nlanguage="rust"')
    (d/'checks.py').write_text('\n'+code)
    before=receipt_checks.find(tmp_path)
    def tips():
        return [s for s in hints(tmp_path) if '版本号相同的无关包' in s]
    assert bool(tips())==flag
    if flag:
        assert '第 2 行' in tips()[0] and '仅供复核' in tips()[0]
    assert before==receipt_checks.find(tmp_path)
    t.write_text('[loom]\nlanguage="go"')
    assert not tips()


@pytest.mark.parametrize('pattern,flag',[
    ('[A-Za-z0-9+/=]{60,}',True), ('[a-zA-Z0-9=+/]{80,}',True),
    ('[0-9a-f]{64}',False), ('[A-Za-z0-9+/]{128,}={0,2}',False),
    ('[A-Za-z0-9+/=]{4,}',False), ('[A-Za-z0-9+/=]{60}',False),
])
def test_review_source_thresholds(tmp_path,pattern,flag):
    from workspace import receipt_checks
    d=tmp_path/'tests'
    d.mkdir()
    f=d/'checks.py'
    f.write_text("import re\nrule = re.compile(rb'"+pattern+"')\n")
    before=receipt_checks.find(tmp_path)
    def tips():
        return [s for s in hints(tmp_path) if '普通分隔注释' in s]
    assert bool(tips())==flag
    if flag:assert '第 2 行' in tips()[0] and '仅供复核' in tips()[0]
    assert before==receipt_checks.find(tmp_path)
    f.write_text('note = '+repr(pattern))
    assert not tips()


@pytest.mark.parametrize('lang,statement,flag',[
    ('rust','let _: &Total = &summary.cost;',True),
    ('rust','let value: &::units::Kind = &lines[0].value;',True),
    ('rust','let v: &Foo = &bar;',False),
    ('rust','let _: Price = line.price;',False),
    ('go','let _: &Price = &line.price;',False),
])
def test_consumer_borrow_and_value_type(tmp_path,lang,statement,flag):
    from workspace import receipt_checks
    d=tmp_path/'tests'
    d.mkdir()
    (tmp_path/'task.toml').write_text('[loom]\nlanguage="'+lang+'"')
    (d/'checks.py').write_text("client='''fn main() {\n    "+statement+"\n}'''")
    before=receipt_checks.find(tmp_path)
    tips=[s for s in hints(tmp_path) if '按值传入' in s]
    assert bool(tips)==flag
    if flag:assert '第 2 行' in tips[0] and '仅供复核' in tips[0]
    assert before==receipt_checks.find(tmp_path)


@pytest.mark.parametrize('spec,command,flag',[
    ('Start the service from cmd/sample.',"[GO, 'build', './harness']",True),
    ('Run the HTTP endpoint using ./cmd/sample', "['go','build','-o',out,'./tool/runner']",True),
    ('The service uses cmd/sample.',"['go','build','./cmd/sample']",False),
    ('The service uses cmd/sample.',"['go','build','./...']",False),
    ('The service uses cmd/sample.',"['go','test','./harness']",False),
    ('Run cmd/sample against the library.',"['go','build','./harness']",False),
    ('Service.',"['go','build','./harness']",False),
    ('Run cmd/else as a service.',"['go','build','./harness']",False),
])
def test_service_entry_with_other_launchers(tmp_path,spec,command,flag):
    from workspace import receipt_checks
    d=tmp_path/'tests'
    d.mkdir()
    f=d/'checks.py'
    f.write_text('\nrun('+command+')')
    (tmp_path/'instruction.md').write_text(spec)
    p=tmp_path/'environment/workspace/cmd/sample/main.go'
    p.parent.mkdir(parents=True)
    p.write_text('package main')
    before=receipt_checks.find(tmp_path)
    def tips():
        return [s for s in hints(tmp_path) if '真实入口提前退出' in s]
    assert bool(tips())==flag
    if flag:assert '第 2 行' in tips()[0] and '仅供复核' in tips()[0]
    assert before==receipt_checks.find(tmp_path)
    p.rename(tmp_path/'other')
    p.symlink_to(tmp_path/'other')
    assert not tips()


@pytest.mark.parametrize('spec,show',[
    ('Compile with warnings as errors under all five\nconfigurations.',True),
    ('The matrix uses -Werror for each target.',True),
    ('Run these profiles. Treat warnings as errors.',True),
    ('The program emits warnings. Run several configurations.',False),
    ('Do not ignore the first build failure.',False),
])
def test_review_single_configuration_failure(tmp_path,spec,show):
    from workspace import receipt_checks
    text='Build policy\n'+spec
    (tmp_path/'instruction.md').write_text(text)
    before=receipt_checks.find(tmp_path)
    tips=[m for m in hints(tmp_path) if '验证编译矩阵' in m]
    assert bool(tips)==show
    if show:
        assert '第 2 行' in tips[0] and '仅供复核' in tips[0] and '默认模式' in tips[0]
    assert before==receipt_checks.find(tmp_path)
    assert (tmp_path/'instruction.md').read_text()==text


@pytest.mark.parametrize('claim,note',[
    ('The package cannot be imported.', '无法评测与可执行'),
    ('The candidate cannot be evaluated.', '无法评测与可执行'),
    ('Return a header Allow listing the configured methods.', '允许方法集合随路径'),
    ('Use the default when no value was captured.', '未捕获、捕获空串'),
])
def test_review_failure_status_and_routing(tmp_path,claim,note):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace/ci'
    d.mkdir(parents=True)
    (d/'CONTRACT.md').write_text('User contract\n'+claim)
    p=tmp_path/'instruction.md'
    p.write_text('The gate is defined in ci/CONTRACT.md.')
    before=receipt_checks.find(tmp_path)
    assert any('workspace/ci/CONTRACT.md 第 2 行' in t and '仅供复核' in t and note in t for t in hints(tmp_path))
    assert before==receipt_checks.find(tmp_path)
    p.write_text('Check the service. Allow new paths.')
    assert not any(note in t for t in hints(tmp_path))


@pytest.mark.parametrize('claim,note',[
    ('Clone has the same deep-copy guarantee.', '区分共享语义和独立入口'),
    ('Reset vs. merge applies to the inputs.', '区分共享语义和独立入口'),
    ('Files are removed before the gate exits.', '进程结束后核对实际残留'),
    ('Remove all temporary files.', '进程结束后核对实际残留'),
])
def test_public_operation_scope_and_cleanup(tmp_path,claim,note):
    from workspace import receipt_checks
    d=tmp_path/'environment/workspace/ci'
    d.mkdir(parents=True)
    (d/'CONTRACT.md').write_text('User contract\n'+claim)
    p=tmp_path/'instruction.md'
    p.write_text('The gate is defined in ci/CONTRACT.md.')
    before=receipt_checks.find(tmp_path)
    assert any('workspace/ci/CONTRACT.md 第 2 行' in t and '仅供复核' in t and note in t for t in hints(tmp_path))
    assert before==receipt_checks.find(tmp_path)
    p.write_text('Check the service. Allow new paths.')
    assert not any(note in t for t in hints(tmp_path))


@pytest.mark.parametrize('command,use,flag',[
    ("['make','test']",'ok(p)',True),
    ("['cargo','test']",'p.returncode==0 and b"Done" in (p.stdout + p.stderr)',True),
    ("['make','all']",'ok(p)',False),
    ("['make','test']",'ok(q)',False),
    ("['make','test']",'p.returncode==0 and check_file()',False),
    ("['make','test']",'p.returncode==0 and p.stderr and p.stdout',False),
])
def test_combined_test_stream_advice(tmp_path,command,use,flag):
    from workspace import receipt_checks
    from workspace.review_hints import combined_test_streams
    code=("def streams(r):\n    out=r.stdout or b''\n    err=r.stderr or b''\n    return out+err\n"
          "def ok(res):\n    return res.returncode==0 and SUCCESS in streams(res)\n"
          f"def verify():\n    p=run({command})\n    return {use}\n")
    assert bool(combined_test_streams(code))==flag
    f=tmp_path/'tests/checks.py'
    f.parent.mkdir()
    f.write_text(code)
    before=receipt_checks.find(tmp_path)
    assert any('把成功日志写入文件' in msg for msg in hints(tmp_path))==flag
    assert receipt_checks.find(tmp_path)==before and f.read_text()==code
    assert not combined_test_streams(code.replace('    return '+use,'    p=other()\n    return '+use))
    assert not combined_test_streams('invalid(')


def test_combined_limits_for_archives(tmp_path):
    p=tmp_path/'instruction.md'
    p.write_text('The command contract is in docs/cli.md.')
    f=tmp_path/'environment/workspace/docs/cli.md'
    f.parent.mkdir(parents=True)
    f.write_text('Merge the input archives into one valid archive.')
    assert any('单个输入都合规' in msg for msg in hints(tmp_path))
    f.write_text('Only list records or filter a single archive.')
    assert not any('单个输入都合规' in msg for msg in hints(tmp_path))


@pytest.mark.parametrize('test,flag',[
    ('if strings.Contains(comment.Text, "go:linkname") { fail() }',True),
    ('if strings.Contains(string(raw), "go:linkname") { fail() }',True),
    ('if bytes.Contains(raw, []byte("//go:embed")) { fail() }',True),
    ('if strings.HasPrefix(s,"//go:linkname ") { fail() }',False),
    ('// strings.Contains(s, "go:linkname")',False),
    ('if strings.Contains(comment.Text, "plain") { skip() }',False),
])
def test_review_go_directives_versus_ordinary_comments(tmp_path,test,flag):
    from workspace import receipt_checks
    f=tmp_path/'tests/inner/gate.go'
    f.parent.mkdir(parents=True)
    src='package gate\n'+test
    f.write_text(src)
    before=receipt_checks.find(tmp_path)
    assert any('普通说明与实际指令' in t and 'inner/gate.go 行 2' in t for t in hints(tmp_path))==flag
    assert receipt_checks.find(tmp_path)==before and f.read_text()==src
    out=tmp_path/'elsewhere.go'
    f.rename(out)
    f.symlink_to(out)
    assert not any('普通说明与实际指令' in t for t in hints(tmp_path))


def test_review_conditional_dependencies_only_if_named(tmp_path):
    p=tmp_path/'instruction.md'
    f=tmp_path/'environment/workspace/ci/README.md'
    f.parent.mkdir(parents=True)
    f.write_text('The manifest sets with_main per program.')
    p.write_text('Read ci/README.md.')
    assert any('不依赖共享入口' in t for t in hints(tmp_path))
    p.write_text('Compile this program.')
    assert not any('不依赖共享入口' in t for t in hints(tmp_path))


@pytest.mark.parametrize('expr', [
    "tempfile.mkdtemp(prefix='worker-' + case.replace('.', '-') + '-')",
    "TemporaryDirectory(suffix=f'-{record.label}')",
    "mkdtemp(None, variant_name)",
    "tempfile.NamedTemporaryFile(prefix=tag, mode='w')",
    "tempfile.mkstemp(suffix=name)",
    "NamedTemporaryFile('w', -1, None, None, None, arm)",
])
def test_review_visible_variant_paths(tmp_path,expr):
    p=tmp_path/'tests/checks.py'
    p.parent.mkdir()
    p.write_text("def probe():\n    root = "+expr+"\n")
    before=p.read_bytes()
    notes=[s for s in hints(tmp_path) if '可能的用例标识拼入临时路径' in s]
    assert len(notes)==1 and '第 2 行' in notes[0]
    assert p.read_bytes()==before


@pytest.mark.parametrize('expr', [
    "tempfile.mkdtemp(prefix='case-')",
    "mkdtemp(prefix='v-' + secrets.token_hex(8))",
    "TemporaryDirectory(prefix='grade-', dir=base_dir)",
    "Path('/fixtures') / variant",
    "open(name)",
    "tempfile.NamedTemporaryFile(mode=name, prefix='out-')",
    "NamedTemporaryFile('w', -1, None, name, '.txt', 'grade-')",
    "'mkdtemp(prefix=case)'",
])
def test_neutral_paths_and_unrelated_lookups(expr):
    from workspace.review_hints import labeled_temporary_paths
    assert labeled_temporary_paths(expr)==[]


@pytest.mark.parametrize('snippet,phrase',[
    ("cmd=['cargo','test']; env=dict(env,CARGO_TARGET_DIR=str(dst))",'默认命令实跑'),
    ("cmd=['cargo','test','--target-dir',out]",'默认命令实跑'),
    ("cmd=['cargo','build','--target-dir=out']",'默认命令实跑'),
    ("cmd=['cargo','build']; binary=root/'target'/'release'/'cli'",'固定的构建位置'),
    ("cmd=['cargo','build']; binary='cli/target/debug/tool'",'固定的构建位置'),
    ("cmd=['cargo','build']; binary=os.path.join(root,'target','release','tool')",'固定的构建位置'),
    ("entries=root.findall('test-result'); count=len(set(entries))",'参数化测试'),
])
def test_local_configuration_notes_preserve_bytes(tmp_path,snippet,phrase):
    from workspace.review_hints import execution_setting_probes
    f=tmp_path/'tests/checks.py'
    f.parent.mkdir()
    original='\n'+snippet+'\n'
    f.write_text(original)
    hits=[m for m in hints(tmp_path) if phrase in m]
    assert len(hits)==1 and '第 2 行' in hits[0] and '仅供复核' in hits[0]
    assert f.read_text()==original
    assert not execution_setting_probes('# '+snippet)


@pytest.mark.parametrize('snippet',[
    "cmd=['cargo','build']; binary=build['executable']",
    "cmd=['cargo','build']; out=workspace/'target'/triple/'debug'",
    "env={'CARGO_TARGET_DIR':'out'}",
    "cmd=['cargo','test']; out='other-target/release'",
    "counter=Counter(root.findall('test-result'))",
    "entries=root.findall('test-run'); count=len(set(entries))",
])
def test_local_configuration_controls(snippet):
    from workspace.review_hints import execution_setting_probes
    assert execution_setting_probes(snippet)==[]


@pytest.mark.parametrize('claim',[
    'The new record is readable afterwards.',
    'A subsequent GET /v1/records/{id} returns that record.',
    'It produces an id,\nand later `GET /items/{new id}` returns the item.',
    'Fetch the created object using its ID.',
])
def test_followup_read_is_distinct_from_initial_response(tmp_path,claim):
    home=tmp_path/'environment/workspace/ci'
    home.mkdir(parents=True)
    file=home/'CONTRACT.md'
    file.write_text('Create an item.\n'+claim)
    brief=tmp_path/'instruction.md'
    brief.write_text('Check the service as described in ci/CONTRACT.md.')
    assert any('有后续读取约定' in m and 'workspace/ci/CONTRACT.md 第 ' in m and '仅供复核' in m
               for m in hints(tmp_path))
    assert file.read_text()=='Create an item.\n'+claim
    brief.write_text('Check GET /v1/items. The following example returns 201.')
    assert not any('有后续读取约定' in m for m in hints(tmp_path))


@pytest.mark.parametrize('claim,needle',[
    ('The totals of all path arguments are added.', '多根输入'),
    ('Hard-link deduplication spans all roots.', '多根输入'),
    ('## Multiple roots', '多根输入'),
    ('\x60cp\x60 and \x60mv\x60 must reject the same file.', '复制和移动'),
    ('move / copy and overwrite existing destinations.', '复制和移动'),
])
def test_one_correct_operation_cannot_mask_another(tmp_path,claim,needle):
    file=tmp_path/'instruction.md'
    file.write_text('Revise the CLI.\n'+claim)
    assert any(needle in s and '仅供复核' in s for s in hints(tmp_path))
    assert file.read_text()=='Revise the CLI.\n'+claim
    file.write_text('A single path can be copied to the directory.')
    assert not any(needle in s for s in hints(tmp_path))


@pytest.mark.parametrize('claim,needle',[
    ('Match the key ignoring ASCII\ncase.', '非 ASCII 原始键'),
    ('Case-insensitive (ASCII) search.', '非 ASCII 原始键'),
    ('Compare by numeric value.', '整值浮点数'),
    ('Floating-point values use a decimal point.', '整值浮点数'),
    ('If there is no usable C++ compiler, exit with 2.', '最小合法输入'),
])
def test_check_the_oracle_against_equivalent_and_distinct_values(tmp_path,claim,needle):
    home=tmp_path/'environment/workspace/compat'
    home.mkdir(parents=True)
    (home/'CONTRACT.md').write_text(claim)
    file=tmp_path/'instruction.md'
    file.write_text('See compat/CONTRACT.md.')
    assert any(needle in s and '仅供复核' in s for s in hints(tmp_path))
    file.write_text('Read ASCII text. Use a compiler.')
    assert not any(needle in s for s in hints(tmp_path))


@pytest.mark.parametrize('expr,line',[
    ('base = os.path.join(fixtures, ident, "base")\nrun([binary, "-base", base])',1),
    ('run([os.path.join(bins, name + ".test"), "-v"])',1),
    ('ws = root / variant\nrun(argv, cwd=ws)',1),
    ('subprocess.run(args=argv, cwd=base.joinpath(arm))',1),
    ('def main():\n    program = folder / f"{case_name}.exe"\n    execute([program])',2),
])
def test_review_directly_visible_case_paths(tmp_path,expr,line):
    from workspace.review_hints import labeled_entry_points
    assert labeled_entry_points(expr)==[line]
    p=tmp_path/'tests/checks.py'
    p.parent.mkdir()
    p.write_text(expr)
    assert any('可能把用例身份传入程序名' in m for m in hints(tmp_path))
    assert p.read_text()==expr


@pytest.mark.parametrize('expr',[
    'private = root / variant\nrun(argv,cwd=home)',
    'bin = os.path.join(folder, secrets.token_hex(8))\nrun([bin])',
    'def one():\n    loc = base / arm\ndef two():\n    run(argv,cwd=loc)',
    'path = root / case_name\nread_text(path)',
])
def test_private_or_random_paths_not_directly_visible(expr):
    from workspace.review_hints import labeled_entry_points
    assert labeled_entry_points(expr)==[]


@pytest.mark.parametrize('claim',[
    'We depend on iteration results, especially ordering.',
    'The values produced by iterating a bar.',
    'Check iterator output.',
])
def test_review_value_correctness_independently_of_counts(tmp_path,claim):
    f=tmp_path/'instruction.md'
    f.write_text(claim)
    assert any('迭代结果约定' in m and '仅供复核' in m for m in hints(tmp_path))
    f.write_text('The current iteration count is printed.')
    assert not any('迭代结果约定' in m for m in hints(tmp_path))


@pytest.mark.parametrize('claim,needle',[
    ('Requests must be routed, bound and rendered by the server.', '多个请求处理环节'),
    ('Responses should be handled and encoded by the framework.', '多个请求处理环节'),
    ('Interface:\nimpl Config {\n}', '限定类型路径'),
    ('impl crate::Service {', '限定类型路径'),
    ('impl<T> Config<T> {', '限定类型路径'),
])
def test_review_only_explicit_downstream_steps(tmp_path,claim,needle):
    f=tmp_path/'instruction.md'
    f.write_text(claim)
    assert any(needle in m and '仅供复核' in m for m in hints(tmp_path))
    f.write_text('The reply is rendered as JSON. Write a CLI implementation.')
    assert not any(needle in m for m in hints(tmp_path))


@pytest.mark.parametrize('claim,needle',[
    ('The two structs keep their current names.', '保留公开名称'),
    ('Public type names remain stable.', '保留公开名称'),
    ('Clients link using pkg-config for the shared library.', '真实消费者验证链接'),
    ('Keep libservice.so; use pkg-config.', '真实消费者验证链接'),
])
def test_review_public_compatibility_beyond_one_specific_spelling(tmp_path,claim,needle):
    f=tmp_path/'instruction.md'
    f.write_text(claim)
    assert any(needle in m and '仅供复核' in m for m in hints(tmp_path))
    f.write_text('The current implementation uses pkg-config to locate a tool.')
    assert not any(needle in m for m in hints(tmp_path))


def test_review_exact_test_totals_without_requiring_a_frozen_user_test_directory(tmp_path):
    p=tmp_path/'tests/checks.py'
    p.parent.mkdir()
    p.write_text("ok = 'test result: ok. 8 passed; 0 failed' in output")
    assert any('固定了测试总数' in m and '第 1 行' in m for m in hints(tmp_path))
    p.write_text("ok = '0 failed' in output")
    assert not any('固定了测试总数' in m for m in hints(tmp_path))


def test_case_paths_returned_to_local_launcher():
    from workspace.review_hints import labeled_entry_points
    program='''def test(run, case, root):
    files = prepare_case(case,root)
    launch(run,files)
    launch(run,control(root,case))
def prepare_case(case,root):
    d=root / case["id"]
    return dict(report=d / "report", dest=d)
def control(root,ctrl):
    d=root / ctrl["id"]
    return {"report":d / "report"}
def argv(paths):
    args=["cli"]
    args.extend(["--report", str(paths["report"])])
    return args
def launch(run,paths):
    return run(argv(paths))
'''
    assert labeled_entry_points(program)==[6,9]
    neutral=program.replace('case["id"]','token_hex(8)').replace('ctrl["id"]','token_hex(8)')
    assert labeled_entry_points(neutral)==[]


@pytest.mark.parametrize('body,expected',[
    ('launch(loc=root / case)',[4]),
    ('other=root / case\nlaunch(public)',[]),
    ('hidden=root / case\nrun([cli],env=dict(DEST=str(hidden)))',[4]),
    ('hidden=root / case\nhidden=root / random_id()\nlaunch(hidden)',[]),
    ('run([cli],cwd=lookup[case["id"]])',[]),
    ('run([cli],cwd=rec(other))',[]),
])
def test_local_launch_distinguishes_arguments(body,expected):
    from workspace.review_hints import labeled_entry_points
    assert labeled_entry_points('def launch(loc):\n    run([cli],cwd=loc)\ndef rec(v):return rec(v)\n'+body)==expected


def test_case_paths_conditional_argv_assignment():
    from workspace.review_hints import labeled_entry_points
    program='''if one:
    args=[cli,os.path.join(d,case_name+".json")]
elif two:
    args=[cli,os.path.join(d,case_name+".bad")]
else:
    args=[cli]
run(args)
'''
    assert labeled_entry_points(program)==[2,4]


@pytest.mark.parametrize('public',[
    'Mutation and visit order, and exact serialization.',
    'Check the order of object keys.', 'Preserve insertion order.',
])
def test_review_independent_observations_of_order(tmp_path,public):
    f=tmp_path/'instruction.md'
    f.write_text(public)
    assert any('区分遍历与序列化顺序' in m for m in hints(tmp_path))
    f.write_text('Revise the visiting hours and print the order total.')
    assert not any('区分遍历与序列化顺序' in m for m in hints(tmp_path))


@pytest.mark.parametrize('line,hit',[
    ('if "-c" in args: record()',True),
    ("if '-c' not in argv: return_value = 1",True),
    ("args = [compiler, '-c', 'main.c']",False),
    ('# if "-c" in args: pass',False),
])
def test_review_compiler_invocation_filter(tmp_path,line,hit):
    p=tmp_path/'tests/checks.py'
    p.parent.mkdir()
    p.write_text("compiler='gcc'\n"+line)
    assert any('响应文件和标准输入' in m and '第 2 行' in m for m in hints(tmp_path))==hit
    p.write_text('if "-c" in args: pass')
    assert not any('响应文件和标准输入' in m for m in hints(tmp_path))


@pytest.mark.parametrize('expr,found',[
    ('_copy_toolchain("/usr", target)',True),
    ("shutil.copytree('/usr/local/', target)",True),
    ("for d in os.walk('/etc'): pass",True),
    ("shutil.copy('/usr/bin/go', target)",False),
    ("# _copy_toolchain('/usr', target)",False),
    ("stage('/usr/local/src/app', tmp)",False),
])
def test_review_large_tool_tree_staging(tmp_path,expr,found):
    p=tmp_path/'tests/checks.py'
    p.parent.mkdir()
    p.write_text(expr)
    assert any('递归搬运完整工具链' in m and '第 1 行' in m for m in hints(tmp_path))==found


@pytest.mark.parametrize('expr,found',[
    ('deps=root.get("dependencies")',True),
    ("deps=root_pkg['dependencies']",True),
    ('# root.get("dependencies")',False),
    ('deps=graph.get("nodes",[])',False),
])
def test_review_cargo_dependency_depth(tmp_path,expr,found):
    p=tmp_path/'tests/checks.py'
    p.parent.mkdir()
    p.write_text(expr)
    meta=tmp_path/'task.toml'
    meta.write_text('[loom]\nlanguage="rust"\n')
    assert any('移除冗余直依赖' in m and '第 1 行' in m for m in hints(tmp_path))==found
    meta.write_text('[loom]\nlanguage="go"\n')
    assert not any('移除冗余直依赖' in m for m in hints(tmp_path))


def test_check_foreign_documents_as_store_inputs(tmp_path):
    p=tmp_path/'instruction.md'
    p.write_text('The public contract is in /workspace/USAGE.md.')
    file=tmp_path/'environment/workspace/USAGE.md'
    file.parent.mkdir(parents=True)
    file.write_text('Return an error when the file does not hold a store written by this tool.')
    assert any('格式正确的无关文档' in tip and 'USAGE.md' in tip for tip in hints(tmp_path))
    file.write_text('Start with an empty workspace.')
    assert not any('格式正确的无关文档' in tip for tip in hints(tmp_path))


@pytest.mark.parametrize('code,expected',[
    ("p = base / (case_id + '.out')\nwith p.open('wb') as out:\n    run([exe], stdout=out)",[1]),
    ("p = base / (name + '.err')\nrun([exe], stderr=open(p,'wb'))",[1]),
    ("with open(root / (tag+'.txt')) as data:\n    subprocess.Popen([exe],stdin=data)",[1]),
    ("arg=os.path.join(inputs,case_name+'.invalid.json')\nrun([exe,arg])",[1]),
    ("log=base / (name+'.err')\nrun([exe],stderr=PIPE)\nlog.write_bytes(result.stderr)",[]),
    ("with open(root / neutral) as f:\n    run([exe],stdin=f)",[]),
    ("with open(base / case_id) as f:\n    data=f.read()\nrun([exe],input=data)",[]),
])
def test_visible_stream_names(code,expected):
    from workspace.review_hints import labeled_entry_points
    assert labeled_entry_points(code)==expected


@pytest.mark.parametrize('description,needle',[
    ('Use binary, XML, and JSON archives for every behavior.', '不同的归档格式'),
    ("Keep licensing intact and don't delete upstream files.",'逐字节冻结文件'),
    ('The hook-returned logger must observe each call.','专用入口与通用入口'),
])
def test_distinct_behavior_probes_do_not_harden_public_contract(tmp_path,description,needle):
    from workspace.review_hints import public_input_boundaries
    f=tmp_path/'instruction.md'
    f.write_text(description)
    assert any(needle in s for s in public_input_boundaries(tmp_path))
    f.write_text('The defaults should stay the same.')
    assert not any(needle in s for s in public_input_boundaries(tmp_path))


def test_review_local_cargo_source_not_spelling(tmp_path):
    from workspace.review_hints import cargo_consumer_hints
    (tmp_path/'task.toml').write_text('[loom]\nlanguage="rust"\n')
    code="manifest='Cargo.toml'\nif 'path' in package: reject()"
    assert any('仓内既有同版本' in m for m in cargo_consumer_hints(tmp_path,code))
    assert not any('仓内既有同版本' in m for m in cargo_consumer_hints(tmp_path,"if 'path' in request: reject()"))


@pytest.mark.parametrize('code,expected',[
    ('shutil.copytree(FIXTURES, public)\nos.chown(parent, owner, group)',[1]),
    ('os.setuid(uid)\ncopytree(src=root / "private" / "checks",dst=d)',[2]),
    ('os.chown(base, uid, gid)\nshutil.copytree(str(c.CONSUMER_SOURCE), dst)',[2]),
    ('os.chown(base,u,g)\ncopytree(src=repo_root,dst=test_fixture)',[]),
    ('shutil.copytree(FIXTURES, data)',[]),
    ('os.chown(base, u, g)\nshutil.copytree(root / "testcases", dst)',[]),
    ('os.chown(root,u,g)\ncopytree(',[]),
    ('os.chown(root,u,g)\ncopytree(**args)',[]),
])
def test_review_role_access_separately_from_test_staging(code,expected):
    from workspace.review_hints import staged_test_inputs
    assert staged_test_inputs(code)==expected


@pytest.mark.parametrize('text,note',[
    ('An io.ErrShortWrite must reach the caller.','单次写入的返回值'),
    ('Report short writes when the writer accepts fewer bytes.','单次写入的返回值'),
    ('After a positive \x60delay\x60 the clock advances.', '正延迟'),
    ('If closed before its delay elapses, write nothing.', '正延迟'),
])
def test_look_at_independent_io_transitions_in_public_specs(tmp_path,text,note):
    (tmp_path/'instruction.md').write_text('Read INCIDENT.md to diagnose this.')
    spec=tmp_path/'environment/workspace/INCIDENT.md'
    spec.parent.mkdir(parents=True)
    spec.write_text(text)
    assert any('INCIDENT.md' in msg and note in msg for msg in hints(tmp_path))
    spec.write_text('The default action is unchanged.')
    assert not any(note in msg for msg in hints(tmp_path))


@pytest.mark.parametrize('code,expected',[
    ('for index, case in enumerate(CASES):\n p=os.path.join(reports,"%02d.json"%index)\n run([exe,p])',[2]),
    ('for n, row in enumerate(all_variants,1):\n run([exe,base/f"{n}.txt"])',[2]),
    ('for n, row in enumerate(all_variants):\n p=base/f"{n}.txt"\n run([exe],input=p.read_bytes())',[]),
    ('for n, row in enumerate(user_files):\n run([exe,base/f"{n}.txt"])',[]),
    ('for n, row in enumerate(cases):\n save(n,row)\nrun([exe,root/f"{n}.json"])',[]),
    ('for n, row in enumerate(cases):\n run([exe,root/anonymous_names[n]])',[]),
])
def test_review_only_observable_case_ordinals(code,expected):
    from workspace.review_hints import labeled_entry_points
    assert labeled_entry_points(code)==expected


@pytest.mark.parametrize('text,note',[
    ('Write the file replacing any earlier report.', '现有输入的可读性'),
    ('Overwrite the previous successful report for each run.', '现有输入的可读性'),
    ('Accept an empty body. Otherwise decode the JSON value.', '非空却没有值'),
    ('Compare untyped values. Booleans are equal by value.', '完全相同的配置'),
    ('Use pkg-config to locate the shared library.', '转发给链接器'),
])
def test_check_report_and_data_equivalence_from_cited_contract(tmp_path,text,note):
    (tmp_path/'instruction.md').write_text('Read compat/README.md for the public contract.')
    p=tmp_path/'environment/workspace/compat/README.md'
    p.parent.mkdir(parents=True)
    p.write_text(text)
    assert any('compat/README.md' in msg and note in msg for msg in hints(tmp_path))
    p.write_text('The default action is unchanged.')
    assert not any(note in msg for msg in hints(tmp_path))


def test_review_rust_documentation_as_consumed(tmp_path):
    from workspace.review_hints import cargo_consumer_hints
    manifest=tmp_path/'task.toml'
    manifest.write_text('[loom]\nlanguage="rust"\n')
    code="ok='doc-test' in result.stdout"
    assert any('静默输出' in m for m in cargo_consumer_hints(tmp_path,code))
    manifest.write_text('[loom]\nlanguage="python"\n')
    assert not any('静默输出' in m for m in cargo_consumer_hints(tmp_path,code))


@pytest.mark.parametrize('code,expected',[
    ('p=base/"invalid"/uid\nrun([exe,p])',[1]),
    ('run([exe,os.path.join(d, "report-invalid-config.json")])',[1]),
    ('run([exe,base/f"must-reject-{i}"])',[1]),
    ('run([exe,base/path["invalid"]])',[]),
    ('run([exe,base/pick("invalid")])',[]),
    ('run([exe],input=(base/"invalid").read_text())',[]),
    ('run([exe,base/"invalidated-cache"])',[]),
    ('run([exe,base/"random-id"])',[]),
    ('p=base/"write-error"\nrun([exe],cwd=p)',[1]),
    ('run([exe],input="malformed")',[]),
])
def test_review_visible_literal_path_components(code,expected):
    from workspace.review_hints import labeled_entry_points
    assert labeled_entry_points(code)==expected


@pytest.mark.parametrize('code,shown,cleanup',[
    ('p=metadata["target_directory"]\nshutil.rmtree(p)',True,True),
    ('p=Path(data["target_directory"])\nshutil.rmtree(path=p)',True,True),
    ('p=metadata["target_directory"]\nlog(p)',False,False),
    ('p=private_root()\nshutil.rmtree(p)',False,False),
    ('p=metadata["target_directory"]\n# shutil.rmtree(p)',False,False),
])
def test_review_path_from_build_metadata(code,shown,cleanup):
    from workspace.review_hints import build_and_migration_probes
    checks=build_and_migration_probes(code)
    assert any('共用旧缓存' in m and '第 1 行' in m for m in checks)==shown
    assert any('项目源码重叠' in m and '第 2 行' in m for m in checks)==cleanup


def test_document_manifest_reports_nested_and_root_but_not_ordinary_digests(tmp_path):
    from workspace import review_hints as hints
    folder=tmp_path/'tests'
    folder.mkdir()
    doc=folder/'manifest.json'
    checks="import hashlib\nprint('manifest.json', hashlib.sha256(b'').hexdigest())\n"
    (folder/'checks.py').write_text(checks)
    h='a'*64
    contents='{\n "README.md": "'+h+'",\n "pkg/tools/README.md":"'+h+'",\n "pkg/src/foo.go":"'+h+'",\n "LICENSE.md":"'+h+'"\n}'
    doc.write_text(contents)
    assert hints.document_digests(tmp_path,checks)==[2,3]
    assert hints.document_digests(tmp_path,"print('manifest.json')")==[]
    notes=[m for m in hints.hints(tmp_path) if '嵌套模块' in m]
    assert len(notes)==1 and '第 2, 3 行' in notes[0] and h not in notes[0]
    doc.rename(folder/'private')
    doc.symlink_to(folder/'private')
    assert hints.document_digests(tmp_path,checks)==[]


def test_output_markers_only_on_whole_streams():
    from workspace.review_hints import stream_marker_sites as find
    code="""out=(r.stdout or '')+(r.stderr or '')
ok=r.returncode==0 and 'FAILED' not in out
other=out
assert 'success' in other.lower()
out={'FAILED'}
if 'FAILED' in out: report()
if 'PASS' in r.stdout.splitlines(): report()
if 'passed' in r.stdout.lower(): report()
if 'ERROR' in fields: report()
if 'not a marker' in r.stderr: report()
"""
    assert find(code)==[2,4,8]
    assert not find("a=r.stdout\nif condition: a=keys\nok='FAILED' not in a")
    assert not find("if 'FAILED' in ")

@pytest.mark.parametrize('doc,fragment,phrase',[
    ('agreed-format.md', 'There is no ' + chr(96)+'Host'+chr(96)+' entry.', '请求的主机字段'),
    ('ci/README.md', 'Failure takes precedence over a build/run error.', '失败同时发生'),
])
def test_contract_hints_are_private(tmp_path,doc,fragment,phrase):
    from workspace.review_hints import public_input_boundaries
    f=tmp_path/'environment'/'workspace'/doc
    f.parent.mkdir(parents=True)
    spec=tmp_path/'instruction.md'
    spec.write_text('See '+chr(96)+doc+chr(96)+'.')
    f.write_text(fragment)
    assert any(phrase in s for s in public_input_boundaries(tmp_path))
    assert f.read_text()==fragment
    f.write_text('The host is reachable. One build failed.')
    assert not any(phrase in s for s in public_input_boundaries(tmp_path))


@pytest.mark.parametrize('spec,phrase',[
    ('Files must not contain invalid UTF-8.', '产生解码错误'),
    ('Convert u8 ↔ f32.', '公开的双向行为'),
    ('Check both directions.', '公开的双向行为'),
    ('Write it, replacing any earlier report.', '单项执行时异常退出'),
])
def test_review_public_boundaries_are_selective(tmp_path,spec,phrase):
    from workspace.review_hints import public_input_boundaries
    f=tmp_path/'instruction.md'
    f.write_text(spec)
    assert any(phrase in s for s in public_input_boundaries(tmp_path))
    f.write_text('The log is UTF-8. Write a new report.')
    assert not any(phrase in s for s in public_input_boundaries(tmp_path))

def test_buffer_types_are_only_reviewed_in_output_checks(tmp_path):
    p=tmp_path/'tests'/'checks.py'
    p.parent.mkdir()
    for txt,expected in [('writer=="*bytes.Buffer"',True), ('kind=="*bytes.Buffer"',False),
                         ('writer=="*bytes.Reader"',False)]:
        p.write_text(txt)
        assert any('中间缓冲' in s for s in hints(tmp_path))==expected


@pytest.mark.parametrize('code,phrase',[
    ("shutil.copytree(src,dst,ignore=shutil.ignore_patterns('build','.git'))",'嵌套源码'),
    ("cmd=['pkg-config','--cflags'];flags=('-I','-isystem')",'预处理器转发参数'),
    ("key='marker'; cmd=['ar','lib.a','CC']; good=digest(x)==y",'可重定位链接'),
])
def test_artifact_checks_only_flag_related_sites(code,phrase):
    from workspace.review_hints import artifact_assumptions as notes
    assert len(notes(code))==1 and phrase in notes(code)[0]
    assert not notes('# '+code)
    assert not notes("shutil.copytree(src,dst,ignore=shutil.ignore_patterns('.git'))")
    assert not notes("entries=['-I','-isystem']; good=digest(x)==y")
    assert not notes("shutil.ignore_patterns('build')")

@pytest.mark.parametrize('path',["target / 'debug' / 'app'", "os.path.join(cargo_target_dir,'release','app')"])
def test_explicit_native_platform_contrast(path):
    from workspace.review_hints import execution_setting_probes as notes
    assert any('当前主机完全相同' in s for s in notes("argv=['cargo','build']; exe="+path))
    assert not notes("argv=['cargo','build']; exe=target/triple/'debug'/'app'")
    assert not notes("argv=['make']; exe="+path)


@pytest.mark.parametrize('word', ['bad-empty','rejected-response.xml','fail-open.txt','corrupt-x','fatal'])
def test_private_writer_filename_hints(tmp_path,word):
    from workspace.review_hints import labeled_staged_inputs, labeled_entry_points
    base=("def emit(root, key, content):\n"
          "    dest=root/key\n"
          "    dest.write_bytes(content)\n"
          "    return dest\n")
    call=f"arg=emit(root,\n    '{word}', b'bytes')\n"
    body=base+call
    assert labeled_staged_inputs(body)==[6]
    assert labeled_staged_inputs(base+f"emit(root,key='{word}',content=b'data')")==[5]
    assert labeled_staged_inputs(base+f"emit(root,'ok','{word}')")==[]
    assert labeled_staged_inputs(body.replace('root/key','root/mapping[key]'))==[]
    assert labeled_staged_inputs(body.replace('dest.write_bytes(content)','dest.read_bytes()'))==[]
    assert labeled_staged_inputs(body.replace(word,'failover-badger'))==[]
    assert labeled_entry_points(f"run([exe,base/'{word}'])")==[1]
    assert labeled_entry_points(f"run([exe],input='{word}')")==[]
    p=tmp_path/'tests/checks.py'
    p.parent.mkdir()
    p.write_text(body)
    assert any('第 6 行将可能暗示预期' in item for item in hints(tmp_path))
    assert p.read_text()==body


def test_private_status_error_review_only(tmp_path):
    p=tmp_path/'instruction.md'
    p.write_text('The decoder can return an error implementing StatusCode() int.')
    assert any('不可比较' in item and '值接收器' in item for item in hints(tmp_path))
    p.write_text('This command produces an HTTP status code.')
    assert not any('不可比较' in item for item in hints(tmp_path))


@pytest.mark.parametrize('word', ['Running tests/unit.rs','Running ','Doc-tests ','test result: ok.'])
def test_private_cargo_progress_hint_only(word):
    from workspace.review_hints import execution_setting_probes as notes
    s="runner=['cargo','test']\nif "+repr(word)+" in result: consume()\n"
    assert any('第 2 行' in item and 'quiet = true' in item and '漏跑' in item for item in notes(s))
    assert not notes(s.replace('cargo','pytest'))
    assert not notes("runner=['cargo','test']\n# Running tests/unit.rs\n")


@pytest.mark.parametrize('text,phrase',[
    ('Use a text stream with write and flush.', '对象可哈希'),
    ('Never leave an old green report behind.', '不遗留旧成功报告'),
    ('No output files are written.', '后续条目失败'),
    ('Directories use mode 0755 and files use mode 0644.', 'umask'),
])
def test_private_promises_are_not_scoring_rules(tmp_path,text,phrase):
    from workspace.review_hints import public_input_boundaries
    p=tmp_path/'instruction.md'
    p.write_text('Read pipeline/CONTRACT.md.')
    c=tmp_path/'environment/workspace/pipeline/CONTRACT.md'
    c.parent.mkdir(parents=True)
    c.write_text(text)
    assert any(phrase in s for s in public_input_boundaries(tmp_path))
    assert c.read_text()==text
    c.write_text('Run the program locally.')
    assert not any(phrase in s for s in public_input_boundaries(tmp_path))


@pytest.mark.parametrize('text,phrase', [
    ('Counts are checked only as JSON integers and otherwise ignored.', '仅验证类型的计数'),
    ('There is an optional message filter.', '提前触发消息格式化'),
    ('Never overwrite input files.', '指向同一普通文件'),
    ('The root itself must not\nbe a symbolic link.', '尾部斜杠'),
    ('The exact summation order is not part of this contract.', '汇总顺序不固定'),
    ('Build both libraries from the same sources.', '统一编译'),
    ('An object whose JSON is invalid is a malformed entry.', '严格 JSON'),
])
def test_review_public_behavior_variants(tmp_path,text,phrase):
    from workspace.review_hints import public_input_boundaries
    brief=tmp_path/'instruction.md'
    brief.write_text('Read cli/PROFILE.md.')
    spec=tmp_path/'environment/workspace/cli/PROFILE.md'
    spec.parent.mkdir(parents=True)
    spec.write_text('Format\n'+text)
    hits=[m for m in public_input_boundaries(tmp_path) if phrase in m]
    assert len(hits)==1 and 'cli/PROFILE.md 第 2 行' in hits[0]
    assert spec.read_text()=='Format\n'+text
    brief.write_text('Process this JSON document and list source files.')
    assert not any(phrase in m for m in public_input_boundaries(tmp_path))


@pytest.mark.parametrize('text,phrase', [
    ('Presentation-only changes remain allowed.', '明确允许展示变化'),
    ('If a later component\'s field is absent, use the prefix.', '复合键允许截断'),
    ('The batch has per-client error codes.', '批量输入的标识'),
])
def test_private_equivalent_input_probes(tmp_path,text,phrase):
    from workspace.review_hints import public_input_boundaries
    path=tmp_path/'instruction.md'
    path.write_text(text)
    assert any(phrase in n for n in public_input_boundaries(tmp_path))
    assert path.read_text()==text
    path.write_text('The application prints errors.')
    assert not any(phrase in n for n in public_input_boundaries(tmp_path))


def test_go_calls_can_be_passed_as_values(tmp_path):
    p=tmp_path/'tests/checks.py'
    p.parent.mkdir()
    p.write_text("source='go/ast ast.CallExpr ast.SelectorExpr'\n")
    assert any('把构造器作为参数' in n for n in hints(tmp_path))
    p.write_text("source='go/ast ast.SelectorExpr'\n")
    assert not any('把构造器作为参数' in n for n in hints(tmp_path))


@pytest.mark.parametrize('param,extra,hit', [
    ("tests_dir / case", "output", True),
    ("source=PRIVATE, target=dst", "", True),
    ("root / item","test_dir",False),
    ("root / item","private",False),
])
def test_review_staged_inputs_through_a_local_copy_helper(param,extra,hit):
    from workspace.review_hints import staged_test_inputs
    line=param+(', '+extra if extra else '')
    code=("def stage(source,target):\n    shutil.copytree(source, target)\n"
          "    os.chown(target, 2000, 2000)\nstage("+line+")\n")
    assert staged_test_inputs(code)==([2] if hit else [])
    assert staged_test_inputs(code.replace('os.chown','log'))==[]


def test_separate_go_checker_notes_are_internal(tmp_path):
    p=tmp_path/'tests/observe/main.go'
    p.parent.mkdir(parents=True)
    s='import "go/ast"\nfunc f(v *ast.CallExpr) *ast.SelectorExpr {return nil}\n'
    p.write_text(s)
    assert any('先取得方法值' in n and 'observe/main.go' in n for n in hints(tmp_path))
    assert p.read_text()==s
    p.write_text(s.replace('ast.CallExpr','ast.Node'))
    assert not any('先取得方法值' in n for n in hints(tmp_path))


def test_cargo_temp_output_advice_scoped_to_clean_source(tmp_path):
    from workspace.review_hints import cargo_consumer_hints
    manifest=tmp_path/'task.toml'
    manifest.write_text('[loom]\nlanguage="rust"\n')
    root=tmp_path/'environment/workspace'
    root.mkdir(parents=True)
    def warned():
        return any('自检的临时编译目录' in n for n in cargo_consumer_hints(tmp_path,'ok=True'))
    assert not warned()
    (root/'Cargo.toml').write_text('[package]\n')
    assert warned()
    (root/'target').mkdir()
    assert not warned()
    (root/'target').rmdir()
    manifest.write_text('[loom]\nlanguage="rust"\ncategory="10-env-build"\n')
    assert not warned()
