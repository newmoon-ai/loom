# -*- coding: utf-8 -*-
"""探针的 timeout 必须可调，判词给的办法必须真能做到（issue #177）。

上一轮给 `UNPROBED` 的 rc=124 判词说「加大 probe_material.sh 里的 timeout 再探一次」，
而那时 timeout 是**写死的** —— 一条读的人做不到的建议（只能改源码）。

**判词里给出的办法必须是工具真的提供的。** 这一组就是来钉这件事的。
"""

import importlib.util
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PM = os.path.join(REPO, "tools", "probe_material.sh")
RM = os.path.join(REPO, "tools", "route_material.py")


@pytest.fixture(scope="module")
def rm():
    spec = importlib.util.spec_from_file_location("_route_material_to", RM)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def test_the_timeout_is_tunable():
    s = open(PM, encoding="utf-8").read()
    assert "LOOM_PROBE_TIMEOUT" in s, "timeout 还是写死的"
    assert 'timeout "${LOOM_PROBE_TIMEOUT:-180}"' in s, \
        "没有用默认值的写法 —— 不设的时候要和以前完全一样"


def test_the_default_did_not_change():
    """默认必须还是 180 —— 这个补丁只补「能不能调」，不动「等多久才放弃」。"""
    s = open(PM, encoding="utf-8").read()
    assert "LOOM_PROBE_TIMEOUT:-180" in s, "默认值被改了"


def test_the_advice_names_the_knob_that_exists(rm):
    """rc=124 的判词给的办法必须是工具真提供的那个旋钮。"""
    cat, adapter = sorted(rm.load_adapters().items())[0]
    _st, rows = rm.route_one(cat, adapter, {"probe_empty": True, "probe_rc": 124})
    why = " ".join(str(r[-1]) for r in rows)
    assert "LOOM_PROBE_TIMEOUT" in why, "判词没点名那个旋钮：%s" % why
    s = open(PM, encoding="utf-8").read()
    assert "LOOM_PROBE_TIMEOUT" in s, "判词点名的旋钮在探针里不存在 —— 又是做不到的建议"


def test_the_advice_does_not_tell_people_to_edit_the_source(rm):
    """不许再让读的人去改源码。"""
    cat, adapter = sorted(rm.load_adapters().items())[0]
    _st, rows = rm.route_one(cat, adapter, {"probe_empty": True, "probe_rc": 124})
    why = " ".join(str(r[-1]) for r in rows)
    assert "里的 timeout" not in why, "判词还在让人改源码：%s" % why


def test_the_tunable_timeout_actually_takes_effect(tmp_path):
    """**行为验**：抽出那几行，喂一个假 docker，看 timeout 的值是不是真的被用上。"""
    s = open(PM, encoding="utf-8").read()
    i = s.index("  _perr=$(mktemp)")
    j = s.index('rm -f "$_perr"', i) + len('rm -f "$_perr"')
    blk = s[i:j]
    fake = tmp_path / "bin"
    fake.mkdir()
    # 假 timeout：把自己收到的第一个参数打出来，然后直接成功
    (fake / "timeout").write_text(
        '#!/bin/sh\necho "TIMEOUT_ARG=$1" >&2\nshift\nexit 0\n', encoding="utf-8")
    (fake / "timeout").chmod(0o755)
    (fake / "docker").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake / "docker").chmod(0o755)
    script = tmp_path / "s.sh"
    script.write_text('set -u\nimg=x\nSCRIPT=y\n%s\necho "ERR=$_ptail"\n' % blk,
                      encoding="utf-8")
    env = dict(os.environ)
    env["PATH"] = "%s:%s" % (fake, env.get("PATH", ""))
    env["LOOM_PROBE_TIMEOUT"] = "777"
    r = subprocess.run(("bash", str(script)), capture_output=True, text=True, env=env)
    assert "TIMEOUT_ARG=777" in (r.stdout + r.stderr), \
        "设了 LOOM_PROBE_TIMEOUT=777 却没传给 timeout：%s" % (r.stdout + r.stderr)
