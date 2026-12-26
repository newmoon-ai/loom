#!/usr/bin/env python3
"""retrofit_reason.py <pkg_dir>: the reopen reason for a package that fails the concentration floors (D21/D22).

Prints markdown with this package's own measured numbers, so the author is not arguing with an abstract rule:
the gate it will have to pass is the same arithmetic printed here.
"""
import json
import os
import re
import sys

pkg = sys.argv[1]
iid = os.listdir(os.path.join(pkg, "tasks"))[0]
br = json.load(open(os.path.join(pkg, "tasks", iid, "tests.json")))["branches"]

fns, per_branch, active = {}, {}, 0
for b, v in br.items():
    if v.get("ignored"):
        continue
    ign = {t["name"] for t in (v.get("ignored_tests") or []) if isinstance(t, dict)}
    names = [n for n in v.get("tests", []) if n not in ign]
    active += len(names)
    seen = set()
    for n in names:
        f = re.sub(r"\[.*$", "", n)
        fns[f] = fns.get(f, 0) + 1
        seen.add(f)
    per_branch[b] = (len(names), len(seen))

top_fn, top_n = max(fns.items(), key=lambda kv: kv[1]) if fns else ("(none)", 0)
print("""## 为什么重开这一轮

这个包已经判过 READY,四臂和泄漏扫描都成立,**不是要你重做**。新增的硬闸门(SUPERDOC §4.1/§4.2,见本轮开头的协调方消息)
量到它在「分数集中度」上不达标,下面是**这个包自己的数字**:

| 项 | 本包 | 闸门要求 | 官方 201 题 |
|---|---|---|---|
| 有效用例 | %d | ≥ 200 | 中位 755 |
| 去参数化后的测试函数数 | **%d** | **≥ 30** | 中位 676 |
| 每个活跃分支的函数数 | %s | **每个 ≥ 3** | — |
| 最大单函数承载的用例 | **%d**(%.0f%%),`%s` | **≤ 20%%** | — |

逐分支(有效用例 / 函数数):

%s

## 这一轮要做的

1. 把大参数化**按行为点重新切分**成独立测试函数:每个测试函数对应一个可观察行为(一个选项、一种错误、一种排版规则),
   函数内部再参数化真实不同的输入。**不要把一个断言拆成 N 个空壳函数糊弄闸门**——审计会看实质。
2. 覆盖面只许增不许减:有效用例 ≥ 200,原来测到的行为一个都不许丢。缺的补上:选项优先级(重复选项谁胜)、
   `usage`/错误文案逐字、退出码、输出排版与截断、默认值、子命令缩写、stdin/管道/TTY 行为。
3. 顺手核一遍 §4.2:这个分支里有多少用例是「背公开规范就能写对」的?超过 30%% 就把分数挪到程序自定行为上。
4. 期望值照旧**只从 cleanroom 镜像里的参考程序取**,不许从源码抄;改完重跑 3 遍 gold、`make_tests_json.py`、
   `pack_blobs.py`、四臂、`leakscan.sh`、`check_package.py`(新三条会显式打印 PASS/FAIL)。
5. README 的区分度说明补上三个数:每分支测试函数数、最大单函数占比、规范决定的用例占比。

镜像不用重建(除非你改了镜像里的东西),`tasks/<iid>/tests/` 和 blobs 要重新打。
""" % (active, len(fns), sorted(n for _, n in per_branch.values()), top_n,
       100.0 * top_n / max(1, active), top_fn,
       "\n".join("- `%s`:%d 条 / **%d** 个函数" % (b, c, f) for b, (c, f) in sorted(per_branch.items()))))
