#!/usr/bin/env python3
"""to_official.py <题包> <输出目录> [--task-id ID]

把一个成品题包转成**官方布局**，并在旁边搭一棵「能跑的测量树」。十类共用。

为什么不是十份转换器：转换本身是机械的 —— 官方布局是
`README.md / LICENSE.md / task.toml / instruction.md / environment/ / solution/ / tests/`，
而我们的包本来就是按这七样写的，差别只在我们多带了 `arms/ evidence/ records/ meta.json run.sh`
这些**流水线自己的东西**。`tools/official/tb_official.py` 的 `convert()` 已经把「哪些发、哪些不发、
内部词汇怎么改写」按官方 v4.0.0 对齐过（它是拿官方 66 道题校准出来的），所以这里只调它，不另写一套。
04 还留着自己的 `delivery/to_harbor.py`：那一类的原生判据（它自己那套原生判据文件）需要专门搬，
不是一般情况。

产物：

    <out>/ship/        官方布局。按官方规矩**不带镜像** —— environment 就是 Dockerfile。
    <out>/run/         ship + 跑臂需要的边料（`arms/`、原 `task.toml`、`environment/IMAGE.json`）
    <out>/convert.json {files, rewritten, leaking, ship, run}

**口径，别说错**：`run/` 里被测的是**转换后的** `tests/`、`solution/`、`instruction.md` ——
也就是真正会发布的那份判据，这正是要验的东西（转换会改写路径与内部名字，改坏了判据就是在这里暴露）。
而跑臂器要的运行参数（`artifacts` / `cpus` / `memory_mb` / `workspace` / `[loom]`）取自**原 task.toml**，
因为官方 task.toml 用官方键名表达同一批参数，`read_pkg()` 读的是我们的键名。
所以这一步证明的是「转换后的判据仍然判得对」，**不是**「官方 task.toml 被执行过一遍」——
官方 task.toml 由 `tb_official.py check` 按官方 schema 校验，那是另一条检查。
"""
import argparse
import importlib.util
import json
import os
import shutil
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# 仓库根：core/tools/ -> core/ -> 根。官方工具在 <根>/tools/official/tb_official.py。
ROOT = os.path.dirname(os.path.dirname(HERE))
OFFICIAL = os.path.join(ROOT, "tools", "official", "tb_official.py")

# 跑臂器要的边料。它们**不发布**，只存在于 run/ 这棵测量树里。
SIDECAR_DIRS = ["arms"]
SIDECAR_FILES = [
    os.path.join("environment", "IMAGE.json"),
    "task.toml",          # 原口径的 task.toml，见模块注释
    "run.sh",             # 包内一键跑的入口；官方那边一键跑是 harbor，这个不发布
    "RUN.md",
]



def _rmtree_robust(p, tries=4):
    """删一棵树，扛住「还有进程在往里写」这种瞬态。

    2026-11-30 实测：一条线的交付在这里崩成裸 traceback ——

        shutil.rmtree(run) → OSError: [Errno 39] Directory not empty: 'qm_golden'

    `rmtree` 自己会走目录再 rmdir，中途有别的进程往里新建文件就会 ENOTEMPTY。
    当时的起因是我做容量调度时杀了一批轮次，残留的判据进程/容器还在写测量树。

    所以：重试几次（每次等一下），仍然失败就**说清原因**而不是抛一个
    「Directory not empty」让人去猜 —— 这条信息在交付日志里是最后一行，
    上面全是 shutil 的栈，光看栈完全看不出「有东西还在写」。
    """
    import time
    last = None
    for i in range(tries):
        try:
            shutil.rmtree(p)
            return
        except OSError as e:
            last = e
            if not os.path.exists(p):
                return
            time.sleep(0.5 * (i + 1))
    raise OSError(
        "删不掉 %s（%s）—— 目录非空通常意味着**还有进程在往里写**：\n"
        "  常见起因：这条线上一轮被杀/被暂停，判据进程或容器还活着；\n"
        "  查法：`ls -la %s` 看新文件的时间戳，再按线名找残留进程（只杀显式 PID）。\n"
        "  已重试 %d 次仍失败。" % (p, last, p, tries))


def _load_official():
    if not os.path.exists(OFFICIAL):
        print("找不到官方工具 %s" % OFFICIAL)
        return None
    spec = importlib.util.spec_from_file_location("tb_official", OFFICIAL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["tb_official"] = mod
    spec.loader.exec_module(mod)
    return mod



def _mirror_dir_modes(src_root, dst_root):
    """把源树每个目录的权限位搬到目标树的同名目录上。返回 (改了几个, 样例)。

    issue #144。实测：题包 `tests/` 是 0700，转换树变 0775（文件位仍 0600）——
    于是在判据入口 chmod 之前，nobody **能列出 /tests 与 /tests/hidden 的文件名**。
    文件名本身常常就把测什么泄出去了。

    为什么是「事后统一搬一遍」而不是在每个创建点传 mode：目标目录可能由三条
    路径之一创建（`os.makedirs(out)`、sidecar 的 `os.makedirs(dirname)`、
    `copytree(dirs_exist_ok=True)`），在每处传 mode 要三处都不漏 —— 而**漏一处的
    后果和没修一样**。事后一遍不依赖哪条路径创建了它。

    只搬目录；文件位靠 `copy2` 已经保住了。源树里没有的目录（转换自己造的）不动。
    """
    changed, sample = 0, []
    for d, dirs, _files in os.walk(dst_root):
        rel = os.path.relpath(d, dst_root)
        src = src_root if rel == "." else os.path.join(src_root, rel)
        if not os.path.isdir(src):
            continue                      # 转换自己造的目录，源树里没有对应
        try:
            want = stat.S_IMODE(os.stat(src).st_mode)
            have = stat.S_IMODE(os.stat(d).st_mode)
        except OSError:
            continue
        if want != have:
            try:
                os.chmod(d, want)
            except OSError:
                continue
            changed += 1
            if len(sample) < 4:
                sample.append("%s %04o→%04o" % (rel, have, want))
    return changed, sample


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pkg")
    ap.add_argument("out")
    ap.add_argument("--task-id", default=None)
    # 发布树从哪里转：默认就是题包本身。04 的原生布局要先由它自己的 to_harbor.py 归一化一遍，
    # 于是那一类传 `--from <归一化后的树>` —— 发布内容取自那棵树，而边料（arms/、task.toml）仍取自题包。
    ap.add_argument("--from", dest="src", default=None)
    a = ap.parse_args()

    pkg = os.path.abspath(a.pkg.rstrip("/"))
    src = os.path.abspath(a.src.rstrip("/")) if a.src else pkg
    out = os.path.abspath(a.out.rstrip("/"))
    if not os.path.exists(os.path.join(pkg, "task.toml")):
        print("CONVERT FAIL  %s 里没有 task.toml" % pkg)
        return 2

    tb = _load_official()
    if tb is None:
        print("CONVERT FAIL  官方工具不可用")
        return 2

    ship = os.path.join(out, "ship")
    run = os.path.join(out, "run")
    os.makedirs(out, exist_ok=True)
    for d in (ship, run):
        if os.path.exists(d):
            shutil.rmtree(d)

    # 线目录名带类名和仓名（`08-ci-gates__tony9402__baekjoon`），官方 slug 最多三段、不带哈希尾巴。
    # 不自己猜：交给 official_slug()，它是按官方 66 道题的命名校准的。
    task_id = a.task_id or os.path.basename(pkg)
    if task_id == "pkg":   # 线里的题包就叫 pkg，取线名
        task_id = os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(pkg))))

    try:
        n, rewritten, leaking = tb.convert(src, ship, task_id)
    except Exception as e:                      # noqa: BLE001 - 转换失败要带着原因进闸门输出
        print("CONVERT FAIL  convert() 抛了 %s: %s" % (type(e).__name__, e))
        return 2

    # 测量树 = ship + 边料。先硬链接复制（同一文件系统不额外占空间），失败再退回普通复制。
    try:
        shutil.copytree(ship, run, copy_function=os.link)
    except (OSError, shutil.Error):
        if os.path.exists(run):
            _rmtree_robust(run)
        shutil.copytree(ship, run)

    missing = []
    for d in SIDECAR_DIRS:
        src = os.path.join(pkg, d)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(run, d), dirs_exist_ok=True)
        else:
            missing.append(d + "/")
    for f in SIDECAR_FILES:
        src = os.path.join(pkg, f)
        dst = os.path.join(run, f)
        if os.path.isfile(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        elif f in ("task.toml", os.path.join("environment", "IMAGE.json"),
                   "arms/EXPECTED.json"):
            missing.append(f)

    if not os.path.isfile(os.path.join(run, "arms", "EXPECTED.json")):
        missing.append("arms/EXPECTED.json")

    rec = {
        "pkg": pkg, "src": src, "ship": ship, "run": run,
        "task_id": tb.official_slug(task_id),
        "files": n,
        "rewritten": [str(x) for x in rewritten],
        "leaking": [str(x) for x in leaking],
        "sidecar_missing": missing,
    }
    json.dump(rec, open(os.path.join(out, "convert.json"), "w"),
              ensure_ascii=False, indent=1)

    print("官方布局：%s（%d 个文件，官方 slug = %s）" % (ship, n, rec["task_id"]))
    if rewritten:
        print("  改写了 %d 处内部名字（转换替你做的）" % len(rewritten))
    for x in rec["leaking"][:8]:
        print("  仍然泄漏：%s" % x)
    print("测量树：%s（ship + %s）" % (run, " ".join(SIDECAR_DIRS + [f for f in SIDECAR_FILES])))
    for m in missing:
        print("  边料缺：%s" % m)

    # 目录权限位（issue #144）：文件位靠 copy2 保住了，目录位三条创建路径都没管。
    # 不搬的后果是跨包的泄题面 —— 判据入口 chmod 之前，隐藏测试的**文件名**可列。
    _nmode, _msample = _mirror_dir_modes(pkg, run)
    if _nmode:
        print("  目录权限位搬回 %d 个（%s）" % (_nmode, "; ".join(_msample)))
    else:
        print("  目录权限位：转换树和题包一致，没有要搬的")

    # 泄漏和缺 EXPECTED.json 都是硬失败：前者是 A 类，后者等于**没法测量**（空臂集会假 PASS，吃过一次）。
    if rec["leaking"]:
        print("CONVERT FAIL  转换后仍有 %d 处泄漏" % len(rec["leaking"]))
        return 1
    if "arms/EXPECTED.json" in missing or "task.toml" in missing:
        print("CONVERT FAIL  测量树缺 %s —— 这不是通过，是没法量" % ",".join(missing))
        return 1
    print("CONVERT PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
