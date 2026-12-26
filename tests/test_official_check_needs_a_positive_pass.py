"""官方审查检查必须正面给出 PASS —— 检查脚本自己抛异常（没有 FAIL 字样）不算通过。"""
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(ROOT, "core", "tools", "official_rollout.sh"), encoding="utf-8").read()


def _step2(text, tmp_path):
    i = SRC.index('grep -q "NOT DELIVERABLE" "$OFFCHK"')
    j = SRC.index('step "=== 3/4', i)
    f = tmp_path / "chk.txt"
    f.write_text(text)
    sh = 'OFFCHK=%s; fail(){ echo "FAILED $*"; exit 0; }; step(){ :; }\n%s\necho PASSED\n' % (f, SRC[i:j])
    return subprocess.run(["bash", "-c", sh], capture_output=True, text=True, errors="replace").stdout


def test_a_crashed_check_does_not_pass(tmp_path):
    out = _step2("Traceback (most recent call last):\nOSError: [Errno 28] No space left on device: 'x' -> '/tmp/loom-check-x'\n", tmp_path)
    assert "PASSED" not in out and "FAILED" in out, out


def test_an_empty_output_does_not_pass(tmp_path):
    assert "PASSED" not in _step2("", tmp_path)


def test_a_real_pass_passes(tmp_path):
    assert "PASSED" in _step2("0 internal name(s)\n\nPASS -- delivery accepts this task.\n", tmp_path)


def test_a_real_fail_still_fails(tmp_path):
    assert "PASSED" not in _step2("FAIL instruction: x\nNOT DELIVERABLE\n", tmp_path)


def test_the_phrase_is_the_one_the_checker_prints():
    tb = open(os.path.join(ROOT, "tools", "official", "tb_official.py"), encoding="utf-8").read()
    assert re.search(r"PASS -- delivery accepts this task", tb)
