from pathlib import Path
import os
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace.implementation_overlap import implementation_overlap,precheck_staging,exposure_hints
from workspace.review_hints import hints


def lines(n,offset=0):
    return ''.join(f'    result_{i} = transform(records[{i}])\n' for i in range(offset,offset+n))


def pkg(p,source,check,start=''):
    for path,text in [('solution/app.py',source),('tests/private/variant.py',check),
                      ('environment/workspace/start.py',start),('tests/checks.py','')]:
        f=p/path
        f.parent.mkdir(parents=True,exist_ok=True)
        f.write_text(text)
    return p


def test_private_overlap_is_advisory_only(tmp_path):
    p=pkg(tmp_path,lines(50),lines(39).replace('    ','  '),lines(12))
    assert implementation_overlap(p)==[('app.py','private/variant.py',27)]
    messages=[m for m in hints(p) if '较大段相同代码' in m]
    assert len(messages)==1 and '27 行' in messages[0] and '仅供复核' in messages[0]
    assert 'transform' not in messages[0] and 'variant' not in messages[0]
    assert (p/'tests/private/variant.py').read_text()==lines(39).replace('    ','  ')


@pytest.mark.parametrize('size,starter,want',[(19,0,False),(20,0,True),(25,6,False),(37,37,False)])
def test_subtract_starter(tmp_path,size,starter,want):
    p=pkg(tmp_path,lines(40),lines(size),lines(starter))
    assert bool(implementation_overlap(p)) is want


@pytest.mark.parametrize('content',[
    lines(1)*75,lines(25,800),'# comment goes here for documentation\n'*60,
    ''.join('// '+r for r in lines(25).splitlines(keepends=True)),
    lines(35)+'\0',lines(39)+'x'*2097152,lines(16)+lines(50,90)])
def test_exclude_noise(tmp_path,content):
    assert not implementation_overlap(pkg(tmp_path,lines(40),content))


def test_patch_additions_only(tmp_path):
    p=pkg(tmp_path,'',lines(28))
    patch=p/'solution/fix.diff'
    patch.write_text('--- a.py\n+++ b.py\n'+''.join('-'+s for s in lines(28).splitlines(keepends=True)))
    assert not implementation_overlap(p)
    patch.write_text(patch.read_text()+''.join('+'+s for s in lines(28).splitlines(keepends=True)))
    assert implementation_overlap(p)==[('fix.diff','private/variant.py',28)]


def test_skip_links_and_non_regular(tmp_path):
    p=pkg(tmp_path/'pkg',lines(32),'')
    outside=tmp_path/'external'
    outside.mkdir()
    (outside/'a.py').write_text(lines(32))
    (p/'tests/checks.py').unlink()
    (p/'tests/checks.py').symlink_to(outside/'a.py')
    (p/'tests/next').symlink_to(outside,target_is_directory=True)
    os.mkfifo(p/'tests/pipe.rb')
    assert exposure_hints(p)==[]
    (p/'tests/private/variant.py').write_text(lines(32))
    assert implementation_overlap(p)[0][-1]==32


def test_dont_execute_verifier_or_report_implementation(tmp_path):
    p=pkg(tmp_path,lines(1),'')
    code="""raise Exception('never execute')
def _stage(doc):
    return tempfile.mkdtemp(prefix='part', dir=PUB)
def _load(doc):
    return _stage(doc)
def prevalidate():
    _load(resolve(spec))
    prevalidate()
"""
    (p/'tests/checks.py').write_text(code)
    assert precheck_staging(code)==[3]
    assert precheck_staging(code.replace('dir=PUB','dir=PRIVATE'))==[]
    assert precheck_staging(code.replace('def prevalidate','def evaluate'))==[]
    notes=[s for s in hints(p) if '预检调用了可能共享' in s]
    assert len(notes)==1 and '第 3 行' in notes[0] and 'resolve' not in notes[0]


@pytest.mark.parametrize('code',['','def prevalidate(): ???','def precheck():\n  pass\n',
                                 'def preflight():\n  return mkdtemp(dir=protected)\n',
                                 'def preflight():\n  return TemporaryDirectory()\n'])
def test_ignore_unrelated_probe(code):
    assert not precheck_staging(code)
