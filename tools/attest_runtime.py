# -*- coding: utf-8 -*-
"""把「跑着的那棵树」和「某个凭据所认证的树」对上 —— 逐文件，带三态判词。

为什么要有它（issue #143）：`gates-V<N>` 这类凭据描述的是**本仓某个提交**上
七道闸门的结果。看板、巡检报告、以及我向用户的汇报，描述的是 **155 那棵运行时
树**。两者之间此前**没有任何一条断言**把它们连起来。

于是「修复已落地」和「修复在生产中生效」长得一模一样。实测过的后果：V52–V58
七个补丁全在 main 上，七个关键文件里**六个**与 155 的运行时树不一致，而 28 道
已交付的 task 是前 V52 的引擎产的 —— 这件事在被量出来之前，没有任何东西会说。

这个工具只做一件事：**说出被测的是哪棵树、对照的是哪个 ref、逐文件结论是什么**。
它不修复任何东西，也不替换任何文件。

判词三态（照本仓的约定，「量不到 ≠ 通过，也 ≠ 不合格」）：

* `PASS`         —— 所有被比对的文件逐字节一致，且没有一个读不到。
* `FAIL`         —— 至少一个文件内容不同、或运行时树里缺了它。
* `UNDECIDABLE`  —— 有文件读不到（权限、路径、ref 取不出），**无法**判断。
                    它不会被算成一致，也不会被算成不一致。

退出码：`0`=PASS，`3`=FAIL，`2`=UNDECIDABLE，`1`=用法/环境错误。
把 FAIL 和 UNDECIDABLE 分到不同的码上，是因为调用方对它们的处置不一样：
前者要升级代码，后者要先修仪器。
"""

import argparse
import hashlib
import os
import subprocess
import sys

DEFAULT_PREFIXES = ("core", "adapters", "tools")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _git(repo, *args):
    """在 repo 里跑 git，返回 (rc, stdout_bytes, stderr_text)。"""
    p = subprocess.run(["git", "-C", repo] + list(args),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace").strip()


def tracked_files(repo, ref, prefixes):
    """列出 ref 上这些前缀下被跟踪的文件。拿不到就抛 RuntimeError。"""
    rc, out, err = _git(repo, "ls-tree", "-r", "--name-only", ref, "--", *prefixes)
    if rc != 0:
        raise RuntimeError("列不出 %s 上的文件：%s" % (ref, err or "git ls-tree 失败"))
    names = [n for n in out.decode("utf-8", "replace").split("\n") if n.strip()]
    if not names:
        # 空结果先证明查询有效 —— 前缀打错时的外观和「真的没有文件」一样
        raise RuntimeError(
            "%s 上这些前缀下一个被跟踪的文件都没有：%s —— "
            "先确认前缀拼对了，空结果不等于不存在" % (ref, ", ".join(prefixes)))
    return names


def ref_blob(repo, ref, path):
    rc, out, err = _git(repo, "show", "%s:%s" % (ref, path))
    if rc != 0:
        return None, (err or "git show 失败")
    return out, None


def runtime_blob(tree, path):
    full = os.path.join(tree, path)
    if not os.path.exists(full):
        return None, "运行时树里没有这个文件"
    if os.path.isdir(full):
        return None, "运行时树里它是个目录"
    try:
        with open(full, "rb") as fh:
            return fh.read(), None
    except OSError as e:
        return None, "读不了：%s" % e


def emit_manifest(repo, ref, prefixes):
    """产出一份清单：`<sha256>  <path>`，外加两行以 `#` 开头的头部。

    第一次真用这个工具时暴露的缺陷：它原先要求仓和运行时树在**同一台机**，
    而真实场景里出题机（155）和仓（156）是两台。正确的形状是**让凭据旅行，
    不是让树旅行** —— 清单只有几 KB，而树有几百 MB。

    头部必须带 ref 和它的提交：一份不说自己来自哪个提交的清单，和一份真清单
    外观相同。
    """
    names = tracked_files(repo, ref, prefixes)
    # `rev-parse <tag>` 给的是 **annotated tag 对象**的 sha，不是提交的。
    # `gates-V58` 曾因此被记成 009d066c（tag 对象）而不是 fc326c1（提交）——
    # 一份点名了错误对象的凭据，正是这个工具该防的东西。`^{commit}` 做解引用。
    rc, out, _ = _git(repo, "rev-parse", ref + "^{commit}")
    ref_sha = out.decode().strip() if rc == 0 else "?"
    lines = ["# ref=%s commit=%s" % (ref, ref_sha),
             "# prefixes=%s files=%d" % (",".join(prefixes), len(names))]
    missing = []
    for path in names:
        blob, err = ref_blob(repo, ref, path)
        if blob is None:
            missing.append((path, err))
            continue
        lines.append("%s  %s" % (_sha(blob), path))
    if missing:
        # 不许产出一份悄悄缺了条目的清单 —— 那会让后续比对把缺失当成「没这个文件」
        raise RuntimeError("有 %d 个文件在 %s 上取不出，清单不完整，拒绝产出：%s"
                           % (len(missing), ref, missing[0][0]))
    return "\n".join(lines) + "\n", ref_sha


def read_manifest(path):
    """读清单，返回 (entries, header)。格式不对就抛 RuntimeError。"""
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
    except OSError as e:
        raise RuntimeError("读不了清单 %s：%s" % (path, e))
    entries, header = {}, {}
    for ln in raw.split("\n"):
        ln = ln.strip()
        if not ln:
            continue
        if ln.startswith("#"):
            for kv in ln.lstrip("#").split():
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    header[k] = v
            continue
        parts = ln.split("  ", 1)
        if len(parts) != 2 or len(parts[0]) != 64:
            raise RuntimeError("清单里有读不懂的行：%r" % ln[:60])
        entries[parts[1]] = parts[0]
    if not entries:
        raise RuntimeError(
            "清单 %s 里一个条目都没有 —— 空清单会让任何树都「全都一致」，拒绝使用" % path)
    return entries, header


def attest_manifest(manifest_path, tree, show_same=False):
    """拿一份清单判一棵树 —— 不需要 git，也不需要仓在同一台机。"""
    entries, header = read_manifest(manifest_path)
    rows = []
    counts = {"SAME": 0, "DIFFERS": 0, "MISSING": 0, "UNREADABLE": 0}
    for path in sorted(entries):
        want = entries[path]
        tb, terr = runtime_blob(tree, path)
        if tb is None:
            kind = "MISSING" if terr == "运行时树里没有这个文件" else "UNREADABLE"
            rows.append((path, kind, terr))
            counts[kind] += 1
            continue
        got = _sha(tb)
        if got == want:
            counts["SAME"] += 1
            if show_same:
                rows.append((path, "SAME", got[:12]))
        else:
            counts["DIFFERS"] += 1
            rows.append((path, "DIFFERS", "清单=%s 运行时=%s" % (want[:12], got[:12])))
    if counts["UNREADABLE"]:
        verdict = "UNDECIDABLE"
    elif counts["DIFFERS"] or counts["MISSING"]:
        verdict = "FAIL"
    else:
        verdict = "PASS"
    return verdict, rows, counts, header


def attest(repo, ref, tree, prefixes, show_same=False):
    """逐文件比对。返回 (verdict, rows, counts)。"""
    names = tracked_files(repo, ref, prefixes)
    rows = []
    counts = {"SAME": 0, "DIFFERS": 0, "MISSING": 0, "UNREADABLE": 0}

    for path in names:
        rb, rerr = ref_blob(repo, ref, path)
        tb, terr = runtime_blob(tree, path)
        if rb is None:
            rows.append((path, "UNREADABLE", "ref 侧取不出：%s" % rerr))
            counts["UNREADABLE"] += 1
            continue
        if tb is None:
            # 「缺文件」是可判定的不一致，不是量不到 —— 我们确实看到了它不在
            kind = "MISSING" if terr == "运行时树里没有这个文件" else "UNREADABLE"
            rows.append((path, kind, terr))
            counts[kind] += 1
            continue
        if rb == tb:
            counts["SAME"] += 1
            if show_same:
                rows.append((path, "SAME", _sha(rb)[:12]))
        else:
            counts["DIFFERS"] += 1
            rows.append((path, "DIFFERS", "ref=%s 运行时=%s" % (_sha(rb)[:12], _sha(tb)[:12])))

    if counts["UNREADABLE"]:
        verdict = "UNDECIDABLE"
    elif counts["DIFFERS"] or counts["MISSING"]:
        verdict = "FAIL"
    else:
        verdict = "PASS"
    return verdict, rows, counts


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="比对一棵运行时树与本仓某个 ref（凭据）是否逐字节一致")
    ap.add_argument("tree", nargs="?", default=None,
                    help="运行时树的路径（跑着的那棵）；配 --emit-manifest 时不需要")
    ap.add_argument("--emit-manifest", metavar="文件",
                    help="在仓这一侧产出清单（`<sha256>  <path>`），带到出题机上用 "
                         "--manifest 判定。凭据旅行，树不旅行。")
    ap.add_argument("--manifest", metavar="文件",
                    help="拿一份清单判这棵树 —— 不需要 git，也不需要仓在同一台机")
    ap.add_argument("--ref", default="HEAD",
                    help="对照的 ref，通常是一个 gates-V<N> 标签（默认 HEAD）")
    ap.add_argument("--repo", default=".", help="本仓路径（默认当前目录）")
    ap.add_argument("--prefix", action="append", default=None,
                    help="只比这些前缀下的文件，可重复（默认 core adapters tools）")
    ap.add_argument("--show-same", action="store_true", help="一致的也逐条列出")
    a = ap.parse_args(argv)

    prefixes = tuple(a.prefix) if a.prefix else DEFAULT_PREFIXES

    # —— 仓侧：产清单 ——
    if a.emit_manifest:
        try:
            body, ref_sha = emit_manifest(a.repo, a.ref, prefixes)
        except RuntimeError as e:
            print("UNDECIDABLE —— %s" % e)
            return 2
        with open(a.emit_manifest, "w", encoding="utf-8") as fh:
            fh.write(body)
        n = len([x for x in body.split("\n") if x and not x.startswith("#")])
        print("清单已写出 : %s" % os.path.abspath(a.emit_manifest))
        print("它认证的是 : %s （提交 %s）" % (a.ref, ref_sha[:12]))
        print("条目数     : %d  前缀：%s" % (n, ", ".join(prefixes)))
        return 0

    if not a.tree:
        print("要给运行时树的路径（或用 --emit-manifest 产清单）")
        return 1

    # —— 出题机侧：拿清单判树 ——
    if a.manifest:
        if not os.path.isdir(a.tree):
            print("运行时树不是个目录：%s" % a.tree)
            return 1
        try:
            verdict, rows, counts, header = attest_manifest(a.manifest, a.tree, a.show_same)
        except RuntimeError as e:
            print("UNDECIDABLE —— %s" % e)
            return 2
        print("被测的运行时树 : %s" % os.path.abspath(a.tree))
        print("清单认证的是   : %s （提交 %s）"
              % (header.get("ref", "?"), (header.get("commit") or "?")[:12]))
        print("比对的文件数   : %d" % sum(counts.values()))
        print()
        for path, kind, detail in rows:
            print("  %-12s %-58s %s" % (kind, path, detail))
        if rows:
            print()
        print("一致=%d  内容不同=%d  运行时缺失=%d  读不到=%d"
              % (counts["SAME"], counts["DIFFERS"], counts["MISSING"], counts["UNREADABLE"]))
        print()
        if verdict == "PASS":
            print("PASS —— 这棵运行时树与 %s 逐字节一致。" % header.get("ref", "清单"))
        elif verdict == "FAIL":
            print("FAIL —— 这棵运行时树**不是** %s 所认证的那棵。" % header.get("ref", "清单"))
            print("        凭据说的是那个提交上的闸门结果，它没有、也不能证明这棵树。")
        else:
            print("UNDECIDABLE —— 有 %d 个文件读不到，**量不到**是否一致。"
                  % counts["UNREADABLE"])
        return {"PASS": 0, "FAIL": 3, "UNDECIDABLE": 2}[verdict]

    if not os.path.isdir(a.tree):
        print("运行时树不是个目录：%s" % a.tree)
        return 1
    rc, out, err = _git(a.repo, "rev-parse", "--git-dir")
    if rc != 0:
        print("%s 不是 git 仓：%s" % (a.repo, err))
        return 1

    rc, out, _ = _git(a.repo, "rev-parse", a.ref + "^{commit}")
    ref_sha = out.decode().strip() if rc == 0 else "?"
    rc, out, _ = _git(a.repo, "rev-parse", "--short", "HEAD")

    try:
        verdict, rows, counts = attest(a.repo, a.ref, a.tree, prefixes, a.show_same)
    except RuntimeError as e:
        print("UNDECIDABLE —— %s" % e)
        return 2

    # 凭据必须点名它证明的那个东西：被测树、对照 ref 及其提交、比了哪些前缀
    print("被测的运行时树 : %s" % os.path.abspath(a.tree))
    print("对照的 ref     : %s  （提交 %s）" % (a.ref, ref_sha[:12]))
    print("比对的前缀     : %s" % ", ".join(prefixes))
    print("比对的文件数   : %d" % sum(counts.values()))
    print()
    for path, kind, detail in rows:
        print("  %-12s %-58s %s" % (kind, path, detail))
    if rows:
        print()
    print("一致=%d  内容不同=%d  运行时缺失=%d  读不到=%d"
          % (counts["SAME"], counts["DIFFERS"], counts["MISSING"], counts["UNREADABLE"]))
    print()
    if verdict == "PASS":
        print("PASS —— 这棵运行时树与 %s 逐字节一致。" % a.ref)
    elif verdict == "FAIL":
        print("FAIL —— 这棵运行时树**不是** %s 所认证的那棵。" % a.ref)
        print("        凭据说的是那个提交上的闸门结果，它没有、也不能证明这棵树。")
    else:
        print("UNDECIDABLE —— 有 %d 个文件读不到，**量不到**是否一致。"
              % counts["UNREADABLE"])
        print("        这既不是「一致」也不是「不一致」—— 先修仪器再下判断。")
    return {"PASS": 0, "FAIL": 3, "UNDECIDABLE": 2}[verdict]


if __name__ == "__main__":
    sys.exit(main())
