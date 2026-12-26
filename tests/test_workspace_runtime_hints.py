import sys
from pathlib import Path

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace.review_hints import cargo_consumer_hints, hints, process_and_write_probes


@pytest.mark.parametrize('code',[
    """args=['sh','-c','ulimit -u 4096 2>/dev/null || exit 126; exec "$@"']""",
    "cmd='ulimit -H -u 4096'",
    "cmd='true; ulimit -Su $LIMIT'",
    "cmd='prlimit --nproc=512 -- go test'",
    'resource.setrlimit(resource.RLIMIT_NPROC, (400, 400))',
    'setrlimit(RLIMIT_NPROC, bounds)',
    'resource.prlimit(pid, resource.RLIMIT_NPROC, new_limit)',
])
def test_per_uid_process_limit(code):
    messages=process_and_write_probes(code)
    assert len(messages)==1 and '共享宿主 UID' in messages[0]


@pytest.mark.parametrize('code',[
    '# RLIMIT_NPROC and ulimit -u 8192 are deliberately absent',
    "cmd='# ulimit -u 4096'",
    "cmd='ulimit -u'",
    "cmd='ulimit -n 512'",
    'resource.getrlimit(resource.RLIMIT_NPROC)',
    'resource.prlimit(pid, resource.RLIMIT_NPROC)',
    'setrlimit(resource.RLIMIT_NOFILE, limits)',
    'os.chmod(d, 0o1777)',
    'setup(d, 0o666)',
])
def test_no_process_or_write_advice(code):
    assert process_and_write_probes(code)==[]


def test_sticky_directory_and_writable_file_as_independent_controls(tmp_path):
    checks=tmp_path/'tests'/'checks.py'
    checks.parent.mkdir()
    checks.write_text('os.chmod(d,0o1777)\nfixture(d/"b",b"old",0o666,0)\n')
    assert any('就地写回' in entry for entry in hints(tmp_path))
    checks.write_text('directory.mkdir(mode=stat.S_ISVTX | 0o777)\nos.chmod(file,0o666)\n')
    assert any('失败回滚' in entry for entry in hints(tmp_path))
    checks.write_text("args=['sh','-c','ulimit -u 512']\n")
    assert any('最小线程' in entry for entry in hints(tmp_path))


def test_direct_edge_in_cargo_metadata(tmp_path):
    (tmp_path/'task.toml').write_text('[loom]\nlanguage="rust"\n')
    code=("packages=meta.get('packages',[])\n"
          "used=any(p.get('name')=='a' and any(d.get('name')=='b' for d in "
          "p.get('dependencies',[])) for p in packages)\n")
    assert any('中间包' in hint for hint in cargo_consumer_hints(tmp_path,code))
    assert not any('中间包' in hint for hint in cargo_consumer_hints(tmp_path,
                   "deps=p['dependencies']; name=p['name']"))


def test_filename_and_execution_are_different_requirements(tmp_path):
    from workspace.review_hints import execution_and_path_probes
    code='''WITNESS_C = 'return strcmp(base, "run_case") == 0;'
r = _execute(run, build, 'run_case')
'''
    def check(spec, text=code):
        return execution_and_path_probes(tmp_path,spec,text)
    assert '可执行文件名' in check('Run all examples via make check.')[0]
    assert check('The executable must be called run_case.')==[]
    assert check('',code.replace("'run_case'","'different'"))==[]
    assert check('',code.replace('WITNESS_C','label'))==[]


def test_relocation_advice_needs_both_contract_and_environment(tmp_path):
    from workspace.review_hints import execution_and_path_probes
    spec='Run from a different\nabsolute path.'
    code='def check_relocation():\n    invoke("/usr/bin/python3")'
    assert '分隔符' in execution_and_path_probes(tmp_path,spec,code)[0]
    assert execution_and_path_probes(tmp_path,'Use the same absolute path.',code)==[]
    for old in ('check_relocation','python3'):
        assert execution_and_path_probes(tmp_path,spec,code.replace(old,'check'))==[]


def test_install_prefix_line_loss(tmp_path):
    from workspace.review_hints import execution_and_path_probes
    f=tmp_path/'solution/solve.sh'
    f.parent.mkdir()
    raw='$(file >.install-path,$(value PREFIX))\nIFS= read -r p < .install-path; run "$p"'
    f.write_text(raw)
    spec='PREFIX may point to any writable directory path.'
    def probe(prompt=spec):
        return execution_and_path_probes(tmp_path,prompt,"cmd=['make', 'PREFIX='+p]")
    assert '只读一行' in probe()[0]
    assert probe(spec+' Use single-line values.')==[]
    f.write_text(raw.replace('< .install-path','< .other'))
    assert probe()==[]
    f.write_text('export PREFIX\nIFS= read -r name < .install-path')
    assert probe()==[]


def test_repeatable_copy_with_permissions_checks_contract_only(tmp_path):
    from workspace.review_hints import execution_and_path_probes
    f=tmp_path/'solution/solve.sh'
    f.parent.mkdir()
    f.write_text('FileUtils.cp(source, dest, preserve: true)')
    notes=tmp_path/'environment/workspace/release/APP-CONTRACT.md'
    notes.parent.mkdir(parents=True)
    spec='Run the staging command twice. Consult release/APP-CONTRACT.md.'
    probe=lambda text:execution_and_path_probes(tmp_path,text,'')
    assert probe(spec)==[]
    notes.write_text('Keep source permission bits.')
    assert '只读普通文件' in probe(spec)[0]
    assert probe(spec.replace('twice','once'))==[]
    assert probe(spec.replace('release/APP-CONTRACT.md','other.md'))==[]
    notes.rename(tmp_path/'outside')
    notes.symlink_to(tmp_path/'outside')
    assert probe(spec)==[]
    assert '硬链接' in probe(spec+' Preserve permissions.')[0]
    f.unlink()
    f.symlink_to(tmp_path/'outside')
    assert probe(spec+' Preserve permissions.')==[]


def test_go_public_types_have_external_consumers(tmp_path):
    from workspace.review_hints import go_named_type_hints
    path=tmp_path/'tests/client/client.go'
    path.parent.mkdir(parents=True)
    spec='Every exported identifier in SPEC.md must be present.'
    docs=tmp_path/'environment/workspace/SPEC.md'
    docs.parent.mkdir(parents=True)
    docs.write_text('type Hook func(string) bool\ntype Option interface{ Key() string }\n')
    path.write_text('package main\nvar x = kit.Build()\nvar y kit.Option\n')
    def probes(text=spec):
        return go_named_type_hints(tmp_path,text,"path = 'client.go'")
    note,=probes()
    assert 'Hook' in note and 'Option' not in note
    assert not probes('See SPEC.md.')
    assert not probes('Every exported identifier is listed elsewhere.')
    path.write_text('package main\nvar h kit.Hook\nvar o kit.Option\n')
    assert not probes()
    path.unlink()
    path.symlink_to(docs)
    assert not probes()


def test_literal_resolution_is_not_macro_expansion(tmp_path):
    (tmp_path/'task.toml').write_text('[loom]\nlanguage="rust"\n')
    body="pat = 'include_str'\nvalue = _string_literal(text)\nargs = ['--doc']\n"
    def targeted(text):
        return [v for v in cargo_consumer_hints(tmp_path,text) if 'concat!' in v]
    assert len(targeted(body))==1
    assert not targeted(body.replace('_string_literal','resolve'))
    assert not targeted(body.replace('include_str','unrelated'))
    assert not targeted(body.replace('--doc','--help'))
    (tmp_path/'task.toml').write_text('[loom]\nlanguage="go"\n')
    assert not targeted(body)


def test_required_paths_keep_public_layout_distinct_from_implementation():
    from workspace.review_hints import required_layout_hints
    check="REQUIRED = ['pkg/model.go','model_test.go','vendor/v.go','x.pb.go','fixed.go']\nmissing=[f for f in REQUIRED if not (ws/f).is_file()]\n"
    msg,=required_layout_hints('Keep fixed.go',check)
    assert 'pkg/model.go' in msg and 'model_test.go' not in msg and 'fixed.go' not in msg
    assert not required_layout_hints('Keep fixed.go and model.go',check)
    assert not required_layout_hints('',check.replace('in REQUIRED','in others'))
    assert not required_layout_hints('',check+'not valid python')


def test_empty_first_option_can_mask_a_duplicate(tmp_path):
    from workspace.review_hints import option_presence_hints
    path=tmp_path/'solution/cmd/app/main.go'
    path.parent.mkdir(parents=True)
    spec='Duplicate options are invalid. Use --source PATH.'
    text='case args[i] == "--source" && i+1 < len(args) && source == "":'
    path.write_text(text)
    assert option_presence_hints(tmp_path,spec)
    assert not option_presence_hints(tmp_path,'Use --source PATH.')
    path.write_text(text.replace('source == ""','!seen'))
    assert not option_presence_hints(tmp_path,spec)
    source=tmp_path/'different.go';source.write_text(text)
    path.unlink();path.symlink_to(source)
    assert not option_presence_hints(tmp_path,spec)


def test_suite_omissions_and_static_ruby_require():
    from workspace.review_hints import suite_behavior_hints
    code="faults=[('m01_result', False)]\ndef bad_require(path):return path.endswith('.rb')"
    spec='Test suite. Use Ruby standard library only.\n'+''.join(
        '## Section %s\n### Behavior\n'%n for n in range(3))
    assert len(suite_behavior_hints(spec,code))==2
    assert not suite_behavior_hints('Use a Ruby test suite.',code)
    assert not suite_behavior_hints(spec,'return True')
    note,=suite_behavior_hints(spec,code.replace(".rb",".sh"))
    assert '间接覆盖' in note
    note,=suite_behavior_hints(spec,code.replace('False','True'))
    assert '标准库' in note


def test_go_public_types_when_driver_uses_an_inferred_return_value(tmp_path):
    from workspace.review_hints import go_named_type_hints
    path=tmp_path/'tests/driver/main.go'
    path.parent.mkdir(parents=True)
    spec='See SPEC.md. A module outside the workspace imports the library.'
    docs=tmp_path/'environment/workspace/SPEC.md'
    docs.parent.mkdir(parents=True)
    docs.write_text('## Public Go API\ntype Report struct { Data []byte }\n')
    path.write_text('package main\nvar x = input.Parse()\n')
    check="cmd = ['driver', 'main.go']"
    def probes():return go_named_type_hints(tmp_path,spec,check)
    message,=probes()
    assert 'Report' in message and 'tests/driver/main.go' in message
    assert not go_named_type_hints(tmp_path,'See SPEC.md.',check)
    path.write_text('package main\nvar x input.Report = input.Parse()\n')
    assert not probes()
    path.unlink();path.symlink_to(docs)
    assert not probes()


def test_preserved_json_requires_byte_level_encoding_controls():
    from workspace.review_hints import raw_json_hints
    docs='func Plan(s []byte) error\nCopy raw JSON. Require well-formed JSON with UTF-8.'
    message,=raw_json_hints(docs)
    assert '替换字符' in message
    assert not raw_json_hints(docs.replace('[]byte','string'))
    assert not raw_json_hints(docs.replace('raw JSON','a value'))
    assert not raw_json_hints(docs.replace('well-formed JSON','syntax'))


def test_cargo_consumer_checks_panic_strategy_only_for_direct_linkage(tmp_path):
    from workspace.review_hints import cargo_consumer_hints
    (tmp_path/'task.toml').write_text('[loom]\nlanguage="rust"\n')
    code="args=['cargo', 'rustc', '--extern', 'dep=libdep.rlib']"
    def probe(text):
        return [v for v in cargo_consumer_hints(tmp_path,text) if 'panic' in v]
    assert len(probe(code))==1
    assert not probe(code.replace('--extern','--version'))
    assert not probe(code+'\nflags=["-C", "panic=abort"]')
    (tmp_path/'task.toml').write_text('[loom]\nlanguage="go"\n')
    assert not probe(code)
