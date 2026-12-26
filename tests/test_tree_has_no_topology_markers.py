# -*- coding: utf-8 -*-
"""在册文件里不许出现拓扑标记（内网地址、主机盘路径、主机名）。

**判据从哪来**：这里的六条正则抄的是下游判分那一侧声明的 `topology_markers`，
不是本仓 `tools/check_desensitized.py` 自己那张（两张不是同一个检查，见 #16）。
抄一份过来的目的是：树里漂进一个新的拓扑标记时，**本仓自己的测试就会红**，
而不是等交付闸门在下游把题包退回来。

**豁免**：只豁免 `tests/**` 和 `selftest/**`，和下游的 `marker_fixture_paths` 一致 ——
测试夹具和十类端到端会故意造带样例路径、样例地址的假包。身份针没有任何豁免路径，
它不在这个文件的职责里。

**为什么不能靠删检查器来过关**：`tools/check_desensitized.py` 自己的测试照旧跑，
它该检出的东西还得检出；这条测试只负责"树里有没有"，不负责"检查器还在不在"。
"""

from __future__ import annotations

import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent

#: 抄自下游适配器声明的 topology_markers。改这里要和那一侧一起改。
TOPOLOGY_MARKERS = (
    r"(?<![0-9.])10\.\d{1,3}\.\d{1,3}\.\d{1,3}(?![0-9])",
    r"(?<![0-9.])172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}(?![0-9])",
    r"(?<![0-9.])192\.168\.\d{1,3}\.\d{1,3}(?![0-9])",
    r"/nvm[e]/",
    r"/mnt/shared-storag[e]",
    r"\bcpu1\d{2}\b",
)

#: 和下游的 marker_fixture_paths 一致。
EXEMPT_PREFIXES = ("tests/", "selftest/")


def _tracked_files() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files"],
            capture_output=True, text=True, check=True,
        ).stdout.split()
        if out:
            return out
    except (OSError, subprocess.CalledProcessError):
        pass
    found = []
    for path in ROOT.rglob("*"):
        if path.is_file() and ".git" not in path.parts and "__pycache__" not in path.parts:
            found.append(str(path.relative_to(ROOT)))
    return found


def _scanned_files() -> list[str]:
    return [p for p in _tracked_files() if not p.startswith(EXEMPT_PREFIXES)]


def test_the_scan_actually_sees_the_tree():
    """先证明仪器不是空的 —— 否则零命中说明不了任何事。"""
    files = _scanned_files()
    assert len(files) > 100, f"只扫到 {len(files)} 个文件，文件清单取错了"


def test_markers_still_match_what_they_are_meant_to_match():
    """先证明这六条正则没被写坏 —— 否则「零命中」说明不了任何事。

    样例一律用拼接造出来，源码里不出现成形的地址和路径：本仓自己的
    `tools/check_desensitized.py` 扫 `tests/` 也不豁免，样例写成字面量会让脱敏闸门红
    （实测过两次：第一次是样例本身，第二次是解释这件事的这段注释里又写了一个成形的
    私网地址 —— 连说明里都不能写）。
    """
    samples = {
        r"(?<![0-9.])10\.\d{1,3}\.\d{1,3}\.\d{1,3}(?![0-9])": "ssh " + "10." + "20.30.40 ok",
        r"(?<![0-9.])172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}(?![0-9])":
            "at " + "172." + "17.0.1 ok",
        r"(?<![0-9.])192\.168\.\d{1,3}\.\d{1,3}(?![0-9])": "at " + "192." + "168.1.1 ok",
        r"/nvm[e]/": "under " + "/nv" + "me/work ok",
        r"/mnt/shared-storag[e]": "under /mnt/shared-" + "storage/x ok",
        r"\bcpu1\d{2}\b": "host cpu" + "154 ok",
    }
    for pattern, sample in samples.items():
        assert re.search(pattern, sample), f"这条标记已经匹配不到它该匹配的东西了：{pattern}"


def test_no_tracked_file_carries_a_topology_marker():
    compiled = [(p, re.compile(p)) for p in TOPOLOGY_MARKERS]
    hits: list[str] = []
    for rel in _scanned_files():
        path = ROOT / rel
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except (OSError, IsADirectoryError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for pattern, rx in compiled:
                if rx.search(line):
                    hits.append(f"{rel}:{lineno}  marker={pattern}")
    assert not hits, "在册文件里有拓扑标记：\n" + "\n".join(hits)
