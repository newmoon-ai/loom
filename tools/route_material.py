#!/usr/bin/env python3
"""route_material.py --facts <probe_material.sh 的 jsonl> [--only <类>] [--json]

一批超集镜像进来，回答**每个镜像能喂哪几类**。

为什么需要它：十类的输入都是超集镜像（`[material] kind = "superset_image"`），但各类对镜像的
硬性要求差别很大，而在这个工具之前，这些要求只有两处是机器可读的 —— `prescreen.py` 的
`STRUCTURAL` 里 04 和 07 两条，而那两条都是**烧过线才补上的**（04 一个纯 Java 仓烧掉约 5 小时才
得出「载体不存在」，07 的 vendor 目录就是 lock 图本身）。其余八类的要求写在
`docs/MATERIAL-REQUEST.md` §3 的表格里，是给供料方看的散文，机器读不到，所以一批新镜像只能靠
人按散文分，或者开线烧几小时才发现不合适。

**三态，没有第四种**：

    REJECT  有一条硬性要求**量到了并且不满足** —— 开线必废，别浪费一条线
    TRY     可查的要求全过，但还有要求**没量到** —— 可以开线试，风险在那几条上
    OK      这一类的要求**全部量到并且满足**，没有未测项

首行按「废 / 可试」分组，因为可操作的问题是**「这批镜像里哪些对这一类明确是废的」**，
不是「哪些保证能用」—— 十类里九类都有静态查不出来的要求（见下），如果把「有未测项」
也算成不可用，那首行永远是空的，工具等于没有。但 `TRY` **不许**被读成 OK：
它下面挂着哪几条没量到、要怎么才量得到，开线前要么补上、要么认下这个风险。

`UNKNOWN` 不是 OK 的近义词。这个仓已经为「把量不到当成通过」付过代价（见 issue #20「同一个口径
问题在七处复现」、以及 `prescreen.py` 开头 2026-11-26 那段自我更正：拿门槛当选料入场券，对 05 报
了 72 个误判 REJECT）。所以：**探针没跑出来的镜像，十类全是 UNKNOWN，不是全是 OK。**

**一条检查可能因为「仪器看不见」而降成 UNKNOWN，而且必须点名是哪个仪器缺口。**
`locks_nonempty` 和 `module_graph_toolchain` 现在就是这样：前者空了是因为我们的探针不认几种清单
文件，后者看不到工具链是因为上游镜像的 login shell 会清掉 PATH（上游反馈单 P1-3）。
两处都**不许**报 REJECT —— 把仪器的属性当成被测物的属性，会让好原料被拒。
缺口补上之后再把它们升成 REJECT，升的时候把这段注释一起删掉。

**不推翻既有的两条规则**：04 和 07 先走 `prescreen.STRUCTURAL`，它判 REJECT 就是 REJECT。
那两条是事故换来的，这个工具只在它们之上补别的类。语言归并也直接用 `prescreen.lang_profile`，
不另写一套 —— 两套语言口径并存就是本仓 issue #79 那个毛病的同一个形状。

要求写在哪：每类 `ADAPTER.toml` 的 `[[material.requires]]`，每条必须有 `check`（下面 CHECKS 里的
名字，或 `unmeasured`）和 `why`。`check = "unmeasured"` 就是在声明「这一条静态查不出来」，
它会如实输出 UNKNOWN —— 这比不写要好得多：不写的那条要求会被静默当成满足。
"""

from __future__ import annotations

import argparse
import json
import re
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import prescreen  # noqa: E402  —— 复用它的语言归并和那两条事故规则

try:
    import tomllib
except ModuleNotFoundError:                     # py<3.11
    import tomli as tomllib                     # noqa

# 能证明「模块边界成立」的工具链，按语言。06 要的就是这个（它的硬要求原话：
# 「该语言要有能证明模块边界成立的工具链，而且离线构建缓存必须在，否则我们判不出分」）。
GRAPH_TOOLS = {
    "Go": ("go",),
    "Rust": ("cargo",),
    "C": ("cpp", "nm"),
    "C++": ("cpp", "nm"),
    "Java": ("jdeps", "javap"),
    "Python": ("python3",),
    "JavaScript": ("node",),
    "TypeScript": ("node",),
}


def _lang(mat):
    return prescreen.lang_profile(mat.get("ext"))


# ---- 检查器 ------------------------------------------------------------------
# 每个返回 (verdict, 一句话)。verdict ∈ {"OK", "REJECT", "UNKNOWN"}。
# 约定：拿不到那个字段 ⇒ UNKNOWN，**不许**返回 OK。

def c_native_sources_nonzero(mat, req):
    n = mat.get("native_sources")
    if n is None:
        return "UNKNOWN", "探针没量 native_sources"
    top, four, tot, agg = _lang(mat)
    brief = ", ".join("%s=%d" % kv for kv in sorted(agg.items(), key=lambda kv: -kv[1])[:3]) or "无"
    if n == 0 or four == 0:
        return "REJECT", "一个 C/C++/Rust/Go 源文件都没有（%s）" % brief
    return "OK", "原生源 %d 个（%s）" % (four, brief)


def c_not_jvm_only(mat, req):
    v = mat.get("jvm_only")
    if v is None:
        return "UNKNOWN", "探针没量 jvm_only"
    return ("REJECT", "纯 JVM 仓：字节码要由 JVM 读，不是这一类的载体") if v else ("OK", "不是纯 JVM 仓")


def c_not_fully_vendored(mat, req):
    v = mat.get("fully_vendored")
    if v is None:
        return "UNKNOWN", "探针没量 fully_vendored"
    if v:
        return "REJECT", ("依赖图完全 vendored（lock %s）—— 「离线可得且不在依赖图里」的迁移目标"
                          "按构造为空" % (",".join(mat.get("locks", [])[:3]) or "无"))
    return "OK", "依赖图不是完全 vendored，目标集可能非空（开线第一步仍要证明目标存在）"


def c_locks_nonempty(mat, req):
    locks = mat.get("locks")
    if locks is None:
        return "UNKNOWN", "探针没量 locks"
    if not locks:
        # **不能报 REJECT。** 2026-12-11 上游评估实测：我们自己的 probe_material.sh 不认
        # Cargo.toml / package.json / pyproject.toml / Gemfile / composer.json / *.csproj /
        # build.gradle.kts 这几种清单，所以「locks 为空」读不出「这个镜像真的没有依赖 freeze」。
        # 这是仪器的缺口，不是被测物的属性。补上那几个扩展名之后这一条才能升成 REJECT。
        return "UNKNOWN", ("locks 为空，但这是**我们探针的缺口**：它不认 Cargo.toml / package.json / "
                           "pyproject.toml / Gemfile / composer.json / *.csproj / build.gradle.kts。"
                           "补齐这几种清单的识别之后这条才判得了")
    return "OK", "有锁文件：%s" % ",".join(locks[:4])


def c_offline_build_cache(mat, req):
    """离线构建缓存在不在 —— **工作区和家目录都要看**。

    原先只读工作区的 `vendor` / `locks`。实测 `cberner__redb`（Rust 库，
    没提交 Cargo.lock）因此被判「离线构建缓存不存在」，而它的
    `~/.cargo/registry` 有 **415 MB** —— cargo 的缓存按设计就在家目录。

    `cache` 这个字段探针一直在产（go / ruby / python / java / node，
    本次补上 rust），这里以前完全没读它。

    `*_modonly` 不算：只有清单没有源码的条目离线构建不了 ——
    07 的 `target-set-nonempty` 已经写过这条（Go 的 .mod-only 没有 .zip）。
    """
    vend, locks, cache = mat.get("vendor"), mat.get("locks"), mat.get("cache")
    if vend is None and locks is None and cache is None:
        return "UNKNOWN", "探针没量 vendor / locks / cache"
    src = {k: v for k, v in (cache or {}).items() if k.endswith("_src") and v}
    if not vend and not locks and not src:
        got = ", ".join("%s=%s" % kv for kv in sorted((cache or {}).items())) or "无"
        return "REJECT", ("工作区没有 vendor 目录和锁文件，家目录也没有带源码的包缓存 —— "
                          "离线构建缓存不存在，判不出分（探针看到的 cache：%s）" % got[:60])
    where = ", ".join(sorted(vend or {})) or ",".join(locks or []) or \
        ", ".join("%s=%s" % kv for kv in sorted(src.items()))
    return "OK", "离线构建缓存在：%s" % where[:60]


def c_module_graph_toolchain(mat, req):
    tools, ext = mat.get("tools"), mat.get("ext")
    if tools is None or ext is None:
        return "UNKNOWN", "探针没量 tools / ext"
    top, four, tot, agg = _lang(mat)
    if not top:
        return "UNKNOWN", "数不出主语言，无法判断该用哪条工具链"
    want = GRAPH_TOOLS.get(top)
    if not want:
        return "UNKNOWN", "主语言 %s 没有登记的模块边界工具链" % top
    have = [t for t in want if t in tools]
    if not have:
        # **不能报 REJECT。** 2026-12-11 上游评估实测（反馈单 P1-3）：上游镜像的 login shell
        # 会把工具链 PATH 清掉，表现成 `checkout rc=12 "dependencies were not all in the cache"`
        # （真因是 `fetch failed 127`）。所以探针在 `bash -l` 下**看不到 cargo / go / rustc**，
        # 而它们其实装着。上游修一个 /etc/profile.d 文件就好，但在那之前「tools 里没有」
        # 读不出「镜像里没有」。这正是把仪器属性当成被测物属性的那个错。
        return "UNKNOWN", ("主语言 %s，探针在 tools 里没看到 %s —— 但上游镜像的 login shell 会清掉"
                           "工具链 PATH（反馈单 P1-3），所以这读不出「镜像里没有」。"
                           "等上游补 /etc/profile.d 或探针不走 login shell 之后才判得了"
                           % (top, "/".join(want)))
    return "OK", "主语言 %s，工具链在：%s" % (top, ",".join(have))


def c_unmeasured(mat, req):
    return "UNKNOWN", req.get("needs") or "静态查不出来，要开线后在镜像里实跑"



def c_eras_at_least(mat, req):
    """交付窗口里有几个世代 —— 这是「能用的历史」的单位。

    依据 HANDBOOK §3：世代**内部**的非预热点提交是支持的（只是更慢），所以能用的历史
    ≈ 世代数，而不是提交数。01 / 06 / 09 要在历史提交上建红/绿基线，07 要「迁移前」那一侧
    真能装起来；只有一个世代时，所有能用的提交共享同一套依赖声明，拿不到「之前 / 之后」。

    这个数来自镜像 label `repo2env.window.eras_total`（`docker image inspect` 就能读，
    不用起容器）。键不在就 UNKNOWN —— **不许当成 0**，0 会被读成「没有历史」而误拒。
    """
    need = req.get("min_eras")
    if need is None:
        return "UNKNOWN", "这条要求没写 min_eras，判不了"
    got = mat.get("eras_total")
    if got is None:
        return "UNKNOWN", ("探针没采到 eras_total（镜像 label repo2env.window.eras_total）——"
                           "补齐之后这条才判得了；**别把缺键当成 0**")
    try:
        got = int(got)
    except (TypeError, ValueError):
        return "UNKNOWN", "eras_total 不是整数（%r）" % (got,)
    if got < int(need):
        return "REJECT", ("只有 %d 个世代，这一类要 >= %d —— 能用的历史 ≈ 世代数，"
                          "一个世代里所有提交共享同一套依赖声明，拿不到「之前/之后」"
                          "（窗口月数 %s）" % (got, need, mat.get("window_months", "?")))
    return "OK", "%d 个世代（>= %s），有历史深度" % (got, need)


def c_offline_target_set(mat, req):
    """离线缓存里有没有「可迁移的目标」—— 07 的那条前提，现在能**决定性地拒**了。

    2026-12-13 的实测把这条从「留给作者」变成了部分可判：07 五条线里**四条判废**，
    死因全是同一个结构性事实，而每条烧了 9.5–14 分钟、3.7 美元去证明它。
    作者自己写出了为什么这不该留给他们：

        "the structural prerequisites (switching surface + offline target with observable
         differential) are **raw-material properties that can't be constructed**"

    这里按两个**决定性为零**的形状判拒，其余报 UNKNOWN：

    * `declared == 0`：仓库一条运行期依赖都没声明 ⇒ 目标集合必然为空。
      实测 rake 的 gemspec 零条 `add_runtime_dependency`，作者原话
      "runtime_deps=[] ... **This is the decisive structural fact.**"
    * 离线缓存里**有源码**的发行版为 0 ⇒ 没有东西可迁移过去。
      注意只数有源码的：Go 的 `.mod`-only 条目**没有 .zip**，离线构建不了
      （作者原话 "no .zip ⇒ no source ⇒ cannot be built against offline"）。

    **其余情形一律 UNKNOWN，不报 PASS。** 因为真正的判据是集合差
    「离线有源码的发行版 − 锚点 lock 图」> 0，而我手上只有两个**计数**，
    计数证明不了集合差 —— 缓存里那些包可能全都已经在 lock 图里（zap 就是这样：
    "**All 8 are already in the lock graph.** Cache − lock = ∅"）。
    拿计数去报 PASS 就是把相关性当规则发出去。
    """
    cache = mat.get("cache")
    declared = mat.get("declared")
    if cache is None and declared is None:
        return "UNKNOWN", ("探针没采到依赖缓存与声明依赖数 —— 补齐 CACHE/DEPS 字段后"
                           "这条才判得了；**别把缺键当成 0**")
    if declared == 0:
        return "REJECT", ("仓库声明了 0 条运行期依赖 —— 迁移目标集合必然为空，"
                          "这一类托不住（实测 rake 即此形状，四条 07 线因同类事实判废）")
    src = None
    if isinstance(cache, dict):
        vals = [v for k, v in cache.items() if k.endswith("_src") and isinstance(v, int)]
        if vals:
            src = max(vals)
    if src == 0:
        return "REJECT", ("离线缓存里一个带源码的发行版都没有 —— 没有可迁移过去的目标"
                          "（只有清单、没有源码的条目离线构建不了，不算）")
    if src is None:
        return "UNKNOWN", "探针没采到任何 *_src 缓存计数 —— 这条判不了"
    modonly = cache.get("go_modonly") if isinstance(cache, dict) else None
    extra = ("；另有 %d 个只有清单没有源码的条目，它们不算目标" % modonly) if modonly else ""
    return "UNKNOWN", ("缓存里有 %d 个带源码的发行版、声明依赖 %s 条，但**计数证不出集合差** ——"
                       "「有源码的发行版 − 锚点 lock 图」是否非空要开线第一步实测（几分钟）%s"
                       % (src, declared, extra))


def c_checker_available(mat, req):
    """08 要的检查器在不在 —— 但**不能用 `command -v` 判**，那会误杀能用的仓。

    2026-12-13 实测给了两个现成反例，所以这条按三条路取并集：

    * **在 PATH 上**；
    * **在镜像自带的离线缓存里**（装得上就算有）。实测 rake 的 `rubocop` 不在 PATH，
      但在 `/repo2env/cache/ruby/bundle-cache/rubocop-1.93.0.gem` 里，跑起来
      "97 files inspected"，默认配置下 **85 条真违规** ⇒ 这个仓能用；
    * **仓库自带的检查脚本 / 带 `-Werror` 的编译器**。实测 Catch2 的
      clang-tidy / cppcheck / clang-format **全部没有**，但 g++ `-Werror` 全套 flag
      加仓库自己的 `checkLicense.py` 等脚本就是真值引擎 ⇒ 这个仓也能用。

    按 SUPERDOC 原来的 `command -v` 写法，上面两个仓都会被判废 —— 方向是**假阴性**。

    这条只判「有没有真值引擎」。**真实违规数是否过阈值不在这里判** ——
    那要实跑（实测 httpx 两样都为 0：检查器没有、而且真实违规也是 0，
    F401 的 25 个命中全是 `from __future__ import annotations` 这种假阳性），
    所以它仍然留给作者，这条要求不替它表态。
    """
    ch = mat.get("checkers")
    tools = mat.get("tools") or []
    if ch is None:
        return "UNKNOWN", ("探针没采到 CHECKER 字段 —— 补齐后这条才判得了；"
                           "**别用 `command -v` 一条路判**，实测会误杀能用的仓")
    on_path = ch.get("path") or []
    cached = ch.get("cached") or []
    scripts = ch.get("repo_scripts") or []
    werror = [t for t in tools if t in ("gcc", "g++", "clang")]
    if on_path or cached or scripts or werror:
        why = []
        if on_path:
            why.append("PATH 上有 %s" % ",".join(on_path[:4]))
        if cached:
            why.append("离线缓存里有 %s" % ",".join(cached[:4]))
        if scripts:
            why.append("仓库自带 %s 个检查脚本" % scripts[0])
        if werror:
            why.append("有可 -Werror 的编译器 %s" % ",".join(werror[:2]))
        return "OK", "；".join(why) + "（真实违规数是否过阈值仍要开线实测）"
    return "REJECT", ("PATH、离线缓存、仓库自带脚本、可 -Werror 的编译器 —— 四条路都没有，"
                      "这一类拿不到真值引擎")




def c_local_pipeline_driver(mat, req):
    """08 要的本地流水线驱动在不在。

    事实来自 `probe_material.sh` 的 `DRIVER file <f>` / `DRIVER needs_network <files>`。
    那两行 2026-12-13 就在采了，而这里一直没有消费者 —— 08 的 requires 因此一直写着
    `unmeasured`，`needs` 还停在「要给探针加这个字段」。字段早加了，缺的是这个函数。
    **一个采到却没人消费的事实，和一个没采到的事实，外观完全相同。**

    这条**只判「有没有驱动」，不判「离线跑得动」** —— 探针自己的注释划清了边界：

        这里只上报「有哪些驱动文件」和「它们里面有没有要联网的配方」，
        离线跑不跑得动要实跑才知道

    两个实测反例说明为什么不能越界：nunit 的 `dotnet build nunit.slnx` 离线失败
    （有包不在离线缓存里）却**不命中**那组 grep；gin 的 Makefile 有 lint 目标但它
    会 `go get -u`。所以「没被标 needs_network」不等于「离线能跑」。
    """
    dr = mat.get("drivers")
    if dr is None:
        return "UNKNOWN", ("探针没采到 DRIVER 字段 —— 补齐后这条才判得了"
                           "（`probe_material.sh` 已经在吐这两行，检查探针跑过没有）")
    files = dr.get("file") or []
    netted = dr.get("needs_network") or []
    if not files:
        return "REJECT", ("一个本地流水线驱动都没有（Makefile / Justfile / Taskfile.yml / "
                          "noxfile.py / tox.ini / .golangci.yml / AGENTS.md / CONTRIBUTING.md "
                          "全不在）—— 这一类要的就是「本地能跑起来的那条流水线」")
    # `needs_network` 报的是**文件名**（逗号分隔的串），把它摊平成集合再比
    flagged = set()
    for item in netted:
        for x in str(item).split(","):
            x = x.strip()
            if x:
                flagged.add(x)
    runnable = [f for f in files if f not in flagged]
    if flagged and not runnable:
        return "REJECT", ("找到的驱动全都要联网（%s）—— 闸门必须离线跑，"
                          "这些配方里有 go get -u / pip install / npm install / curl 之类"
                          % ",".join(sorted(flagged)[:4]))
    why = "有驱动：%s" % ",".join(files[:5])
    if flagged:
        why += "；其中 %s 要联网（剩下的不要）" % ",".join(sorted(flagged)[:3])
    return "OK", (why + "。**这一条只说「驱动文件在」，不说「离线跑得动」** —— "
                  "后者要实跑（实测反例：nunit 的 dotnet build 离线失败却不命中这组 grep）")


# ---- 通用废料闸门（2026-12-13）------------------------------------------------
# `docs/MATERIAL-REQUEST.md` §4「有这些就直接不能用」是一张**适用于十类全部**的清单，
# 而在这之前它**一个字都没有被编码**：`route_one` 只评估 per-class 的
# `[[material.requires]]`，加上 `prescreen.structural`（而那个只有两类有规则）。
#
# 后果：02-feature / 03-terminal / 10-env-build 这三类只声明了 `unmeasured` 条目，
# **可判检查数为 0** —— 于是一个「完全 vendor 死 + 零源文件」的仓对它们会拿到
# TRY/UNKNOWN 而不是 REJECT。散文里写着「直接不能用」，机器却说「可以试」。
#
# §4 自己带着实测数：**96 个仓里 27 个完全 vendor 死、12 个一个原生源文件都没有**。
#
# **为什么不直接复用 per-class 的那几个函数**：事实共享，断言不同。
#   * `c_native_sources_nonzero` 判的是「没有 C/C++/Rust/Go」—— 那是 **04 的红线**，
#     而 §4 说的是「一个**源文件**都没有（纯配置/纯文档/纯脚本仓）」，范围宽得多。
#     复用它会把一个纯 Python 仓对**所有类**判废，而 02/05/09 正常吃 Python。
#   * `c_not_fully_vendored` 的 REJECT 措辞是 07 专属的（「迁移目标按构造为空」）。
#     同一个事实，对别的类要说别的理由。
# 所以下面是**另一组函数**，共享探针事实、各说各的断言。这不是第二份实现 ——
# 是同一个测量支撑的两个不同判断。


def u_any_source_nonzero(mat, req):
    """§4：「一个原生源文件都没有（纯配置/纯文档/纯脚本仓）」。实测 96 个里 12 个。

    注意和 04 的 `native_sources_nonzero` 区别：这里数的是**全语言**源文件总数，
    不限编译型。纯 Python / 纯 Ruby 仓在这一条下是合格的（02/05/09 正常吃它们）。
    """
    if mat.get("ext") is None:
        return "UNKNOWN", "探针没量 ext（文件扩展名分布）"
    top, four, tot, agg = _lang(mat)
    if tot == 0:
        # 判词里要印**原始的扩展名分布**，不是 lang_profile 聚合后的 ——
        # 文档仓的 md/yaml 根本不被算作语言，聚合后是空的，于是判词会写成
        # 「扩展名分布：无」，把「它其实是个 40 个 md 的文档仓」这个信息吃掉。
        # 判 0 要说出是哪一条检查判的，也要说出看到的是什么。
        raw = mat.get("ext") or {}
        brief = ", ".join("%s=%s" % kv for kv in sorted(raw.items(), key=lambda kv: -kv[1])[:5]) or "空"
        return "REJECT", "一个源文件都没有（纯配置/纯文档/纯脚本仓；镜像里的扩展名：%s）" % brief
    return "OK", "源文件 %d 个，主语言 %s" % (tot, top or "?")


def u_not_fully_vendored(mat, req):
    """§4：「依赖完全 vendor 死、锁文件里的版本和缓存一模一样」。实测 96 个里 27 个。

    和 07 的同名检查共享 `fully_vendored` 这个事实，但**断言不同**：
    07 说的是「迁移目标按构造为空」，这里说的是「这个仓没有换一个版本的空间」——
    §4 把它列为通用废料，不只是 07 的问题。
    """
    v = mat.get("fully_vendored")
    if v is None:
        return "UNKNOWN", "探针没量 fully_vendored"
    if v:
        return "REJECT", ("依赖完全 vendor 死（lock %s）—— 这个仓没有「换一个版本」的空间；"
                          "§4 把它列为通用废料（实测 96 个仓里 27 个）"
                          % (",".join(mat.get("locks", [])[:3]) or "无"))
    return "OK", "依赖不是完全 vendored"


UNIVERSAL = [
    {"id": "any-source-nonzero", "check": "u_any_source_nonzero",
     "why": "§4：一个原生源文件都没有（纯配置/纯文档/纯脚本仓）"},
    {"id": "not-fully-vendored-universal", "check": "u_not_fully_vendored",
     "why": "§4：依赖完全 vendor 死，没有「换一个版本」的空间"},
    # 下面几条 §4 也点名了，但**静态查不出来** —— 如实声明成 unmeasured，
    # 不许因为「想让表好看」就编一个判据。量不到既不是通过也不是不合格。
    {"id": "boots-offline", "check": "unmeasured",
     "why": "§4：断网起不来、或必须联网才能构建（最常见的废料原因）",
     "needs": "要在 --network none 下真起一次容器并跑一次构建。**其中「起得来」那半已经量到了**：2026-12-14 实测 11 张 superset 镜像，probe_rc 非 0 的 0 张、probe_empty 全 False —— 11/11 在 --network none 下起来了并跑完了探针脚本（探针本来就是这么起的，probe_material.sh:178）。仍然声明成 unmeasured，是因为「必须联网才能构建」那半没量，而且**把这条拆成两条的决策价值是零** —— 知道起得来路由不了任何一张镜像。要不要拆是内容裁定，见 2026-12-14 的汇报"},
    {"id": "upstream-suite-runs-twice", "check": "unmeasured",
     "why": "§4：上游测试套件跑不起来、或两遍结果不一致",
     "needs": "要实跑两遍上游套件并比对"},
    {"id": "single-container-no-gpu", "check": "unmeasured",
     "why": "§4：要多容器编排、要 GPU、要外部服务（数据库/消息队列在镜像外）",
     "needs": "探针要能看出 compose 文件/GPU 依赖/对外部服务的硬连接。**前两样已经加了**（probe_material.sh 的 COMPOSEFILE / GPUMARK，记录键 compose / gpumark）；第三样「对外部服务的硬连接」仍然没有 —— 它没有一个无歧义的静态形态。2026-12-14 实测 11 张 superset：compose 0 张、GPU 标记 0 张。**这批上这两个信号一个都没命中，也就是说它们在这批上没有区分力** —— 有区分力的信号要在别的批次上才看得出来。探测器本身有阳性对照：造一张确定带 compose + nvidia 的镜像，两个字段都报出来了（compose={docker-compose.yml: 62}、gpumark={requirements.txt: nvidia}）；**第一次对照用 busybox 当底，probe_rc=127（探针是 --entrypoint bash 起的），两字段报空 —— 那一次证明的是「我的对照坏了」，不是「探测器坏了」**。已知范围：只看工作区根下那几个文件名，不递归（独立核过 dolt，find -maxdepth 3 也没有）；**不数 compose 里有几个 service** —— 按缩进数在非常规缩进的 compose 上会错，错的计数比没有更糟，它看起来像测量。这条要求本身仍然 unmeasured：要不要据此挂检查是裁定，见 2026-12-14 的汇报"},
    {"id": "task-not-already-solved-upstream", "check": "unmeasured",
     "why": "§4：上游后来真做过我们想出的那道题，而且镜像里还留着证据",
     "needs": "这条要在候选确定之后才判得了（和具体题目绑定），不是镜像的静态属性"},
]

U_CHECKS = {
    "u_any_source_nonzero": u_any_source_nonzero,
    "u_not_fully_vendored": u_not_fully_vendored,
    "unmeasured": c_unmeasured,
}

def c_version_pinnable_without_git(mat, req):
    """05：判分工作区没有 `.git`，所以版本号不能从 git 推出来。

    吃的是探针的 `versionsrc` 事实（`pyproject.toml` / `setup.py` / `setup.cfg` 里
    有没有 setuptools_scm / hatch-vcs / versioneer / dunamai 这类工具）。

    三态，不把「没看到」说成「没问题」：
      * 有 git-derived ⇒ REJECT，点名文件和命中的工具；
      * `versionsrc` 键不在（一个包装文件都没扫到）⇒ UNKNOWN；
      * 只有 static ⇒ OK；
      * 只有 unknown（有包装文件，既无 scm 标记也无静态版本号）⇒ UNKNOWN ——
        版本可能来自别的动态途径，看不出来不等于没问题。
    """
    vs = mat.get("versionsrc")
    if vs is None:
        return "UNKNOWN", "探针没报 versionsrc（镜像里没扫到 pyproject/setup.py/setup.cfg）"
    bad = vs.get("git-derived") or []
    if bad:
        return "REJECT", ("版本号从 git 推出来（%s）—— 判分工作区没有 .git，"
                          "那套在那里取不到版本号" % ", ".join(sorted(bad)[:3]))
    if vs.get("static"):
        return "OK", "版本号是写死的（%s）" % ", ".join(sorted(vs["static"])[:3])
    return "UNKNOWN", ("有包装文件但既没有 git 派生的标记、也没有静态版本号（%s）"
                       "—— 版本可能来自别的动态途径，看不出来不等于没问题"
                       % ", ".join(sorted(vs.get("unknown") or [])[:3]))


def c_no_uninjected_copy(mat, req):
    """01：镜像里不许已经存在同内容的源文件副本。

    往其中一份注入病灶之后，解题方直接拿另一份对比就能定位 —— 题目就废了。

    吃探针的 `dupsrc` 事实：`files`（哈希了几个，**分母**）和 `groups`（重复组数）。

    三态：
      * 键不在 ⇒ UNKNOWN（探针没跑这一段）；
      * `files == 0` ⇒ UNKNOWN，**不是 OK** —— 一个候选文件都没哈希到，
        「没找到重复」什么都不说明（空集 ≢ 干净）；
      * `groups > 0` ⇒ REJECT，报出组数和分母；
      * 否则 ⇒ OK，但判词写明**基准率未知**。

    基准率这件事是真的没量：超集镜像里「有重复源文件」是常态还是异常，要
    docker + 那批镜像才知道。如果多数镜像都有重复组，这条要改成 WARN ——
    一个把大多数材料都拒掉的检查和没有检查一样坏，而且更隐蔽：
    它会悄悄缩小材料池。
    """
    d = mat.get("dupsrc")
    if d is None:
        return "UNKNOWN", "探针没报 dupsrc（没跑重复组那一段）"
    n = d.get("files")
    if not n:
        return "UNKNOWN", ("一个候选源文件都没哈希到（files=%r）——「没找到重复」"
                           "在这种情况下什么都不说明" % n)
    g = d.get("groups") or 0
    if g > 0:
        # **不是 REJECT。** 实测基准率：11 个超集镜像里 6 个有重复组（55%），
        # 分布 0,0,0,0,0,1,1,1,1,17,100。判 REJECT 会把 01 类的材料池砍掉一半以上。
        #
        # 而且那个判决本来就不成立：「有同内容副本」是真事实，但推不出「这个镜像
        # 不能用」—— 重复要不要紧取决于作者往**哪个文件**注入病灶，而那在路由
        # 阶段还不知道。1663 个文件里 1 组重复，避开那两个文件就行。
        #
        # 本工具的 REJECT 定义是「量到了**并且不满足**」。这里量到了事实，
        # 「不满足」推不出来 ⇒ UNKNOWN（落进「可试」，计数挂在下面让人看见）。
        return "UNKNOWN", ("镜像里有 %d 组同内容源文件（共哈希 %d 个）—— 注入病灶时"
                           "**必须避开这些文件**，否则解题方拿另一份对比就能定位。"
                           "这不构成废线：实测 11 个超集镜像里 6 个（55%%）都有重复组，"
                           "分布 0,0,0,0,0,1,1,1,1,17,100" % (g, n))
    # **截断只会造假阴性。** 在样本里找到重复 ⇒ 重复确实存在（上面那一支不变）；
    # 在样本里没找到 ⇒ 只证明「前 N 个里没有」。实测 11 张里两张撞上限
    # （apache__artemis / apache__iceberg-python，files 恰好 5000），其中一张
    # groups=0 —— 那个「没有重复」是从截断的扫描里得出的，不能当结论。
    if d.get("capped"):
        return "UNKNOWN", ("只扫了前 %d 个源文件就撞上限了（没找到重复组，但那是"
                           "**下界**不是结论）—— 用 LOOM_DUP_MAX=<个数> 加大上限再探"
                           % n)
    return "OK", ("%d 个源文件里没有同内容的重复组（扫全了，没撞上限；实测基准率："
                  "11 个超集镜像里 5 个是这样）" % n)


CHECKS = {
    "eras_at_least": c_eras_at_least,
    "no_uninjected_copy": c_no_uninjected_copy,
    "version_pinnable_without_git": c_version_pinnable_without_git,
    "native_sources_nonzero": c_native_sources_nonzero,
    "not_jvm_only": c_not_jvm_only,
    "not_fully_vendored": c_not_fully_vendored,
    "locks_nonempty": c_locks_nonempty,
    "offline_build_cache": c_offline_build_cache,
    "module_graph_toolchain": c_module_graph_toolchain,
    "offline_target_set": c_offline_target_set,
    "checker_available": c_checker_available,
    "local_pipeline_driver": c_local_pipeline_driver,
    "unmeasured": c_unmeasured,
}


def load_adapters():
    out = {}
    adir = os.path.join(ROOT, "adapters")
    for d in sorted(os.listdir(adir)):
        p = os.path.join(adir, d, "ADAPTER.toml")
        if d == "TEMPLATE" or not os.path.exists(p):
            continue
        out[d] = tomllib.load(open(p, "rb"))
    return out


def route_one(cat, adapter, mat):
    """一个镜像对一个类的判决：(verdict, [每条要求的结论])。"""
    rows = []

    # 探针没输出 ⇒ 什么都不说。这是 prescreen 的纪律，照抄。
    # 单独一个状态 UNPROBED：它和 TRY 不是一回事 —— TRY 是「可查的都过了」，
    # 这个是「一条都没查过」。混在一起会让一个没探过的镜像看起来和查过的一样可试。
    if mat.get("probe_empty"):
        # 把原因说出来，别只说「没有输出」（issue #176）。
        #   124      timeout 把容器杀了 —— **我们的预算不够，不是料源的毛病**
        #   其它非 0  容器自己起不来 / bash 不在 / entrypoint 覆盖失败
        #   0        容器正常跑完却什么都没打印 —— 这才是料源属性
        #   键不在    旧版探针的记录，连退出码都没留
        _prc = mat.get("probe_rc")
        _perr = mat.get("probe_err")
        if _prc == 124:
            _why = ("探针的容器被 timeout 杀了（rc=124）—— 这是**我们的预算不够**，"
                    "不是这张镜像的毛病。用 LOOM_PROBE_TIMEOUT=<秒> 加大预算再探一次"
                    "（默认 180；实测热启动 3–17 秒/张，所以这多半是冷启动）")
        elif _prc:
            _why = ("探针的容器非正常退出（rc=%s）—— 起不来 / bash 不在 / entrypoint "
                    "覆盖失败都长这样%s" % (_prc, "：%s" % _perr if _perr else ""))
        elif _prc == 0:
            _why = ("探针的容器正常跑完却没有任何输出（rc=0）—— 这一条才是镜像属性，"
                    "不是仪器问题%s" % ("；stderr：%s" % _perr if _perr else ""))
        else:
            _why = "探针在这个镜像上没有输出，而且连退出码都没记（旧版探针的记录）"
        return "UNPROBED", [("probe", "UNKNOWN", _why)]

    # 事故换来的那两条优先，这个工具不许推翻它们。
    hard = prescreen.structural(mat, cat)
    if hard and hard[0] == "REJECT":
        return "REJECT", [("structural", "REJECT", hard[1])]
    if hard:
        rows.append(("structural", hard[0], hard[1]))

    # 通用废料闸门先跑（§4 的清单适用于十类全部）。
    # 它的 REJECT 和 structural 一样是决定性的：散文说「直接不能用」，这里就不许报可以试。
    for req in UNIVERSAL:
        fn = U_CHECKS.get(req["check"])
        v, msg = fn(mat, req) if fn else ("UNKNOWN", "认不出 check=%r" % req["check"])
        rows.append((req["id"], v, msg))
        if v == "REJECT":
            return "REJECT", rows

    reqs = (adapter.get("material") or {}).get("requires") or []
    for req in reqs:
        name = req.get("check")
        fn = CHECKS.get(name)
        if fn is None:
            rows.append((req.get("id", "?"), "UNKNOWN",
                         "声明了一个本工具不认识的 check=%r —— 补 CHECKS 或改声明" % name))
            continue
        v, msg = fn(mat, req)
        rows.append((req.get("id", name), v, msg))

    if not reqs:
        rows.append(("(本类无专属声明)", "UNKNOWN",
                     "这一类还没有把对输入的硬性要求写成 [[material.requires]] —— "
                     "散文在 docs/MATERIAL-REQUEST.md §3"))

    if any(v == "REJECT" for _, v, _ in rows):
        return "REJECT", rows
    if any(v == "UNKNOWN" for _, v, _ in rows):
        return "TRY", rows
    return "OK", rows


def upstream_repo(key, mat=None):
    """取上游仓名。**优先用 label，其次才解析镜像名。**

    镜像名的 `b2-<hash>-` 前缀和 `-fh8-<n>` 后缀是我们编的，
    `org.opencontainers.image.source` 是作者写的。实测只按镜像名解析时，
    同一个仓会在两种拼法下算成两个（97 个仓 vs label 口径的 89 个）。

    认不出的形状**原样返回** —— 猜不出来的时候不要瞎拆，
    把两个不同的仓并成一行比分开列更糟。
    """
    src = (mat or {}).get("source")
    if src:
        m = re.search(r"[:/]//?[^/]*/([^/]+)/([^/.\s]+)", str(src))
        if m:
            return (m.group(1) + "__" + m.group(2)).lower()
    m = re.match(r"^b2-[0-9a-f]{8,}-(.+?)-fh8(?:-\d+)?$", key)
    return m.group(1).lower() if m else key.lower()


def collapse_by_repo(out, cats, facts=None):
    """同一个上游仓的多个镜像合成一行：每一类取最好的那个判决。

    一个仓对某一类可用，只要它的**任何一个**镜像对那一类可用。
    记下是哪张镜像给出的 —— 否则「这个仓能用」是一句无法回查的话。
    """
    rank = {"OK": 3, "TRY": 2, "UNPROBED": 1, "REJECT": 0}
    merged = {}
    for key in sorted(out):
        r = upstream_repo(key, (facts or {}).get(key))
        slot = merged.setdefault(r, {})
        for cat in cats:
            cur = slot.get(cat)
            new = out[key][cat]
            if cur is None or rank.get(new["verdict"], 0) > rank.get(cur["verdict"], 0):
                # 派单要的是能 docker run 的那个引用，不是仓名。
                _img = ((facts or {}).get(key) or {}).get("image")
                slot[cat] = dict(new, best_from=key, best_image=_img)
    return merged


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--facts", required=True, help="probe_material.sh 量出来的 jsonl")
    ap.add_argument("--only", help="只看这一类")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--verbose", action="store_true", help="逐条要求都打印，不只打印判决")
    ap.add_argument("--by-repo", action="store_true",
                    help="同一个上游仓的多个阶段镜像合成一行，每类取最好的那个判决")
    ap.add_argument("--roster", action="store_true",
                    help="倒置成派单：按类列出可试的仓和要用的那张镜像")
    a = ap.parse_args()

    facts = prescreen.load_facts(a.facts)
    if not facts:
        print("读不到任何镜像事实：%s —— 先跑 tools/probe_material.sh" % a.facts, file=sys.stderr)
        return 2

    adapters = load_adapters()
    cats = [a.only] if a.only else sorted(adapters)
    missing = [c for c in cats if c not in adapters]
    if missing:
        print("没有这些类：%s" % ", ".join(missing), file=sys.stderr)
        return 2

    out = {}
    for repo, mat in sorted(facts.items()):
        out[repo] = {}
        for cat in cats:
            v, rows = route_one(cat, adapters[cat], mat)
            out[repo][cat] = {"verdict": v, "rows": [list(r) for r in rows]}

    if a.by_repo:
        _n_img = len(out)
        out = collapse_by_repo(out, cats, facts)
        print("%d 张镜像合成 %d 个上游仓（同一个仓的多个阶段取最好的那个判决）"
              % (_n_img, len(out)))

    if a.roster:
        # 可派 = TRY 或 OK。**UNPROBED 不算** —— 量不到既不是通过也不是不合格，
        # 把它放进派单等于拿没量到的东西开线。
        roster = {}
        for cat in cats:
            rows = []
            for key in sorted(out):
                d = out[key][cat]
                if d["verdict"] in ("TRY", "OK"):
                    rows.append({"repo": key,
                                 "verdict": d["verdict"],
                                 "image": d.get("best_image"),
                                 "from": d.get("best_from")})
            roster[cat] = rows
        if a.json:
            print(json.dumps(roster, ensure_ascii=False, indent=2))
            return 0
        _tot = len(out)
        for cat in cats:
            rows = roster[cat]
            print("\n%s  可派 %d / %d" % (cat, len(rows), _tot))
            for r in rows:
                print("  %-34s %-6s %s" % (r["repo"][:34], r["verdict"],
                                           r["image"] or "<这条记录没有 image 字段>"))
        print("\n可派 = TRY 或 OK。TRY 不是 OK —— 它是「可查的都过了，还有没量到的」，"
              "开线前要么补探针、要么认下那几条风险。")
        return 0

    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    tally = {"OK": 0, "REJECT": 0, "TRY": 0, "UNPROBED": 0}
    for repo in sorted(out):
        bad = [c for c in cats if out[repo][c]["verdict"] == "REJECT"]
        okc = [c for c in cats if out[repo][c]["verdict"] == "OK"]
        tryc = [c for c in cats if out[repo][c]["verdict"] == "TRY"]
        unp = [c for c in cats if out[repo][c]["verdict"] == "UNPROBED"]
        print("\n%s" % repo)
        if unp:
            print("  探针没量过这个镜像 —— 十类都说不了（先跑 tools/probe_material.sh）")
            tally["UNPROBED"] += len(unp)
            continue
        print("  废（别开线）：%s" % (", ".join(bad) or "（无）"))
        print("  可试：%s" % (", ".join(sorted(okc + tryc)) or "（无）"))
        for cat in cats:
            r = out[repo][cat]
            tally[r["verdict"]] += 1
            unmeas = [rid for rid, v, _ in r["rows"] if v == "UNKNOWN"]
            if a.verbose or r["verdict"] == "REJECT":
                note = ("，%d 条没量到：%s" % (len(unmeas), ",".join(unmeas))) if unmeas else "，无未测项"
                print("  %-20s %-7s%s" % (cat, r["verdict"], note))
                for rid, v, msg in r["rows"]:
                    if a.verbose or v == "REJECT":
                        print("      %-26s %-8s %s" % (rid, v, msg))

    n = len(out) * len(cats)
    # 标签要跟着它数的东西走：--by-repo 下这里是上游仓，不是镜像。
    _unit = "个上游仓" if a.by_repo else "个镜像"
    print("\n合计 %d %s × %d 类 = %d 个判决：REJECT %d / TRY %d / OK %d / 没探过 %d"
          % (len(out), _unit, len(cats), n, tally["REJECT"], tally["TRY"], tally["OK"], tally["UNPROBED"]))
    print("TRY 不是 OK —— 它是「可查的都过了，还有没量到的」。开线前要么补探针、要么认下那几条风险；")
    print("加 --verbose 看每个镜像每一类具体还差哪几条。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
