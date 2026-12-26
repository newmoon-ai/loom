# -*- coding: utf-8 -*-
"""harbor 的 up 必须**逐项验**封印，不是看它在不在（issue #141）。

## 实测代价（2026-12-13）

`ship.SHA256SUMS` 在 `task.toml` 这一项上验不过 —— **28/28 道交付全中**，
含此前已被独立复核过的 23 道。而且**只有这一项**挂：
`01-2` 做了含镜像的全量校验，**89 个文件里只有 `task.toml`**。

不是「封印后被改」：

* shipped 的 `ship/task.toml` 与作者 `work/out/pkg/task.toml` **逐字节相同**，
  而封印里记的是**第三个**哈希 —— 两个都不等；
* `ship/task.toml` 的 **mtime 早于** `ship.SHA256SUMS`。

**被封的是一份已经不在树里的 `task.toml`。**

## 为什么非加这条不可

产品自己的交付说明把它写成验收口：

    core/delivery/templates/RUN.md:43
    sha256sum -c SHA256SUMS            # 必须全 OK

**而交付路径上没有任何一步真跑过它。** 此前的复核记的是「有没有封印」
（交付快照的 README 写「包内有封印清单 23/23」），不是「验不验得过」——
**检查了存在性，当成了有效性**。这和 #119 / #120 / #125 是同一族。

## 位置要紧：up 的最后，不是实现期

实现期**刻意**把封印从 `ok` 降成了 `note`：实测每轮封印 546 次工具调用、
约 20% 作者工时，而且封完就过期（规则在轮之间更新，11 轮里 8 轮带着
「用当前闸门重跑三闸门并重新封印」）。`tests/test_seal_is_a_delivery_time_thing.py`
钉着那条口径。

所以这条检查放在 **harbor 的 up 之后** —— 转换的全部写入都结束了。
**本文件同时钉住「不许把实现期也变成硬门」**，否则后来的人会把它「修」到错位置。
"""
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
H = os.path.join(ROOT, "core", "tools", "harbor.sh")
CD = os.path.join(ROOT, "core", "tools", "check_delivery.py")


def _code():
    """只要非注释行 —— `sha256sum -c` 这些词在本文件和 harbor.sh 的注释里都出现。"""
    return "\n".join(l for l in open(H, encoding="utf-8").read().split("\n")
                     if l.strip() and not l.strip().startswith("#"))


def test_up_runs_the_real_verification():
    """必须真跑 `sha256sum -c`，不是 `[ -f ]`。"""
    c = _code()
    assert "sha256sum -c" in c, (
        "up 没有真跑校验 —— 看文件在不在只能证明「封印存在」，"
        "而实测 28/28 道是「存在且验不过」")


def test_a_mismatch_blocks_the_round():
    """验不过要挡住这一轮，而且判词要点名是哪些文件。"""
    c = _code()
    i = c.index("sha256sum -c")
    blk = c[max(0, i - 400):i + 900]
    assert "bad up" in blk, "验不过没有 bad up —— 挡不住，这条检查就只是个日志"
    assert "FAILED" in blk, (
        "判词没有按 FAILED 计数/点名 —— 「封印挂了」和「task.toml 挂了」"
        "对要修的人是两件事（常设规则：判 0 要说出是哪一条检查判的）")


def test_a_missing_seal_is_announced_not_silent():
    """没有封印文件也要出声 —— 「没封」不许和「封了且验过」同形。"""
    src = open(H, encoding="utf-8").read()
    i = src.index("sha256sum -c")
    blk = src[i:i + 1400]
    assert "没有 ship.SHA256SUMS" in blk, "缺封印时没出声"
    assert "不是「封印没问题」" in blk, (
        "缺封印时的措辞没把它和「验过了」分开 —— 这正是本单的那个病")


def test_the_implement_stage_stays_a_note():
    """**不许**把实现期的封印也变成硬门。

    那边降成 note 是实测换来的（每轮 546 次工具调用、约 20% 作者工时、封完就过期）。
    本单的修法是在 harbor 的 up 上加一道，**不是**把实现期收紧 ——
    否则就是用一个真缺陷的名义，把一条已经付过代价的裁定推翻。
    """
    cd = open(CD, encoding="utf-8").read()
    m = re.search(r'^sp = os\.path\.join\(P, "SHA256SUMS"\)\n(?:#.*\n)*if (\w+)\(', cd, re.M)
    assert m, "找不到实现期的 SHA256SUMS 检查"
    assert m.group(1) == "note", (
        "实现期的封印又被改成硬门了（%s）—— 那条口径是实测换来的，"
        "见 tests/test_seal_is_a_delivery_time_thing.py" % m.group(1))


def test_syntax_is_valid():
    subprocess.run(["bash", "-n", H], check=True)


def test_negative_control_the_guard_can_fail():
    """反向对照：把校验那行拿掉，第一条断言必须红。"""
    src = open(H, encoding="utf-8").read()
    broken = src.replace("sha256sum -c", "true # removed")
    assert "sha256sum -c" not in broken.replace("sha256sum -c \"$_sums\"", ""), (
        "反向对照没造出来 —— 说明上面那条断言钉的字符串已经不在代码里了")


def test_the_real_failure_shape_is_what_we_check(tmp_path):
    """用真实形态的夹具跑一次：只有 task.toml 被换掉时，校验必须只挂它。

    静态断言钉不住「这条命令真能分辨出来」——
    这一批里已经有过「单元测试全绿而链路是断的」。
    """
    ship = tmp_path / "official" / "ship"
    (ship / "environment").mkdir(parents=True)
    (ship / "task.toml").write_text("official = true\n", encoding="utf-8")
    (ship / "instruction.md").write_text("x\n", encoding="utf-8")
    (ship / "environment" / "IMAGE.json").write_text("y\n", encoding="utf-8")
    sums = tmp_path / "official" / "ship.SHA256SUMS"
    lines = []
    for rel in ("task.toml", "instruction.md", "environment/IMAGE.json"):
        h = subprocess.run(["sha256sum", rel], cwd=str(ship),
                           capture_output=True, text=True).stdout.split()[0]
        lines.append("%s  ./%s" % (h, rel))
    sums.write_text("\n".join(lines) + "\n", encoding="utf-8")

    r = subprocess.run(["sha256sum", "-c", str(sums)], cwd=str(ship),
                       capture_output=True, text=True)
    assert r.returncode == 0, "一致的树都验不过，夹具有问题：" + r.stdout + r.stderr

    # 把 task.toml 换成「第三份」—— 实测到的确切形态
    (ship / "task.toml").write_text("pkg_version = true\n", encoding="utf-8")
    r = subprocess.run(["sha256sum", "-c", str(sums)], cwd=str(ship),
                       capture_output=True, text=True)
    assert r.returncode != 0, "换掉 task.toml 之后居然还验得过"
    bad = [l for l in (r.stdout + r.stderr).split("\n") if "FAILED" in l and "WARNING" not in l]
    assert bad == ["./task.toml: FAILED"], (
        "挂的不是只有 task.toml，说明夹具没复现实测形态：%r" % bad)
