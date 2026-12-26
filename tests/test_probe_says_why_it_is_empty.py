# -*- coding: utf-8 -*-
"""探针空输出要说出原因：超时被杀 ≠ 容器跑了但没输出（issue #176）。

实测起因：第一次探两个超集镜像，产出的是空壳记录（`probe_empty=True`、
`workspace=''`、`ext={}`），而摘要行打印 `native=0 工具链=- jvm_only=F` ——
**读起来像「没有原生源文件」**。同样的命令第二次跑就正确了（`go 1688` / `go 444`）。

原因被 `2>/dev/null` 吞了，退出码也没留。于是 `probe_empty` 这一个布尔要同时表示：

    124       timeout 把容器杀了      —— **我们的预算不够**，料源没问题
    其它非 0   容器起不来 / bash 不在   —— 这张镜像有问题
    0         跑完了但什么都没打印    —— 这才是料源属性

**第一种是仪器问题，第三种是料源属性。** 混成一个布尔就分不开了。
"""

import importlib.util
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
RM = os.path.join(REPO, "tools", "route_material.py")
PM = os.path.join(REPO, "tools", "probe_material.sh")


@pytest.fixture(scope="module")
def rm():
    spec = importlib.util.spec_from_file_location("_route_material_rc", RM)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def _unprobed_why(rm, mat):
    """走到 UNPROBED 那一支，把判词取出来。

    入口是 `route_one(cat, adapter, mat)` —— 我先前**猜**成了 `(mat, cat)` 并试了四个
    名字，结果四条用例全 skip（而 skip 看起来和通过一样无害）。现在按实际签名调，
    adapter 用 `load_adapters()` 拿真的那一份。
    """
    cat, adapter = sorted(rm.load_adapters().items())[0]
    st, rows = rm.route_one(cat, adapter, mat)
    assert st == "UNPROBED", (st, rows)
    return " ".join(str(r[-1]) for r in rows)


def test_a_timeout_is_named_as_our_problem(rm):
    """rc=124 ⇒ 判词必须说这是**我们的预算不够**，不是料源的毛病。"""
    why = _unprobed_why(rm, {"probe_empty": True, "probe_rc": 124})
    assert "124" in why, why
    assert "预算" in why, "没说清这是我们的仪器问题"


def test_a_container_failure_names_the_code_and_stderr(rm):
    why = _unprobed_why(rm, {"probe_empty": True, "probe_rc": 7,
                             "probe_err": "bash: not found"})
    assert "rc=7" in why, why
    assert "bash: not found" in why, "stderr 没带出来"


def test_a_clean_empty_run_is_named_as_an_image_property(rm):
    """rc=0 且无输出 ⇒ 这一条才是镜像属性。"""
    why = _unprobed_why(rm, {"probe_empty": True, "probe_rc": 0})
    assert "镜像属性" in why, why
    assert "不是仪器问题" in why, why


def test_an_old_record_without_rc_is_not_guessed(rm):
    """旧记录没有 probe_rc ⇒ 要说「连退出码都没记」，不许猜成某一种。"""
    why = _unprobed_why(rm, {"probe_empty": True})
    assert "没记" in why or "旧版" in why, why
    assert "124" not in why, "把缺失的退出码猜成了超时"


def test_the_probe_captures_the_exit_code_without_a_pipe():
    """`raw=$( … )` 之后必须紧接着取 `$?`，中间不插任何命令。

    `cmd | tail` 的码是 tail 的 —— 这是这个仓反复付过代价的那条。
    """
    s = open(PM, encoding="utf-8").read()
    i = s.index('--entrypoint bash "$img" -c "$SCRIPT" 2>"$_perr")')
    seg = s[i:i + 200]
    nxt = [ln.strip() for ln in seg.splitlines()[1:] if ln.strip()][0]
    assert nxt == "_prc=$?", "取退出码之前插了别的命令：%r" % nxt


def test_the_probe_no_longer_swallows_stderr():
    s = open(PM, encoding="utf-8").read()
    i = s.index("docker run --rm --network none")
    # 窗口只取到 docker run 那一条命令的收尾括号为止。上一版取 300 字符，
    # 把**我自己写的** `tail -c 300 "$_perr" 2>/dev/null`（合法：文件没了就别吵）
    # 也框了进来，于是产品对而测试红。
    seg = s[i:s.index('2>"$_perr")', i) + len('2>"$_perr")')]
    assert "2>/dev/null" not in seg, "docker run 自己的 stderr 又被吞了：%r" % seg
    assert '2>"$_perr"' in seg, "stderr 没有落到文件里"


def test_the_rc_capture_really_works(tmp_path):
    """**行为验**：把那几行抽出来，喂一个必定失败的 docker，看 rc 是不是真被捕到。"""
    s = open(PM, encoding="utf-8").read()
    i = s.index("  _perr=$(mktemp)")
    j = s.index('rm -f "$_perr"', i) + len('rm -f "$_perr"')
    blk = s[i:j]
    # 把真 docker 换成一个退 124 的假货
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "docker").write_text("#!/bin/sh\necho oops >&2\nexit 124\n", encoding="utf-8")
    (fake / "docker").chmod(0o755)
    script = tmp_path / "s.sh"
    script.write_text(
        'set -u\nimg=x\nSCRIPT=y\n%s\necho "RC=$_prc"\necho "ERR=$_ptail"\n' % blk,
        encoding="utf-8")
    env = dict(os.environ)
    env["PATH"] = "%s:%s" % (fake, env.get("PATH", ""))
    r = subprocess.run(("bash", str(script)), capture_output=True, text=True, env=env)
    assert "RC=124" in r.stdout, r.stdout + r.stderr
    assert "oops" in r.stdout, "stderr 没被收进 _ptail：%s" % r.stdout
