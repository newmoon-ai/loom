"""交付门的汇总必须**按行**读，不能拿整串做前缀匹配。

2026-11-29 实测 05/jinzhu__copier：`run_gates.sh` 在「作者轮用的规则版本 ≠ 闸门开跑时的版本」时，
会把一句注意事项经 `tee` 打到 stdout。`deliver.sh` 把 run_gates 的**全部** stdout 收进 `$DSUM`，
再 `case "$DSUM" in check=PASS*)` —— 横幅一加在前面，这个前缀就永远不匹配。

后果：一个四步全 PASS、官方门 `verdict=PASS`、17 条臂全对的包被判 `DELIVER-BLOCKED` 并退回作者，
作者收到的 `in/i10.txt` 要求他「修交付门」，正文贴的却是四个 PASS。
同一条会接着吃掉 regexp2 / amfora / raft 三个包。

`impl_round.sh` 和 `cand_round.sh` 用的是行锚定的 `sed`，没踩到 —— 只有这里是整串，
所以这个测试直接把 deliver.sh 里那一行**抽出来真跑**，而不是扫正则。
"""
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = open(os.path.join(ROOT, "core", "tools", "deliver.sh"), encoding="utf-8").read()
BANNER = ("注意：本轮作者启动时用的是 loom-20261128-30，这次闸门开跑时是 loom-20261129-1 —— "
          "下面可能有本轮开始之后才加的规则。")


def _extract():
    """取 deliver.sh 里「从 $DSUM 算出判定」的那一行，以及紧跟的 case 头。"""
    m = re.search(r"^\s*(\w+)=\$\(printf [^\n]*DSUM[^\n]*\)\s*$", BODY, re.M)
    assert m, "deliver.sh 里找不到从 $DSUM 取闸门行的赋值 —— 它是不是又在拿整串做匹配？"
    var, line = m.group(1), m.group(0).strip()
    case = re.search(r"^\s*case \"\$%s\" in\s*$" % var, BODY, re.M)
    assert case, "case 判的不是 %s —— 取了闸门行却没用上" % var
    return var, line


def _verdict(dsum):
    """把 deliver.sh 的真实两行跑一遍，返回 pass / blocked。"""
    var, line = _extract()
    script = ('set -u\nDSUM=$1\n%s\ncase "$%s" in\n  check=PASS*) echo pass ;;\n  *) echo blocked ;;\nesac\n'
              % (line, var))
    r = subprocess.run(["bash", "-c", script, "x", dsum], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_a_version_banner_does_not_block_a_passing_package():
    dsum = BANNER + "\ncheck=PASS official=PASS {\"verdict\":\"PASS\",\"arms\":\"PASS\"}"
    assert _verdict(dsum) == "pass", "带版本横幅的全 PASS 包又被挡了 —— 这正是 copier 那次的原状"


def test_a_plain_pass_still_passes():
    assert _verdict("check=PASS official=PASS") == "pass"


def test_a_real_failure_is_still_blocked():
    assert _verdict(BANNER + "\ncheck=FAIL official=FAIL 转换没过") == "blocked"
    assert _verdict("check=FAIL official=FAIL") == "blocked"


def test_a_summary_with_no_gate_line_is_blocked():
    # 闸门一个字都没打（脚本崩了）：必须按没过算，不能因为「没看到 FAIL」就放行。
    assert _verdict(BANNER) == "blocked"
    assert _verdict("") == "blocked"


def test_pass_is_not_matched_as_a_substring_of_another_field():
    # 只认行首的 check=PASS。别让 `official=PASS` 或正文里的 "check=PASS" 字样蒙过去。
    assert _verdict("official=PASS\ncheck=FAIL") == "blocked"
    assert _verdict("作者自己贴了一句 check=PASS\ncheck=FAIL") == "blocked"
