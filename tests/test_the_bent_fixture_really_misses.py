# -*- coding: utf-8 -*-
"""「刚好不达标」的夹具必须真的不达标。

`--probe-thresholds`（#87）靠的是：把一条门槛的**被测数**弯到刚好不达标，然后要求
至少一条必过闸门变红。这一层错了，上面整条探测就是在拿一个**仍然达标**的夹具去
「证明」门槛咬不住 —— 那会把好的门槛全报成 NO-BITE。

弯这件事有个真实的坑：`numbers_from_quality` 末尾有 `setdefault` 和
`nums["test_functions"] = max(nums["test_functions"], 3 * nums["branches"])`，
会把扰动顶回去。所以扰动必须加在最后，并且**核对值真的变了**；顶不动要给出理由
（报 UNPROBEABLE），而不是默默交出一个仍然达标的夹具。

2026-12-12 全批实测里 06 / 07 的 `min_test_functions` 正是被这个下界顶住的，
被正确识别成「没法单独弯」。
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load():
    p = os.path.join(ROOT, "tools", "selftest_adapter.py")
    spec = importlib.util.spec_from_file_location("selftest_adapter", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


SA = _load()


def test_without_bend_the_fixture_just_meets():
    """不弯的时候每条门槛都刚好达标 —— 这是基线必须绿的前提。"""
    Q = {"min_active_tests": 10, "min_branches": 2, "max_single_function_share": 0.2}
    nums = SA.numbers_from_quality(Q)
    assert nums["active_tests"] == 10
    assert nums["branches"] == 2
    assert nums["single_function_share"] == 0.2


def test_a_min_threshold_bends_below_it():
    Q = {"min_active_tests": 10, "min_branches": 2}
    nums, why = SA.numbers_from_quality(Q, "min_active_tests")
    assert why == "", "弯 min_active_tests 不该失败：%s" % why
    assert nums["active_tests"] < 10, (
        "弯完还是 %s，没有低于门槛 10 —— 夹具仍然达标，探测会把好门槛报成 NO-BITE"
        % nums["active_tests"])


def test_a_max_threshold_bends_above_it():
    Q = {"max_single_function_share": 0.2, "min_branches": 1}
    nums, why = SA.numbers_from_quality(Q, "max_single_function_share")
    assert why == "", "弯 max_single_function_share 不该失败：%s" % why
    assert nums["single_function_share"] > 0.2, (
        "弯完还是 %s，没有超过上限 0.2 —— 夹具仍然达标" % nums["single_function_share"])


def test_a_threshold_that_cannot_be_bent_says_why():
    """撞上共用硬规矩时要给出理由，不许默默交一个仍然达标的夹具。

    `test_functions` 有一条共用下界「每分支 ≥ 3 个测试函数」。弯到下界以下是做不到的，
    那时必须报出来 —— 这正是 06 / 07 的 min_test_functions 在全批实测里的情形。
    """
    Q = {"min_test_functions": 9, "min_branches": 3, "min_active_tests": 1}
    nums, why = SA.numbers_from_quality(Q, "min_test_functions")
    assert why, "弯不动却没给理由 —— 上层会以为夹具是不达标的"
    assert "3" in why, "理由里没提那条共用下界：%s" % why
    assert nums["test_functions"] >= 3 * nums["branches"], \
        "共用硬规矩被弯破了（每分支 ≥ 3 个测试函数）"


def test_bending_something_not_in_the_fixture_says_why():
    """门槛没进夹具就没法弯，要报理由而不是假装弯了。"""
    Q = {"min_active_tests": 5}
    nums, why = SA.numbers_from_quality(Q, "min_nonexistent_thing")
    assert why, "弯一个夹具里没有的键却说成功了"
