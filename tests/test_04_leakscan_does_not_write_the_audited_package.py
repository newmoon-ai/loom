# -*- coding: utf-8 -*-
"""04 的 leakscan 副本默认不往被审包里写（issue #161）。

核心版 `core/tools/leakscan.sh` 2026-11-27 就改成默认不写了（`WRITE_EV=0`），理由写在
它自己的注释里：闸门在封印之后跑，每跑一次就把封印弄坏，还会盖掉作者自己放在
同名文件里的逐类证据。

而 `adapters/04-program-rebuild/env/leakscan.sh` 是**没跟上的分叉** ——
`grep -c WRITE_EV` 核心版 6、这份曾经 0。十类里只有 04 有自己的副本。

实测后果（`04/review/COORD-NOTE.md:1394` A10，mtime 链）：作者 11:32 写的正确
`evidence/image.json`（带 `tag_collision` / `tag_now_points_to`）在 **11:40:36** 被引擎覆盖成
外来 id，`snap/i2/pkg/` 冻结的就是被污染那版 —— 交付件和它自己 README 的自述不一致。

**没有删这个副本**：两份不是同一个工具（核心 373 行 / 副本 175 行 / 差异 540 行），
副本做的是 cleanroom 镜像专有的检查。删了会丢掉那些。

这一组不起 docker（那要真镜像）。它把**参数解析**和**写出守卫**两段从脚本里切出来跑。
"""

import os
import re
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
COPY = os.path.join(REPO, "adapters", "04-program-rebuild", "env", "leakscan.sh")
CORE = os.path.join(REPO, "core", "tools", "leakscan.sh")


def _argparse(argv, tmp_path):
    """把副本里那段参数解析切出来跑，返回 (WRITE_EV, EVDIR)。"""
    src = open(COPY, encoding="utf-8").read()
    m = re.search(r'(WRITE_EV=0; EVDIR=""\n(?:.*\n)*?\[ -n "\$EVDIR" \] \|\| EVDIR="\$PKG/evidence"\n)',
                  src)
    assert m, "副本里找不到那段参数解析 —— 形状变了"
    script = tmp_path / "a.sh"
    script.write_text('PKG=/tmp/pkg\nset -- /tmp/pkg %s\n' % " ".join(argv)
                      + m.group(1)
                      + 'printf "%s|%s\\n" "$WRITE_EV" "$EVDIR"\n', encoding="utf-8")
    out = subprocess.run(["bash", str(script)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    w, d = out.stdout.strip().split("|")
    return w, d


def test_default_is_not_to_write(tmp_path):
    """只给 pkg 时不写 —— 这是闸门的调用形状（`ADAPTER.toml:115`）。"""
    w, d = _argparse([], tmp_path)
    assert w == "0", "默认还在写被审包"
    assert d == "/tmp/pkg/evidence"


def test_write_evidence_turns_it_on(tmp_path):
    w, _d = _argparse(["--write-evidence"], tmp_path)
    assert w == "1"


def test_evidence_dir_implies_writing_and_sets_the_path(tmp_path):
    w, d = _argparse(["--evidence-dir", "/tmp/elsewhere"], tmp_path)
    assert w == "1"
    assert d == "/tmp/elsewhere"


def _guard(env, tmp_path):
    """把写出守卫那段 Python 切出来跑，返回 (stdout, 是否写了文件)。"""
    src = open(COPY, encoding="utf-8").read()
    m = re.search(r'(# 只有显式要求时才写进题包(?:.*\n)*?    print\("\[leakscan\] 没有往题包里写证据[^\n]*\n)',
                  src)
    assert m, "副本里找不到写出守卫 —— 形状变了"
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    prog = tmp_path / "g.py"
    prog.write_text("import json, os\npkg = %r\nimage = {'id': 'x'}\nleak = {'files': []}\n"
                    % str(pkg) + m.group(1), encoding="utf-8")
    out = subprocess.run(["python3", str(prog)], capture_output=True, text=True,
                         env=dict(os.environ, **env))
    assert out.returncode == 0, out.stderr
    wrote = (pkg / "evidence" / "image.json").exists()
    return out.stdout, wrote


def test_the_guard_does_not_write_by_default(tmp_path):
    out, wrote = _guard({"LOOM_LEAKSCAN_WRITE_EV": "0"}, tmp_path)
    assert not wrote, "默认还在往题包里写"
    assert "没有往题包里写证据" in out, "不写的时候要说出来 —— 否则「没写」和「写了但是空的」一样"


def test_the_guard_writes_when_asked(tmp_path):
    out, wrote = _guard({"LOOM_LEAKSCAN_WRITE_EV": "1"}, tmp_path)
    assert wrote, "显式要求了却没写"
    assert "证据已写入" in out


def test_the_interface_matches_the_core_version():
    """旗标名要和核心版一致 —— 不另发明一套。"""
    copy_src = open(COPY, encoding="utf-8").read()
    core_src = open(CORE, encoding="utf-8").read()
    for flag in ("--write-evidence", "--evidence-dir"):
        assert flag in core_src, "核心版没有 %s？那这条测试的前提错了" % flag
        assert flag in copy_src, "副本缺 %s" % flag


def test_the_copy_is_not_silently_replaced_by_core():
    """这个副本**不是**核心版的拷贝 —— 它有 cleanroom 专有的检查，不许被当成重复删掉。

    这条守的是未来：有人看到两个同名文件会想合并。合并会丢掉下面这些。
    """
    copy_src = open(COPY, encoding="utf-8").read()
    for own in ("task_cleanroom", "loom-src/"):
        assert own in copy_src, "副本里本该有的 cleanroom 专有内容不见了：%s" % own
