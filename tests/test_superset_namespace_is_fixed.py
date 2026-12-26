"""超集底座的命名空间是固定的 `loom-src/`，不跟 `$LOOM_ORG` 变。

2026-11-29：`make_brief.py` 原先把底座也套了 `$LOOM_ORG`，于是 BRIEF 里的「载入」一行写着
`<org>-src/<仓>:v1`，而 `load_superset.sh` 创建的是 `loom-src/<仓>:v1`。
第一条车道上 `LOOM_ORG=loom`，两边碰巧一样，所以这个洞一直没暴露；
接第二条车道（`LOOM_ORG=loom154`）时实测 BRIEF 就把作者指向了一个永远不存在的镜像。

按 `env.sh` 的注释，`$LOOM_ORG` 是**题包任务镜像**的命名空间（`verify.sh` 的判据镜像、
`derive_image.sh` 的任务镜像都用它）；底座不走它 —— `docker_gc.sh` 有 5 处保护名单
写死 `loom-src/*`，底座名跟着 org 变会让 GC 把别的 org 的底座当垃圾删掉。

顺带钉一个容易踩的：改这行时只删了参数、忘了删模板里的 `%s`，占位符和参数就错位，
BRIEF 会把仓名渲染成命名空间。所以这里数一遍 `%s` 和参数个数。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRIEF = open(os.path.join(ROOT, "core", "tools", "make_brief.py"), encoding="utf-8").read()
LOAD = open(os.path.join(ROOT, "core", "tools", "load_superset.sh"), encoding="utf-8").read()


def test_brief_and_loader_agree_on_the_namespace():
    m = re.search(r"\| 载入 \|[^\n]*`([^`]*-src/[^`]*)`", BRIEF)
    assert m, "BRIEF 里找不到「载入」那一行的镜像名"
    shown = m.group(1)
    assert shown.startswith("loom-src/"), \
        "BRIEF 把底座写成 %r —— 和 load_superset.sh 创建的 loom-src/ 不一致" % shown
    assert "%s-src" not in BRIEF, "BRIEF 的模板里还有可变的命名空间占位符"
    m2 = re.search(r"^TAG=([^\s]+)", LOAD, re.M)
    assert m2, "load_superset.sh 里找不到 TAG="
    assert m2.group(1).startswith("loom-src/"), \
        "load_superset.sh 的标签不是 loom-src/：%s" % m2.group(1)


def test_loom_org_is_not_used_for_the_base_image():
    """`$LOOM_ORG` 不该出现在渲染底座名的那段里。"""
    i = BRIEF.index('""" % (')
    args = BRIEF[i + len('""" % ('):i + 1400]
    # 注释里解释为什么不用它是应该的，**参数列表里**出现就是还在用
    code = "\n".join(ln for ln in args.splitlines() if not ln.strip().startswith("#"))
    assert "LOOM_ORG" not in code, "底座名还在从 $LOOM_ORG 取：%s" % code[:200]


def test_placeholders_and_arguments_still_match():
    """只删参数、忘删模板里的 `%s` 会让所有字段错位一格。"""
    i = BRIEF.index('""" % (')
    tmpl_start = BRIEF.rindex('"""', 0, i)
    tmpl = BRIEF[tmpl_start + 3:i]
    n_ph = len(re.findall(r"%s", tmpl))
    args = BRIEF[i + len('""" % ('):]
    depth, n_arg = 0, 1
    for ch in args:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif ch == "," and depth == 0:
            n_arg += 1
    assert n_ph == n_arg, "模板里 %d 个 %%s，参数 %d 个 —— 字段会错位" % (n_ph, n_arg)


def test_the_gc_protect_list_still_matches_that_namespace():
    """GC 的保护名单必须认同一个字面量，否则底座会被当垃圾。"""
    gc = open(os.path.join(ROOT, "core", "tools", "docker_gc.sh"), encoding="utf-8").read()
    assert "loom-src/*" in gc, "docker_gc.sh 的保护名单里没有 loom-src/*"
