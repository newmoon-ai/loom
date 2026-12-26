# -*- coding: utf-8 -*-
"""只对标有 `@pytest.mark.docker` 的测试检查真实 daemon。

断言命令拼装、使用测试自己的 docker 替身或只读归档的用例可以离线运行。
"""
from __future__ import annotations

import functools
import os
import shutil
import subprocess

import pytest

SKIP_REASON = (
    "需要可用的 docker daemon：本机没有 docker 可执行文件，或 `docker info` 不通"
    "（没装、没起、或当前用户没有权限）"
)


@functools.lru_cache(maxsize=1)
def docker_available() -> bool:
    """本机现在能不能真的用 docker。

    只看可执行文件存在是不够的 —— 装了 docker 但 daemon 没起、或者当前用户不在
    docker 组，`which` 一样能找到它。所以要真的问一次 daemon。
    """
    if os.environ.get("LOOM_TESTS_ASSUME_DOCKER") == "0":
        return False  # 给"没有 docker 的环境"做实测用，不改 PATH 也能复现
    if shutil.which("docker") is None:
        return False
    try:
        done = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "docker: 需要可用的 docker daemon；没有时自动 skip（守卫在 tests/conftest.py）",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        if item.get_closest_marker("docker") is not None and not docker_available():
            item.add_marker(pytest.mark.skip(reason=SKIP_REASON))
