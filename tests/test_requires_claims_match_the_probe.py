# -*- coding: utf-8 -*-
"""`[material].requires` 里关于探针能力的声明不许过期。

## 实测代价

两条 requires 的 `needs` 写着：

* `01/no-uninjected-copy`：「要给 probe_material.sh 加一个「同内容文件的重复组」字段；
  **现在只能开线后在镜像里查**」
* `05/version-pinnable`：「要给 probe_material.sh 加「构建配置里有没有 vcs-版本号插件」字段」

**两个字段都已经加了**（`DUPSRC files/groups/capped`、`VERSIONSRC <kind> <file>`），
而这两句话一直留着。后果不是写错一句话：`route_material.py` 只要看到一条要求没有
`evidence`，就不会给出 OK —— 实测 11 张镜像 × 10 类 = 110 个判定里 **OK 0 个**，
96 个全是 TRY。**工具有能力，声明说它没有，于是能力等于不存在。**

## 这条测试钉的是什么

关于探针能力的声明必须**机器可读地点名那个字段**（`blocked_on_probe_field`），
然后这条测试去问探针：你产不产这个字段？产了就红 —— 逼着那条 requires 要么升成
`evidence`，要么写明「字段有了但仍然不够」的理由。

散文里的「现在还查不了」没人会去复核；一个字段名可以。
"""

import glob
import os
import re
import tomllib

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PROBE = os.path.join(REPO, "tools", "probe_material.sh")


def _emitted_fields():
    """探针实际会打印的字段名（`echo "NAME ..."` 的 NAME）。"""
    src = open(PROBE, encoding="utf-8").read()
    return set(re.findall(r'echo\s+"([A-Z][A-Z0-9_]{2,})\b', src))


def _entries():
    out = []
    for f in sorted(glob.glob(os.path.join(REPO, "adapters", "*", "ADAPTER.toml"))):
        d = tomllib.load(open(f, "rb"))
        for r in d.get("material", {}).get("requires", []):
            if isinstance(r, dict):
                out.append((os.path.basename(os.path.dirname(f)), r))
    return out


def test_the_field_extraction_itself_works():
    """先证明这把尺子量得到东西 —— 否则下面两条在拿空集当绿灯。

    这正是本仓反复付过代价的那个形状：查询本身失效时，空结果和「没问题」同形。
    """
    got = _emitted_fields()
    for must in ("EXT", "TOOL", "DUPSRC", "VERSIONSRC"):
        assert must in got, "探针字段提取坏了：没抽到 %s（抽到的是 %s）" % (must, sorted(got)[:12])


def test_there_are_requires_entries_to_check():
    es = _entries()
    assert len(es) >= 10, "只找到 %d 条 requires —— 路径或键名对不上" % len(es)


def test_no_entry_claims_the_probe_lacks_a_field_it_emits():
    """声明说「探针还没这个字段」，而探针已经在产它 —— 这条声明过期了。"""
    emitted = _emitted_fields()
    bad = []
    for cls, r in _entries():
        f = r.get("blocked_on_probe_field")
        if f and f in emitted and "evidence" not in r:
            bad.append("%s/%s 说探针缺 %s，但探针在产它" % (cls, r.get("id", "?"), f))
    assert not bad, ("这些 requires 的 needs 过期了 —— 字段已经有了，"
                     "要么升成 evidence，要么写明为什么仍然不够：\n  " + "\n  ".join(bad))


def test_prose_about_the_probe_must_name_the_field():
    """`needs` 里提到 probe_material.sh 就必须同时给出 `blocked_on_probe_field`。

    否则下一次字段加上了，还是没有任何东西会注意到 —— 和这次一模一样。
    """
    bad = []
    for cls, r in _entries():
        n = r.get("needs", "")
        if "probe_material" in n and "blocked_on_probe_field" not in r:
            bad.append("%s/%s" % (cls, r.get("id", "?")))
    assert not bad, ("这些 requires 在散文里谈探针能力却没点名字段"
                     "（加 `blocked_on_probe_field = \"XXX\"`）：\n  " + "\n  ".join(bad))
