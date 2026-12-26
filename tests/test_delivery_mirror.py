# -*- coding: utf-8 -*-
"""交付包的桶镜像（issue #175）。

2026-12-14：跑着 59 条线的那台机器被回收重建（主机密钥变了），39 道 `harbor=OK`
的题包连同轨迹一起消失。那之前仓里没有任何把交付推到节点之外的路径。

**这一组真跑那段 shell**（拿假 rclone 喂它），不是比对字符串 —— 字符串对了而行为
错了的检查，和没有检查一样。
"""

import os
import re
import stat
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DV = os.path.join(REPO, "core", "tools", "deliver.sh")


def _block():
    s = open(DV, encoding="utf-8").read()
    i = s.index("# ---- 让交付包活过这台机器")
    # 结束锚点取**最后**那个硬阻断分支 —— LOOM_REQUIRE_MIRROR 那两段也要进来，
    # 否则测开关的用例跑的是一段不含开关的代码（那就成了同义反复）。
    k = s.index('没有落点，这次判失败"')
    j = s.index("\nfi\n", k) + 4
    return s[i:j]


def _run(tmp_path, mirror=None, rclone=None, require=False):
    """在临时目录里跑那一段，返回 (rc, 输出, 是否留下 MIRROR-FAILED)。"""
    d = tmp_path / "pkg"
    d.mkdir()
    (d / "x.txt").write_text("hi", encoding="utf-8")

    bin_ = tmp_path / "bin"
    bin_.mkdir()
    if rclone is not None:
        f = bin_ / "rclone"
        f.write_text(rclone, encoding="utf-8")
        f.chmod(f.stat().st_mode | stat.S_IEXEC)

    script = tmp_path / "s.sh"
    script.write_text('set -u\nD="%s"\n%s' % (d, _block()), encoding="utf-8")

    # **PATH 必须是干净的**：上一版写成 `<bin>:/usr/bin:/bin`，而真 rclone 就在
    # /usr/bin/rclone —— 于是「没有 rclone」那条用例根本造不出来（仪器问题，
    # 不是产品问题）。这里只把那一段真正用到的工具链进去，不含 rclone。
    import shutil
    # `bash` 也要链 —— subprocess 在子进程里按**传入的** PATH 解析程序名。
    for t in ("bash", "mktemp", "basename", "tail", "rm", "env", "cat", "sh"):
        src = shutil.which(t)
        if src and not (bin_ / t).exists():
            os.symlink(src, bin_ / t)
    env = {"PATH": str(bin_), "HOME": str(tmp_path)}
    if mirror is not None:
        env["LOOM_DELIVERY_MIRROR"] = mirror
    if require:
        env["LOOM_REQUIRE_MIRROR"] = "1"
    r = subprocess.run(("bash", str(script)), capture_output=True, text=True, env=env)
    return r.returncode, r.stdout + r.stderr, (d / "MIRROR-FAILED").exists()


def test_without_the_mirror_it_warns_and_does_not_fail(tmp_path):
    """没设 ⇒ 出声，但**交付照常完成**（这一段不改判决）。"""
    rc, out, failed = _run(tmp_path)
    assert rc == 0, out
    assert "只存在于本机" in out, out
    assert not failed, "没设镜像不该留 MIRROR-FAILED —— 那是上传失败的标记"


def test_a_successful_upload_leaves_no_marker(tmp_path):
    rc, out, failed = _run(tmp_path, mirror="petrel:b/p", rclone="#!/bin/sh\nexit 0\n")
    assert rc == 0, out
    assert "已镜像到 petrel:b/p/pkg" in out, out
    assert not failed


def test_a_failed_upload_leaves_a_marker_but_still_succeeds(tmp_path):
    """上传失败 ⇒ 留标记 + 出声，**交付仍然完成**。

    要不要让 harbor 在没镜像时拒绝标 OK，是口径问题（issue #175 建议 1），
    不在这一段里决定。
    """
    rc, out, failed = _run(tmp_path, mirror="petrel:b/p",
                           rclone="#!/bin/sh\necho boom >&2\nexit 7\n")
    assert rc == 0, out
    assert "失败" in out, out
    assert failed, "上传失败却没留 MIRROR-FAILED —— 下游看不出这个包没有备份"


def test_the_exit_code_is_not_taken_through_a_pipe(tmp_path):
    """`cmd | tail` 的码是 tail 的，0 是假的 —— 这是我自己记过的坑。

    行为上验：rclone 退 7 而仍被判成功的话，这条就红。
    """
    _rc, _out, failed = _run(tmp_path, mirror="petrel:b/p",
                             rclone="#!/bin/sh\necho noisy\nexit 7\n")
    assert failed, "rclone 退 7 却被当成成功 —— 退出码多半是经管道取的"


def test_no_rclone_is_reported_not_silently_skipped(tmp_path):
    """设了镜像但机器上没有 rclone ⇒ 要留标记，不能静默跳过。"""
    rc, out, failed = _run(tmp_path, mirror="petrel:b/p")
    assert rc == 0, out
    assert "没有 rclone" in out, out
    assert failed, "没有 rclone 却不留标记 —— 看起来和备份成功一样"


def test_the_proxy_is_stripped_for_petrel():
    """petrel 桶带代理返回 403（resources.yaml 的实测记录）。"""
    b = _block()
    assert "-u https_proxy" in b and "-u HTTPS_PROXY" in b, \
        "没把代理变量摘掉 —— petrel 带代理会 403"


def test_the_default_path_has_no_unconditional_exit():
    """默认路径上不许有无条件 exit —— 退非零只能发生在开关打开时。

    原先这条断言「整段里不许有 exit」。加了 `LOOM_REQUIRE_MIRROR`（#175 建议 1 的
    可选形态）之后，那个断言会把一个**更好**的产品判红 —— 那是钉写法不是钉行为。
    改成：每个 `exit` 都必须被 `LOOM_REQUIRE_MIRROR` 的条件罩着。
    """
    b = _block()
    # 别要求 `exit` 和条件同一行 —— shell 里 `if … then` 后面换行写 exit 才是常态，
    # 上一版那条断言是**我自己写错的**，它会把正常写法判红。
    # 真正要钉的是：每个 exit 之前最近的那段里必须提到那个开关。
    chunks = b.split("exit 2")
    assert len(chunks) >= 2, "没有任何硬阻断分支"
    for pre in chunks[:-1]:
        tail = pre[-400:]
        assert "LOOM_REQUIRE_MIRROR" in tail, \
            "有一个 exit 不在 LOOM_REQUIRE_MIRROR 的条件里 —— 默认路径会被它改掉"


def test_require_mirror_is_off_by_default(tmp_path):
    """默认不开：和加这个开关之前的行为完全一样。"""
    rc, out, failed = _run(tmp_path, rclone="#!/bin/sh\nexit 7\n")
    assert rc == 0, out


def test_require_mirror_fails_the_delivery_when_the_upload_failed(tmp_path):
    """开关打开 + 上传失败 ⇒ 退非零，而且**包不删**。"""
    rc, out, failed = _run(tmp_path, mirror="petrel:b/p",
                           rclone="#!/bin/sh\nexit 7\n", require=True)
    assert rc == 2, (rc, out)
    assert failed, "标记没留下"
    assert (tmp_path / "pkg" / "x.txt").exists(), \
        "包被删了 —— 已经冻结的产物不该因为备份失败而销毁"


def test_require_mirror_with_no_destination_fails(tmp_path):
    """开关打开却没给落点 ⇒ 退非零（不能静默当成功）。"""
    rc, out, _f = _run(tmp_path, require=True)
    assert rc == 2, (rc, out)
    assert "没有落点" in out, out


def test_require_mirror_passes_when_the_upload_worked(tmp_path):
    rc, out, failed = _run(tmp_path, mirror="petrel:b/p",
                           rclone="#!/bin/sh\nexit 0\n", require=True)
    assert rc == 0, (rc, out)
    assert not failed
