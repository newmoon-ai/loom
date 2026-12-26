#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给一条管线升自己的版本号 —— 改了它自己的文件就必须跑这个。

    python3 tools/class_version.py bump <类> "这一版改了什么" "为什么"
    python3 tools/class_version.py show [类]

**为什么要有这个工具**：每条管线自己的提示词（`CARD.md` / `JUDGING.md` / `quality.toml`
以及适配器目录下其余 git 跟踪的文件）有自己的版本轴，台账是 `adapters/<类>/docs/PROMPTS.md`
里那行 `<!-- class-version: vN sha256=... -->`。`tests/test_versions_bump_with_content.py`
把那个 sha256 和当前内容重算的比对 —— 改了不升就红。

2026-11-30：台账里一直写着「跑 `tools/class_version.py bump`」，但**这个文件压根不存在**。
于是没人能按说明升版，只能手工改那行 sha256（手工就会漏、会写错）。
一个说明里存在、盘上不存在的工具，比没有说明更坏。

升版和版本校验共用以下指纹规则：
  * 保留 V5 从 `git ls-files` 文本清单得到的 ASCII 路径和读取方式；
  * 从 NUL 分隔的 Git 索引清单补入此前不可直接读取的非 ASCII 源路径；
  * 排除台账（`docs/PROMPTS.md`）和派生提示词（`prompts/**`）；
  * 非 ASCII 索引路径不能通过父目录链接读取目标；
  * 补入的末级链接使用链接文本。直接列出的非 ASCII 末级链接只有在整条路径
    都由已跟踪且未排除的链接和普通文件组成时，才沿用 V5 的目标字节；
    经目录折返时，目录若没有未排除的索引条目，则使用链接文本；
    其他已通过索引检查的路径组件若缺少工作树副本，沿用 V5 的跳过规则；
  * 按路径排序后，将相对路径和工作树中的文件字节一并计入哈希。
"""
from collections import deque
import errno
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AD = os.path.join(ROOT, "adapters")


def _ls_files(cat, root, *options):
    pathspec = [] if cat is None else ["adapters/%s" % cat]
    r = subprocess.run(["git", "-C", root, "ls-files", *options, "--", *pathspec],
                       capture_output=True)
    if r.returncode != 0:
        sys.stderr.write("git ls-files 失败 —— 这棵树没有 .git？\n")
        return None
    return r.stdout


def owned_files(cat, *, root=None):
    root = ROOT if root is None else root
    listed = _ls_files(cat, root)
    if listed is None:
        return None
    return sorted(path for path in os.fsdecode(listed).split("\n") if path.strip())


def _index_entries(entries):
    for record in entries.split(b"\0"):
        if record:
            metadata, raw = record.split(b"\t", 1)
            yield metadata.split(b" ", 1)[0], os.fsdecode(raw)


def _excluded(rel):
    return rel.endswith("docs/PROMPTS.md") or "/prompts/" in rel


def _tracked_paths(entries):
    files = {}
    for mode, rel in _index_entries(entries):
        files.setdefault(Path(rel), set()).add(mode)
    parents = {parent for path in files for parent in path.parents}
    return files, parents


def _has_tracked_directory_evidence(root, directory, sources):
    for rel, modes in sources:
        parents = reversed(rel.relative_to(directory).parents)
        if any((root / directory / parent).is_symlink() for parent in parents if parent.parts):
            continue
        path = root / rel
        if path.is_symlink():
            if b"120000" in modes:
                return True
        elif (b"100644" in modes or b"100755" in modes) and path.is_file():
            return True
        elif b"160000" in modes and path.is_dir() and (path / ".git").exists():
            return True
    return False


def _tracked_link_target(root, source, files, directories):
    # 按文件系统顺序检查路径组件，不能先归一化掉 link/.. 中的链接。
    # 通过索引检查后才访问工作树，让调用方区分缺失路径与排除目标。
    parts = deque(source.parts)
    current = Path(".")
    unavailable_directory = None
    crossed_missing_directory = False
    links = 0
    while parts:
        part = parts.popleft()
        if part == ".":
            continue
        if part == "..":
            if not current.parts:
                return None
            # 排除项不能决定折返是否读取目标。只要没有合格索引条目，
            # 无论目录是否存在，都回退到链接文本。
            sources = [(rel, modes) for rel, modes in files.items()
                       if current in rel.parents and not _excluded(rel.as_posix())]
            if not sources:
                return None
            if current == unavailable_directory:
                unavailable_directory = None
                crossed_missing_directory = True
            elif unavailable_directory is None and not _has_tracked_directory_evidence(root, current, sources):
                # 仅含未跟踪文件的目录与缺失目录等价，不能靠它让链接恢复可遍历。
                crossed_missing_directory = True
            current = current.parent
            continue

        current /= part
        rel = current.as_posix()
        if _excluded(rel) or _excluded(rel + "/"):
            return None
        modes = files.get(current, ())
        if not modes and current not in directories:
            return None
        path = root / current
        # 索引只记录目录下的条目。目录缺失或被未跟踪路径占用时，
        # 继续按索引判断后续目标，但不要读取该目录下的工作树路径。
        if unavailable_directory is not None:
            if not modes:
                continue
            raise FileNotFoundError(path)
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            if modes:
                raise
            mode = 0
        except OSError as exc:
            if exc.errno in (errno.ENOTDIR, errno.ENAMETOOLONG, errno.ELOOP):
                return None
            raise
        if not modes and not stat.S_ISDIR(mode):
            unavailable_directory = current
            continue
        if stat.S_ISLNK(mode):
            if b"120000" not in modes or links == 40:
                return None
            links += 1
            link_text = os.readlink(path)
            destination = Path(link_text)
            if destination.is_absolute():
                try:
                    destination = destination.relative_to(root)
                except ValueError:
                    return None
                current = Path(".")
            else:
                current = current.parent
            if link_text.endswith((os.sep, os.sep + ".")):
                parts.appendleft(".")
            parts.extendleft(reversed(destination.parts))
        elif stat.S_ISDIR(mode) and current in directories:
            continue
        elif not parts and stat.S_ISREG(mode) and (b"100644" in modes or b"100755" in modes):
            if crossed_missing_directory:
                raise FileNotFoundError(path)
            return path
        else:
            return None
    return None


def class_sha(cat, *, root=None):
    root = Path(ROOT if root is None else root).resolve()
    displayed = owned_files(cat, root=root)
    if displayed is None:
        return None
    entries = _ls_files(cat, root, "--stage", "-z")
    if entries is None:
        return None
    non_ascii = {rel for mode, rel in _index_entries(entries)
                 if not rel.isascii() and mode != b"160000"}
    paths = [(rel, False) for rel in displayed if rel.isascii() or rel in non_ascii]
    # 冲突阶段共享同一份工作树文件，补入的路径只计一次。
    paths.extend((rel, True) for rel in non_ascii.difference(displayed))
    tracked = None
    h = hashlib.sha256()
    for rel, additional in sorted(paths):
        # 台账和渲染产物都依赖指纹，计入它们会形成循环。
        if _excluded(rel):
            continue
        path = root / rel
        if rel in non_ascii:
            # Git 把目录链接遮住的索引条目视为缺失。
            relative = Path(rel)
            if any((root / parent).is_symlink() for parent in reversed(relative.parents) if parent.parts):
                continue
            if path.is_symlink():
                content = os.fsencode(os.readlink(path))
                if not additional:
                    if tracked is None:
                        index = _ls_files(None, root, "--stage", "-z")
                        if index is None:
                            return None
                        tracked = _tracked_paths(index)
                    try:
                        target = _tracked_link_target(root, relative, *tracked)
                        if target is not None:
                            content = target.read_bytes()
                    except FileNotFoundError:
                        continue
            elif path.is_file():
                content = path.read_bytes()
            else:
                continue
            h.update(os.fsencode(rel))
        else:
            if not path.exists():
                continue
            content = path.read_bytes()
            h.update(rel.encode())
        h.update(content)
    return h.hexdigest()


def classes():
    return sorted(d for d in os.listdir(AD)
                  if re.match(r"^\d\d-", d) and os.path.isdir(os.path.join(AD, d)))


def ledger(cat):
    return os.path.join(AD, cat, "docs", "PROMPTS.md")


def read_ver(cat):
    p = ledger(cat)
    if not os.path.exists(p):
        return None, None
    m = re.search(r"class-version:\s*v(\d+)\s+sha256=([0-9a-f]{64})",
                  open(p, encoding="utf-8").read())
    return (int(m.group(1)), m.group(2)) if m else (None, None)


def cmd_show(args):
    cats = args or classes()
    bad = 0
    for c in cats:
        v, sha = read_ver(c)
        cur = class_sha(c)
        if v is None:
            print("  %-22s 没有版本行" % c)
            bad += 1
            continue
        ok = (cur == sha)
        if not ok:
            bad += 1
        print("  %-22s v%-3d %s  %s" % (
            c, v, (sha or "")[:12], "一致" if ok else "**对不上**（当前内容 %s）—— 该 bump" % (cur or "?")[:12]))
    return 1 if bad else 0


def cmd_bump(args):
    if len(args) < 3:
        sys.stderr.write('用法: class_version.py bump <类> "改了什么" "为什么"\n')
        return 2
    cat, what, why = args[0], args[1], args[2]
    if cat not in classes():
        sys.stderr.write("没有这条管线：%s\n可选：%s\n" % (cat, " ".join(classes())))
        return 2
    p = ledger(cat)
    if not os.path.exists(p):
        sys.stderr.write("没有台账 %s —— 先建台账再 bump\n" % p)
        return 2
    # **先重渲染再算指纹**（#89）。render_prompts.py 会重写 adapters/<类>/prompts/ 下的
    # 在册文件，而那些文件在类指纹里。此前这一步是打印给人看的「下一步」，照着先 bump
    # 后 render，刚记下的指纹立刻过期 —— 2026-12-12 实测七道红在
    # test_class_content_matches_its_recorded_fingerprint（台账 v8 / 5c4cbee31f65，
    # 当前内容 0d811679508e）。放进来之后顺序就不可能搞错。
    _r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "render_prompts.py"),
                         "--force"], capture_output=True, text=True, cwd=ROOT)
    if _r.returncode != 0:
        sys.stderr.write("重渲染失败，不能 bump（指纹会记在一份过期的渲染产物上）：\n%s\n"
                         % (_r.stderr or _r.stdout)[:800])
        return 2
    _lines = (_r.stdout or "").strip().splitlines()
    print("  已重渲染：%s" % (_lines[-1] if _lines else "(无输出)"))

    b = open(p, encoding="utf-8").read()
    old_v, old_sha = read_ver(cat)
    if old_v is None:
        sys.stderr.write("台账里没有 class-version 那一行\n")
        return 2
    new_sha = class_sha(cat)
    if new_sha is None:
        return 2
    if new_sha == old_sha:
        print("  内容没变（指纹还是 %s）—— 不需要 bump" % new_sha[:12])
        return 0
    new_v = old_v + 1
    b = re.sub(r"class-version:\s*v\d+\s+sha256=[0-9a-f]{64}",
               "class-version: v%d sha256=%s" % (new_v, new_sha), b, count=1)
    # 表里那两处「当前版本 / 内容指纹 / git tag」若在，也一起更新
    b = re.sub(r"(\|\s*当前版本\s*\|\s*)\*\*v\d+\*\*", r"\g<1>**v%d**" % new_v, b)
    b = re.sub(r"(\|\s*内容指纹\s*\|\s*)`[0-9a-f]{32}`", r"\g<1>`%s`" % new_sha[:32], b)
    b = re.sub(r"(\|\s*git tag\s*\|\s*)`loom-%s-v\d+`" % re.escape(cat),
               r"\g<1>`loom-%s-v%d`" % (cat, new_v), b)
    row = "| `loom-%s-v%d` | %s | %s | %s |\n" % (
        cat, new_v, time.strftime("%Y-%m-%d"), what.replace("|", "/"), why.replace("|", "/"))
    # 追在版本记录表的末尾；没有那张表就补一张
    m = None
    for m in re.finditer(r"^\| `loom-[^`]+` \| \d{4}-\d\d-\d\d \|.*\|\s*$", b, re.M):
        pass
    if m:
        b = b[:m.end()] + "\n" + row.rstrip("\n") + b[m.end():]
    else:
        b = b.rstrip() + "\n\n## 版本记录\n\n| tag | 日期 | 改动 | 原因 |\n|---|---|---|---|\n" + row
    open(p, "w", encoding="utf-8").write(b)
    print("  %s  v%d → v%d   指纹 %s → %s" % (cat, old_v, new_v, (old_sha or "")[:12], new_sha[:12]))
    print("  台账已更新：%s" % os.path.relpath(p, ROOT))
    # 渲染已经在上面做过了，所以这里不再印它（#89）。
    # 打标也不在这里做：升版时内容还没提交，git tag 会指向上一个提交 —— 那是让标签说谎。
    # 正确落点是 tools/bump_version.sh：七道全绿之后在 HEAD 上打，而那个 HEAD 正是被验过的树（#88）。
    print("  下一步：提交，然后跑 tools/bump_version.sh —— 它会在七道全绿后把")
    print("          loom-%s-v%d 打在被验过的那个提交上。" % (cat, new_v))
    return 0


def cmd_rebaseline(args):
    """只重算指纹、**不动版本号** —— 给「指纹口径变了但内容没变」用。

    2026-11-30：把渲染产物 `prompts/**` 从指纹里排除之后，十类的记录值全部对不上，
    但它们的**作者内容一个字没改**。这种情况下升版号会把「谁改了什么」这条轴弄脏
    （版本记录里会多出十行没有实际改动的行），所以要有一条「只重算基线」的路。
    真有内容改动时用 `bump`，不要用这个。
    """
    cats = args or classes()
    for c in cats:
        v, old_sha = read_ver(c)
        if v is None:
            print("  %-22s 没有版本行，跳过" % c)
            continue
        cur = class_sha(c)
        if cur == old_sha:
            print("  %-22s v%-3d 本来就一致" % (c, v))
            continue
        q = ledger(c)
        t = open(q, encoding="utf-8").read()
        t = re.sub(r"class-version:\s*v\d+\s+sha256=[0-9a-f]{64}",
                   "class-version: v%d sha256=%s" % (v, cur), t, count=1)
        t = re.sub(r"(\|\s*内容指纹\s*\|\s*)`[0-9a-f]{32}`", r"\g<1>`%s`" % cur[:32], t)
        open(q, "w", encoding="utf-8").write(t)
        print("  %-22s v%-3d 指纹 %s → %s（版本号不动）" % (c, v, (old_sha or "")[:12], cur[:12]))
    return 0


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "bump":
        return cmd_bump(args)
    if cmd == "show":
        return cmd_show(args)
    if cmd == "rebaseline":
        return cmd_rebaseline(args)
    sys.stderr.write("不认识的子命令 %r（只有 bump / show / rebaseline）\n" % cmd)
    return 2


if __name__ == "__main__":
    sys.exit(main())
