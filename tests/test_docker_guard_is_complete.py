# -*- coding: utf-8 -*-
"""同一模块里，只有真正依赖 daemon 的测试按主机能力跳过。"""

from pathlib import Path
from unittest.mock import Mock

import pytest

import conftest

pytest_plugins = ["pytester"]


@pytest.fixture
def mixed_suite(pytester):
    pytester.makeconftest(Path(conftest.__file__).read_text(encoding="utf-8"))
    pytester.makepyfile(test_mixed="""
        import pytest

        def test_docker_command_text():
            assert "docker" in ["docker", "info"]

        @pytest.mark.docker
        def test_daemon():
            pass
    """)
    return pytester


def test_every_test_that_uses_docker_is_registered(mixed_suite):
    result = mixed_suite.runpytest("--strict-markers", "-m", "docker", "--collect-only", "-q")
    assert result.ret == pytest.ExitCode.OK
    result.stdout.fnmatch_lines(["test_mixed.py::test_daemon"])
    result.stdout.no_fnmatch_line("*::test_docker_command_text*")


def test_guard_skips_with_a_reason_that_names_docker(mixed_suite, monkeypatch):
    monkeypatch.setenv("LOOM_TESTS_ASSUME_DOCKER", "0")
    result = mixed_suite.runpytest("-rs")
    result.assert_outcomes(passed=1, skipped=1)
    result.stdout.fnmatch_lines(["*SKIPPED*docker daemon*"])


def test_guard_adds_nothing_when_docker_is_available(monkeypatch):
    monkeypatch.setattr(conftest, "docker_available", lambda: True)
    marked_item = Mock(spec=pytest.Item)
    marked_item.get_closest_marker.return_value = pytest.mark.docker
    conftest.pytest_collection_modifyitems(None, [marked_item])
    marked_item.add_marker.assert_not_called()


def test_the_env_knob_can_reproduce_a_host_without_docker(monkeypatch):
    monkeypatch.setenv("LOOM_TESTS_ASSUME_DOCKER", "0")
    conftest.docker_available.cache_clear()
    try:
        assert conftest.docker_available() is False
    finally:
        conftest.docker_available.cache_clear()
