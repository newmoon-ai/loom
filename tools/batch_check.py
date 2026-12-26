#!/usr/bin/env python3
"""batch_check.py <题包目录> [--gates] [--rollout N] [--model M] [--jobs K] [--out FILE]

对一个目录下的**所有题包**批量做两件事之一或两件：

  --gates       用**当前版本**重跑三道闸门（格式 / 泄漏 / 臂）+ 封印校验，出一张汇总表
  --rollout N   每个包跑 N 次真实解题并判分（走 rollout.py，它自己管并发）

为什么要这个：验收一批题包时，这三道闸门要逐包重跑 —— 2026-11-27 那天我手工跑了十几遍，
每遍都要先设 `LOOM_ROOT`/`LOOM_ADAPTER` 再拼命令，错一个字就白跑。而且**「闸门全过」必须带版本**：
同一个包在旧闸门下 78–90 项全过，用新版重跑直接 FAIL（外部质检就是用这一点推翻了两个包）。
所以这里每次都把闸门版本记进输出。

类别从题包的 `meta.json`（`category` 字段）读，用来找对应的 `quality.toml`；读不到就按目录名猜。
只读题包。汇总文件由 `--out` 指定，每行的 `receipt_dir` 指向该题包在 `<out>.d/` 下的回执目录。
批内包名唯一时沿用 `<out>.d/<包名>/`，同名时为每个题包另分配独立目录。
"""
import argparse
import concurrent.futures as cf
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from itertools import count
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

# 允许用 $CODE 指向已发布的 core（这个脚本常被单独拷到别处跑，而发布目录是不可变的）。
# **开跑就把版本钉死**：$CODE 通常指向 Loom-deploy/current 这个符号链接，而一批题包要跑几小时，
# 期间可能连发好几版 —— 2026-11-27 实测一张 6 行的表里出现了 41 / 44 / 45 三个闸门版本，
# 其中那行 PASS 是旧版给的（不含当轮新规则）。那正是我们要求各线「三份闸门输出同一版本」的理由，
# 工具自己不能犯。realpath 一次，整批都用这一份。
CORE = os.path.realpath(os.environ.get("CODE") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core"))


def sh(*a, capture_timeout=False, **kw):
    kw.setdefault("capture_output", True)
    kw.setdefault("text", True)
    kw.setdefault("timeout", 3600)
    try:
        return subprocess.run(list(a), **kw)
    except subprocess.TimeoutExpired as e:
        if not capture_timeout:
            # Preserve the gates' distinction between a silent timeout and
            # interrupted stdout, which never supplied a complete verdict.
            if e.stdout:
                raise
            return subprocess.CompletedProcess(a, 124, "", "timeout")
        # TimeoutExpired stores captured output as bytes even in text mode.
        stdout = (e.stdout or b"").decode(errors="replace")
        stderr = (e.stderr or b"").decode(errors="replace")
        return subprocess.CompletedProcess(a, 124, stdout, stderr + "\ntimeout\n")


def pkgs_under(d):
    out = []
    for root, dirs, files in os.walk(d):
        if "task.toml" in files:
            out.append(root)
            dirs[:] = []          # 题包内部不再往下找
    return sorted(out)


def category_of(p):
    try:
        m = json.load(open(os.path.join(p, "meta.json")))
        c = m.get("category")
        if c:
            return str(c)
    except Exception:
        pass
    mt = re.search(r"(\d\d-[a-z-]+)", p)
    return mt.group(1) if mt else ""


def plan_receipts(packages, outdir):
    names = [os.path.basename(os.path.abspath(p)) for p in packages]
    counts = Counter(names)
    numbers = count(1)
    for p, name in zip(packages, names):
        leaf = name
        if counts[name] > 1:
            # 给所有真实包名留位，包括名字本身形如 receipt-1 的包。
            while leaf in counts:
                leaf = "receipt-%d" % next(numbers)
        yield {"pkg": p, "name": name, "receipt_dir": os.path.join(outdir, leaf)}


def rollout_task(pkg):
    try:
        with open(os.path.join(pkg, "task.toml"), "rb") as f:
            config = tomllib.load(f)
    except (OSError, ValueError, RecursionError):
        return None, None  # rollout.py reports the original failure in its log.
    task, loom = config.get("task", {}), config.get("loom", {})
    if isinstance(task, dict) and isinstance(loom, dict):
        name = task.get("name") or os.path.basename(os.path.abspath(pkg))
        # A multiline name still determines where rollout.py extracts files.
        if isinstance(name, str) and "\x00" not in name:
            return name, loom.get("judge", "ratio")
    return None, None


def rollout_measurements(stdout, task_id, judge, attempts, out_root):
    # Match the complete startup record using the task configuration. A
    # newline in the printed judge is still part of that record.
    if task_id is None:
        return {}, "无法从 task.toml 确认任务 ID"
    if "\n" in task_id or "\r" in task_id:
        return {}, "任务 ID 含换行，无法确认 rollout 完成行"
    report = re.compile(re.escape(task_id) +
                        r" attempt([1-9][0-9]*) reward=(\S+) valid=(True|False) agent_end=\S+(?: (.*))?")
    if stdout.startswith("task=") and not report.fullmatch(stdout.partition("\n")[0]):
        tail = f" judge={judge} attempts={attempts} out={os.path.abspath(out_root)}\n"
        tail = tail.replace("\r\n", "\n").replace("\r", "\n")
        header = re.match(re.escape(f"task={task_id} image=") + r"(?s:.{1,19}?)" + re.escape(tail), stdout)
        if not header:
            return {}, "rollout 启动记录格式不受支持"
        stdout = stdout[header.end():]

    # one_attempt emits this completion line after writing the result and
    # index. The final aggregate reads shared history.
    rewards = {}
    seen = set()
    reason = ""
    for line in stdout.split("\n"):
        # A task ID may itself start with a diagnostic prefix. Only
        # interpret non-records as boundaries of the attempt output.
        match = report.fullmatch(line)
        if not match:
            # No-index diagnostics may quote entire historical logs.
            if line.startswith("一次有效测量都没有："):
                reason = reason or "本次未生成 rollout 索引"
                break
            if (line.startswith("镜像装不进来，停止：")
                    or re.match(r"valid [0-9]+/[0-9]+ +mean reward ", line)):
                break
            continue
        attempt, reward, valid, detail = match.groups()
        if len(attempt) > len(str(attempts)) or int(attempt) > attempts:
            continue
        if attempt in seen:
            rewards.pop(attempt, None)
            reason = f"attempt{attempt} 有多条完成记录，无法确认测量"
            continue
        seen.add(attempt)
        if valid == "False":
            reason = detail or f"attempt{attempt} valid=False"
            continue
        if re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", reward):
            value = float(reward)
            if math.isfinite(value):
                rewards[attempt] = value
                continue
        reason = f"attempt{attempt} 分数格式不受支持"

    return rewards, reason


def attempt_dirs(out_root, task_id, model, attempts):
    if task_id is None:
        return
    # Match rollout.py's --out normalization and attempt layout.
    root = os.path.join(os.path.abspath(out_root), task_id.replace("/", "__"), model)
    for n in range(1, attempts + 1):
        yield os.path.join(root, f"attempt{n}")


def attempt_result_stats(*attempt_args):
    results = {}
    for directory in attempt_dirs(*attempt_args):
        path = os.path.join(directory, "result.json")
        try:
            info = os.stat(path)
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode):
            results[path] = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    return results


def attempt_failure(path, task_id):
    # Capture the executor's early-return diagnostic now. A later rollout
    # may overwrite result.json, and stdout may only show index history.
    try:
        with open(path, encoding="utf-8") as stream:
            result = json.load(stream)
    except (OSError, ValueError, RecursionError):
        return ""
    if not isinstance(result, dict) or result.get("task_id") != task_id or result.get("valid") is not False:
        return ""
    fields = (result.get("invalid_reason"), result.get("detail"))
    message = " ".join(field.strip() for field in fields if isinstance(field, str))
    return message.encode("utf-8", "backslashreplace").decode("utf-8")


def overlapping_paths(owners, fresh=()):
    # A destination can also be inside another package's write tree.
    conflicts = {}
    for path, packages in owners.items():
        overlapping = packages.copy()
        for parent in path.parents:
            overlapping.update(owners.get(parent, ()))
        if len(overlapping) > 1:
            # pkgs_under schedules in sorted order. Only the first serial
            # writer may claim a fresh tree, including nested destinations.
            first = min(overlapping)
            if first in fresh:
                overlapping.remove(first)
            for pkg in overlapping:
                conflicts.setdefault(pkg, path)
    return conflicts


def archive_path(path, references):
    # realpath alone loses the links an earlier extraction can replace.
    # Inspect each link's own path before following it, including prefixes
    # before "..". Resolve its parent so aliases name the same directory entry.
    pending = [Path(path)]
    while pending:
        current = pending.pop()
        for part in (current, *current.parents):
            if part.name == "..":
                references.add(Path(os.path.realpath(part.parent)))
            elif part.is_symlink():
                link = Path(os.path.realpath(part.parent)) / part.name
                if link not in references:
                    references.add(link)
                    pending.append(link.parent / os.readlink(link))
    return Path(os.path.realpath(path))


def linked_submission_dirs(submission, archive, references, file_ids, plan):
    # Follow directory aliases inside the archive, once per physical
    # directory. Never walk arbitrary external trees via an old submission.
    pending = [submission]
    seen = set()
    while pending:
        directory = pending.pop()
        if directory in seen:
            continue
        seen.add(directory)
        if not directory.is_relative_to(archive):
            raise ValueError("submission outside archive")
        with os.scandir(directory) as entries:
            for entry in entries:
                if not entry.is_symlink():
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(Path(entry.path))
                    elif entry.is_file():
                        info = entry.stat()
                        if info.st_nlink > 1:
                            plan.isolate = True
                            file_ids.add((info.st_dev, info.st_ino))
                    continue

                # An extractor may follow an existing link or reject it.
                # Write to a fresh directory in either case. Keep scanning
                # so other writers are also protected from old aliases.
                plan.isolate = True
                # Local chains need no resolution. Any link leaving this
                # subtree will itself be inspected, even in a cycle.
                link = Path(os.readlink(entry.path))
                if ".." not in link.parts and (directory / link).is_relative_to(directory):
                    continue
                target = archive_path(entry.path, references)
                if entry.is_file():
                    references.add(target)
                    info = entry.stat()
                    file_ids.add((info.st_dev, info.st_ino))
                    continue
                # A dangling link may resolve to a directory after extraction.
                yield target
                if entry.is_dir():
                    pending.append(target)


@dataclass
class RolloutPlan:
    conflict: Path = None
    isolate: bool = False
    private_index: bool = False
    log_mode: str = "fixed"


def package_env(category, adapters):
    env = dict(os.environ)
    env["LOOM_ADAPTER"] = os.path.join(adapters, category) if category else env.get("LOOM_ADAPTER", "")
    return env


def missing_image_archive(pkg, adapters):
    # Only probe an otherwise blocking collision. A missing archive alone
    # says nothing about local availability. Use the pinned image resolver
    # (including alternate digests) only when there is nothing to load.
    try:
        with open(os.path.join(pkg, "environment", "IMAGE.json")) as f:
            image = json.load(f)
        archive = image.get("archive") if isinstance(image, dict) else None
        if not isinstance(archive, str) or not archive or os.path.isfile(os.path.join(pkg, archive)):
            return False
        check = sh("bash", os.path.join(CORE, "tools", "ensure_image.sh"), pkg,
                   env=package_env(category_of(pkg), adapters), capture_timeout=True)
        return check.returncode == 3
    except (OSError, ValueError, RecursionError):
        return False


def rollout_plans(outdir, destinations, tasks, model, attempts, parallel, adapters):
    plans = {pkg: RolloutPlan() for pkg in tasks}
    # A single-package rerun can also have links in an old submission.

    owners = {}
    writers = {}
    log_links = {}
    references = {}
    fresh = set() if parallel else set(tasks)
    submissions = []
    unsafe = set()
    archive = Path(os.path.realpath(outdir))

    def register(pkg, role, path):
        # Match a not-yet-created file by destination and an existing hard
        # link by device/inode. Keep the role: relocating an attempt alone
        # leaves both its append-only index and its fixed log in place.
        writer = (pkg, role)
        refs = references.setdefault(writer, set())
        try:
            target = archive_path(path, refs)
            writers.setdefault(target, set()).add(writer)
            if role != "attempt" or target != path:
                refs.add(target)
            if role == "log":
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink > 1):
                    log_links[writer] = Path(os.path.realpath(path.parent)) / path.name
            info = target.stat()
            if stat.S_ISREG(info.st_mode):
                writers.setdefault((info.st_dev, info.st_ino), set()).add(writer)
        except FileNotFoundError:
            pass
        except (OSError, RecursionError):
            unsafe.add(writer)

    for pkg, (task_id, _) in tasks.items():
        package_dir = Path(destinations[pkg]).absolute()
        register(pkg, "log", package_dir / "rollout.txt")
        # Even packages that fail read_pkg write a log, but no attempt.
        if task_id is None or not os.path.isfile(os.path.join(pkg, "environment", "IMAGE.json")):
            continue
        root = package_dir / "rollout"
        register(pkg, "index", root / "index.jsonl")
        refs = references.setdefault((pkg, "attempt"), set())
        for directory in attempt_dirs(root, task_id, model, attempts):
            try:
                attempt = archive_path(directory, refs)
                submission = archive_path(attempt / "submission", refs)
                if (attempt / "submission").is_symlink():
                    plans[pkg].isolate = True
                if attempt.exists():
                    fresh.discard(pkg)
                for path in (attempt, submission):
                    owners.setdefault(path, set()).add(pkg)
                if submission.is_dir():
                    submissions.append((pkg, submission))
                for name in ("result.json", "instruction.md", "trace.jsonl", "stderr.txt"):
                    register(pkg, "attempt", attempt / name)
                register(pkg, "attempt", submission / "artifact.tar.gz")
            except (OSError, RecursionError):
                unsafe.add((pkg, "attempt"))

    if parallel:
        conflicts = overlapping_paths(owners)
        blocked = {pkg for pkg in conflicts if missing_image_archive(pkg, adapters)}
        if blocked:
            # Still launch for the original diagnostic. Give it an independent
            # destination in case the local image becomes available meanwhile.
            for packages in owners.values():
                packages.difference_update(blocked)
            unsafe.update((pkg, "index") for pkg in blocked)
            conflicts = overlapping_paths(owners)
        for pkg, path in conflicts.items():
            plans[pkg].conflict = path

    for pkg, submission in submissions:
        if plans[pkg].conflict or (pkg, "index") in unsafe:
            continue
        try:
            file_ids = set()
            refs = references[pkg, "attempt"]
            for target in linked_submission_dirs(submission, archive, refs, file_ids, plans[pkg]):
                owners.setdefault(target, set()).add(pkg)
            for key in file_ids:
                unsafe.update(w for w in writers.get(key, ()) if w != (pkg, "attempt"))
        except (OSError, ValueError, RecursionError):
            unsafe.add((pkg, "attempt"))

    for pkg in overlapping_paths(owners, fresh):
        plans[pkg].isolate = True
    for writer, targets in references.items():
        pkg, role = writer
        own_tree = {pkg} if role == "attempt" else set()
        for target in targets:
            if any(owners.get(path, set()) - own_tree for path in (target, *target.parents)):
                unsafe.add(writer)
                break

    # Keep logs readable after subsequent writes. Multiple logs sharing a
    # name are handled in completion order by RolloutLogs as before.
    for group in writers.values():
        roles = {role for _, role in group}
        if "log" in roles and len(roles) > 1:
            unsafe.update(w for w in group if w[1] != "log" or w in log_links)
        elif "index" in roles:
            unsafe.update(w for w in group if w[1] == "attempt")

    for pkg, plan in plans.items():
        plan.private_index = (pkg, "index") in unsafe
        plan.isolate |= plan.private_index or (pkg, "attempt") in unsafe
        if (pkg, "log") in unsafe:
            plan.log_mode = "separate"
            # Detach an outgoing link only if the directory entry itself
            # isn't a grading input or a step in another write path.
            link = log_links.get((pkg, "log"))
            if (link and not any(owners.get(p) for p in (link, *link.parents))
                    and not any(link in refs for (_, role), refs in references.items() if role != "log")):
                plan.log_mode = "replace"
    return plans


def new_archive_dir(package_dir, prefix, extra=()):
    outdir = os.path.dirname(package_dir)
    for parent in (outdir, package_dir, os.path.dirname(outdir) or ".", *extra):
        try:
            return tempfile.mkdtemp(prefix=prefix, dir=parent)
        except OSError:
            continue
    return None


def rollout_destination(package_dir, task_id, model, attempts, plan):
    root = os.path.join(package_dir, "rollout")
    if not plan.isolate:
        return root

    # Isolation was decided for the whole batch. A model link can change
    # before the executor creates even the first attempt.
    directories = list(attempt_dirs(root, task_id, model, attempts))
    # Keep the complete attempt even if the usual archive parents are
    # read-only. The executor has already discarded its container on return.
    parents = [os.path.dirname(d) for d in directories]
    isolated = new_archive_dir(package_dir, "rollout-", directories + parents)
    if isolated is None:
        isolated = tempfile.mkdtemp(prefix="rollout-")
    base = os.path.realpath(isolated)
    for directory in attempt_dirs(isolated, task_id, model, attempts):
        if os.path.commonpath((base, os.path.realpath(directory))) != base:
            raise ValueError(f"尝试路径超出独立 rollout 目录：{directory}")
    if not plan.private_index and os.path.isdir(root):
        os.symlink(os.path.abspath(os.path.join(root, "index.jsonl")),
                   os.path.join(isolated, "index.jsonl"))
    return isolated


class RolloutLogs:
    """Refresh each fixed log once per batch, in actual completion order."""

    def __init__(self):
        self.written = set()
        self.replaced = set()
        self.lock = threading.Lock()

    def write(self, package_dir, output, mode):
        log = os.path.join(package_dir, "rollout.txt")
        if mode != "fixed":
            # Never truncate the aliased file. Publish a new log atomically
            # when safe, otherwise keep its separate path in the summary.
            folder = new_archive_dir(package_dir, "rollout-log-") or tempfile.mkdtemp(prefix="rollout-log-")
            separate = os.path.join(folder, "rollout.txt")
            with open(separate, "w") as stream:
                stream.write(output)
            if mode == "replace":
                key = os.path.realpath(package_dir)
                with self.lock:
                    if key not in self.replaced:
                        try:
                            os.replace(separate, log)
                        except OSError:
                            return separate
                        self.replaced.add(key)
                        os.rmdir(folder)
                        return log
            return separate
        with self.lock, open(log, "a") as stream:
            info = os.fstat(stream.fileno())
            key = info.st_dev, info.st_ino
            if key not in self.written:
                stream.truncate(0)
                self.written.add(key)
            else:
                # Also handles different names pointing at the same file.
                folder = new_archive_dir(package_dir, "rollout-log-")
                if folder:
                    separate = os.path.join(folder, "rollout.txt")
                    with open(separate, "w") as other:
                        other.write(output)
                    return separate
                # No new directory is possible. Append without interleaving.
            stream.write(output)
        return log


def one_pkg(r, adapters, outdir, do_gates, rollout_n, model, task, plan, logs):
    p, name = r["pkg"], r["name"]
    cat = category_of(p)
    env = package_env(cat, adapters)
    od = r["receipt_dir"]
    os.makedirs(od, exist_ok=True)
    r["category"] = cat
    py = env.get("LOOM_PY") or sys.executable

    if do_gates:
        q = os.path.join(env["LOOM_ADAPTER"], "quality.toml")
        a = [py, os.path.join(CORE, "tools", "check_delivery.py"), p]
        if os.path.exists(q):
            a += ["--quality", q]
        v = sh(*a, env=env)
        open(os.path.join(od, "pkg.txt"), "w").write(v.stdout + v.stderr)
        r["fmt"] = "PASS" if "OVERALL PASS" in v.stdout else "FAIL"
        r["fmt_fails"] = [l for l in v.stdout.splitlines() if l.startswith("FAIL")]
        mv = re.search(r"^== 闸门版本 (\S+)", v.stdout, re.M)
        r["gate_version"] = mv.group(1) if mv else "?"

        v = sh("bash", os.path.join(CORE, "tools", "leakscan.sh"), p, env=env, timeout=1800)
        open(os.path.join(od, "leak.txt"), "w").write(v.stdout + v.stderr)
        r["leak"] = "PASS" if "LEAKSCAN PASS" in v.stdout else "FAIL"

        v = sh(py, os.path.join(CORE, "tools", "run_arms.py"), p,
               "--out", os.path.join(od, "arms"), env=env, timeout=7200)
        open(os.path.join(od, "arms.txt"), "w").write(v.stdout + v.stderr)
        # 三态照实记。压成二值的话，一批里「没量到」和「真的不符期望」在汇总表上
        # 长得一样，而这两者的处置完全不同（补测量重跑 vs 退回作者）。
        _av = re.search(r"^verdict=(PASS|UNDECIDABLE|FAIL)", v.stdout, re.M)
        r["arms"] = _av.group(1) if _av else "FAIL"
        md = re.search(r"determinism (\d+) 次: (\[[^\]]*\])", v.stdout)
        r["determinism"] = (md.group(1) + "次 " + md.group(2)) if md else "?"

        v = sh("bash", "-c", "sha256sum -c SHA256SUMS 2>/dev/null | grep -vc ': OK$'", cwd=p)
        r["seal_drift"] = (v.stdout or "").strip() or "?"

    if not rollout_n:
        return
    if plan.conflict:
        r.update(rollout_n=0, rollout_rewards=[], rollout_pass=0,
                 rollout_reason=f"同批题包的 rollout 尝试写入路径冲突：{plan.conflict}")
        return

    task_id, judge = task
    model_id = model or env.get("LOOM_MODEL", "")
    rollout_root = rollout_destination(od, task_id, model_id, rollout_n, plan)
    if rollout_root != os.path.join(od, "rollout"):
        r["rollout_root"] = rollout_root
    a = [py, os.path.join(CORE, "tools", "rollout.py"), p, "--attempts", str(rollout_n),
         "--out", rollout_root]
    if model:
        a += ["--model", model]
    result_args = rollout_root, task_id, model_id, rollout_n
    previous_results = attempt_result_stats(*result_args)
    v = sh(*a, env=env, timeout=14400, capture_timeout=True, errors="backslashreplace")
    rewards, reason = rollout_measurements(v.stdout, task_id, judge, rollout_n, rollout_root)
    rw = list(rewards.values())
    r["rollout_n"] = len(rw)
    r["rollout_rewards"] = rw
    r["rollout_pass"] = sum(1 for x in rw if x >= 1.0)
    try:
        r["rollout_log"] = logs.write(od, v.stdout + v.stderr, plan.log_mode)
    except OSError as e:
        r["error"] = str(e)
    if not rw:
        # On an early child failure, surface its diagnostic as well as the log path.
        if v.returncode:
            # Prefer a known failure over the last line of a quoted archive.
            diagnostic = "\n".join(line for line in v.stderr.splitlines() if not line.startswith("[env]")) or reason or v.stdout.strip()
            lines = [line for line in diagnostic.splitlines() if line.strip() and not line.startswith("[env]")]
            if lines:
                reason = lines[-1]
        reason = reason or "本次没有可确认的有效尝试完成行"
        # Early attempt failures can be absent from stdout when an older index exists.
        # Locate updated diagnostics; archived scores never enter the measurement count.
        sources = [r["rollout_log"]] if "rollout_log" in r else []
        for path, current in attempt_result_stats(*result_args).items():
            if current != previous_results.get(path) and os.access(path, os.R_OK):
                failure = attempt_failure(path, task_id)
                if failure:
                    if failure != reason:
                        reason += "；" + failure
                else:
                    sources.append(path)
        r["rollout_reason"] = reason
        if sources:
            r["rollout_reason"] += f"（见 {'、'.join(sources)}）"
        if "error" in r:
            r["rollout_reason"] += f"；原始日志写入失败：{r['error']}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--adapters", default=os.path.join(os.path.dirname(CORE), "adapters"))
    ap.add_argument("--gates", action="store_true")
    ap.add_argument("--rollout", type=int, default=0)
    ap.add_argument("--model", default="")
    ap.add_argument("--jobs", type=int, default=1, help="并行几个包；闸门要起容器，默认 1")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    if not (a.gates or a.rollout):
        sys.exit("至少给一个：--gates 或 --rollout N")

    ps = pkgs_under(a.dir)
    if not ps:
        sys.exit("这个目录下没有题包（找不到 task.toml）：" + a.dir)
    input_dirs = {Path(p).resolve() for p in ps}
    default_dir = Path(a.dir).resolve()
    if default_dir in input_dirs:
        default_dir = default_dir.parent
    out = a.out or str(default_dir / ("batch-%s.json" % time.strftime("%Y%m%dT%H%M%S")))
    outdir = os.path.realpath(out + ".d")
    planned = list(plan_receipts(ps, outdir))
    for destination in (out, outdir, *(row["receipt_dir"] for row in planned)):
        path = Path(destination).resolve()
        if path in input_dirs or input_dirs.intersection(path.parents):
            sys.exit("汇总和回执必须写在题包目录之外：" + destination)
    os.makedirs(outdir, exist_ok=True)
    _pin = ""
    _vf = os.path.join(os.path.dirname(CORE), "VERSION")
    if os.path.exists(_vf):
        _pin = open(_vf).read().strip()
    print("题包 %d 个 · 闸门钉在 %s（整批同一版）→ %s" % (len(ps), _pin or os.path.basename(os.path.dirname(CORE)), out))

    tasks = {p: rollout_task(p) for p in ps} if a.rollout else {}
    logs = RolloutLogs()
    jobs = max(1, a.jobs)
    plans = rollout_plans(
        outdir, {r["pkg"]: r["receipt_dir"] for r in planned}, tasks, a.model or os.environ.get("LOOM_MODEL", ""), a.rollout, jobs > 1, a.adapters)
    rows = []
    with cf.ThreadPoolExecutor(max_workers=jobs) as ex:
        futs = {}
        for row in planned:
            # Keep completed gate verdicts even if a later rollout step fails.
            p = row["pkg"]
            future = ex.submit(one_pkg, row, a.adapters, outdir, a.gates, a.rollout, a.model,
                               tasks.get(p), plans.get(p), logs)
            futs[future] = row
        for f in cf.as_completed(futs):
            row = futs[f]
            try:
                f.result()
            except Exception as e:
                if not a.rollout:
                    # Gate-only errors historically omit incomplete gate results.
                    row = {k: row[k] for k in ("pkg", "name", "receipt_dir")}
                row["error"] = str(e)[:200]
                if a.rollout and not row.get("rollout_n"):
                    row.update(rollout_n=0, rollout_rewards=[], rollout_pass=0)
                    row.setdefault("rollout_reason", str(e) or type(e).__name__)
            rows.append(row)
            print("  完成 %d/%d" % (len(rows), len(ps)), flush=True)

    rows.sort(key=lambda r: r.get("name", ""))
    with open(out, "w", encoding="utf-8", errors="backslashreplace") as summary:
        json.dump(rows, summary, indent=1, ensure_ascii=False)
    print()
    hdr = "%-42s %-6s %-6s %-6s %-8s %-18s %s  %s" % (
        "题包", "格式", "泄漏", "臂", "封印漂", "确定性", "闸门版本", "回执目录")
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        if "error" in r and "seal_drift" not in r:
            print("%-42s 跑不起来: %s  %s" % (r["name"][:42], r["error"][:60], r["receipt_dir"]))
        else:
            print("%-42s %-6s %-6s %-6s %-8s %-18s %s  %s" % (
                r["name"][:42], r.get("fmt", "-"), r.get("leak", "-"), r.get("arms", "-"),
                r.get("seal_drift", "-"), r.get("determinism", "-"), r.get("gate_version", "-"), r["receipt_dir"]))
            for l in r.get("fmt_fails", [])[:3]:
                print("      %s" % l[:120])
            if "error" in r and r.get("rollout_n"):
                print("      rollout 错误：%s" % r["error"])
        if r.get("rollout_n"):
            print("      rollout %d 次，满分 %d 次：%s" % (r["rollout_n"], r["rollout_pass"], r["rollout_rewards"]))
        elif "rollout_reason" in r:
            print("      rollout 0 次有效测量：%s" % r["rollout_reason"])
    bad = [r for r in rows if "error" in r or any(r.get(k) == "FAIL" for k in ("fmt", "leak", "arms"))]
    unmeasured = sum(r["rollout_n"] == 0 for r in rows) if a.rollout else 0
    if unmeasured:
        print("\n批次未完成：%d/%d 个题包没有有效 rollout 测量" % (unmeasured, len(rows)))
    else:
        print("\n%d/%d 全绿" % (len(rows) - len(bad), len(rows)))
    sys.exit(1 if bad or unmeasured else 0)


if __name__ == "__main__":
    main()
