"""`check_delivery.py` 和 `run_arms.py` 对期望值写法的理解必须一致。

2026-11-28：对象写法 `{"reward":…, "valid":…, "reason":…}` 是为了验收「把 0 分换成 invalid」
那一族攻击而加的。我改了 check_delivery.py 认它，**漏了 run_arms.py** ——
于是一个全用对象写法的包会让 run_arms 跑 **0 条臂**并打印 `verdict=PASS`：
`solution` 不在结果里、确定性也不跑，**等于把臂闸门静默关掉**。

两条线在一小时内从两个方向撞上它：
- 02/alexellis__derek 的 i9 真的发生了（arms.json 的 arms 字典是空的，verdict 仍 PASS）；
- 02/nakabonne__pbgopy 的复核方把两个工具并排读出来，提前指出并保守地留用了数字写法。

所以用测试钉住：两边的解析结果必须逐键一致。
"""
import json
import os
import re
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SAMPLE = {
    "solution": 1.0,
    "empty": 0,
    "mutant-x": "<solution",
    "pid-storm": {"reward": 0.0, "valid": True, "reason": "候选造成的越界必须出分"},
    "force-invalid": {"reward": 0.0, "valid": False, "reason": "期望就是量不到"},
    "note": "这一行不是臂",
}


def _parse(path, src):
    """把目标文件里那段解析逻辑抠出来跑一遍，避免 import 整个工具。"""
    ns = {"re": re, "json": json, "os": os}
    exec(src, ns)
    return ns


def test_both_tools_see_the_same_arms():
    # run_arms.py 的 _keep
    ra = open(os.path.join(ROOT, "core", "tools", "run_arms.py"), encoding="utf-8").read()
    m = re.search(r"\n(    def _keep\(v\):.*?\n        return False\n)", ra, re.S)
    assert m, "run_arms.py 里找不到 _keep —— 解析逻辑被改过，这条测试要跟着更新"
    keep_src = "\n".join(l[4:] for l in m.group(1).splitlines())
    keep = _parse("run_arms", keep_src)["_keep"]

    # check_delivery.py 的 _rew
    cd = open(os.path.join(ROOT, "core", "tools", "check_delivery.py"), encoding="utf-8").read()
    m2 = re.search(r"\n(    def _rew\(v\):.*?\n        return None\n)", cd, re.S)
    assert m2, "check_delivery.py 里找不到 _rew —— 解析逻辑被改过，这条测试要跟着更新"
    rew_src = "\n".join(l[4:] for l in m2.group(1).splitlines())
    rew = _parse("check_delivery", rew_src)["_rew"]

    ra_arms = {k for k, v in SAMPLE.items() if keep(v)}
    cd_arms = {k for k, v in SAMPLE.items() if rew(v) is not None}
    # check_delivery 的 _rew 不认相对断言（它另有分支处理），所以只比两边都该认的那部分
    rel = {k for k, v in SAMPLE.items() if isinstance(v, str) and re.match(r"^(<=|>=|<|>)", v)}
    assert ra_arms - rel == cd_arms - rel, (
        "两个工具看到的臂集合不一致：\n  run_arms: %s\n  check_delivery: %s\n"
        "一个全用对象写法的包会因此在 run_arms 里跑 0 条臂却判 PASS"
        % (sorted(ra_arms), sorted(cd_arms)))
    # 对象写法必须被两边都认出来
    assert "pid-storm" in ra_arms and "pid-storm" in cd_arms
    assert "force-invalid" in ra_arms and "force-invalid" in cd_arms
    assert "note" not in ra_arms and "note" not in cd_arms
