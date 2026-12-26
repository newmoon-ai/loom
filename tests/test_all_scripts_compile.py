"""仓库里每个 Python 脚本都要能编译，每个 shell 脚本都要过 `bash -n`。

2026-11-30：我在 `core/tools/check_delivery.py` 里写了个语法错
（`["']` 放在双引号原始串里，把串提前闭合），**全量测试照样 184 passed** ——
因为这些闸门脚本不是被 import 的模块，而是被 `subprocess` 调起来的脚本，
没有任何测试会碰到它们的语法。

后果会是：闸门在生产里一跑就崩，而 CI 全绿。这比闸门判错更糟 ——
判错至少有输出可读，语法错只会在交付日志里留一段 traceback。

这条测试很笨但很值：它把「能不能编译」这件事从「等生产告诉我」变成「提交前就知道」。
"""
import os
import py_compile
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".worktrees"}


def _walk(exts):
    for dp, ds, fns in os.walk(ROOT):
        ds[:] = [d for d in ds if d not in SKIP_DIRS]
        for fn in fns:
            if fn.endswith(exts):
                yield os.path.join(dp, fn)


def test_every_python_file_compiles():
    bad = []
    with tempfile.TemporaryDirectory() as d:
        for p in sorted(_walk((".py",))):
            out = os.path.join(d, os.path.basename(p) + "c")
            try:
                py_compile.compile(p, cfile=out, doraise=True)
            except py_compile.PyCompileError as e:
                bad.append("%s: %s" % (os.path.relpath(p, ROOT), str(e).strip().splitlines()[-1][:140]))
    assert not bad, ("这些 Python 文件编译不过 —— 闸门会在生产里崩而 CI 全绿：\n  "
                     + "\n  ".join(bad))


def test_every_shell_script_parses():
    bad = []
    for p in sorted(_walk((".sh",))):
        r = subprocess.run(["bash", "-n", p], capture_output=True, text=True)
        if r.returncode != 0:
            bad.append("%s: %s" % (os.path.relpath(p, ROOT),
                                   (r.stderr or "").strip().splitlines()[-1][:140] if r.stderr else "rc=%d" % r.returncode))
    assert not bad, ("这些 shell 脚本 bash -n 不过：\n  " + "\n  ".join(bad))


def test_the_check_runs_over_the_gate_scripts():
    """别让这条测试因为扫不到闸门目录而空过。"""
    seen = {os.path.relpath(p, ROOT) for p in _walk((".py", ".sh"))}
    for must in ("core/tools/check_delivery.py", "core/tools/loomd.py",
                 "tools/official/tb_official.py", "tools/harvest_ready.sh"):
        assert must in seen, "扫不到 %s —— 这条测试的覆盖面不对" % must
