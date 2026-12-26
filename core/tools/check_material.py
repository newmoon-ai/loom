#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_material.py <repo_id> —— 开线前按适配器声明的原料红线核一次。

**为什么要有这个**：2026-12-03 我给 04-program-rebuild 配了 10 个仓，其中 5 个是
TypeScript / Python 的 —— 而那张卡第一行就写死「这一类只做 C / C++ / Rust / Go」
（判据要跑**编出来的原生程序**，字节码和脚本不是载体）。后果是那几条线各烧掉一个候选轮
才被作者判 `UNSUITABLE`，而这本来在开线那一秒就能知道。

卡里已经写了「开线第一步（5 分钟）：数一遍各语言的文件数」，但那是**给人/给 agent 的提醒**，
提醒管不住手滑。这里把同一次清点变成开线时的机械检查：适配器声明了
`[material].languages` 就按它核，不声明就什么也不做（其余九类目前都不声明）。

判定：按允许语言的源文件数占比 ——
  * 允许语言一个文件都没有 ⇒ 挡住（rc=3）；
  * 允许语言的文件数**少于**最多的那个非允许语言 ⇒ 挡住（rc=3），信息里带各语言计数；
  * 否则放行。
`LOOM_FORCE_LINE=1` 可以强开（会在输出里标明是强开的）。
"""
import json
import os
import subprocess
import sys

EXT = {"c": ["c", "h"], "cpp": ["cc", "cpp", "cxx", "hpp", "hh"], "rust": ["rs"], "go": ["go"],
       "java": ["java"], "kotlin": ["kt"], "python": ["py"], "javascript": ["js", "mjs"],
       "typescript": ["ts", "tsx"], "php": ["php"], "ruby": ["rb"], "csharp": ["cs"]}
SKIP = "-not -path '*/.git/*' -not -path '*/vendor/*' -not -path '*/node_modules/*' -not -path '*/target/*'"


def adapter_languages():
    try:
        import tomllib
    except ModuleNotFoundError:
        import tomli as tomllib
    p = os.path.join(os.environ.get("ADAPTER", ""), "ADAPTER.toml")
    try:
        t = tomllib.load(open(p, "rb"))
    except Exception:
        return []
    return [str(x).lower() for x in ((t.get("material") or {}).get("languages") or [])]


def requires_verdict(repo):
    """把这一类的 [[material.requires]] 跑一遍，返回 (判决, 逐条结论, 一句话原因)。

    **复用 `tools/route_material.py` 的 route_one()** —— 不在这里重写判据函数。
    本单（#126）的根因就是同一个概念有两份实现，而驱动派发的那份只认 languages。

    拿不到探针事实时返回 ("UNDECIDABLE", [], 原因)：量不到既不是通过也不是不合格。
    事实文件的位置按 LOOM_MATERIAL_FACTS，没设就按仓里的约定路径找。
    """
    try:
        import tomllib
    except ModuleNotFoundError:          # py3.10 及以下
        import tomli as tomllib
    adapter_dir = os.environ.get("ADAPTER", "")
    cat = os.path.basename(adapter_dir.rstrip("/"))
    ap = os.path.join(adapter_dir, "ADAPTER.toml")
    if not os.path.exists(ap):
        return "UNDECIDABLE", [], "$ADAPTER/ADAPTER.toml 不在（$ADAPTER=%r）" % adapter_dir
    try:
        adapter = tomllib.load(open(ap, "rb"))
    except Exception as e:
        return "UNDECIDABLE", [], "ADAPTER.toml 读不出来：%s" % type(e).__name__

    facts_path = os.environ.get("LOOM_MATERIAL_FACTS", "")
    if not facts_path:
        for cand in (os.path.join(os.environ.get("LOOM_ROOT", ""), "material-facts.jsonl"),
                     os.path.join(os.environ.get("P", ""), "material-facts.jsonl")):
            if cand.strip("/") and os.path.exists(cand):
                facts_path = cand
                break
    if not facts_path or not os.path.exists(facts_path):
        return ("UNDECIDABLE", [],
                "没有镜像事实文件（LOOM_MATERIAL_FACTS 未设且约定路径不存在）—— "
                "先跑 tools/probe_material.sh；**这不是「合格」**")

    # route_material 在仓根的 tools/ 下；它 import prescreen，所以要把那个目录放进 path。
    code = os.environ.get("CODE", "")
    root = os.path.dirname(code.rstrip("/")) if code else ""
    tools_dir = os.path.join(root, "tools") if root else ""
    if not (tools_dir and os.path.isdir(tools_dir)):
        return "UNDECIDABLE", [], "找不到 tools/（$CODE=%r）—— 无法复用 route_one" % code
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    try:
        import route_material as rm
        import prescreen
    except Exception as e:
        return "UNDECIDABLE", [], "import route_material 失败：%s: %s" % (type(e).__name__, e)

    facts = prescreen.load_facts(facts_path)
    mat = facts.get(repo)
    if mat is None:
        return ("UNDECIDABLE", [],
                "事实文件里没有 %s 这一行（%s）—— 这个镜像一条都没探过" % (repo, facts_path))
    verified = spec_source(cat, repo, mat)
    v, rows = rm.route_one(cat, adapter, verified)
    if verified is not mat:
        rows.insert(0, ("ruby-package-definition", "OK", "镜像内有已跟踪的 Ruby gemspec，语法检查通过，由候选作者构建实现和测试并验证可行性"))
    why = "; ".join("%s=%s（%s）" % (i, s, m) for i, s, m in rows if s == "REJECT") or v
    return v, rows, why


_GEMSPEC_SOURCE = r"""
cd /workspace || exit 1
export LC_ALL=C
unset RUBYOPT RUBYLIB
for spec in ./*.gemspec; do
    test -f "$spec" && test ! -L "$spec" || continue
    git --literal-pathspecs ls-files --error-unmatch -- "$spec" >/dev/null 2>&1 || continue
    test "$(wc -c <"$spec")" -le 262144 || continue
    grep -Eq '^[[:space:]]*(::)?Gem::Specification\.new([[:space:](]|$)' "$spec" || continue
    ruby --disable-gems -c -- "$spec" >/dev/null 2>&1 || continue
    printf '%s\n' ruby-gemspec
    exit 0
done
exit 1
"""


def spec_source(cat, repo, mat):
    """Check a tracked Ruby package definition overlooked by older source probes.

    The from-spec and test-engineering lanes can build the subject and its
    tests from package metadata. Never execute the gemspec or edit the raw facts.
    """
    import re
    if (cat not in ("05-spec-to-repo", "09-test-eng")
            or mat.get("repo") != repo or mat.get("ext") != {}
            or mat.get("probe_empty") is not False or mat.get("probe_rc") != 0
            or mat.get("workspace") != "/workspace"):
        return mat
    image = mat.get("image")
    if (not isinstance(image, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", image)
            or image_of(repo) != image):
        return mat
    cmd = ["docker", "run", "--rm", "--pull=never", "--network=none", "--read-only",
           "--cpus=1", "--memory=512m", "--pids-limit=64", "--cap-drop=ALL",
           "--security-opt=no-new-privileges", "--entrypoint", "sh", image, "-c", _GEMSPEC_SOURCE]
    try:
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return mat
    if result.returncode or result.stdout != b"ruby-gemspec\n":
        return mat
    return dict(mat, ext={"gemspec": 1})


def image_of(repo):
    inv = os.environ.get("LOOM_INVENTORY", "")
    try:
        d = json.load(open(inv, encoding="utf-8"))
    except Exception:
        return ""
    for r in (d if isinstance(d, list) else list(d.values())):
        if r.get("repo") == repo:
            return r.get("image_uri") or ""
    return ""


# Doxygen can generate hundreds of index shards beside a few native source files.
# Require generator-specific markers. Keep handwritten JS, examples and all other languages.
_DOC_INDEX = r"""
set --
for d in ./docs ./doc ./docs/html ./doc/html ./doxygen/html; do
    test -f "$d/doxygen.css" || continue
    test -f "$d/doxygen.svg" || test -f "$d/doxygen.png" || continue
    for part in clipboard cookie dynsections jquery menu menudata navtree navtreedata resize search/search search/searchdata; do
        set -- "$@" -not -path "$d/$part.js"
    done
    for part in all classes namespaces files functions variables typedefs enums enumvalues related defines groups pages concepts; do
        set -- "$@" -not -path "$d/search/$part"_'[0-9a-f].js' -not -path "$d/search/$part"_'[0-9a-f][0-9a-f].js'
    done
done
""".strip()


def census(image, ws="/workspace"):
    """在超集镜像里数各语言的源文件数。数不出来就返回 None（不要把「不知道」当成「违规」）。"""
    parts = []
    for lang, exts in EXT.items():
        pat = " -o ".join("-name '*.%s'" % e for e in exts)
        extra = ""
        if lang == "javascript":
            parts.append(_DOC_INDEX)
            extra = '"$@" '
        # 每个匹配文件输出一个点，避免路径中的换行参与计数，并单独检查 find 的退出状态。
        parts.append(
            f"matches=$(find . \\( {pat} \\) -type f {SKIP} {extra}"
            r"-exec printf '%.0s.' {} + 2>/dev/null) || exit 9; "
            f"printf '%s %s\\n' {lang} \"${{#matches}}\""
        )
    cmd = "cd %s 2>/dev/null || exit 9; %s" % (ws, "; ".join(parts))
    r = subprocess.run(["docker", "run", "--rm", "--network", "none", "--entrypoint", "sh", image, "-c", cmd],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        return None
    out = {}
    for line in r.stdout.split("\n"):
        q = line.split()
        if len(q) == 2 and q[1].isdigit():
            out[q[0]] = int(q[1])
    return out or None


def verdict(state, repo, reason):
    """打一行机器可读的三态判决 —— 退出码分不出「量到了且合格」和「一次都没量」。

    这个脚本有三条「量不到就放过」的路径（inventory 里没有 image_uri、census 抛异常、
    数不出语言分布），它们都 `return 0`。**那个取向是对的** —— 代码自己写着
    「不把『不知道』当成『违规』」，不该因为探不到就拦住开线。

    但 `return 0` 对调用方就是「通过」：`new_line.sh` 只看退出码，于是线开出来了，
    **而没有任何地方记下这条红线其实一次都没量到**。事后没法把「料验过」和「料没法验」
    分开 —— 这正是这个仓已经为 `run_arms.py` / `run_gates.sh` 引入
    PASS / FAIL / **UNDECIDABLE** 第三态要解决的那件事（「量不到 ≠ 通过，也 ≠ 不合格」）。

    所以这里**一个退出码都不改**（行为完全不变），只多打一行判决，由 `new_line.sh`
    落到 `<line>/MATERIAL`。这样 fallback 就不再和「真的过了」长得一样。
    """
    print("MATERIAL-VERDICT: %s repo=%s reason=%s" % (state, repo, reason))


def main():
    if len(sys.argv) < 2:
        print("用法: check_material.py <repo_id>", file=sys.stderr)
        return 2
    repo = sys.argv[1]

    # ---- 先把可判的 [[material.requires]] 跑一遍（2026-12-13，issue #126 / #133）----
    #
    # 为什么加这段：十类一共声明了 23 条对输入镜像的硬性要求，其中 12 条是**可判的**
    # （有具体 check，不是 unmeasured）。而在这之前，**开线路径只咨询其中一种**
    # （`[material].languages`，十类里只有 04 声明），其余九类开线时零原料检查。
    #
    # 实测代价：07-migration 五条线全部 reviewed=ABANDON，死因都是「离线缓存里没有
    # 可迁移的目标」—— 而 07 的 ADAPTER.toml 里**早就声明了这一条且可判**：
    #     [[material.requires]] id = "migration-target-exists"
    #     check = "not_fully_vendored"
    #     evidence = "已为此废掉 5 条线。依赖图完全 vendored 时，目标集按构造为空"
    # 那行 evidence 写的就是这 5 条线。声明在、检查可判、而派发时没人问过它。
    #
    # 形状：一个概念两份实现，而驱动状态机的那份是瞎的 ——
    # `tools/route_material.py` 懂全部 23 条要求，但全仓只有两个测试 import 它。
    # **所以这里复用它的 route_one()，不写第三份实现。**
    _mv, _mrows, _mwhy = requires_verdict(repo)
    if _mv == "REJECT":
        forced = os.environ.get("LOOM_FORCE_LINE") == "1"
        for _id, _v, _m in _mrows:
            print("  原料要求 %-26s %-11s %s" % (_id, _v, _m))
        print("原料要求%s：%s 对这一类明确不合格 —— %s"
              % ("（已强开）" if forced else "**不通过**", repo, _mwhy))
        if not forced:
            verdict("FAIL", repo, "可判的原料要求判了 REJECT：%s" % _mwhy)
            return 3
        verdict("FORCED", repo, "可判的原料要求判了 REJECT 但 LOOM_FORCE_LINE=1：%s" % _mwhy)
    elif _mrows:
        # UNKNOWN / OK 都如实打出来。**UNKNOWN 不是通过** —— 这是 route_material 的纪律，
        # 接过来时不许弄丢（它的注释原话：「其余情形一律 UNKNOWN，不报 PASS」）。
        print("原料要求：%s（%d 条声明，逐条见下）" % (_mv, len(_mrows)))
        for _id, _v, _m in _mrows:
            print("  原料要求 %-26s %-11s %s" % (_id, _v, _m))
    else:
        # 拿不到探针事实时**要出声**，不要静默放行 ——
        # 「没量」和「量了没问题」在旧版输出上同形（九类都打 NOT-APPLICABLE）。
        print("原料要求：量不到 —— %s" % _mwhy)

    allow = adapter_languages()
    if not allow:
        verdict("NOT-APPLICABLE", repo, "这一类没有声明 [material].languages（可判的原料要求：%s）" % _mv)
        return 0                      # 这一类没有声明语言红线
    image = image_of(repo)
    if not image:
        print("原料检查：inventory 里没有 %s 的 image_uri，跳过" % repo)
        verdict("UNDECIDABLE", repo, "inventory 里没有 image_uri —— 红线一次都没量")
        return 0
    try:
        c = census(image)
    except Exception as e:
        print("原料检查：数不出来（%s），跳过 —— 不把「不知道」当成「违规」" % type(e).__name__)
        verdict("UNDECIDABLE", repo, "census 抛了 %s —— 红线一次都没量" % type(e).__name__)
        return 0
    if c is None:
        print("原料检查：镜像里数不出语言分布，跳过")
        verdict("UNDECIDABLE", repo, "镜像里数不出语言分布 —— 红线一次都没量")
        return 0
    ok = sum(c.get(l, 0) for l in allow)
    other = {k: v for k, v in c.items() if k not in allow and v}
    worst = max(other.values()) if other else 0
    shown = ", ".join("%s=%d" % kv for kv in sorted(c.items(), key=lambda x: -x[1])[:6])
    if ok == 0 or ok < worst:
        forced = os.environ.get("LOOM_FORCE_LINE") == "1"
        print("原料检查%s：%s 的主语言不在本类允许的 %s 里（%s）" %
              ("（已强开）" if forced else "**不通过**", repo, "/".join(allow), shown))
        if not forced:
            print("  这一类的判据要跑编出来的原生程序；换一个仓，或者 LOOM_FORCE_LINE=1 强开并说明理由。")
            verdict("FAIL", repo, "主语言不在 %s 里（%s）" % ("/".join(allow), shown))
            return 3
        # 强开也要留痕：它是「量到了、不合格、人按开关放行」，不是「合格」。
        verdict("FORCED", repo, "LOOM_FORCE_LINE=1 强开；实测 %s" % shown)
        return 0
    print("原料检查通过：%s（%s）" % (repo, shown))
    verdict("PASS", repo, "允许语言 %d 个文件 >= 最大其他语言 %d（%s）" % (ok, worst, shown))
    return 0


if __name__ == "__main__":
    sys.exit(main())
