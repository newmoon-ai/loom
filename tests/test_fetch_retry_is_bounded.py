# -*- coding: utf-8 -*-
"""fetch 的有界重试（issue #177）。

实测：同一棵树上 `git push` 成功落 main，**两分钟后** fetch 连续 5 次失败
（每次卡在 19–20 秒的连接超时）。不是按连接随机抖，是**以分钟为单位的窗口**。
连续三轮出现「七道全绿、凭据铸不出来」。

**重试不许削弱判据** —— 这一组大半是在守这件事。
"""

import os
import re
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BV = os.path.join(REPO, "tools", "bump_version.sh")


def _src():
    return open(BV, encoding="utf-8").read()


def test_the_retry_is_bounded():
    """必须有上限 —— 无限重试会把闸门跑挂死，而挂死和失败外观不同、后果更坏。"""
    s = _src()
    assert "LOOM_FETCH_TRIES" in s, "没有重试次数上限"
    m = re.search(r'_ft=\$\{LOOM_FETCH_TRIES:-(\d+)\}', s)
    assert m, "取不到默认次数"
    assert 1 <= int(m.group(1)) <= 6, "默认重试次数 %s 不合理" % m.group(1)


def test_it_still_dies_when_all_tries_fail():
    """试完还是失败就要 die —— 否则后面会拿着陈旧的 origin/main 去铸号。"""
    s = _src()
    i = s.index("_ft=${LOOM_FETCH_TRIES")
    seg = s[i:i + 900]
    assert "die" in seg, "重试循环里没有 die，失败会被吞掉"


def test_the_head_equals_origin_check_survives():
    """HEAD == origin/main 那道校验还在 —— 重试只是多试几次，不是放宽。"""
    s = _src()
    assert "origin/main" in s, "HEAD == origin/main 的校验没了"
    assert re.search(r"HEAD 和 origin/main 不一致", s), "那句判词没了"


def test_no_fetch_still_cannot_mint():
    """`--no-fetch` 下仍然不许铸新号 —— 这条是实打实付过代价的。"""
    s = _src()
    assert 'NO_FETCH' in s
    assert re.search(r'--no-fetch.{0,40}(不许铸|不.{0,6}铸)', s, re.S), \
        "`--no-fetch` 不许铸号那条规矩的说明没了"


def test_the_wait_is_configurable_but_sane():
    s = _src()
    m = re.search(r'_fw=\$\{LOOM_FETCH_WAIT:-(\d+)\}', s)
    assert m, "取不到默认间隔"
    assert 5 <= int(m.group(1)) <= 60, "默认间隔 %s 秒不合理" % m.group(1)


def test_the_script_still_parses():
    """改的是 shell，`bash -n` 必须过 —— 循环写错会在铸币那一刻才炸。"""
    r = subprocess.run(("bash", "-n", BV), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_the_retry_says_which_attempt():
    """每次重试要报第几次 —— 否则日志里看不出是在等还是挂了。

    这是踩过的形状：`claude -p` 结束前不写输出，空日志被我当成挂了，杀了一批
    正常的 agent。
    """
    s = _src()
    i = s.index("_ft=${LOOM_FETCH_TRIES")
    seg = s[i:i + 900]
    assert "$_fi/$_ft" in seg, "重试没有报第几次 / 共几次"
