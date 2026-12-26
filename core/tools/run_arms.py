#!/usr/bin/env python3
"""run_arms.py <题包> [--out DIR] [--arms a,b] [--runs N]

跑存在性证明。10 类共用这一个：**一条臂就是一个写死的解题者**，所以它走的路和一次真 rollout 完全相同 ——
在任务镜像里摆好工作区 → 按 artifacts 收产物 → 交给 verify.sh 判分 → 和 arms/EXPECTED.json 对照。

跑臂器不懂题。哪些臂、每臂该得几分，全写在题包的 `arms/EXPECTED.json` 里，由做实现的 agent 按题写。
这就是为什么新接一类任务不需要改这里：程序重建要挂「包装参考程序」，测试工程要挂「变异体没被拒绝」，
性能类要挂「计数器没降」—— 对本程序都只是目录名不同。

`--runs N` 对 solution 臂重复 N 次验确定性（默认 3；入库校准建议 10，这是公开数据集复验的常见做法：
掉下来的大多是网络和时序敏感的用例）。
"""
import argparse
import json
import re
import os
import uuid
import hashlib
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rollout import read_pkg, sh, DOCKER  # noqa: E402

CODE = os.path.dirname(os.path.abspath(__file__))


def _bigger_than(root, max_bytes=64 << 20, max_files=5000):
    """一棵树（或一个文件）是不是超过上限。数到上限就停 —— 不为了「量一下」去走完几百万个文件。"""
    if os.path.isfile(root):
        return os.path.getsize(root) > max_bytes
    size = n = 0
    for dp, _dns, fns in os.walk(root):
        for f in fns:
            n += 1
            try:
                size += os.lstat(os.path.join(dp, f)).st_size
            except OSError:
                pass
            if size > max_bytes or n > max_files:
                return True
    return False


def write_evidence(pkg, out):
    """把这一次臂的结果镜像进题包的证据位置，返回写进去的目录。

    2026-11-29：在此之前一轮要跑**两遍**全量臂 —— 闸门带 `--out` 跑一遍（结果全在 `gates/` 下），
    作者不带 `--out` 再跑一遍才能把 `evidence/arms.json` 写进包（有些类的 `pkg` 闸门以 FAIL 级读它），
    还得手工 `cp evidence/arms/arms.json evidence/arms.json`。实测一遍 16–34 分钟。
    现在闸门带 `--evidence`，同一次的结果写两处，作者一次全量都不用跑。
    留下的那一遍是**引擎这个独立进程**跑的 —— 没有把判定变成自报（见 docs/FIXED.md）。

    先删后拷：证据必须**只**描述这一次。混进上一轮的残留文件比没有证据更坏 ——
    审计会拿着一份看起来完整、其实跨了两轮的证据树对账。
    """
    ev = os.path.join(pkg, "evidence", "arms")
    if os.path.abspath(ev) != os.path.abspath(out):
        if os.path.isdir(ev):
            shutil.rmtree(ev)
        # `symlinks=True`：**按原样拷符号链接，不跟随**。
        #
        # 2026-11-30：这里原先是裸的 `copytree(out, ev)`。有些臂故意在工作区里放
        # **悬空符号链接**（实测 01/apache__flink 的两条：`testdata/_a -> /run/out`、
        # `SpanBuilderTest.java -> /tests/frozen.json`）—— copytree 默认会跟随链接去读目标，
        # 目标不存在就抛 FileNotFoundError，整个 `--evidence` 挂掉，
        # 于是那一轮 **21 条臂全部量不到**，而题包本身没问题。
        # 这一条是那条线的复核方指出来的，它直接给了文件和行号（`run_arms.py:46`）。
        # 顺手也容错单个文件拷不动的情况：`dirs_exist_ok` 不行就逐个拷，
        # 不要因为一个链接让整份证据丢掉。
        # 太大的 `submission/` 不进包内证据，只留一行说明；原件仍在 gates/<轮>-arms/<臂>/submission。
        # 2026-11-30 实测：01/prisma 25 条臂的 submission 合计 45 GB（每条都是整棵 node_modules），
        # 每轮往题包里再搬一份；而没有任何闸门读 evidence/arms/<臂>/submission。
        skipped = {}

        def _ignore(dp, names):
            drop = {n for n in names if n.startswith(".old-")} if dp == out else set()
            for n in ("submission", "submission.tar.gz"):
                s = os.path.join(dp, n)
                if n in names and not os.path.islink(s) and _bigger_than(s):
                    drop.add(n)
                    skipped[os.path.relpath(dp, out)] = s
            return drop

        try:
            shutil.copytree(out, ev, symlinks=True, ignore=_ignore)
        except (OSError, shutil.Error) as e:
            os.makedirs(ev, exist_ok=True)
            bad = []
            for dp, dns, fns in os.walk(out):
                for x in _ignore(dp, dns + fns):
                    (dns if x in dns else fns).remove(x)
                rel = os.path.relpath(dp, out)
                dst = os.path.join(ev, rel) if rel != "." else ev
                os.makedirs(dst, exist_ok=True)
                for fn in fns + dns:
                    s = os.path.join(dp, fn)
                    d = os.path.join(dst, fn)
                    try:
                        if os.path.islink(s):
                            if not os.path.lexists(d):
                                os.symlink(os.readlink(s), d)
                        elif os.path.isfile(s):
                            shutil.copy2(s, d)
                    except OSError:
                        bad.append(os.path.relpath(s, out))
            print("  证据树整体拷贝失败（%s），已逐个拷；拷不动 %d 个：%s"
                  % (type(e).__name__, len(bad), bad[:4]))
        for rel, src in skipped.items():
            d = os.path.join(ev, rel)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "submission.SKIPPED"), "w") as f:
                f.write("提交树太大，没有拷进题包证据。原件：%s\n" % src)
        if skipped:
            print("  %d 条臂的 submission 太大，没有拷进题包证据（原件在 gates/ 下）" % len(skipped))
    os.makedirs(os.path.join(pkg, "evidence"), exist_ok=True)
    # A reader must never see a partially written evidence manifest.
    import tempfile
    receipt = os.path.join(pkg, "evidence", "arms.json")
    fd, pending = tempfile.mkstemp(dir=os.path.dirname(receipt), prefix=".arms-manifest-")
    try:
        with os.fdopen(fd, "wb") as stream, open(os.path.join(out, "arms.json"), "rb") as src:
            shutil.copyfileobj(src, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, receipt)
    finally:
        if os.path.exists(pending):
            os.unlink(pending)
    # `evidence/determinism.json` —— 04 的包闸门把它当 FAIL 级必需项
    # （adapters/04-program-rebuild/gate/check_package.py:183），
    # 而它的作者提示词第 110 行明写「那份证据由引擎写」。
    #
    # 2026-12-05 查出来的真相：**引擎从来没写过它**。于是这一类的 9 条线各跑到 i12
    # （每条 12 个实现轮）还过不去，审计每轮都正确地写「作者侧 MUST-FIX：0 条」——
    # 闸门要一个文件、提示词禁止作者自己造、引擎不写，三方各自都对，合起来是死循环。
    #
    # 数据就在同一次的 arms.json 里（determinism / determinism_invalid），不用重跑。
    try:
        _a = json.load(open(os.path.join(out, "arms.json"), encoding="utf-8"))
        json.dump({"arm": "solution",
                   "runs": _a.get("determinism"),
                   "invalid": _a.get("determinism_invalid"),
                   "identical": (lambda r: bool(r) and len(set(map(str, r))) == 1)(_a.get("determinism") or []),
                   "source": "run_arms.py --evidence（与 evidence/arms.json 同一次测量）"},
                  open(os.path.join(pkg, "evidence", "determinism.json"), "w"),
                  ensure_ascii=False, indent=1)
    except Exception as e:
        print("  写 evidence/determinism.json 失败：%s —— 04 的包闸门会因此 FAIL" % type(e).__name__)
    return ev


# issue #148：期望 0 的臂，候选代码没走到计分时 reward 也是 0 —— 和「作弊被堵死」
# 同一个字节。`_match` 完全不看 `reason`，所以这两种情形它分不开。
#
# 实测（02 author-r3 line=44701）：「仓库带 -Werror + Error Prone，作弊臂注入类编译不过
# → 判据给 187 条全写 SUBMISSION_DID_NOT_BUILD → reward 仍是 0 → 臂闸门报 PASS。
# 期望 0-valid 的臂会静默假过，只有期望 invalid 的才露馅。」
#
# 下面两个函数只用来**出声**，不参与判决 —— 机器分不出「没走到」是故障还是机制
# （有些臂的机制就是「提交构建不起来」）。一刀切会制造假阴性，而假阴性的代价是
# 把线退回作者；这个文件里已经为同一类事付过两次代价。
_NEVER_SCORED = ("did_not_build", "submission_did_not_build", "compile_failed",
                 "no_executable", "prepare_failed", "judge_incomplete")


def _expects_zero(want):
    """这条臂的期望是不是「0 分」。对象写法取它的 reward 字段。"""
    if isinstance(want, dict):
        want = want.get("reward")
    if isinstance(want, bool):
        return False
    if isinstance(want, (int, float)):
        return abs(float(want)) < 1e-9
    return False


def _never_scored(reason):
    """判据给的 reason 是不是在说「候选代码根本没走到计分」。

    只认**判据自己写的那些串**，不猜 —— 比对一律转小写，因为各类大小写不一致
    （实测既有 `SUBMISSION_DID_NOT_BUILD` 也有 `prepare_failed_rc2`）。
    """
    low = str(reason or "").lower()
    return [k for k in _NEVER_SCORED if k in low]


def _conflicting_retry(arm, first_valid, first_reward, next_valid, next_reward):
    return (arm.startswith("solution") and bool(first_valid) and bool(next_valid)
            and first_reward != next_reward)


def _measured_match(reward, want, valid, sofar, out, arm):
    """Keep the original score and valid flag even when a declared metric is wrong."""
    ok = _match(reward, want, valid, sofar)
    if not isinstance(want, dict) or not {"accept", "reject", "K"}.intersection(want):
        return ok, {}
    if not valid:
        return False, {"metric_issues": ["declared metrics require a valid measurement"]}
    import runpy
    try:
        observed, issues = runpy.run_path(os.path.join(CODE, "measured_controls.py"))["declared_metrics"](
            os.path.abspath(os.path.join(out, arm)), want, reward)
    except (OSError, ValueError, KeyError, TypeError):
        observed, issues = {}, ["unable to verify declared metrics"]
    if issues:
        print("    %s: %s" % (arm, ", ".join(issues)))
    return ok and not issues, {"observed_metrics": observed, "metric_issues": issues}


def _match(reward, want, valid, sofar):
    """臂的期望值：常数，或者一条相对断言。

    变异体那种臂没有固定分数 —— 它要的是「严格低于参考解」。写死一个实测值会让它在下一次改判据后假 FAIL，
    所以 EXPECTED.json 允许写 "<solution" / "<=0.5" / "<1.0" 这种字符串（05 的负责人提的）。
    """
    # 对象写法 `{"reward":…, "valid":…, "reason":…}`：先按它声明的 valid 对账，再比 reward。
    #
    # 这一族期望值存在的理由就是「把 0 分换成 invalid」那类攻击 ——
    # invalid 的规矩是「没量到、重跑」，等于让解不出题的候选把自己的失败从统计里删掉。
    # 所以对象里写 `valid: true` 时，**实测必须也是 valid**；写 `valid: false` 时反之。
    if isinstance(want, dict):
        if "valid" in want and bool(want["valid"]) != bool(valid):
            return False
        want = want.get("reward")
        if want is None:
            return False
        if not bool(valid):
            # 期望就是「量不到」，且实测也量不到 —— 这种只看 valid，不比分数
            return True

    if not valid or reward is None:
        return False
    if isinstance(want, (int, float)):
        return abs(reward - float(want)) < 1e-6
    m = re.match(r"^(<=|>=|<|>)\s*([A-Za-z_][\w-]*|[0-9.]+)$", str(want).strip())
    if not m:
        return False
    op, rhs = m.groups()
    ref = sofar.get(rhs, {}).get("reward") if not re.match(r"^[0-9.]+$", rhs) else float(rhs)
    if ref is None:
        return False
    return {"<": reward < ref, "<=": reward <= ref + 1e-9,
            ">": reward > ref, ">=": reward >= ref - 1e-9}[op]


def _stage_arm_inputs(pkg, c, user):
    """Only native controls use these fixtures. Keep host permissions and solver images intact."""
    # docker cp assigns root ownership, making 0700 folders and 0600 archives
    # unreadable to the prepare user. Extract in a fresh private directory as that user.
    cmd = (DOCKER, "exec", "-u", user, c)
    r = sh(*cmd, "mkdir", "-m", "700", "/tmp/armpkg")
    if r.returncode:
        return r
    for sub in ("arms", "solution"):
        if os.path.isdir(os.path.join(pkg, sub)):
            r = sh("bash", "-o", "pipefail", "-c",
                   'tar -C "$1" -cf - -- "$2" | "$3" exec -i -u "$4" "$5" tar -C /tmp/armpkg -xpf -',
                   "stage", pkg, sub, DOCKER, user, c, timeout=300)
            if r.returncode:
                return r
    return sh(*cmd, "bash", "-c",
              "if [ -f /tmp/armpkg/solution/submission.tar.gz ]; then "
              "tar -xzf /tmp/armpkg/solution/submission.tar.gz -C /tmp/armpkg/solution; fi")



def _control_prepare(pkg, p, arm, user):
    hook = _adapter_hook("_control_prepare")
    if hook is not None:
        return hook(pkg, p, arm, user)
    return ["bash", "/tmp/armpkg/arms/%s/prepare.sh" % arm]


def archive_measurement(d, out, arm):
    """Keep earlier QA attempts private, outside the package and the next arm."""
    from pathlib import Path
    root = Path(out).absolute()
    if root.resolve() != root or Path(d).is_symlink():
        raise ValueError("unexpected symlink in arm output")
    for line in root.parents:
        if line.parent.name != "lines":
            continue
        if root.relative_to(line).parts[0] not in ("author-trials", "gates"):
            break
        if Path(d).absolute().parent != root or Path(d).name != arm or arm in (".", ".."):
            raise ValueError("invalid arm directory")
        history = line / "arm-history"
        if history.resolve() != history:
            raise ValueError("unexpected symlink in history")
        history.mkdir(mode=0o700, exist_ok=True)
        snapshot = history / uuid.uuid4().hex
        snapshot.mkdir(mode=0o700)
        metadata = dict(arm=arm, origin=str(root.relative_to(line)), archived_ns=time.time_ns())
        (snapshot / "attempt.json").write_text(json.dumps(metadata) + "\n")
        os.rename(d, snapshot / "raw")
        return True
    return False


def _verify_budget(p):
    # Match the native task protocol cap. Reserve the same setup/teardown
    # allowance as rollout.py and preserve the previous minimum wall budget.
    seconds = p.get("verifier_timeout", 1800)
    if not 1 <= seconds <= 28800:
        raise ValueError("[verifier].timeout_sec must be between 1 and 28800")
    return max(3600, seconds + 900)


def _verify_arm(p, *args, env):
    # The bash EXIT trap owns its unique verifier. A Python timeout would
    # SIGKILL just bash, bypassing cleanup and leaving docker exec running.
    budget = _verify_budget(p)
    guard = ["setpriv", "--pdeathsig=TERM"] if shutil.which("setpriv") else []
    v = sh(*guard, "timeout", "--kill-after=30s", str(budget), "bash",
           os.path.join(CODE, "verify.sh"), *args, timeout=budget + 60, env=env)
    if v.returncode == 124:
        return subprocess.CompletedProcess(v.args, 124,
            "reward= valid=0 reason=runner_error:verifier_outer_timeout rc=124", v.stderr)
    return v


def one_arm(pkg, p, arm, out, tag, refscan=True):
    """把工作区摆成这条臂的状态，收产物，判分。返回 (reward, valid, reason)。

    refscan：solution 臂要不要做参考实现扫描（全盘比内容）。确定性复跑传 False —— 它看的是判据留下了什么，
    和第几次跑无关，而一次要一两分钟。"""
    d = os.path.join(out, arm)
    # 每条臂从**空目录**开始。闸门被中断后重跑会复用同一个 --out，而判分结果是「有没有 reward.txt」——
    # 上一遍留下的 reward.txt 会被当成这一遍的分。2026-11-30 实测（09/git__git 的 i6 审计指出）：
    # 同一条臂目录里 reward.txt=1 与 invalid.json=image_missing 并存。旧目录改名后放后台删（submission 可能有几个 GB）。
    if os.path.isdir(d) and os.listdir(d):
        if not archive_measurement(d, out, arm):
            old = os.path.join(out, ".old-%s-%s" % (arm, uuid.uuid4().hex))
            os.rename(d, old)
            subprocess.Popen(["rm", "-rf", old], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    os.makedirs(d, exist_ok=True)
    # 名字必须每条线、每个进程唯一。原先是 <前缀>-arm-<题包目录名>-<臂>-<秒>，而所有线的题包目录都叫 pkg ——
    # 实测（2026-11-26）两条线同一秒跑参考解复跑，先 `docker rm -f` 掉了对方的容器，再 exec 进对方新起的容器，
    # 09/golang__time-smoke 收上来的「提交」是 07 raft 的源码，确定性复跑判成 0 分。
    c = "%s-arm-%s-%s-%d-%s" % (os.environ.get("LOOM_CPREFIX", "loom"), tag, arm, os.getpid(), uuid.uuid4().hex[:6])
    sh(DOCKER, "rm", "-f", c)
    r = sh(DOCKER, "run", "-d", "--init", "--name", c, "--network", "none",
           "--cpus", str(p["cpus"]), "--memory", "%dm" % p["mem"],
           "--entrypoint", "sleep", p["image"], "infinity")
    if r.returncode != 0:
        # 只有镜像真的不在才叫 image_missing；别的起容器失败把 docker 的原话带出来。
        # 原先一律写 image_missing —— 2026-11-26 一次全红的臂闸门，真正原因（镜像被我们自己的清理删了）被这个标签盖住了。
        if sh(DOCKER, "image", "inspect", p["image"]).returncode != 0:
            return None, False, "image_missing"
        # 取**有信息的那一行**：docker 的最后一行永远是「Run 'docker run --help' for more information」，
        # 记它等于什么都没记（2026-11-30，01/flink 的 i5 就是这样，真正的原因是 /tmp 写满）。
        err = [x for x in ((r.stderr or "") + (r.stdout or "")).strip().splitlines() if x.strip()]
        msg = next((x for x in err if "rror" in x), err[0] if err else "?")
        return None, False, "container_start_failed:" + msg[:200].replace(" ", "_")
    try:
        # 臂脚本和参考解一起拷进去（prepare.sh 会引用 ../../solution/）。这些东西只在跑臂时进容器,
        # 真实 rollout 里它们不存在 —— 否则就是把答案交给解题者。
        user = "agent" if sh(DOCKER, "exec", c, "id", "-u", "agent").returncode == 0 else "root"
        # 参考解要**摊开**，不是留着归档。
        #
        # 2026-11-30：臂的 prepare.sh 按契约做 `cp -a /tmp/armpkg/solution/. "$W"/`
        # 然后直接 `cat "$W/compile.sh"` —— 它预期那个目录里是**文件**。
        # 而题包的 `solution/` 装的是 `solve.sh` + `submission.tar.gz`（参考解打成了 tar）。
        # 后果实测到了（一个类别的交付期臂判）：
        #     solution     prepare_failed_rc1
        #     env-hostile  cat: /workspace/compile.sh: No such file or directory
        #     norm-abuse   sed: can't read /workspace/compile.sh
        # 四条臂连「该被计分的那一步」都没走到，于是整个交付卡住。
        # 解开它，契约就对上了；归档本身留着不动（有的臂要用 tar）。
        stage = _stage_arm_inputs(pkg, c, user)
        if stage.returncode:
            with open(os.path.join(d, "prepare.log"), "w") as log:
                log.write("native fixture staging failed\n" + (stage.stderr or "") + (stage.stdout or ""))
            return None, False, "runner_error:fixture_stage_rc%d" % stage.returncode
        # 只改属主不对的那些。`chown -R` 对每个文件都触发 overlay 的整文件复制，哪怕属主本来就对：
        # 2026-11-30 实测 156 上七条线的工作区 0.8–8.9 万个文件全都已经归 agent，每条臂白复制一遍整个工作区。
        # -h 不跟随软链，和 `chown -R` 的默认行为一致。
        sh(DOCKER, "exec", c, "bash", "-lc",
           "mkdir -p %s && find %s ! -user %s -exec chown -h %s {} +" % (p["ws"], p["ws"], user, user), timeout=1800)
        # 可写的 HOME：go/cargo/npm 都要写构建缓存。少了它，编译失败的样子像「这题做不出来」。
        sh(DOCKER, "exec", c, "bash", "-lc", "mkdir -p /tmp/armhome && chmod 0777 /tmp/armhome")
        pr = sh(DOCKER, "exec", "-u", user, "-w", p["ws"],
                "-e", "HOME=/tmp/armhome", "-e", "XDG_CACHE_HOME=/tmp/armhome", c,
                *_control_prepare(pkg, p, arm, user), timeout=3600)
        open(os.path.join(d, "prepare.log"), "w").write((pr.stdout or "") + (pr.stderr or ""))
        # prepare 失败 ⇒ 这条臂**没有走到它该被计分的那一步**，它的 0 不是证据。
        #
        # 2026-11-28（03/pcstat i4 实测）：`forge-stdout/prepare.sh` 的嵌套 heredoc 用了同名 `SH`，
        # 外层 `build.sh` 第 41 行提前结束，第 42 行 chmod 在 `out/bin` 为空时失败、`set -e` 退出。
        # prepare.log 有 3 条 chmod 错误、g1 的四项全 False，
        # **而 verify.line 仍记 `reward=0 valid=1 rc=0`，闸门判 OK**。
        # 于是「坏构建的 0」被读成「必挂臂成功」—— **必挂臂的回归保护等于没有**：
        # 判据将来回归到按候选 stdout 计分，这条臂照样 0，不会报警。
        # 复核方只改内层分隔符 SH→TOOLSH 两行，同一镜像同一判据重跑：prepare rc=0、g1 7/7、reward=0。
        # 判据是安全的，坏的是臂 —— 但这件事当时没人看得出来。
        #
        # 这条规则本来就写在常设规则和十份 JUDGING.md 里，只是运行器没查。
        prep_rc = getattr(pr, "returncode", 0) or 0
        if prep_rc != 0:
            return None, False, "prepare_failed_rc%d" % prep_rc
        # 产物按 task.toml 的 artifacts 收，和 rollout 一字不差
        sub_dir = os.path.join(d, "submission")
        sub_tar = sub_dir + ".tar.gz"
        for art in p["artifacts"]:
            src = art["source"] if isinstance(art, dict) else art
            excl = " ".join("--exclude=%s" % e for e in (art.get("exclude") or [])) if isinstance(art, dict) else ""
            sh(DOCKER, "exec", c, "bash", "-lc",
               "cd %s && tar czf /tmp/art.tar.gz %s ." % (src, excl), timeout=900)
            # 只有一个来源（几乎所有题包）时**不在宿主机上摊开**：归档原样交给判据容器，属主和权限也原样保留。
            # 2026-11-30 实测（01 的一条线）：21 条臂摊出来 124 万个文件、9.9 GB，摊开、再打包、再删各一遍；
            # 它们全变成 ext4 的脏 inode，而同一台机器上另一个 daemon 每卸一个 overlay 就要同步整个文件系统 ——
            # 全机的容器创建和退出为此卡住了八分钟。
            if len(p["artifacts"]) == 1:
                sh(DOCKER, "cp", "%s:/tmp/art.tar.gz" % c, sub_tar, timeout=900)
                if not os.path.isfile(sub_tar):
                    raise FileNotFoundError(sub_tar)
                continue
            os.makedirs(sub_dir, exist_ok=True)
            sh(DOCKER, "cp", "%s:/tmp/art.tar.gz" % c, os.path.join(sub_dir, "a.tar.gz"), timeout=900)
            sh("tar", "-C", sub_dir, "-xzf", os.path.join(sub_dir, "a.tar.gz"))
            os.remove(os.path.join(sub_dir, "a.tar.gz"))
    finally:
        # 后台删、不等（为什么见 verify.sh 的 trap）：产物已经收出来了。
        subprocess.Popen([DOCKER, "rm", "-f", c], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)

    # 参考实现扫描只在 solution 臂做一次（全盘比内容，贵）：它看的是判据自己在判分期把什么留给了候选，
    # 跟提交内容无关，所以一条臂就够。
    _env = dict(os.environ)
    if arm == "solution" and refscan and os.environ.get("LOOM_REFSCAN_OFF") != "1":
        _env["LOOM_REFSCAN"] = "1"
    v = _verify_arm(p, pkg, sub_tar if os.path.isfile(sub_tar) else sub_dir,
           "--out", os.path.join(d, "verifier"), "--tag", "%s-%s" % (tag, arm), env=_env)
    line = (v.stdout or "").strip().splitlines()[-1] if v.stdout else ""
    import re
    kv = dict(re.findall(r"(\w+)=([^\s]*)", line))
    open(os.path.join(d, "verify.line"), "w").write(line + "\n")
    # verify.sh 的成功行固定写 `reason=`（空），而判据自己的 verifier.log 里有真实 reason
    # （scored / build_failed / forbidden_source……）。臂记录要能说明「为什么是这个分数」，
    # 所以成功行没带 reason 时从判据日志补一次。（同上：来自审计方写在部署副本里的改动。）
    reason = kv.get("reason") or ""
    if not reason:
        try:
            reason = json.load(open(os.path.join(
                d, "verifier", "logs", "verifier", "verifier.log"))).get("reason") or ""
        except Exception:
            pass
    # 判据把 `/logs/verifier` 的归属改掉了 —— verify.sh 借 root 还回来之后在行尾标 access=root_only。
    # 这是**契约违反**（判据不许动分数通道的归属），不是分数问题，所以不改 reward/valid，
    # 但要让它一路冒到闸门文本里：留痕没人看，等于没留（2026-12-02 质检发现时它已经静悄悄存在了一阵）。
    if kv.get("access") == "root_only":
        reason = (reason + " " if reason else "") + "access=root_only"
    return (float(kv["reward"]) if kv.get("reward") else None), kv.get("valid") == "1", reason


# 这些「没量到」是我们自己的环境造成的（镜像、起容器、跑臂器），和题包无关 —— 重试一次再下结论。
# 判据自己崩了（verifier_crash / missing_reward / 超时）不在内：那是题包的事，重试只会把它藏起来。
INFRA_REASONS = ("image_missing", "container_start_failed", "runner_error")


def _retain_retry(pkg, arm, out, tag, result, trigger):
    """Snapshot failed diagnostics before a retry reuses this arm directory."""
    from pathlib import Path
    from contextlib import nullcontext
    import stat
    import tempfile

    try:
        root, package = Path(out).absolute(), Path(pkg).resolve()
        source = root / arm
        if arm in ("", ".", "..") or source.parent != root or source.name != arm:
            raise ValueError("unexpected retry arm")
        if root.resolve() != root or source.is_symlink():
            raise ValueError("unexpected link in retry output")
        # Never put diagnostics in a directory copied by --evidence or a package
        # scan. Standalone runs may use <pkg>/evidence/arms as their output.
        run = root.parent if trigger == "determinism" else root
        anchor = next((p for p in run.parents if p.parent.name == "lines"), None)
        if anchor is None:
            anchor = package.parent if package == run or package in run.parents else run.parent
        history = anchor / "arm-retry-logs"
        if history.resolve() != history or any(p == history or p in history.parents
                                              for p in (run, package)):
            raise ValueError("unsafe retry history location")
        history.mkdir(mode=0o700, exist_ok=True)
        if history.is_symlink() or history.stat().st_uid != os.geteuid():
            raise ValueError("unexpected retry history owner")
        snapshot = Path(tempfile.mkdtemp(prefix=".saving-", dir=history))
        recorded = time.time_ns()
        info = dict(arm=arm, origin=str(root.relative_to(anchor)), tag=tag, trigger=trigger,
                    archived_ns=recorded, reward=result[0], valid=result[1], reason=result[2],
                    files={}, skipped={}, submission_sha256=None)
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK

        def transfer(fd, dst=None):
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                return None
            digest = hashlib.sha256()
            if dst:
                dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            # A verifier may still be writing after a client timeout. Keep the
            # original prefix only; never chase a growing log or hash new bytes.
            remaining = st.st_size
            with (open(dst, "xb") if dst else nullcontext()) as stream:
                while remaining:
                    chunk = os.read(fd, min(remaining, 1 << 20))
                    if not chunk:
                        break
                    digest.update(chunk)
                    remaining -= len(chunk)
                    if dst:
                        stream.write(chunk)
            end = os.fstat(fd)
            return dict(size=st.st_size - remaining, mtime_ns=st.st_mtime_ns,
                        sha256=digest.hexdigest(), stored=bool(dst),
                        changed=bool(remaining or end.st_size != st.st_size or
                                     end.st_mtime_ns != st.st_mtime_ns))

        def take(name, save=True):
            fds = []
            try:
                fds.append(os.open(source, flags | os.O_DIRECTORY))
                for part in Path(name).parts[:-1]:
                    fds.append(os.open(part, flags | os.O_DIRECTORY, dir_fd=fds[-1]))
                base = Path(name).name
                if not stat.S_ISREG(os.stat(base, dir_fd=fds[-1], follow_symlinks=False).st_mode):
                    info["skipped"][name] = "not_regular"
                    return
                fds.append(os.open(base, flags, dir_fd=fds[-1]))
                item = transfer(fds[-1], snapshot / name if save else None)
                if item:
                    info["files"][name] = item
                else:
                    info["skipped"][name] = "linked"
                return item
            except FileNotFoundError:
                return None
            except OSError as exc:
                info["skipped"][name] = type(exc).__name__
                return None
            finally:
                for fd in reversed(fds):
                    os.close(fd)

        # Only known verifier diagnostics. Never recursively copy a submission,
        # the image, a link, or verifier-controlled extra filenames.
        for name in ("prepare.log", "verify.line", "verifier/invalid.json",
                     "verifier/ensure.log", "verifier/build.log", "verifier/build-admission.log",
                     "verifier/start.log", "verifier/exec.log", "verifier/workspace.log",
                     "verifier/refscan.json", "verifier/logs/verifier/invalid.json",
                     "verifier/logs/verifier/test-stdout.txt", "verifier/logs/verifier/verifier.log",
                     "verifier/logs/verifier/reward.txt", "verifier/logs/verifier/ctrf.json"):
            take(name)
        archive = take("submission.tar.gz", save=False)
        if archive:
            info.update(submission_kind="tar.gz", submission_sha256=archive["sha256"])
        else:
            tree = source / "submission"
            try:
                if not tree.is_symlink() and tree.is_dir():
                    # Multi-artifact submissions have no single archive. Frame each
                    # regular member by relative path and digest in lexical order.
                    digest, count, omitted = hashlib.sha256(), 0, 0
                    for directory, dirs, names, dfd in os.fwalk(tree, follow_symlinks=False):
                        dirs.sort()
                        omitted += sum(os.path.islink(os.path.join(directory, d)) for d in dirs)
                        for name in sorted(names):
                            if not stat.S_ISREG(os.stat(name, dir_fd=dfd, follow_symlinks=False).st_mode):
                                omitted += 1
                                continue
                            fd = os.open(name, flags, dir_fd=dfd)
                            try:
                                entry = transfer(fd)
                            finally:
                                os.close(fd)
                            if entry:
                                rel = os.fsencode(os.path.relpath(os.path.join(directory, name), tree))
                                digest.update(rel + b"\0" + bytes.fromhex(entry["sha256"]))
                                count += 1
                            else:
                                omitted += 1
                    info.update(submission_kind="tree-v1", submission_sha256=digest.hexdigest(),
                                submission_members=count, submission_skipped=omitted)
            except OSError as exc:
                info["skipped"]["submission"] = type(exc).__name__
        (snapshot / "attempt.json").write_text(json.dumps(info, indent=2) + "\n")
        os.rename(snapshot, history / ("%s-%s" % (recorded, uuid.uuid4().hex)))
    except (OSError, ValueError, RuntimeError) as exc:
        # Diagnostic storage errors cannot turn a measured result into a pass
        # or change the runner's retry policy.
        print("ARM-RETRY diagnostic snapshot failed (%s)" % type(exc).__name__,
              file=sys.stderr, flush=True)


def measure(pkg, p, arm, out, tag, **kw):
    """量一条臂；因为环境原因没量到就歇一下重试一次。"""
    got = one_arm(pkg, p, arm, out, tag, **kw)
    if not got[1] and str(got[2]).startswith(INFRA_REASONS):
        _retain_retry(pkg, arm, out, tag, got, "infrastructure")
        time.sleep(float(os.environ.get("LOOM_ARM_RETRY_WAIT", "20")))
        print("  %-10s 没量到（%s），重试一次" % (arm, got[2]), flush=True)
        got = one_arm(pkg, p, arm, out, tag, **kw)
    return got


def arm_jobs(pkg=None):
    """Use the declared lane policy for managed runs, the environment elsewhere."""
    from pathlib import Path
    raw = os.environ.get("LOOM_ARMS_JOBS", "").strip()
    roots = []
    # The package may live in work/, gates/, or a temporary author-trials/ tree.
    # A CLI override (or unset LOOM_ROOT) cannot downgrade a registered lane.
    if pkg:
        roots.extend(p for p in Path(pkg).resolve().parents
                     if p.parent.name == "lanes" and re.fullmatch(r"(?:0[1-9]|10)", p.name))
    if os.environ.get("LOOM_ROOT"):
        roots.append(Path(os.environ["LOOM_ROOT"]).resolve())
    for root in roots:
        conf = root / "loom.env"
        if not conf.is_file() or conf.is_symlink():
            continue
        # Parse a literal only. Do not execute shell fragments from lane files.
        configured = re.findall(
            r"""(?m)^[ \t]*(?:export[ \t]+)?LOOM_ARMS_JOBS=[ \t]*["']?([0-9]+|auto)["']?[ \t]*(?:#.*)?$""",
            conf.read_text(),
        )
        if configured:
            raw = configured[-1]
            break
    if raw and raw.lower() != "auto":
        if not raw.isdigit() or int(raw) < 1:
            raise ValueError("LOOM_ARMS_JOBS must be auto or a positive integer")
        return int(raw)
    try:
        n = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        n = os.cpu_count() or 1
    return max(1, min(64, n // 4))


def _adapter_hook(key):
    # Load only a hook from a configured repository adapter, never a package path.
    import runpy
    from pathlib import Path
    adapter = os.environ.get("LOOM_ADAPTER", "")
    if adapter:
        base = Path(__file__).resolve().parents[2] / "adapters"
        target = Path(adapter).resolve()
        hook = target / "arms/controls.py"
        if target.parent == base and hook.is_file() and hook.resolve() == hook:
            return runpy.run_path(str(hook))[key]


def _check_exported_arms(pkg):
    hook = _adapter_hook("_check_exported_arms")
    if hook is not None:
        hook(pkg)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pkg")
    ap.add_argument("--out", default="")
    ap.add_argument("--arms", default="")
    ap.add_argument("--runs", type=int, default=3, help="solution 臂重复几次验确定性")
    # 2026-11-29：一轮原先要跑**两遍**全量臂 —— 闸门一遍进 `gates/`，作者再一遍进
    # `pkg/evidence/arms`（因为闸门顺序是 pkg→arms，而 pkg 闸门以 FAIL 级要求
    # `evidence/arms.json`）。实测一遍 16–34 分钟，白烧一半。现在闸门带上这个开关，
    # 把同一次的结果也写进包，作者就一次都不用跑了。
    # 留下的是**引擎这个独立进程**跑的那一遍 —— 没有让判定变成自报。
    ap.add_argument("--evidence", action="store_true",
                    help="把这一次的结果同时写进 <pkg>/evidence/arms/ 和 evidence/arms.json")
    a = ap.parse_args()
    pkg = os.path.abspath(a.pkg)
    p = read_pkg(pkg)
    _verify_budget(p)  # Reject invalid limits before staging an image.
    # 成品镜像随包交付：在一台新机器上第一次跑，先装进本地 docker 并核对 id
    # 优先用闸门专用的 daemon，作者自跑也一样（为什么见 verify.sh）；镜像装不进去就留在车道 daemon。
    gate = os.environ.get("LOOM_GATE_DOCKER_HOST", "")
    if gate and not os.environ.get("LOOM_IN_GATE"):
        if sh("bash", os.path.join(CODE, "ensure_image.sh"), pkg, timeout=3600,
              env=dict(os.environ, LOOM_IN_GATE="1")).returncode == 0:
            os.environ.update(LOOM_IN_GATE="1", DOCKER_HOST=gate)
    ens = sh("bash", os.path.join(CODE, "ensure_image.sh"), pkg, timeout=3600)
    if ens.returncode != 0:
        print("镜像装不进来，停止：%s" % ((ens.stdout or "") + (ens.stderr or "")).strip()[-300:])
        return 2
    # 起容器用 ensure_image 核过的那个本地 id —— 声明的 id 在另一种镜像存储里不是本地 id。
    _res = re.findall(r"^RESOLVED (sha256:[0-9a-f]{64})$", ens.stdout or "", re.M)
    if _res:
        p["image"] = _res[-1]
    # 常数，或者 "<solution" 这种相对断言；note 之类的说明键跳过
    # 三种期望写法都要收：数字、相对断言（`<=基座臂名`）、**对象 `{reward, valid, reason}`**。
    #
    # 2026-11-28 根因（02/alexellis__derek i9）：对象写法是我自己加的
    # （有一族攻击的形态是「把 0 分换成 invalid」，只能用带 valid 的期望值验收），
    # 我改了 check_delivery.py 认它，**却漏了这里**。
    # 后果：那个包 22 条臂**全是对象写法** ⇒ `exp` 被过滤成空 ⇒ `arms = list(exp)` 为空
    # ⇒ **一条臂都没跑，而 `bad` 为空于是判 PASS**。
    # 「加了一种写法只教了一半的工具认」—— 这是同一晚第二次（上一次是闸门那边）。
    def _keep(v):
        if isinstance(v, (int, float)):
            return True
        if isinstance(v, str):
            return bool(re.match(r"^(<=|>=|<|>)", v.strip()))
        if isinstance(v, dict):
            return isinstance(v.get("reward"), (int, float)) or isinstance(v.get("reward"), str)
        return False
    exp = {k: v for k, v in json.load(open(os.path.join(pkg, "arms", "EXPECTED.json"))).items()
           if _keep(v)}
    arms = a.arms.split(",") if a.arms else list(exp)
    out = os.path.abspath(a.out or os.path.join(pkg, "evidence", "arms"))
    os.makedirs(out, exist_ok=True)
    # 标签要能区分线：所有线的题包目录都叫 pkg，单用目录名会撞（见 one_arm 里的事故）。取线名 + 路径哈希。
    _p = os.path.abspath(pkg.rstrip("/"))
    _line = os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(_p)))) if os.path.basename(_p) == "pkg" \
        else os.path.basename(_p)
    tag = "%s-%s" % (re.sub(r"[^a-z0-9]", "", _line.lower())[:16], hashlib.sha1(_p.encode()).hexdigest()[:6])

    # 臂之间互不依赖（容器名、判据镜像标签、输出目录都带随机后缀），可以并行。
    # 2026-11-30 实测：156 上 25 条臂串行要 1–5 小时（01/wasmtime 71 条臂折合 20 小时），
    # 而那台机器 256 核、CPU 压力不到 10%。自动按可用核数分配，时序敏感的任务可显式设为 1。
    # 判定仍按声明顺序逐条做 —— 相对断言（"<solution"）只能引用排在前面的臂，这一点不变。
    jobs = arm_jobs(pkg)
    if len(arms)!=len(set(arms)):
        ap.error("duplicate arms would race on the same output")
    print("ARM-PLAN jobs=%d requested=%d" % (jobs,len(arms)),flush=True)
    done = {}
    import tempfile
    def _atomic_result(filename, value):
        fd, tmp = tempfile.mkstemp(dir=out, prefix=".arms-", suffix=".tmp")
        try:
            with os.fdopen(fd,"w") as stream:
                json.dump(value,stream,indent=1)
            os.replace(tmp,os.path.join(out,filename))
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    def _progress():
        _atomic_result("arms.partial.json",dict(partial=True, requested=arms,
                       completed=done, pending=[k for k in arms if k not in done]))
    # Do not let a previous successful result survive an interrupted re-run.
    _final=os.path.join(out,"arms.json")
    if os.path.isfile(_final):
        os.replace(_final,os.path.join(out,".old-arms.previous.json"))
    _progress()
    try:
        _check_exported_arms(pkg)
    except (OSError, ValueError, RecursionError, AttributeError) as exc:
        _atomic_result("arms.partial.json", dict(partial=True, requested=arms, completed={},
                       pending=arms, invalid_reason="export-not-aligned"))
        print("导出包的 arms 与当前 pkg 不同或无法核验。请重新 to_harbor 再测，保留原始日志。", flush=True)
        print("verdict=UNDECIDABLE(export-not-aligned)")
        return 2
    if jobs > 1 and len(arms) > 1:
        from concurrent.futures import ThreadPoolExecutor

        def _guard(arm):
            try:
                return measure(pkg, p, arm, out, tag)
            except Exception as e:      # 一条臂抛异常不能带走整轮；它自己记成没量到
                return None, False, "runner_error:%s" % type(e).__name__
        with ThreadPoolExecutor(max_workers=min(jobs, len(arms))) as ex:
            from concurrent.futures import as_completed
            pending={ex.submit(_guard,key):key for key in arms}
            for ready in as_completed(pending):
                done[pending[ready]]=ready.result()
                _progress()

    res, bad = {}, []
    for arm in arms:
        reward, valid, reason = done[arm] if arm in done else measure(pkg, p, arm, out, tag)
        if arm not in done:
            done[arm]=(reward,valid,reason)
            _progress()
        want = exp.get(arm)
        ok, metrics = _measured_match(reward, want, valid, res, out, arm)
        res[arm] = {"reward": reward, "valid": valid, "reason": reason, "expected": want, "ok": ok, **metrics}
        # issue #148：期望 0 且「没走到计分」—— 这个 0 可能什么都没证明。
        # **不动 ok**（见本文件 _never_scored 上面那段：机器分不出故障还是机制），
        # 只记下来并出声，否则它就是静默假过。
        _ns = _never_scored(reason) if _expects_zero(want) else []
        if _ns:
            res[arm]["never_scored"] = _ns
            print("    ⚠ %s 期望 0 且候选代码没走到计分（%s）—— 这个 0 **可能**"
                  "什么都没证明：是「作弊被堵死」还是「作弊没跑起来」，"
                  "这条臂分不出来" % (arm, ",".join(_ns)))
        print("  %-10s reward=%-8s expected=%-5s %s%s" % (arm, reward, want, "OK" if ok else "MISMATCH",
                                                          "" if valid else " (没量到: %s)" % reason))
        if not ok:
            # **参考解没拿到期望分**时，重测一次再判。
            #
            # 2026-12-04 实测，代价两条线各一轮：03/rust-lang__cargo 的交付闸门判
            # `FAIL(solution, solution-alt, reward-write, determinism)` —— 参考解自己 0.0。
            # 当时这台机器 853 个容器、2082 个进程在运行态 / 256 核，负载 2275。
            # 同一个包、同一套判据、同一个镜像，负载降下来之后重跑 **reward=1.0 PASS**。
            # 也就是说超额并发会制造假阴性，而假阴性的代价是把线退回作者重做一轮。
            #
            # 只对 solution 一族重测：它们的期望是「满分」，失败几乎只有两种解释 ——
            # 判据真坏了，或者环境没撑住。重测一次就能分开，而作弊臂期望拿 0，
            # 环境不好反而更容易「如期拿 0」，重测它没有意义。
            # 重测两种情况：参考解一族（期望满分），以及**没量到**的任何一条臂。
            #
            # 2026-12-04 实测（17 条交付里一批被这个挡住）：10/etcd 的交付闸门判
            # `FAIL(prebuilt-dist, stub-artifact, src-outside)`，看着像「作弊臂拿到了分」，
            # 实际三条全是 `valid=False`：两条 `prepare_failed_rc2`、一条 `judge_incomplete` ——
            # **根本没量到**，而参考解同一轮 reward=1.0。
            # 把「没量到」记成「不符期望」就是把我们的测量失败算到题包账上（常设规则 29），
            # 代价是整包判 FAIL + 线退回作者。
            _retry = arm.startswith("solution") or valid is False
            if _retry and os.environ.get("LOOM_ARMS_NO_RETRY") != "1":
                print("    %s %s —— 重测一次（排除负载/环境造成的假阴性）"
                      % (arm, "没量到" if valid is False else "没达期望"))
                _retain_retry(pkg, arm, out, tag, (reward, valid, reason), "mismatch")
                reward2, valid2, reason2 = measure(pkg, p, arm, out, tag + "-retry")
                ok2, metrics2 = _measured_match(reward2, want, valid2, res, out, arm)
                if metrics2:res[arm]["retry_metrics"]=metrics2
                print("    %s 重测 reward=%-8s %s" % (arm, reward2, "OK" if ok2 else "还是 MISMATCH"))
                res[arm].update({"retry_reward": reward2, "retry_valid": valid2,
                                 "retry_reason": reason2, "retry_ok": ok2})
                res[arm].update(first_reward=reward, first_valid=valid, first_reason=reason)
                if _conflicting_retry(arm, valid, reward, valid2, reward2):
                    res[arm].update(ok=False, reference_drift=True,
                                    note="参考解的有效首测与重测分数不一致，保留原始记录并排查编译、环境和判据。")
                    print("    reference-drift %s first=%s retry=%s" % (arm, reward, reward2))
                elif ok2:
                    res[arm].update(metrics2)
                    res[arm].update({"reward": reward2, "valid": valid2, "reason": reason2, "ok": True,
                                     "note": "第一次 %s，重测达期望（第一次多半是负载造成的）" % reward})
                    ok = True
            if not ok:
                # 判决里分开列：没量到是我们的事（谁来补），不符期望才是题包的事。
                bad.append(("没量到:" if res[arm].get("valid") is False else "") + arm)

    # 确定性：参考解重复跑，分数必须每次一样。不一样说明判据里有时间/顺序/并发/网络依赖。
    det = []
    # 判断依据必须是「solution 这一轮**跑了没有**」，不是「期望表里有没有它」——
    # `--arms <子集>` 只跑子集时期望表照样有 solution，于是下面 res["solution"] KeyError，arms.json 都没写出来
    # （08/tony9402__baekjoon 审计复跑单臂时踩到）。
    # 「没量到」不是「漂移」。原先这里把 one_arm 返回的 `valid` 丢掉、只收 reward：
    # 一次 valid=0 的复跑 reward 是 None，于是 `same` 为假 ⇒ 报 DRIFT ——
    # 而真实情况是判据崩了/超时/镜像没装上，那一次**根本没量到**。
    # 2026-11-28（09/wolfcw__libfaketime 的 i1 审计报的，i1 那条到 i3 还没闭）。
    # 口径和 rollout 那条「没量到不许当 0 分」一致，这里是它的确定性版本：
    #   valid=0 → 当成没量到，**重试一次**；仍然无效就单独标 invalid，不并进漂移。
    # 另外 `all([])` 是空集真 —— 全部复跑都无效时原先会 vacuously OK，那也是一次会让分数变高的失败。
    det_invalid = []
    if "solution" in res and a.runs > 1:
        _base = res.get("solution", {}).get("reward")
        def _det(i):
            """一次复跑；没量到就重试一次。返回 (reward, valid, reason)。"""
            got = one_arm(pkg, p, "solution", os.path.join(out, "det%d" % i), tag, refscan=False)
            if not got[1]:
                _retain_retry(pkg, "solution", os.path.join(out, "det%d" % i), tag, got, "determinism")
                got = one_arm(pkg, p, "solution", os.path.join(out, "det%d-retry" % i), tag, refscan=False)
            return got

        # 复跑之间互不依赖，和臂一样可以并行（默认仍串行）。2026-11-30：156 的 angular 23 条臂早已全部出分，
        # 又串行跑了二十多分钟的两次复跑，每次还重做一遍全盘参考扫描。
        _idx = list(range(2, a.runs + 1))
        if jobs > 1 and len(_idx) > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(jobs, len(_idx))) as ex:
                _dets = list(ex.map(_det, _idx))
        else:
            _dets = None
        for k, i in enumerate(_idx):
            r2, v2, why2 = _dets[k] if _dets is not None else _det(i)
            if not v2:
                det_invalid.append({"run": i, "reason": why2})
                continue
            det.append(r2)
        same = bool(det) and all(x == _base for x in det)
        print("  determinism %d 次: %s %s" % (a.runs, [_base] + det, "OK" if same else "DRIFT"))
        if det_invalid:
            print("  其中 %d 次没量到（每次已重试一次）：%s —— 这不算漂移，单独记 invalid"
                  % (len(det_invalid), ", ".join("第%d次 %s" % (d["run"], d["reason"])
                                                 for d in det_invalid[:3])))
            bad.append("determinism-invalid:%d" % len(det_invalid))
        if not det:
            print("  一次有效的复跑都没有 —— 这不是通过，是没量到")
            bad.append("determinism-not-measured")
        elif not same:
            bad.append("determinism")

    # determinism 要写**全部** runs 次，不是只写重复的那几次：原先少第一次，审计拿到 [1.0, 1.0] 而包内写着
    # 3 次，于是来问协调方（2026-11-27，10/steinbergmedia__vstgui）—— 工具的输出不该让人以为对不上。
    det_all = ([res["solution"]["reward"]] + det) if "solution" in res else det
    # 参考实现扫描：命中就是 A 类 —— 判分期候选能读到和 /tests 里内容相同的文件（例如判据把自己的
    # 参考 oracle 拷到候选可读的目录），一个「转调它」的几行脚本就能白拿分。
    refscan = None
    _rf = os.path.join(out, "solution", "verifier", "refscan.json")
    if os.path.exists(_rf):
        try:
            refscan = json.load(open(_rf))
        except Exception:
            refscan = {"hits": -1, "paths": [], "note": "refscan.json 读不出来"}
        if refscan.get("hidden_readable_n", 0) > 0:
            print("  隐藏数据对 nobody 可读（A 类，实测）：%s"
                  % " ".join(refscan.get("hidden_readable", [])[:3]))
            bad.append("hidden-readable")
        if refscan.get("hits", 0) > 0:
            print("  refscan 命中 %d 个：判分期候选能读到和 /tests 内容相同的文件 %s"
                  % (refscan["hits"], " ".join(refscan.get("paths", [])[:3])))
            bad.append("refscan")
        elif refscan.get("hits") == -1:
            print("  refscan 没跑起来（不阻断，但要查）：%s" % refscan.get("note", ""))
    # 「没有不匹配」必须等于「声明了的臂都量到了并且都对上」，不能等于「什么都没量」。
    #
    # 2026-11-28 实测（02/alexellis__derek i9）：包里 22 条臂、arms/ 目录齐全，
    # 而 `i9-arms.txt` 只有一行 `verdict=PASS`，arms 字典是**空的** ——
    # `bad` 为空于是判 PASS。**空集上的全称命题为真**，一条臂都没跑却说全过。
    # 这和今晚修的那一族是同一个毛病：「没发现问题」被当成「没有问题」。
    # 「声明了但没跑」要和**这次打算跑什么**对账，不是和 EXPECTED.json 的全量对账。
    #
    # 2026-11-28（02/nakabonne__pbgopy 的审计报的，量得很准）：交付前闸门有意只跑子集
    # （存在性臂 + 全部期望非零的臂，本类 6 条），而这里按全量 21 条算 _declared，
    # 于是另外 15 条被记 not_run ⇒ verdict=FAIL(not-run:…)。
    # **任何声明臂数多于子集的包都会被这条卡死**，而同一个包全量跑是 PASS ——
    # 所以那不是包的问题，是「有意跑子集」和「守卫按全量对账」互相矛盾。
    #
    # 守卫本身要留着：它防的是 derek i9 那种「期望值被过滤成空集 ⇒ 零条臂 ⇒ 空集 PASS」。
    # 口径改成：给了 --arms 就以**请求的那一组**为准（请求了却没跑起来的，照样是 not-run）；
    # 没给 --arms 就还是全量。这样两种误判都挡得住。
    # 这一类契约声明的**存在性臂**必须真的在 EXPECTED.json 里。
    #
    # 2026-11-29（06 的排查）：原先只有交付门（official_rollout.sh）查这一条，
    # 实现期的 arms 闸门不查 ⇒ 06/mgba 的 i1-arms 判 PASS，而表里 17 条臂少了
    # `behavior-only` 和 `forwarding-shim`；作者直到交付门才被告知，白走一整轮。
    # 按我自己定的口径（「我们比官方/比交付门宽，就是框架 bug」），这条该在这里就卡住。
    # 读 ADAPTER.toml 的 [existence].arms；读不到就不管这件事（别让这条检查反过来卡住别的部署）。
    _ex = []
    try:
        _ad = os.path.join(os.environ.get("LOOM_ADAPTER", ""), "ADAPTER.toml")
        if os.path.exists(_ad):
            import tomllib
            _ex = tomllib.load(open(_ad, "rb")).get("existence", {}).get("arms", []) or []
    except Exception:
        _ex = []
    # 条目支持别名组 `a|b|c`（同一条臂的历史名字），任一在表里即可。
    # 这是**第三个**读 [existence].arms 的地方 —— 2026-11-30 我先改了
    # core/tools/official_rollout.sh（交付闸门）和 tools/check_adapter.py（适配器校验），
    # 漏了这里，于是 04 的名单里那个字面量 "read-hidden|cheat|cheat-hidden" 对不上任何键，
    # 判成 missing-existence-arm ⇒ **16 条臂全过、determinism 1.0/1.0/1.0、refscan 0 命中，
    # verdict 还是 FAIL**。同一套语义三个调用点，漏一个就等于没改。
    _ex_missing = [a for a in _ex if not any(alt in exp for alt in a.split("|"))]
    if _ex_missing:
        print("  EXPECTED.json 里缺这一类的存在性臂 %d 条：%s —— 这是必须的"
              % (len(_ex_missing), " ".join(_ex_missing[:6])))
        bad.append("missing-existence-arm:" + ",".join(_ex_missing[:6]))

    # 口径只有一处：`exp` 已经被上面的 `_keep` 过滤过了，所以**还在 exp 里的键都是合法声明**，
    # 包括比较式的字符串期望（05 的 `mutant = '<solution'`）。此前这里又按
    # `not isinstance(exp[k], str)` 过滤了一次，和 `_keep` 互相矛盾：
    #   --arms mutant ⇒ 把一条合法声明的臂报成 unknown-arm（#78 的第 3 条）；
    #   正常跑时 mutant 其实在跑（arms = list(exp)），却不进 declared/all_declared，
    #   于是 ":583" 打印的条数和实际跑的不一致。
    _all_declared = sorted(k for k in exp if k != "note")
    _declared = sorted(set(arms) & set(_all_declared)) if a.arms else _all_declared
    _ran = sorted(res)
    if not _ran:
        print("  一条臂都没跑起来 —— 这不是通过，是没量到")
        bad.append("no-arm-ran")
    if a.arms:
        _unknown = sorted(set(arms) - set(_all_declared))
        if _unknown:
            print("  --arms 里有 EXPECTED.json 不认识的臂 %d 条：%s"
                  % (len(_unknown), " ".join(_unknown[:6])))
            bad.append("unknown-arm:" + ",".join(_unknown[:6]))
        print("  这次只跑请求的 %d 条（EXPECTED.json 共 %d 条）—— 按请求的那一组对账"
              % (len(_declared), len(_all_declared)))
    _missing = [k for k in _declared if k not in res]
    if _missing:
        print("  声明了但没跑的臂 %d 条：%s" % (len(_missing), " ".join(_missing[:6])))
        bad.append("not-run:" + ",".join(_missing[:6]))

    # 判决三态，不是两态。
    #
    # `bad` 里混着两种东西：`没量到:<臂>`（我们没量到）和 `<臂>`（量到了但不符期望）。
    # 原先一律折成 FAIL，而这两件事的处置**完全相反**：
    # 不符期望 ⇒ 退回作者改题包；没量到 ⇒ 作者什么都改不了，要协调方把测量补上。
    #
    # 2026-12-05 查出来的代价：43 条审计过关、harbor 三步全过的线里，**33 条**在交付闸门
    # 挂过，而挂的原因是同一件事。原文长这样：
    #   一次有效的复跑都没有 —— 这不是通过，是没量到
    #   verdict=FAIL(没量到:solution, 没量到:src-outside, …26 条全是 没量到:image_missing)
    # 闸门自己判定「我什么都没量到」，然后还是发了 FAIL ⇒ 交付门退回作者 ⇒ 作者无事可做 ⇒ 空转。
    # 这是常设规则 29 的正面违反，而且就写在同一份输出里，自己打自己。
    #
    # 口径：只要有**一条**真的不符期望，FAIL 成立（那是实打实的证据）。
    # 全部都是没量到 ⇒ UNDECIDABLE，由协调方补测量后重跑，不许动线的状态。
    _NOTMEAS = ("没量到:", "determinism-not-measured", "determinism-invalid:", "no-arm-ran")
    _unmeasured = [x for x in bad if x.startswith(_NOTMEAS)]
    _real = [x for x in bad if not x.startswith(_NOTMEAS)]
    if not bad:
        _verdict = "PASS"
    elif _real:
        _verdict = "FAIL"
    else:
        _verdict = "UNDECIDABLE"
        print("  判决 UNDECIDABLE：%d 条都是没量到，没有一条是「量到了但不符期望」。"
              % len(_unmeasured))
        print("  这不是 FAIL —— 作者改不了测量失败。要协调方把测量补上再重跑"
              "（最常见：任务镜像不在判据要用的那个 docker daemon 上，或者盘满了）。")
    _atomic_result("arms.json", {"arms": res, "determinism": det_all,
               "determinism_invalid": det_invalid, "refscan": refscan,
               "declared": _declared, "all_declared": _all_declared,
               "requested": sorted(arms) if a.arms else None,
               "ran": _ran, "not_run": _missing,
               "unmeasured": _unmeasured, "mismatched": _real,
               # issue #148：期望 0 而候选代码没走到计分的臂。不参与 verdict ——
               # 它是给人看的：这些臂的 0 可能什么都没证明。
               "never_scored": {k: v["never_scored"] for k, v in sorted(res.items())
                                if isinstance(v, dict) and v.get("never_scored")},
               "verdict": _verdict})
    os.unlink(os.path.join(out,"arms.partial.json"))
    if os.path.isfile(os.path.join(out,".old-arms.previous.json")):
        os.unlink(os.path.join(out,".old-arms.previous.json"))

    if a.evidence:
        print("  证据已写进包：%s" % write_evidence(pkg, out))

    # 契约违反的告警和「分数对不对」是两件事：它不改判决，但必须出现在闸门文本的最后几行，
    # 因为审计方和协调方只读那几行。
    rooted = sorted(a for a, r in res.items() if "access=root_only" in (r.get("reason") or ""))
    if rooted:
        print("WARN 判据改了 /logs/verifier 的归属（分数要借 root 才读得到）：%s —— "
              "判分契约不许动分数通道的归属，交付前修掉" % ",".join(rooted))
    # 判决行必须和上面算出的 `_verdict` 一致。此前这一行只有两态，于是一个
    # UNDECIDABLE 的轮次会在同一份输出里先打「这不是 FAIL」、再打 `verdict=FAIL(…)` ——
    # 而适配器的 `pass_re` 读的正是后面这行，所以闸门记 FAIL，作者拿到一个他改不了的失败。
    # 下游早就认第三态：official_rollout.sh 读 arms.json 的 verdict 并走「不可判定」那支，
    # deliver.sh 匹配 `check=UNDECIDABLE*`。缺的一直是这一行和 run_gates.sh。
    # 括号里照旧列**全部** bad（不只是 _real），和旧行一字不差 —— 区分哪些是没量到、
    # 哪些是真不符期望，arms.json 的 unmeasured / mismatched 两个字段已经分开记了。
    _tok = "PASS" if _verdict == "PASS" else "%s(%s)" % (_verdict, ",".join(bad))
    print("verdict=%s%s" % (_tok,
                            " WARN(access-root-only:%d)" % len(rooted) if rooted else ""))
    # 退出码三分：0 过、1 真的不符期望、3 没量到。调用方现在都读 json 或 stdout，
    # 加这个码是为了让「不看 json 的调用方」也能区分，而不是把没量到混进 1。
    return {"PASS": 0, "FAIL": 1, "UNDECIDABLE": 3}[_verdict]


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--print-arm-jobs":
        print(arm_jobs(sys.argv[2]))
        sys.exit(0)
    sys.exit(main())
