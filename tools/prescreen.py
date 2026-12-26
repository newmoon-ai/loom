#!/usr/bin/env python3
"""prescreen.py --pool <超集池根> [--out prescreen.jsonl] [--only <类>] [--limit N]

**在开线之前**，用盘上已有的记录便宜地筛掉不可能过门槛的原料。

为什么需要它：实测一条线的候选第一轮要跑 8 小时（224 个 turn）。而第一批 39 条线里有 8 条
在烧完那 8 小时之后以 ABANDON / UNSUITABLE 结束，判决理由全都是**原料的结构性事实**，
比如「上游套件只有 26 个可寻址测试节点，05 类的硬门是 80」。这类事实**不需要 agent 去发现** ——
repo2env 建环境的时候就量过了，数就躺在证据包里。所以这一步把 8 小时的死胡同变成几秒的否决。

**2026-11-26 的更正 —— 这个工具最初是按一个错误的前提建的。**
第一版拿每类 `quality.toml` 的 `min_*` 去卡上游套件的规模，把不达标的仓报成 `REJECT`。
那是把门槛当成了**挑原料的入场券**，而门槛其实是**作者要构造出来的目标**：
判据、用例、分支、样本、变异体都是作者造的，上游当年写了多少测试和这道题该有多大无关
（见 `docs/CATEGORIES.md`「判据可以是合成的」）。按那个前提，本工具对 05 类报了 72 个 REJECT，
其中绝大多数只是「上游套件小」—— 全是误判，而且已经让 3 条线白烧了 8 小时。

所以现在它**只报一件事**：这个仓的环境**有没有被量过、量下来是不是能跑**。
规模数字照样打出来，但那是**信息**（告诉作者大概要构造多少），不是闸门。

它读什么：每个仓的 `records/evidence-bundle.tar.gz` 里两个 JSON（流式取，不解整包）
  - `post-stage/final-measurement.json` → `per_probe[].tests_total / tests_passed / kind / status`
  - `contracts/spec.json`               → `repo.url / repo.commit`、探针命令
加上池里的 `inventory.json`（归档大小）。

**它只用来拒绝，不用来接受。** 两个原因：
  1. 这些数是 repo2env 量的，不是我们量的 —— 作者和复核方仍然要在镜像里自己重跑三次；
  2. 有些门槛（单函数占比、剔除比例、私有面、大数据表占比）盘上的记录里根本没有，
     只能进镜像才知道。拿不到的东西一律报 UNKNOWN，**不许**用「没发现问题」冒充「合格」。

所以结论只有两种，而且**与类别无关**（门槛是构造目标，不是筛选条件）：
  OK      环境被量过、测试类探针跑过 —— 可以开线
  NODATA  没有有效测量（`valid=null`，或一条测试类探针都没跑成）—— 先去把原料修好

另外打一列「上游套件规模」：它只是提示作者「要构造多少」。**小不是毛病。**

退出码：0 正常。
"""
import argparse
import glob
import json
import os
import sys
import tarfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WANT = ("post-stage/final-measurement.json", "contracts/spec.json")



def read_bundle(eb):
    got = {}
    try:
        with tarfile.open(eb, "r:gz") as tf:
            for m in tf:
                name = m.name.lstrip("./")
                if name in WANT and m.isfile():
                    got[name] = json.load(tf.extractfile(m))
                    if len(got) == len(WANT):
                        break
    except Exception as e:
        return None, "%s: %s" % (type(e).__name__, e)
    return got, None


def facts(repo, eb, inv):
    got, err = read_bundle(eb)
    if err:
        return {"repo": repo, "error": err}
    fm = got.get("post-stage/final-measurement.json") or {}
    sp = got.get("contracts/spec.json") or {}
    probes = [p for p in (fm.get("per_probe") or []) if isinstance(p, dict)]

    # 权威套件 = kind 为 official_test 的探针里**通过**且报了用例数的那个，取最大。
    # 为什么要「通过」：如果原实现上套件自己都不绿，按通过比例判分这件事就没有分母可言。
    suite_total = 0
    suite_probe = ""
    green_suite = False
    any_test_probe = False
    for p in probes:
        if p.get("kind") in ("official_test", "ci_subset"):
            any_test_probe = True
            if p.get("status") == "passed":
                if p.get("kind") == "official_test":
                    green_suite = True
                n = p.get("tests_total") or 0
                if n > suite_total:
                    suite_total, suite_probe = n, p.get("id") or ""
    # 有数但一条都没过的套件单独记下来：这不是「小」，是「坏」
    broken = [(p.get("id"), p.get("tests_total"), p.get("tests_passed"))
              for p in probes
              if p.get("kind") in ("official_test", "ci_subset") and p.get("status") != "passed"
              and (p.get("tests_total") or 0) > 0]

    r = {
        "repo": repo,
        "url": ((sp.get("repo") or {}).get("url") or ""),
        "commit": ((sp.get("repo") or {}).get("commit") or "")[:12],
        "r2e_score": fm.get("score"),
        "r2e_valid": fm.get("valid"),
        "bytes": inv.get("bytes"),
        "n_probes": len(probes),
        "suite_total": suite_total or None,
        "suite_probe": suite_probe,
        "green_official_suite": green_suite,
        "has_test_probe": any_test_probe,
        "broken_suites": broken,
        "operability": fm.get("operability") or {},
    }
    return r


def verdicts(f, quality):
    """一个仓一个结论，**不按类别分**。

    门槛是作者的构造目标，不是原料的入场券 —— 所以这里不碰 `quality.toml`。
    留下 `quality` 这个参数只是为了让调用方不必改；它现在只用来数一下有几个类别。
    """
    if f.get("error"):
        return ("NODATA", "读不到证据包：%s" % f["error"][:60])
    if not f.get("r2e_valid"):
        return ("NODATA", "repo2env 没留下有效测量（valid=%s）——这个仓的环境没被量过"
                % f.get("r2e_valid"))
    if not f.get("has_test_probe"):
        return ("NODATA", "一条测试类探针都没跑成 —— 不知道这个环境里测试能不能跑")
    note = "套件 %s 用例" % (f.get("suite_total") or "未记")
    if not f.get("green_official_suite"):
        bad = ", ".join("%s(%s/%s)" % b for b in (f.get("broken_suites") or [])[:2])
        note += "；原实现上权威套件不绿（%s）—— 按上游套件判分这条路走不通，" % (bad or "没有通过的 official_test 探针")
        note += "自己造判据仍然可以"
    return ("OK", note)


# ---------------------------------------------------------------- 按类的「载体」规则
# 上面那段更正说的是**规模**：上游套件多大和这道题该有多大无关，所以不许拿规模拒绝。
# 这一段是另一件事：**载体**。有些类要求原料里存在某个东西，不存在就不是难度问题、是无解 ——
# 这种必须拒，而且要在开线之前拒。
#
# 每一条都来自实测的 ABANDON（作者判 UNSUITABLE、复核方独立复现同意），不是推想：
#
#   04-program-rebuild  judge 要跑**编出来的原生程序**。2026-11-28 04/apache__artemis：
#                       5117 个 `.java`、**0 个** C/C++/Rust/Go/Zig 源，镜像里也没有 native 工具链；
#                       字节码必须由 JVM 进程读取 —— 载体不存在。烧了约 5 小时才得出这个结论。
#                       注意这条**只对 04 致命**：同一批 JVM 原料上，06（重构）、08（CI 闸门）、
#                       10（离线构建 Maven）都成立，别顺手把它们一起拒了。
#
#   07-migration        要「换掉一个库」，所以必须存在一个**离线可得、且不在当前依赖图里**的目标。
#                       2026-11-28 07 的三条（upgit / aiac / torrent-file-editor）全是同一个死因：
#                       vendor 目录 == lock 图本身，每个候选目标都已经是传递依赖，
#                       唯一能动的同 crate 升级只改 2 个清单文件、源码 0 行变化、测试 30/30 全过。
#                       但「完全 vendored」只是**强烈怀疑**不是证明（镜像里可能另装了库），
#                       所以这里只给 WARN + 一条几分钟能跑完的先验命令，不拒绝 ——
#                       宁可多花几分钟，也不要重犯前面那次「按错误前提批量 REJECT」。
# 2026-11-28 用户裁定：**04 只做那四个编译型语言 —— C / C++ / Rust / Go。**
# 所以这里有两个不同口径，别混：
#   * **选料口径**（`prefer_for_04`）：主语言必须是四语言之一。实测 88 个仓里 72 个满足。
#     开新线时按这个挑 —— 这是用户那条裁定的落地。
#   * **硬拒口径**（下面的 STRUCTURAL）：只拒**明显无解**的。为什么不直接拿选料口径当闸门：
#     实测 `plummerssoftwarellc__primes` 的 C 只占 4%（133/3273，那是个多语言实现集），
#     而它**现在有一条活着的 04 线、oracle 臂 1.0、216 个用例通过** ——
#     按占比拒会把一个已经在产出的材料拒掉。这正是本文件开头那次「按错误前提批量 REJECT」的同族错误。
#     同理 `>=20 个原生文件` 这种绝对门槛也误杀：`opsengine__cpulimit` 只有 13 个 `.c`，
#     纯 C 小程序恰恰是 04 最理想的材料。
#   所以闸门只拒两种：四语言文件数为 0；或者四语言只占不到 2% 且主语言不属四语言。
FOUR = {"c": "C", "h": "C", "cc": "C++", "cpp": "C++", "cxx": "C++", "hpp": "C++",
        "rs": "Rust", "go": "Go"}
OTHERLANG = {"java": "Java", "kt": "Kotlin", "py": "Python", "js": "JS", "ts": "TS",
             "rb": "Ruby", "gemspec": "Ruby", "php": "PHP", "cs": "C#", "swift": "Swift", "m": "ObjC", "mm": "ObjC"}
FOUR_NAMES = ("C", "C++", "Rust", "Go")


def lang_profile(ext):
    """按语言归并文件数。返回 (主语言, 四语言文件数, 全部源文件数, 各语言计数)。

    注意一个已知的测量噪声：`probe_material.sh` 数的是工作区里的全部源文件，
    vendored 依赖会把计数抬上去（实测 `ad-si__transity` 有 1874 个 `.rs`，它其实是个 JS 项目）。
    探针已经排除常见的 vendor 目录，但别把这些数字当成「项目自己写了多少代码」。
    """
    agg = {}
    for e, n in (ext or {}).items():
        g = FOUR.get(e) or OTHERLANG.get(e)
        if g:
            agg[g] = agg.get(g, 0) + n
    if not agg:
        return None, 0, 0, agg
    top = max(agg, key=lambda k: agg[k])
    four = sum(n for g, n in agg.items() if g in FOUR_NAMES)
    return top, four, sum(agg.values()), agg


def prefer_for_04(mat):
    """选料口径：主语言是 C / C++ / Rust / Go 才给 04 开线。"""
    if not mat or mat.get("probe_empty"):
        return False
    top, _four, _tot, _agg = lang_profile(mat.get("ext"))
    return top in FOUR_NAMES


def _r04(m):
    if m.get("probe_empty"):
        return None
    top, four, tot, agg = lang_profile(m.get("ext"))
    share = four / tot if tot else 0.0
    brief = ", ".join("%s=%d" % kv for kv in sorted(agg.items(), key=lambda kv: -kv[1])[:3])
    if four == 0:
        return ("REJECT", "一个 C/C++/Rust/Go 源文件都没有（%s）—— 04 的判据要跑编出来的原生程序，"
                          "字节码和脚本不是载体" % brief)
    if share < 0.02 and top not in FOUR_NAMES:
        return ("REJECT", "四语言只占 %.1f%%（%d/%d，主语言 %s：%s）—— 原生部分是附带的，撑不起一道重建题"
                % (share * 100, four, tot, top, brief))
    if top not in FOUR_NAMES:
        return ("WARN", "主语言是 %s，四语言占 %.0f%%（%s）—— 能用但不优先；"
                        "题目必须落在那部分原生代码上，别碰主语言那一侧" % (top, share * 100, brief))
    return None


STRUCTURAL = {
    "04-program-rebuild": _r04,
    "07-migration": lambda m: (
        ("WARN", "依赖图看起来完全 vendored（lock %s + vendor %s）—— 迁移目标很可能不存在。"
                 "开线后**第一步**先证明目标存在（几分钟），别先去设计题目："
                 "列出镜像里离线可得的库，减掉 lock 图里已有的，剩下的才是候选"
         % (",".join(m.get("locks", [])[:3]) or "无", ",".join(m.get("vendor", {})) or "无"))
        if m.get("fully_vendored") else None),
}


def structural(mat, cat):
    """按类的载体规则。mat 是 probe_material.sh 量出来的一行；没量过就什么都不说。"""
    if not mat or cat not in STRUCTURAL:
        return None
    return STRUCTURAL[cat](mat)


def load_facts(path):
    """probe_material.sh 的 jsonl：{repo: 事实}。读不到就返回空 —— 没量过不等于合格，
    但也不等于不合格，所以调用方该照「没这条信息」处理，不要当成 OK。"""
    out = {}
    if not path:
        return out
    try:
        for line in open(path):
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            if d.get("repo"):
                out[d["repo"]] = d
    except Exception:
        return out
    return out


def load_quality():
    try:
        import tomllib
    except ModuleNotFoundError:                     # py<3.11
        import tomli as tomllib                     # noqa
    q = {}
    for d in sorted(os.listdir(os.path.join(ROOT, "adapters"))):
        if d == "TEMPLATE":
            continue
        p = os.path.join(ROOT, "adapters", d, "quality.toml")
        m = os.path.join(ROOT, "adapters", d, "ADAPTER.toml")
        if not os.path.exists(p):
            continue
        vals = dict((tomllib.load(open(p, "rb")).get("quality") or {}))
        if os.path.exists(m):
            jt = (tomllib.load(open(m, "rb")) or {}).get("judge")
            vals["_ratio"] = (jt == "ratio")
        q[d] = vals
    return q


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pool", required=True)
    ap.add_argument("--out", default="prescreen.jsonl")
    ap.add_argument("--only", default="", help="只看某一类（子串匹配）")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--facts", default="",
                    help="probe_material.sh 量出来的 jsonl；有它才能跑按类的载体规则")
    a = ap.parse_args()

    quality = load_quality()
    if a.only:
        quality = {k: v for k, v in quality.items() if a.only in k}
    if not quality:
        sys.exit("没有找到任何 quality.toml")

    inv = {}
    ip = os.path.join(a.pool, "inventory.json")
    if os.path.exists(ip):
        try:
            data = json.load(open(ip))
            rows = data if isinstance(data, list) else data.get("repos") or []
            for r in rows:
                inv[(r.get("repo") or "")] = r
        except Exception:
            for ln in open(ip):
                try:
                    r = json.loads(ln)
                    inv[(r.get("repo") or "")] = r
                except Exception:
                    pass

    ebs = sorted(glob.glob(os.path.join(a.pool, "*", "*", "records", "evidence-bundle.tar.gz")))
    if a.limit:
        ebs = ebs[:a.limit]
    print("池里 %d 个仓的证据包，类别 %d 个\n" % (len(ebs), len(quality)))

    mats = load_facts(a.facts)
    # 载体规则只在指定了类别时跑：它按类拒绝，不指定类就不知道拿哪一条去卡。
    cat = ""
    if a.facts:
        cats = sorted(quality)
        if len(cats) == 1:
            cat = cats[0]
        else:
            print("给了 --facts 但类别有 %d 个 —— 载体规则要配 --only <类> 才跑\n" % len(cats))
    if a.facts and not mats:
        print("⚠ --facts 指向的文件读不出任何一行 —— 载体规则这一轮没有生效\n")

    tally = {"OK": 0, "NODATA": 0, "REJECT": 0, "WARN": 0}
    rows = []
    sizes = []
    for eb in ebs:
        repo = os.path.relpath(eb, a.pool).split(os.sep)[0]
        f = facts(repo, eb, inv.get(repo, {}))
        k, why = verdicts(f, quality)
        st = structural(mats.get(repo), cat) if cat else None
        if st:
            # 载体不存在 → 覆盖掉环境侧的结论（环境再好也无解）；WARN 只附加，不改结论。
            if st[0] == "REJECT":
                k, why = st[0], "%s（%s）" % (st[1], cat)
            else:
                why = "%s ｜ %s：%s" % (why, st[0], st[1])
                f["structural_warn"] = st[1]
        tally[k] = tally.get(k, 0) + 1
        f["verdict"] = {"verdict": k, "why": why}
        rows.append(f)
        if f.get("suite_total"):
            sizes.append(f["suite_total"])
        print("%-46s %-7s 套件=%-6s score=%-4s %s"
              % (repo[:46], k, f.get("suite_total") or "-", f.get("r2e_score"), why[:70]))

    with open(a.out, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    print("\n可以开线 %d / 没有有效测量 %d（共 %d 个仓）"
          % (tally["OK"], tally["NODATA"], len(rows)))
    if sizes:
        sizes.sort()
        print("上游套件规模（只是提示作者要构造多少，**小不是毛病**）："
              "中位 %d，p25 %d，p75 %d，最小 %d，最大 %d"
              % (sizes[len(sizes) // 2], sizes[len(sizes) // 4], sizes[3 * len(sizes) // 4],
                 sizes[0], sizes[-1]))
    print("写了 %s（%d 行）" % (a.out, len(rows)))
    print("\n这个工具**不按类别筛**。门槛（最少用例/分支/函数数、冻结分母）是作者要构造出来的目标，"
          "不是原料的入场券 —— 判据、用例、样本、变异体都是作者造的。"
          "\n它只回答一件事：这个仓的环境有没有被量过、量下来能不能跑。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
