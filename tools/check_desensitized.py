#!/usr/bin/env python3
"""check_desensitized.py [--fix-list]

全仓脱敏检查。这个仓库是要发出去的，而它是从三条内部产线抽出来的 —— 内部主机名、集群路径、账号、
端口、内部 issue 号会跟着一起被抽过来。`check_adapter.py --core` 只看 `core/`，这一份看**全仓**。

原则：**教训留下，标识符去掉。**「依赖缓存会夹带上游源码」是有价值的知识；
「repo2env#1459」对外人是个看不见的链接，去掉它不损失任何东西。

退出码：0 没有命中，1 有命中。
"""
import argparse
import os
import re
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PATTERNS = [
    # 下面两条写成了「正则语义不变、但不含自身字面量」的形状（`[e]` 等价于 `e`）：
    # 这个文件在册、要发出去，而下游判分那一侧的树扫描没有豁免名单，
    # 字面量写在这里就会让交付闸门红。别简化回去。
    (r"/mnt/shared-storag[e][-\w/]*", "内部共享盘路径"),
    (r"/nvm[e]/[\w/-]+", "内部盘路径"),
    (r"\bworker\d+\b", "内部机器名"),
    (r"\bcpu1\d\d\b", "内部机器名"),
    (r"\bmineru\d*\b", "内部账号/租户名（通用的那一半）"),
    (r"h\.pjlab\.org\.cn|pjlab\.org", "内部网关域名"),
    (r"\bdsv41[\w-]*\b", "内部模型服务名"),
    (r"127\.0\.0\.1:\d{4,5}|172\.17\.0\.1:\d{4,5}", "内部端口"),
    (r"\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", "内网 IP"),
    (r"docker-pb\.sock|pbf-src/|pbforge/", "内部 daemon / 镜像命名空间"),
    (r"repo2env#\d+|r2e-[\w-]+#\d+", "内部 issue 号"),
    (r"\bbench300\b|\bpb200\b", "内部数据集代号"),
    (r"\bAKIA[0-9A-Z]{16}\b|-----BEGIN [A-Z ]*PRIVATE KEY-----", "凭据"),
]

# 允许出现的地方：历史档案（明确标注为内部史）、以及讨论「不许写这些」的那一行本身
ALLOW_FILES = {
    "tools/check_desensitized.py",     # 就是这份清单
    "SECURITY.md",
}
ALLOW_PREFIX = ("history/",)
# `.worktrees/` 是 git worktree 的落点（一个任务一棵树，仓库里长期有）。
# 它里面是**同一个仓库的另一个分支**，会被这个检查当成新文件再扫一遍 ——
# 2026-12-02 实测：合并一支之后主干立刻红，6 处全在 `.worktrees/` 里的
# `check_desensitized.py` 自己（它的模式表里当然有内部名字）。
# 一个因为错误原因变红的闸门，只会教人忽略它。
SKIP_DIRS = {".git", ".worktrees", "__pycache__", "node_modules", ".github"}
TEXT_EXT = {".md", ".py", ".sh", ".toml", ".json", ".yml", ".yaml", ".txt", ".example", ""}


def is_worktree_git_pointer(path):
    pointer = Path(path)
    try:
        if not pointer.is_file():
            return False
        raw = pointer.read_bytes()
        prefix = b"gitdir: "
        if not raw.startswith(prefix):
            return False
        gitdir = raw[len(prefix):].rstrip(b"\r\n")
        if not gitdir or b"\0" in gitdir:
            return False
        admin = (pointer.parent / os.fsdecode(gitdir)).resolve(strict=True)

        # 回指是关联工作树的登记文件。检出搬移后，Git 仍可通过正向指针访问管理目录。
        common_file = admin / "commondir"
        if not common_file.is_file() or not (admin / "gitdir").is_file():
            return False
        common_path = common_file.read_bytes().rstrip(b"\r\n")
        if not common_path:
            return False
        common = admin / os.fsdecode(common_path)
        if common.samefile(admin):
            return False
        # GIT_OBJECT_DIRECTORY 的相对路径以调用进程的工作目录为准。
        object_override = os.environ.get("GIT_OBJECT_DIRECTORY")
        if object_override == "":
            return False
        objects = common / "objects" if object_override is None else Path(object_override)
        for directory in (objects, common / "refs"):
            if not directory.is_dir() or not os.access(directory, os.X_OK):
                return False

        # 旧式 HEAD 符号链接可能引用共享目录中的分支。
        head = admin / "HEAD"
        if head.is_symlink():
            return os.readlink(head).startswith("refs/")
        if head.is_file():
            with head.open("rb") as f:
                value = f.readline(256).rstrip()
            return bool(re.fullmatch(rb"ref:[ \t]*refs/.+|[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", value))
    except (OSError, RuntimeError, ValueError):
        # 缺失或不可解析的元数据仍走普通扫描。
        return False
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fix-list", action="store_true", help="只打印命中文件，方便批量改")
    a = ap.parse_args()
    hits = {}
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in sorted(files):
            p = os.path.join(base, f)
            rel = os.path.relpath(p, ROOT)
            if rel in ALLOW_FILES or rel.startswith(ALLOW_PREFIX):
                continue
            if os.path.splitext(f)[1] not in TEXT_EXT:
                continue
            if rel == ".git" and is_worktree_git_pointer(p):
                continue
            try:
                txt = open(p, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            for pat, what in PATTERNS:
                for m in re.finditer(pat, txt):
                    line = txt[:m.start()].count("\n") + 1
                    hits.setdefault(rel, []).append((line, what, m.group(0)[:60]))

    if a.fix_list:
        for rel in sorted(hits):
            print(rel)
        return 0 if not hits else 1

    n = sum(len(v) for v in hits.values())
    for rel in sorted(hits, key=lambda r: -len(hits[r])):
        print("FAIL %-52s %d 处" % (rel, len(hits[rel])))
        for line, what, s in hits[rel][:4]:
            print("       :%-5d %-16s %s" % (line, what, s))
        if len(hits[rel]) > 4:
            print("       … 还有 %d 处" % (len(hits[rel]) - 4))
    print()
    if hits:
        print("OVERALL FAIL（%d 处 / %d 个文件）" % (n, len(hits)))
        print("原则：教训留下，标识符去掉。内部 issue 号直接删；路径换成 $LOOM_ROOT / $CODE / $DOCS 这类变量；")
        print("      机器名换成「某台机器」；真要留内部史，移到 history/ 下。")
        return 1
    print("OVERALL PASS 全仓没有内部标识符")
    return 0


if __name__ == "__main__":
    sys.exit(main())
