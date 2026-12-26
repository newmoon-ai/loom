# -*- coding: utf-8 -*-
"""探针的 COMPOSEFILE / GPUMARK 两个字段（`single-container-no-gpu` 的 needs 点名要的）。

## 为什么这几条测试是这个样子

`{}` 和「探测器坏了」外观完全相同。2026-12-14 第一次做阳性对照时两个字段都报空，
看上去像「探测器是坏的」—— 实际是**对照本身无效**：对照镜像用 busybox 当底，
而探针是 `--entrypoint bash` 起的，`probe_rc=127`，容器里那段脚本一行都没跑。
换成一张确定有 bash 的超集镜像当底之后，两个字段都报出来了
（`compose={'docker-compose.yml': 62}`、`gpumark={'requirements.txt': 'nvidia'}`）。

所以这里钉两件事：**字段要被解析进记录**，以及**探测代码不许悄悄退化成永远报空**。
"""

import os
import re

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PROBE = os.path.join(REPO, "tools", "probe_material.sh")


def _src():
    return open(PROBE, encoding="utf-8").read()


def test_the_container_side_emits_both_fields():
    s = _src()
    assert 'echo "COMPOSEFILE' in s, "容器内没有产 COMPOSEFILE 的那行"
    assert 'echo "GPUMARK' in s, "容器内没有产 GPUMARK 的那行"


def test_the_parser_reads_both_fields():
    """产了但不解析，等于没产 —— 记录里看不到。"""
    s = _src()
    assert 'p[0] == "COMPOSEFILE"' in s, "解析侧不认 COMPOSEFILE"
    assert 'p[0] == "GPUMARK"' in s, "解析侧不认 GPUMARK"


def test_both_fields_reach_the_record():
    s = _src()
    assert '"compose": compose,' in s, "compose 没进记录"
    assert '"gpumark": gpumark,' in s, "gpumark 没进记录"


def test_the_defaults_are_empty_dicts_not_zero():
    """缺省必须是空字典，不是 0 —— 「没量到」和「量到是 0」不是一回事。

    这是这个探针里既有的约定（见 `cache, checkers, drivers` 那几行的注释）。
    """
    s = _src()
    assert re.search(r"^compose = \{\}$", s, re.M), "compose 的缺省不是 {}"
    assert re.search(r"^gpumark = \{\}$", s, re.M), "gpumark 的缺省不是 {}"


def test_gpu_markers_stay_unambiguous():
    """GPU 只认 nvidia / cuda / rocm。

    **torch 不算** —— 装了 torch 不等于要 GPU，把它算进去就是拿相关性当规则。
    """
    s = _src()
    m = re.search(r'grep -ioE "([^"]+)" "\$f"', s)
    assert m, "找不到 GPU 标记那条 grep —— 这条测试的尺子失效了，先修尺子"
    toks = set(m.group(1).split("|"))
    assert toks == {"nvidia", "cuda", "rocm"}, "GPU 标记集合变了：%s" % sorted(toks)
    assert "torch" not in toks


def test_it_does_not_invent_a_service_count():
    """**不许数 compose 里有几个 service。**

    按缩进数 `^  name:` 在任何一份非常规缩进的 compose 上都会错，
    而一个错的服务数比没有更糟 —— 它看起来像测量。
    """
    s = _src()
    assert "SERVICECOUNT" not in s and "services_count" not in s, (
        "有人开始数 service 了 —— 按缩进数在非常规缩进的 compose 上会错，"
        "错的计数比没有更糟，因为它看起来像测量")


def test_the_requirement_itself_is_still_unmeasured():
    """补的是**事实**，不是判据。

    `single-container-no-gpu` 仍然声明成 unmeasured ——
    `test_unmeasured_items_are_declared_not_faked` 钉着这一条，
    要不要给它挂检查是用户裁定，不是补丁能顺手做的。
    """
    rm = open(os.path.join(REPO, "tools", "route_material.py"), encoding="utf-8").read()
    i = rm.find('"id": "single-container-no-gpu"')
    assert i > 0, "找不到这条要求"
    assert '"check": "unmeasured"' in rm[i:i + 200], "这条要求被偷偷挂上检查了"
