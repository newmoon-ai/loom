from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace.prompt import build_review_focus
from workspace.review_hints import build_output_sites, hints
from workspace.lanes import LANES

SPEC='Observe executable, then build your own with ./compile.sh from a fresh copy.'
COMPILE="run(['./compile.sh'], cwd=tree)\n"


@pytest.mark.parametrize('probe',[
    'output.is_symlink()', 'os.path.islink(binary)', 'stat.S_ISLNK(s.st_mode)',
    'p.lstat()', 'islink(file)',
])
def test_local_binary_link(probe):
    notes=build_output_sites(SPEC,COMPILE+'if '+probe+':return_bad()')
    assert len(notes)==1 and '树内相对链接' in notes[0] and '第 2 行' in notes[0]
    assert '断链、循环和越界' in notes[0]


@pytest.mark.parametrize('probe',[
    'p.suffix in suffixes', 'p.suffixes != [".rs"]', 'binary.endswith((".go", ".c"))',
    'work.rglob("*.cpp")', 'glob("src/*.cc")',
])
def test_explicit_language(probe):
    notes=build_output_sites(SPEC,COMPILE+probe)
    assert len(notes)==1 and '显式指定编译语言' in notes[0]


@pytest.mark.parametrize('spec,code',[
    ('', COMPILE+'f.lstat()'), (SPEC, 'f.lstat()'),
    (SPEC, COMPILE+'# f.is_symlink()\nprint("lstat()")'),
    (SPEC, COMPILE+'flag.endswith(".txt")'),
    (SPEC, COMPILE+'p.is_file()'),
    (SPEC, COMPILE+'('),
])
def test_no_irrelevant_probe(spec,code):
    assert build_output_sites(spec,code)==[]


def test_private_review_integration(tmp_path):
    p=tmp_path/'tests';p.mkdir()
    (tmp_path/'instruction.md').write_text(SPEC)
    checks=p/'checks.py'
    checks.write_text(COMPILE+'if out.is_symlink() or f.suffix not in suffixes: bad()\n')
    before=checks.read_bytes()
    notes=hints(tmp_path)
    assert sum('树内相对链接' in s for s in notes)==1
    assert sum('显式指定编译语言' in s for s in notes)==1
    assert checks.read_bytes()==before
    assert (tmp_path/'instruction.md').read_text()==SPEC


@pytest.mark.parametrize('key',list(LANES))
def test_prompt_only_intended_steps(key):
    assert not build_review_focus('d1',key)
    message=build_review_focus('i3',key)
    if key.startswith('04-'):
        assert '自定义后缀' in message and '树内相对链接' in message
    elif key[:2] in ('01','02','05','06','07','10'):
        assert '只破坏必需源码' in message and '正确源码' in message
    else:
        assert not message


@pytest.mark.parametrize('command',[
    "['/bin/bash', './compile.sh']",
    "('sh','--','compile.sh')",
    "['env','bash','-eu',str(build / 'compile.sh')]",
    "['runuser','-u','worker','--','dash','/tmp/build/compile.sh']",
])
def test_review_only_forced_shell(command):
    notes=build_output_sites(SPEC,'# compile.sh\nrun('+command+')')
    assert len(notes)==1 and '仅供复核' in notes[0] and '第 2 行' in notes[0]
    assert '解释器' in notes[0] and '不可执行' in notes[0]


@pytest.mark.parametrize('command',[
    "['./compile.sh']",
    "['sh','-c','./compile.sh']",
    "['program','sh','compile.sh']",
    "['bash','setup.sh','./compile.sh']",
    "['bash','not-compile.sh']",
    "['/bin/sh',other,'compile.sh']",
    "['--shell', 'bash', 'compile.sh']",
])
def test_no_shell_assumption_for_direct_or_unrelated_calls(command):
    assert build_output_sites(SPEC,'run('+command+')')==[]


def test_private_advice_only_in_implementation():
    from workspace.prompt import contrast_focus
    for role in ('author','reviewer'):
        assert not contrast_focus('d2',role)
        message=contrast_focus('i2',role)
        assert '合法别名' in message and '线程上下文' in message
    assert '解释器' in build_review_focus('i2','04-program-rebuild')
    assert '解释器' not in build_review_focus('i2','06-refactor')


def test_private_checks_protect_follow_up_observations():
    from workspace.prompt import contrast_focus
    for role in ('author','reviewer'):
        assert contrast_focus('d1',role)==''
        text=contrast_focus('i1',role)
        for part in ('独立调用方','父目录','答卷用户','关闭标准输入','正式验题用原有时限'):
            assert part in text
        assert '构建变量' not in build_review_focus('d1','02-feature')
        assert '构建变量' in build_review_focus('i1','02-feature')
        assert '替代布局' in build_review_focus('i1','10-env-build')
