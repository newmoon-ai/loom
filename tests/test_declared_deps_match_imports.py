# -*- coding: utf-8 -*-
"""依赖清单和实际 import 必须一一对应，而且 CI 要从清单安装。

闸门本体是 `tools/check_deps.py`。这个文件守三件事：

1. 清单存在，而且核对通过（双向：少声明红、多声明也红）；
2. **CI 从清单安装，而不是在步骤里写死包名** —— 写死的那种形态正是这张单的起因：
   `pip install -q pytest` 让 `import yaml` 的三条路径从来没被装过依赖；
3. 被 import 的第三方包确实都在清单里（直接核对 `check_deps` 自己的两个集合，
   这样失败信息里能看见是哪个包、哪个文件，而不只是一个退出码）。
"""

from __future__ import annotations

import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
CHECKER = ROOT / "tools" / "check_deps.py"
MANIFESTS = ("requirements.txt", "requirements-dev.txt")


def test_manifests_exist():
    for name in MANIFESTS:
        assert (ROOT / name).exists(), f"缺依赖清单 {name}"


def test_checker_passes():
    done = subprocess.run(
        [sys.executable, str(CHECKER)], capture_output=True, text=True, cwd=str(ROOT),
    )
    assert done.returncode == 0, (
        f"依赖清单与实际 import 不一致：\n{done.stdout}\n{done.stderr}"
    )


def test_every_third_party_import_is_declared():
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import check_deps
    finally:
        sys.path.pop(0)
    in_use = check_deps.used()
    on_paper = check_deps.declared()
    assert in_use, "一个第三方 import 都没扫到：扫描器坏了，不是依赖面真的为空"
    missing = {dist: where for dist, where in in_use.items() if dist not in on_paper}
    assert not missing, f"被 import 但没声明：{ {k: v[0] for k, v in missing.items()} }"
    extra = sorted(set(on_paper) - set(in_use))
    assert not extra, f"声明了但没人 import：{extra}"


def test_ci_installs_from_the_manifests():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for name in MANIFESTS:
        assert name in ci, f"CI 没有从 {name} 安装依赖"
    assert "pip install -q pytest\n" not in ci, (
        "CI 里仍然把包名写死在步骤里；写死的清单不会跟着代码变，这正是本单的起因"
    )
