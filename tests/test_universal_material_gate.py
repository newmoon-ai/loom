# -*- coding: utf-8 -*-
"""`docs/MATERIAL-REQUEST.md` §4 的通用废料清单必须对十类全部生效。

## 缺口（2026-12-13 量出来的）

§4「有这些就直接不能用」是一张**适用于十类全部**的清单，带实测数：

> - 依赖**完全 vendor 死**、锁文件里的版本和缓存一模一样 …… 实测我们 96 个仓里有 27 个是这样。
> - 一个原生源文件都没有（纯配置/纯文档/纯脚本仓）。实测 96 个里有 12 个。
> - 断网起不来、或必须联网才能构建（最常见的废料原因）。
> - 上游测试套件跑不起来、或两遍结果不一致。
> - 要多容器编排、要 GPU、要外部服务。
> - 上游后来**真的做过**我们想出的那道题，而且镜像里还留着证据。

**而它一个字都没有被编码。** `route_one` 只评估 per-class 的 `[[material.requires]]`，
加上 `prescreen.structural`（而那个只有两类有规则）。

实测的后果：十类里 **02-feature / 03-terminal / 10-env-build 的可判检查数 = 0**
（它们只声明了 `unmeasured` 条目）。于是一个「完全 vendor 死 + 零源文件」的仓
对这三类会拿到 **TRY/UNKNOWN 而不是 REJECT** ——
**散文说「直接不能用」，机器说「可以试」。**

## 为什么不复用 per-class 的那几个函数

事实共享，**断言不同**：

* `c_native_sources_nonzero` 判的是「没有 C/C++/Rust/Go」—— 那是 **04 的红线**。
  §4 说的是「一个**源文件**都没有」，范围宽得多。复用它会把一个纯 Python 仓
  对**所有类**判废，而 02/05/09 正常吃 Python。
* `c_not_fully_vendored` 的 REJECT 措辞是 **07 专属**（「迁移目标按构造为空」）。
  同一个事实，对别的类要说别的理由。

所以通用闸门是**另一组函数**，共享探针事实、各说各的断言 ——
这不是第二份实现，是同一个测量支撑的两个不同判断。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import route_material as rm  # noqa: E402

BLIND = {"material": {"requires": [{"id": "x", "check": "unmeasured", "why": "y"}]}}


def _route(mat, cat="02-feature", adapter=None):
    return rm.route_one(cat, adapter or BLIND, mat)


def test_a_docs_only_repo_is_rejected_for_every_class():
    """§4 第 3 条：纯配置/纯文档/纯脚本仓，对十类全部判废。

    这一条以前对 02/03/10 判不出来（它们没有任何可判检查）。
    """
    mat = {"ext": {"md": 40, "yaml": 12}, "fully_vendored": False}
    for cat in ("02-feature", "03-terminal", "10-env-build"):
        v, rows = _route(mat, cat)
        assert v == "REJECT", "%s 对纯文档仓没判废：%s / %s" % (cat, v, rows)


def test_the_verdict_says_what_it_saw():
    """判 0 要说出看到的是什么 —— 印**原始**扩展名，不是聚合后的。

    `lang_profile` 不把 md/yaml 算作语言，聚合后是空的，
    于是判词会写成「扩展名分布：无」，把「它其实是个 40 个 md 的文档仓」吃掉。
    """
    _, rows = _route({"ext": {"md": 40, "yaml": 12}})
    hit = [r for r in rows if r[1] == "REJECT"]
    assert hit, "没有 REJECT 行"
    assert "md=40" in hit[0][2], (
        "判词没印原始扩展名，读报告的人看不出它是文档仓：%s" % hit[0][2])


def test_fully_vendored_is_universal_not_just_07():
    """§4 第 2 条：完全 vendor 死对十类全部判废，不只是 07。"""
    mat = {"ext": {"go": 120}, "fully_vendored": True, "locks": ["go.sum"]}
    for cat in ("02-feature", "03-terminal", "10-env-build"):
        v, _ = _route(mat, cat)
        assert v == "REJECT", "%s 对完全 vendored 的仓没判废：%s" % (cat, v)


def test_the_universal_reason_differs_from_07s_reason():
    """同一个事实、两个不同断言 —— 措辞必须分得开。

    07 说的是「迁移目标按构造为空」，通用那条说的是「没有换一个版本的空间」。
    如果两边措辞一样，就说明有人把其中一个复用成了另一个，
    而那正是本单要避免的「一个概念两份实现」。
    """
    mat = {"ext": {"go": 120}, "fully_vendored": True, "locks": ["go.sum"]}
    _, rows = _route(mat)
    uni = [r for r in rows if r[0] == "not-fully-vendored-universal"]
    assert uni, "通用那条不在"
    assert "换一个版本" in uni[0][2], "通用那条的理由变了：%s" % uni[0][2]
    assert "迁移目标" not in uni[0][2], (
        "通用那条用了 07 的措辞 —— 说明被复用成了同一个判断：%s" % uni[0][2])


def test_a_pure_python_repo_is_not_killed():
    """**反向对照**：纯 Python 仓不许被通用闸门误杀。

    02/05/09 正常吃 Python。如果这条红了，说明通用检查错用了
    04 的「只收 C/C++/Rust/Go」红线。
    """
    mat = {"ext": {"py": 300, "md": 9}, "fully_vendored": False, "locks": ["poetry.lock"]}
    v, rows = _route(mat)
    assert v != "REJECT", (
        "纯 Python 仓被通用闸门判废了 —— 通用检查错用了 04 的编译型红线：%s" % rows)


def test_unmeasured_items_are_declared_not_faked():
    """§4 里静态查不出来的几条要如实声明成 unmeasured，不许编判据。"""
    ids = {u["id"]: u for u in rm.UNIVERSAL}
    for k in ("boots-offline", "upstream-suite-runs-twice",
              "single-container-no-gpu", "task-not-already-solved-upstream"):
        assert k in ids, "§4 的这一条没被声明：%s" % k
        assert ids[k]["check"] == "unmeasured", (
            "%s 被编了一个判据 —— 它静态查不出来，量不到既不是通过也不是不合格" % k)
        assert ids[k].get("needs"), "%s 没写清要怎样才量得到" % k


def test_unprobed_is_not_try():
    """探针没输出 ⇒ UNPROBED，不许混进 TRY。

    `route_one` 自己的注释：「TRY 是『可查的都过了』，这个是『一条都没查过』。
    混在一起会让一个没探过的镜像看起来和查过的一样可试。」
    通用闸门接在它后面，不许把这条纪律冲掉。
    """
    v, rows = _route({"probe_empty": True})
    assert v == "UNPROBED", "没探过的镜像被判成了 %s：%s" % (v, rows)


def test_reject_short_circuits():
    """通用闸门 REJECT 要立刻短路 —— 后面的 per-class 检查不必再跑。

    不是为了省时间：一个已经被判「直接不能用」的镜像，再给它一串 per-class
    的 OK/UNKNOWN 会让报表读起来像「大部分都过了」。
    """
    v, rows = _route({"ext": {"md": 5}})
    assert v == "REJECT"
    assert not any(r[0] == "x" for r in rows), (
        "短路失效：per-class 的检查在通用 REJECT 之后还跑了：%s" % rows)
