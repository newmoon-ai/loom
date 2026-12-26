from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace import case_paths as paths


@pytest.mark.parametrize('word,exact,outcome', [
    ('/temp/input.xml', False, False),
    ('service.minimal', True, False),
    ('--mode=service.minimal', True, False),
    ('service.minimal + extra', False, False),
    ('/tmp/t-fatal-04.json', False, True),
    ('/tmp/corrupt/report', False, True),
    ('/tmp/rejected/cfg', False, True),
    ('/tmp/fail-sites/input', False, True),
    ('./h-fail-configure', False, True),
    ('/tmp/output_rejects.png', False, True),
    ('./bad-a/config', False, True),
    ('./failover/config', False, False),
    ('./corruption/report', False, False),
    ('./badger/record', False, False),
    ('./nonfatal.tmp', False, False),
    ('./prejected.tmp', False, False),
    ('/temp/service.minimal.xml', True, False),
    ('/temp/service.minimal', True, False),
    ('/temp/service.minimal.txt.bak', False, False),
    ('/temp/invalid/example.csv', False, True),
    ('/temp/invalidated', False, False),
    ('/temp/fixture/should-pass.log', False, True),
    ('test group/output-invalid-3.txt', False, True),
    ('--report=/temp/service.minimal.xml', True, False),
    ('./report-service.minimal.json', True, False),
    ('/root/output-service.minimal/result.xml', True, False),
    ('/root/invalid/service.minimal', True, True),
    ('http://host/example/invalid', False, False),
    ('not-a-path', False, False),
    ('invalid', False, False),
    ('word/ö/should-fail', False, True),
    ('/x/other-(service.minimal)', False, False),
])
def test_command_components(word,exact,outcome):
    assert paths._path_categories(['app',word],{'service.minimal'}) == (exact,outcome)


@pytest.mark.parametrize('line', [
    b"run ['a', f'{name}'] exit 1", b"run [['notflat']] exit 1", b'run [] exit 1',
    b"other ['a'] exit 1", b"run [b'a'] exit 1", b"run ['a', 'b'] stdout",
    b"run [f()] exit 1", b"run ["+b"["*50000,
    b"run ['"+(b'a'*5000)+b"'] exit 1",
    b"run ['valid', 'foo'] allow", b"run ['unterminated",
])
def test_parse_only_flat_recorded_command(line):
    assert not paths._command(line)


def test_logged_argv_only(tmp_path,capsys):
    results = [{'name':'service.minimal'}, {'name':'malformed'}, {'name':'valid'}]
    d = tmp_path/'verifier'
    d.mkdir()
    f = d/'verifier.log'
    label='/private-identifier/service.minimal'
    f.write_text("run ['app', '/x/1'] exit 0 stdout "+repr(label)+" stderr '/x/invalid'\n"
                 "passed service.minimal exit 0 /x/invalid\n"
                 "run ['app', \"a'b\", '"+label+".json', '"+label+"'] exit 2 stderr 'x'\n"
                 "run ['app', '/tmp/invalid-folder/9'] exit 2\n"
                 "run ['app', '/tmp/valid'] exit 0\n"
                 "run ['app', 'unclosed' exit 2\n")
    result = paths.inspect_command_log(f,results)
    assert result==dict(calls=4,exact=1,outcome=1,lines={'exact':[3],'outcome':[4]},truncated=False)
    paths.advise(tmp_path,{'test_results':results})
    out=capsys.readouterr()
    assert not out.out
    assert '第 3, 4 行' in out.err and '1 次路径名' in out.err and '1 次路径带有' in out.err
    assert all(t not in out.err for t in (label,'invalid-folder','service.minimal','private-identifier'))


def test_bounded_and_no_follow(tmp_path,monkeypatch,capsys):
    d=tmp_path/'verifier'
    d.mkdir()
    f=d/'verifier.log'
    src=tmp_path/'source'
    src.write_bytes(b"run ['cmd','/path/invalid/c.txt'] exit 2\n"*20)
    paths.advise(tmp_path,{'test_results':[]})
    f.symlink_to(src)
    paths.advise(tmp_path,{'test_results':[]})
    f.unlink()
    f.hardlink_to(src)
    paths.advise(tmp_path,{'test_results':[]})
    assert capsys.readouterr().err==''
    src.unlink()
    monkeypatch.setattr(paths,'_MAX_LINES',7)
    info=paths.inspect_command_log(f,[])
    assert info['truncated'] and info['outcome']==7 and info['lines']['outcome']==[1,2,3,4,5]
    monkeypatch.setattr(paths,'_MAX_BYTES',5)
    info=paths.inspect_command_log(f,[])
    assert info['truncated'] and info['outcome']==0


@pytest.mark.parametrize('word,signal', [
    ('err-sample.csv', True),
    ('--path=err_x.txt', True),
    ('/work/ERR-1/input', True),
    ('err.log', False),
    ('app.err', False),
    ('cherr-y.csv', False),
    ('err_name', False),
    ('https://host/err-negative.csv', False),
    ('a literal err-sample.csv string', False),
    ('--quiet', False),
])
def test_relative_outcome_filename(word,signal):
    assert paths._path_categories([word],set())==(False,signal)
