"""Protect exact-output contracts without constraining semantic comparisons."""
from pathlib import Path
import runpy
from subprocess import CompletedProcess
import pytest


ROOT=Path(__file__).resolve().parents[1]/'tools/workspace'
observe=runpy.run_path(str(ROOT/'template/tests/checks.py'))['observed_bytes']
expected=b'<p>1 1 1 2 1</p>\n<total>27</total>\n'


def result(body=expected,code=0,diagnostic=b''):
    return CompletedProcess(['renderer'],code,body,diagnostic)


@pytest.mark.parametrize('bad',[expected.replace(b'1 2 1',b'1 1 1'),expected[:-1],
    expected.replace(b'\n',b'\r\n'),expected+b'\0',b'\xef\xbb\xbf'+expected,expected+b'\xe9',
    b'<total>27</total>\n',b'',b'PASS\n'])
def test_exact_bytes_reject_local_change_or_truncation(bad):
    assert not observe(result(bad),expected)


def test_checks_exit_and_only_contractual_diagnostics():
    assert observe(result(diagnostic=b'progress'),expected)
    assert not observe(result(code=3),expected)
    assert not observe(result(code=-1),expected)
    failure=result(b'',3,b'invalid byte 7\n')
    assert observe(failure,b'',status=3,stderr=b'invalid byte 7\n')
    assert not observe(failure,b'',status=3,stderr=b'invalid byte 8\n')
    assert observe(result(b'\x00\xe9\xff\r\n'),b'\x00\xe9\xff\r\n')


@pytest.mark.parametrize('status',[-1,256,None,True,0.0])
def test_bad_expected_status_aborts(status):
    with pytest.raises(ValueError):
        observe(result(),expected,status=status)


def test_text_readers_never_silently_replace_invalid_input():
    for got,want in [(expected.decode(),expected),(expected,expected.decode()),('','')]:
        with pytest.raises(TypeError):
            observe(result(got),want)
    with pytest.raises(TypeError):
        observe(result(diagnostic=''),expected,stderr=b'')
    with pytest.raises(TypeError):
        observe(result(),expected,stderr='')
