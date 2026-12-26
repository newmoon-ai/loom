"""转换器不许把闸门必挂的东西写死在模板里。

2026-11-29 实测 04-program-rebuild：`delivery/to_harbor.py` 的 task.toml 模板里写死
`description = ""`，而官方审查要求 `[task].description` 非空；同一份模板里自带的 `tests/test.sh`
用 `chmod 0700 "$R"`，而官方的 `VERIFIER_LOCK` 正则只认**字面**路径。
`core/delivery/templates/tests/test.sh` 11-28 已经改成字面了，04 这份自带的没跟上。

于是出现最荒谬的一种失败：**转换器自己的产物过不了它自己喂的那道闸门**，
而作者的包里这两样都是对的 —— primes 一条线因此连续 22 轮「作者侧：无」、空转 35 小时。

这个测试扫所有转换器与随包测试模板，按**官方的那条正则**判 chmod（不自己造口径）。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _official_lock_re():
    """直接从 tools/official/tb_official.py **导入**编译好的 VERIFIER_LOCK ——
    测试和闸门必须同一个口径。不要去解析它的源码：它是跨三行的隐式拼接，
    自己再实现一遍正则就等于又造了第二套口径（这正是我们在修的毛病）。"""
    import importlib.util
    s = importlib.util.spec_from_file_location("tb_official_t", os.path.join(ROOT, "tools", "official", "tb_official.py"))
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m.VERIFIER_LOCK


def _files():
    out = []
    for base in (os.path.join(ROOT, "adapters"), os.path.join(ROOT, "core", "delivery")):
        for d, _, fs in os.walk(base):
            for f in fs:
                if f.endswith((".py", ".sh")) and ("delivery" in d or "templates" in d):
                    out.append(os.path.join(d, f))
    return out


def test_no_converter_hardcodes_an_empty_description():
    bad = [os.path.relpath(p, ROOT) for p in _files()
           if re.search(r'^\s*description\s*=\s*(""|\'\')\s*$',
                        open(p, encoding="utf-8", errors="replace").read(), re.M)]
    assert not bad, "这些模板写死了空 description，官方审查必挂：\n  " + "\n  ".join(bad)


def test_every_score_channel_lock_uses_the_literal_path():
    rx = _official_lock_re()
    checked, bad = 0, []
    for p in _files():
        body = open(p, encoding="utf-8", errors="replace").read()
        if "0700" not in body or "/logs/verifier" not in body:
            continue
        checked += 1
        if not rx.search(body):
            bad.append("%s：有 0700 和 /logs/verifier，但官方正则认不出来（多半用了变量形式）"
                       % os.path.relpath(p, ROOT))
    assert checked >= 2, "只扫到 %d 个带分数通道锁的文件 —— 扫描逻辑多半坏了" % checked
    assert not bad, "分数通道的锁不是字面路径：\n  " + "\n  ".join(bad)
