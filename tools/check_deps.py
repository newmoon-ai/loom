#!/usr/bin/env python3
"""依赖清单闸门：声明的第三方包和实际 import 的第三方模块必须一一对应。

双向核对，两个方向都会让闸门红：

- **少声明**：某个 `.py` 里 `import X`，X 既不是标准库也不是本仓自己的模块，
  而 X 不在任何一份清单里 —— 外人照 CI 的步骤装完环境会在那一行 ImportError。
- **多声明**：清单里写了一个包，全树没有任何地方 import 它 ——
  缺这一侧的话，「把半个 PyPI 写进 requirements.txt」也能让第一侧过关。

为什么要这条闸门：这个仓有一百多个 `.py`，而 CI 从前是把包名写死在步骤里
（`pip install -q pytest`），所以 `import yaml` 的三条路径从来没被装过依赖，
而 CI 自己恰好没走到那三条路径，于是一直是绿的。闸门红的那一刻就是清单过期的那一刻。

用法：
    python3 tools/check_deps.py            # 核对，退出码 0/1
    python3 tools/check_deps.py --list     # 只打印实际用到的第三方模块

不覆盖的部分（照实说）：只认静态 import。`importlib.import_module("name")`
这类动态导入看不见；真有动态依赖，在清单里写一行注释说明，并在这里加进
`DYNAMIC_IMPORTS`，否则它会被当成「多声明」。
"""

from __future__ import annotations

import argparse
import ast
import functools
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MANIFESTS = ("requirements.txt", "requirements-dev.txt")

# import 名 → 发行包名（PyPI 上的名字）。只在两者不同时才需要登记。
DIST_OF_IMPORT = {
    "yaml": "PyYAML",
}

# 静态扫描看不见、但确实需要的包：写在这里并说明原因。
DYNAMIC_IMPORTS: dict[str, str] = {}

# 被 import、但**不是** PyPI 上的包，所以不该进依赖清单。
# 每一条都必须写出它到底是什么 —— 这张表不是用来让闸门闭嘴的。
NOT_ON_PYPI: dict[str, str] = {}


def normalize(name: str) -> str:
    """PEP 503 的名字归一化：大小写和 - _ . 的差别都不算差别。"""
    return re.sub(r"[-_.]+", "-", name).lower()


def tracked_py_files() -> list[str]:
    """在册的 .py 文件。git 不可用时退回遍历磁盘，闸门在压缩包里也能跑。"""
    try:
        out = subprocess.run(
            ["git", "-C", ROOT, "ls-files", "*.py"],
            capture_output=True, text=True, check=True,
        ).stdout.split()
        if out:
            return [os.path.join(ROOT, p) for p in out]
    except (OSError, subprocess.CalledProcessError):
        pass
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in {".git", "__pycache__", ".worktrees"}]
        found += [os.path.join(dirpath, f) for f in filenames if f.endswith(".py")]
    return found


def top_level_imports(path: str) -> set[str]:
    """一个文件里所有 import 的顶层模块名。语法错误不在这条闸门的职责里。"""
    try:
        tree = ast.parse(open(path, encoding="utf-8", errors="replace").read(), filename=path)
    except SyntaxError:
        return set()
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            # 相对 import（level > 0）指的是本仓自己的模块，不是第三方。
            if node.level == 0 and node.module:
                names.add(node.module.split(".")[0])
    return names


@functools.lru_cache(maxsize=1)
def local_module_names() -> frozenset[str]:
    """本仓自己能被 import 的顶层名字。

    这个仓里的脚本靠 `sys.path.insert(0, …)` 互相 import：`tests/` 下的测试 import
    `core/tools/run_arms.py`、`tools/check_deps.py`，`adapters/<类>/grade/` 下的脚本
    import 同目录的兄弟模块。所以「是不是本仓的」不能只看仓根和 importer 旁边 ——
    任何一个 `.py` 的文件名、以及任何带 `__init__.py` 的目录名，都可能是被 import 的
    顶层名。只看那两处会把 `run_arms`、`numagree` 这类自己的模块误报成缺声明的第三方包。
    """
    names: set[str] = set()
    for path in tracked_py_files():
        rel = os.path.relpath(path, ROOT)
        names.add(os.path.splitext(os.path.basename(rel))[0])
        parts = rel.split(os.sep)[:-1]
        for depth in range(len(parts)):
            pkg_dir = os.path.join(ROOT, *parts[: depth + 1])
            if os.path.exists(os.path.join(pkg_dir, "__init__.py")):
                names.add(parts[depth])
    return frozenset(names)


def is_first_party(name: str, importer: str) -> bool:
    """本仓自己的模块（仓根、importer 旁边，或仓里任何一个同名模块/包）。"""
    for base in (ROOT, os.path.dirname(importer)):
        if os.path.isdir(os.path.join(base, name)):
            return True
        if os.path.exists(os.path.join(base, name + ".py")):
            return True
    return name in local_module_names()


def declared() -> dict[str, str]:
    """清单里声明的发行包：归一化名 → 它来自哪份清单。"""
    out: dict[str, str] = {}
    for manifest in MANIFESTS:
        path = os.path.join(ROOT, manifest)
        if not os.path.exists(path):
            continue
        for raw in open(path, encoding="utf-8"):
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            # 名字就是第一个版本/环境标记之前的部分。
            name = re.split(r"[<>=!~;\[ ]", line, 1)[0].strip()
            if name:
                out[normalize(name)] = manifest
    return out


def used() -> dict[str, list[str]]:
    """实际 import 的第三方发行包：归一化名 → 哪些文件 import 了它。"""
    stdlib = set(sys.stdlib_module_names)
    hits: dict[str, list[str]] = {}
    for path in sorted(tracked_py_files()):
        for name in sorted(top_level_imports(path)):
            if name in stdlib or name in NOT_ON_PYPI or is_first_party(name, path):
                continue
            dist = normalize(DIST_OF_IMPORT.get(name, name))
            hits.setdefault(dist, []).append(os.path.relpath(path, ROOT))
    for name, why in DYNAMIC_IMPORTS.items():
        hits.setdefault(normalize(DIST_OF_IMPORT.get(name, name)), []).append(why)
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--list", action="store_true", help="只打印实际用到的第三方模块")
    args = ap.parse_args()

    in_use = used()
    if args.list:
        for dist, where in sorted(in_use.items()):
            print(f"{dist}\t{len(where)} 处\t{where[0]}")
        for name, why in sorted(NOT_ON_PYPI.items()):
            print(f"{name}\t不在 PyPI 上，不进清单：{why}")
        return 0

    on_paper = declared()
    missing = sorted(set(in_use) - set(on_paper))
    extra = sorted(set(on_paper) - set(in_use))

    for dist in missing:
        where = in_use[dist]
        print(f"FAIL 少声明 {dist}：被 {len(where)} 个文件 import，清单里没有 —— {where[0]}")
    for dist in extra:
        print(f"FAIL 多声明 {dist}：在 {on_paper[dist]} 里，但全树没有任何 .py import 它")

    if missing or extra:
        print(f"\nOVERALL FAIL 清单与实际不一致（少 {len(missing)} 个、多 {len(extra)} 个）")
        print(f"清单：{', '.join(MANIFESTS)}")
        return 1

    print(f"OVERALL PASS 依赖清单与实际 import 一致（{len(in_use)} 个第三方包）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
