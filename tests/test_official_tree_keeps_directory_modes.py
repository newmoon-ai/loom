# -*- coding: utf-8 -*-
"""转换树保住源树的目录权限位（issue #144）。

实测（线 02-3 author-r5 `line=5696`）：

> **to_official.py 丢目录权限位**：题包 tests/ 是 0700，转换树变 0775（文件位仍 0600）。
> 实测把转换树送进镜像、在判据入口跑之前，nobody **能列出 /tests 与 /tests/hidden 的
> 文件名**（内容读不到）…… **常设 17 的闸门只读题包树、看不到转换树 —— 对入口不先
> chmod 的包就是真泄题。**

本包恰好不受影响是巧合（`test.sh:24-25` 排在任何候选代码之前），不是设计。
文件名本身常常就把测什么泄出去了。
"""

import importlib.util
import os
import stat
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
TO = os.path.join(REPO, "core", "tools", "to_official.py")


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("_to_official_under_test", TO)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def _mode(p):
    return stat.S_IMODE(os.stat(str(p)).st_mode)


def test_it_restores_the_measured_shape(mod, tmp_path):
    """照抄实测形状：源 `tests/` 是 0700，目标被建成 0775 ⇒ 要搬回 0700。"""
    src = tmp_path / "pkg"
    (src / "tests" / "hidden").mkdir(parents=True)
    (src / "tests" / "hidden" / "t.py").write_text("x", encoding="utf-8")
    os.chmod(str(src / "tests" / "hidden"), 0o700)
    os.chmod(str(src / "tests"), 0o700)

    dst = tmp_path / "official"
    (dst / "tests" / "hidden").mkdir(parents=True)
    os.chmod(str(dst / "tests" / "hidden"), 0o775)
    os.chmod(str(dst / "tests"), 0o775)

    n, sample = mod._mirror_dir_modes(str(src), str(dst))
    assert n == 2, (n, sample)
    assert _mode(dst / "tests") == 0o700, oct(_mode(dst / "tests"))
    assert _mode(dst / "tests" / "hidden") == 0o700


def test_the_listing_leak_is_actually_closed(mod, tmp_path):
    """判「其他人能不能列目录」—— 这才是泄题面，不是「权限位数字对不对」。"""
    src = tmp_path / "pkg"
    (src / "tests").mkdir(parents=True)
    os.chmod(str(src / "tests"), 0o700)
    dst = tmp_path / "official"
    (dst / "tests").mkdir(parents=True)
    os.chmod(str(dst / "tests"), 0o775)
    assert _mode(dst / "tests") & stat.S_IROTH, "夹具没造出「别人可列」的状态"
    mod._mirror_dir_modes(str(src), str(dst))
    assert not (_mode(dst / "tests") & stat.S_IROTH), "别人仍然可以列这个目录"
    assert not (_mode(dst / "tests") & stat.S_IXOTH), "别人仍然可以进这个目录"


def test_it_leaves_directories_the_conversion_invented(mod, tmp_path):
    """转换自己造的目录（源树里没有）不动 —— 它们没有「源的权限位」可搬。"""
    src = tmp_path / "pkg"
    src.mkdir()
    dst = tmp_path / "official"
    (dst / "environment").mkdir(parents=True)
    os.chmod(str(dst / "environment"), 0o755)
    n, _ = mod._mirror_dir_modes(str(src), str(dst))
    assert n == 0
    assert _mode(dst / "environment") == 0o755


def test_it_does_not_touch_file_modes(mod, tmp_path):
    """只搬目录位。文件位靠 copy2 已经保住了，动它反而可能改坏。"""
    src = tmp_path / "pkg"
    (src / "d").mkdir(parents=True)
    (src / "d" / "f").write_text("x", encoding="utf-8")
    os.chmod(str(src / "d"), 0o700)
    os.chmod(str(src / "d" / "f"), 0o600)
    dst = tmp_path / "official"
    (dst / "d").mkdir(parents=True)
    (dst / "d" / "f").write_text("x", encoding="utf-8")
    os.chmod(str(dst / "d"), 0o775)
    os.chmod(str(dst / "d" / "f"), 0o644)
    mod._mirror_dir_modes(str(src), str(dst))
    assert _mode(dst / "d") == 0o700
    assert _mode(dst / "d" / "f") == 0o644, "文件位被动了"


def test_an_already_correct_tree_reports_zero(mod, tmp_path):
    """已经一致时报 0 —— 调用方会据此打印「没有要搬的」，那句话必须是真的。"""
    src = tmp_path / "pkg"
    (src / "a").mkdir(parents=True)
    os.chmod(str(src / "a"), 0o750)
    dst = tmp_path / "official"
    (dst / "a").mkdir(parents=True)
    os.chmod(str(dst / "a"), 0o750)
    n, sample = mod._mirror_dir_modes(str(src), str(dst))
    assert n == 0 and sample == []


def test_the_conversion_calls_it_before_judging_leaks():
    """调用点要在判泄漏**之前** —— 否则这一轮的判词是在没搬位的树上下的。"""
    src = open(TO, encoding="utf-8").read()
    i_call = src.index("_mirror_dir_modes(pkg, run)")
    i_leak = src.index('if rec["leaking"]:')
    assert i_call < i_leak, "搬权限位排在判泄漏之后了"
