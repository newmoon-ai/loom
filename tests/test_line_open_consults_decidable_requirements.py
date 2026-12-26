# -*- coding: utf-8 -*-
"""开线时必须咨询**可判的** `[[material.requires]]`，不能只看 `languages`。

## 实测代价（2026-12-13，issue #126 / #133）

十类一共声明了 **23 条**对输入镜像的硬性要求，其中 **12 条是可判的**
（有具体 `check`，不是 `unmeasured`）。而在这之前，开线路径只咨询其中一种：

```
core/tools/new_line.sh:15   开线唯一的原料闸门 = check_material.py
check_material.py           allow = adapter_languages(); if not allow: NOT-APPLICABLE; return 0
                            文件头自陈：「其余九类目前都不声明」
```

**除 04 以外的九类，开线时零原料检查。**

07-migration 五条线全部 `reviewed=ABANDON`，死因都是「离线缓存里没有可迁移的目标」：
rake 的三类 gemspec 依赖全为 `[]`、nunit 运行期依赖 0、testify 没有第二个 Go YAML 模块、
zap 的「带源码的 8 个模块 == go.mod 直接+间接依赖全集」⇒ **缓存 − lock 图 = ∅**。

而 07 的 `ADAPTER.toml` 里早就声明了这一条，**且它是可判的**：

```toml
[[material.requires]]
id = "migration-target-exists"
check = "not_fully_vendored"
evidence = "已为此废掉 5 条线。依赖图完全 vendored 时，目标集按构造为空"
```

那行 `evidence` 写的就是这 5 条线。**声明在、检查可判、而派发时没人问过它。**

## 形状

一个概念两份实现，而驱动状态机的那份是瞎的：

* `tools/route_material.py` —— 懂全部 23 条要求，但只是批量分流工具，
  全仓只有两个测试 import 它；
* `core/tools/check_material.py` —— 接在 `new_line.sh` 上、真能挡住开线，
  但只认 `languages` 一种。

两份各自都"对"，而错的那份在驱动派发。

## 这个文件钉什么

**钉行为，不钉实现细节**：

1. 开线路径必须**复用** `route_one()`，不许出现第三份判据实现；
2. 决定性 `REJECT` 必须能**挡住开线**（非零退出），`LOOM_FORCE_LINE=1` 可强开；
3. **`UNKNOWN` 必须保持 `UNKNOWN`** —— 不许当成通过
   （`route_material` 的注释原话：「其余情形一律 UNKNOWN，不报 PASS」）；
4. 拿不到探针事实时**要出声**，不要静默放行 ——
   「没量」和「量了没问题」在旧版输出上同形（九类都打 `NOT-APPLICABLE`）。
"""
import ast
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CM = os.path.join(ROOT, "core", "tools", "check_material.py")


def _src():
    return open(CM, encoding="utf-8").read()


def _code():
    """只要代码里的标识符与字符串常量 —— 这几个词在本文件和它的注释里都出现。

    2026-12-07 的教训：自检数子串会把自己注释里的词算进去，一天四次误报。
    """
    tree = ast.parse(_src())
    names, consts = set(), []
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            names.add(n.id)
        elif isinstance(n, ast.Attribute):
            names.add(n.attr)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            consts.append(n.value)
    return names, consts


def test_it_reuses_route_one_instead_of_reimplementing():
    """必须复用 route_one，而不是再写一份判据。

    本单的根因就是同一个概念有两份实现；补一个第三份会让问题变大。
    """
    names, _ = _code()
    assert "route_one" in names, (
        "开线路径没有调用 route_material.route_one —— 可判的要求仍然不会被咨询")
    src = _src()
    # 不许把判据函数抄过来：CHECKS 里那些 c_* 的定义不该出现在这个文件里
    bad = [l for l in src.split("\n")
           if l.startswith("def c_") and "route" not in l]
    assert not bad, (
        "把判据函数抄进了开线路径：\n  " + "\n  ".join(bad)
        + "\n这会造出第三份实现 —— 而本单的根因正是两份实现各自为政。")


def test_a_decisive_reject_blocks_the_line():
    """REJECT 要挡住开线（非零退出），而不是只打印一行。"""
    src = _src()
    i = src.index('if _mv == "REJECT":')
    blk = src[i:i + 900]
    assert "return 3" in blk, (
        "REJECT 分支没有非零退出 —— 挡不住开线，那这条检查等于只是个日志")
    assert "LOOM_FORCE_LINE" in blk, (
        "没有强开旋钮 —— 协调方在确实想试的时候没有出路")
    assert "FORCED" in blk, "强开时要记 FORCED，不许记成普通通过"


def test_unknown_is_not_a_pass():
    """UNKNOWN 不许被当成通过。"""
    src = _src()
    # REJECT 之外的分支里不许出现 return 0 之前把 UNKNOWN 改写成 PASS 的动作
    assert '"FAIL"' in src and '"FORCED"' in src, "判决状态不全"
    i = src.index('elif _mrows:')
    blk = src[i:i + 600]
    assert "UNKNOWN 不是通过" in blk or "不报 PASS" in blk, (
        "没有把「UNKNOWN 不是通过」这条纪律写在接线处 —— "
        "route_material 那边做对了，接过来时容易弄丢")


def test_missing_facts_is_loud_and_undecidable():
    """拿不到探针事实要出声且判 UNDECIDABLE，不许静默放行。"""
    _, consts = _code()
    blob = "\n".join(consts)
    assert "UNDECIDABLE" in blob, "没有 UNDECIDABLE 这一档"
    assert "这不是「合格」" in blob, (
        "缺事实时没有明说它不是合格 —— 「没量」和「量了没问题」在输出上会同形")
    assert "probe_material.sh" in blob, "没有告诉人怎么把事实补上"


def test_the_verdict_line_still_prints_for_every_path():
    """`new_line.sh` 靠 `MATERIAL-VERDICT:` 这一行取判决 —— 任何分支都不许不打它。"""
    src = _src()
    nl = open(os.path.join(ROOT, "core", "tools", "new_line.sh"), encoding="utf-8").read()
    assert "MATERIAL-VERDICT" in nl, "new_line.sh 不再读这一行了？先确认契约"
    assert src.count("verdict(") >= 5, (
        "判决函数的调用点变少了 —— 某条分支可能不打判决行，"
        "而 new_line.sh 对「没打印判决行」的处置是记 UNRECORDED")


def test_it_actually_runs_on_a_realistic_fixture(tmp_path):
    """真跑一次：没有事实文件时必须是「出声的 UNDECIDABLE」，且**不挡**开线。

    静态断言钉不住「它真能跑起来」—— 这一批里已经有过
    「单元测试全绿而链路是断的」（探针把字段解析出来却从没写进记录）。
    """
    ad = tmp_path / "07-migration"
    ad.mkdir()
    (ad / "ADAPTER.toml").write_text(
        '[material]\nkind = "superset_image"\n\n'
        '[[material.requires]]\nid = "migration-target-exists"\n'
        'check = "not_fully_vendored"\nwhy = "夹具"\n', encoding="utf-8")
    env = dict(os.environ, ADAPTER=str(ad), LOOM_MATERIAL_FACTS=str(tmp_path / "nope.jsonl"))
    env.pop("LOOM_INVENTORY", None)
    r = subprocess.run([sys.executable, CM, "some__repo"],
                       capture_output=True, text=True, env=env, timeout=120)
    out = r.stdout + r.stderr
    assert "原料要求" in out, "没有打印原料要求那一段：\n" + out[:2000]
    assert "MATERIAL-VERDICT:" in out, "没有打印判决行：\n" + out[:2000]
    # 缺事实 ⇒ 不许挡线（那会把整批卡死），但必须出声
    assert r.returncode == 0, "缺事实时挡住了开线（rc=%d）—— 量不到不该等于不合格" % r.returncode
    assert "probe_material.sh" in out, "没告诉人怎么补事实：\n" + out[:2000]
