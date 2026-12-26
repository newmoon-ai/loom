#!/usr/bin/env python3
"""check_tracked.py

承重的源码必须真的在 git 里。

为什么要有这一份：`.gitignore` 里一条不带前导 `/` 的 `delivery/` 会匹配**任意层级**的
`delivery/` 目录。本意是忽略战役根下的产物目录，实际把 `core/delivery/`（所有任务共用的
判据外壳）和 `adapters/*/delivery/`（每类的交付代码）一起吞了 —— 仓库推上去了、
克隆下来却没有判据、没有转换器，而 `git status` 全程干净，看不出任何异常。

所以不能只靠「写 .gitignore 的时候小心」，要有一条会失败的检查。

退出码：0 全部在册，1 有漏。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 必须在册的具体文件（缺一个流水线就跑不起来 / 交付物就判不了分）
MUST_FILES = [
    "core/delivery/templates/tests/test.sh",       # 共用判据外壳：三条隔离规矩都在里面
    "core/delivery/templates/tests/Dockerfile",    # 判据层（FROM ${SOLVER_IMAGE}）
    "core/tools/env.sh",
    "core/tools/deliver.sh",
    "core/tools/verify.sh",
    "core/tools/run_arms.py",
    "core/tools/check_delivery.py",
    "core/tools/check_candidate.py",
    "prompts/base/candidate-author.md",
    "prompts/base/implement-author.md",
]

# 类别清单独立于适配器目录、生成器及进度表，整类误删时仍可核对。
# 新增或下线类别时，与生成器的 CATS 一并更新。
SUPPORTED_ADAPTERS = {
    "01-bugfix",
    "02-feature",
    "03-terminal",
    "04-program-rebuild",
    "05-spec-to-repo",
    "06-refactor",
    "07-migration",
    "08-ci-gates",
    "09-test-eng",
    "10-env-build",
}

# 每个适配器必须在册的文件
MUST_PER_ADAPTER = [
    "ADAPTER.toml",
    "quality.toml",
    "CARD.md",
]


def tracked():
    out = subprocess.run(["git", "-C", ROOT, "ls-files", "-z"],
                         capture_output=True, text=True, check=True).stdout
    return set(p for p in out.split("\0") if p)


def main():
    have = tracked()
    if not have:
        print("FAIL  git ls-files 返回空：这里不是一个 git 仓库，或者 git 不可用")
        return 1

    missing = {}
    for rel in MUST_FILES:
        if not os.path.exists(os.path.join(ROOT, rel)):
            missing[rel] = "盘上也没有"
        elif rel not in have:
            missing[rel] = "盘上有、git 里没有"

    adir = os.path.join(ROOT, "adapters")
    names = SUPPORTED_ADAPTERS.copy()
    if os.path.isdir(adir):
        names.update(os.listdir(adir))
    for name in sorted(names):
        adapter = f"adapters/{name}"
        if not os.path.isdir(os.path.join(ROOT, adapter)):
            if name in SUPPORTED_ADAPTERS:
                missing[adapter] = "适配器目录缺失"
            continue
        for leaf in MUST_PER_ADAPTER:
            rel = f"{adapter}/{leaf}"
            if not os.path.exists(os.path.join(ROOT, rel)):
                missing[rel] = "盘上也没有"
            elif rel not in have:
                missing[rel] = "盘上有、git 里没有"

    # 额外一条：任何 .py/.sh/.md 源码文件被 .gitignore 挡住都要报出来（产物目录除外）
    ignored = subprocess.run(
        ["git", "-C", ROOT, "status", "--porcelain", "--ignored=matching",
         "--untracked-files=all"],
        capture_output=True, text=True, check=True).stdout
    swallowed = []
    for line in ignored.splitlines():
        if not line.startswith("!! "):
            continue
        p = line[3:]
        if p.startswith(("lines/", "delivery/", "rollouts/", ".pytest_cache/")):
            continue
        if "__pycache__" in p or p.endswith((".pyc", ".DS_Store")):
            continue
        swallowed.append(p)

    for rel, why in missing.items():
        print("FAIL  %-56s %s" % (rel, why))
    for p in swallowed:
        print("WARN  被 .gitignore 挡住、看起来像源码： %s" % p)

    print()
    if missing:
        print("OVERALL FAIL（%d 处承重路径缺失或未纳入 git）" % len(missing))
        print("先查 .gitignore：不带前导 / 的模式会匹配任意层级的同名目录。")
        return 1
    print("OVERALL PASS 承重源码全部在册（%d 个文件在 git 中）" % len(have))
    return 0


if __name__ == "__main__":
    sys.exit(main())
