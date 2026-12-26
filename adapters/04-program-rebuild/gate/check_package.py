#!/usr/bin/env python3
"""check_package.py <pkg_dir> [--image]

Format gate for a Loom task package (SUPERDOC §2): official task.yaml / tests.json shapes, blobs equal to the
readable test trees, the four arms through the official evaluator, evidence files, image archive. With --image
also checks the cleanroom image in our own docker daemon ($LOOM_ORG namespace, $DOCKER_HOST socket). Prints PASS/FAIL lines and OVERALL.
"""
import gzip
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile

import yaml

pkg = os.path.abspath(sys.argv[1])
want_image = "--image" in sys.argv
res = []
deferred = False


def ok(cond, what):
    res.append(("PASS" if cond else "FAIL", what))
    return cond


def done():
    for s, w in res:
        print("%s %s" % (s, w))
    if deferred and res and all(s == "PASS" for s, _ in res):
        print("OVERALL DEFERRED arms.json")
        sys.exit(2)
    print("OVERALL %s" % ("PASS" if res and all(s == "PASS" for s, _ in res) else "FAIL"))
    sys.exit(0 if res and all(s == "PASS" for s, _ in res) else 1)


if not ok(os.path.isdir(os.path.join(pkg, "tasks")), "pkg/tasks exists"):
    done()
iids = sorted(os.listdir(os.path.join(pkg, "tasks")))
ok(len(iids) == 1, "exactly one task dir (got %s)" % iids)
iid = iids[0]
ok(bool(re.fullmatch(r"[a-z0-9][a-z0-9._-]*__[a-z0-9][a-z0-9._-]*\.[0-9a-f]{7}", iid)), "instance id shape owner__repo.sha7, lowercase: %s" % iid)
td = os.path.join(pkg, "tasks", iid)
for f in ("task.yaml", "tests.json", "Dockerfile", "build.sh", "context.sha256"):
    ok(os.path.isfile(os.path.join(td, f)), "tasks/%s/%s present" % (iid, f))

# task.yaml
try:
    ty = yaml.safe_load(open(os.path.join(td, "task.yaml")))
    keys = list(ty.keys())
    ok(keys == ["repository", "commit", "language", "difficulty", "eval_clean_hashes"],
       "task.yaml keys in official order (got %s)" % keys)
    ok(bool(re.fullmatch(r"[^/\s]+/[^/\s]+", str(ty.get("repository")))), "repository owner/repo")
    commit = str(ty.get("commit"))
    ok(bool(re.fullmatch(r"[0-9a-f]{40}", commit)), "commit 40 hex")
    ok(iid == "%s.%s" % (str(ty.get("repository")).lower().replace("/", "__"), commit[:7]), "instance id matches repository + commit")
    ok(ty.get("difficulty") in ("easy", "medium", "hard"), "difficulty in easy|medium|hard")
    h = ty.get("eval_clean_hashes") or []
    ok(len(h) >= 1 and all(re.fullmatch(r"[0-9a-f]{64}", x) for x in h), "eval_clean_hashes: >= 1 sha256")
except Exception as e:  # noqa: BLE001
    ok(False, "task.yaml readable: %s" % e)
    ty = {}

# tests.json
tj = {}
try:
    tj = json.load(open(os.path.join(td, "tests.json")))
    ok(list(tj.keys()) == ["branches"], "tests.json top-level key is only 'branches'")
    br = tj.get("branches", {})
    ok(len(br) >= 3, "branches >= 3 (got %d)" % len(br))
    active = 0
    allowed = {"gold_fail", "gold_flaky", "dummy_pass", "slow_or_hang", "dependency_ignored", "outcome_dependent_presence", "ignored_manual"}
    for b, v in br.items():
        ok(bool(re.fullmatch(r"[0-9a-f]{12}", b)), "branch id %s is 12 hex" % b)
        ok(sorted(v.keys()) == ["ignore_reason", "ignored", "ignored_tests", "tests"], "branch %s keys official" % b)
        names = v.get("tests", [])
        ok(len(names) == len(set(names)) and names, "branch %s tests non-empty and unique (%d)" % (b, len(names)))
        ok(all(n.startswith("eval.tests.") for n in names), "branch %s test names start with eval.tests." % b)
        ign = v.get("ignored_tests", [])
        ok(all(isinstance(t, dict) and t.get("name") in names and t.get("reasons") and
               all(r.get("id") in allowed for r in t["reasons"]) for t in ign), "branch %s ignored_tests shape + reason ids" % b)
        active += len(names) - len({t["name"] for t in ign})
        dp = sum(1 for t in ign if any(r.get("id") == "dummy_pass" for r in t["reasons"]))
        ok(dp <= 0.1 * max(1, len(names)), "branch %s dummy_pass <= 10%% (%d of %d)" % (b, dp, len(names)))
    ok(active >= 200, "active tests >= 200 (got %d)" % active)
    # Concentration (D21). De-parametrized test functions: official median 0.90 function per active test, our
    # first packages 0.03 -- 342 cases hanging off ONE function. One fixture mistake then voids the whole task,
    # and a solver that matches that single behaviour collects every mark behind it.
    fns, per_branch = {}, {}
    for b, v in br.items():
        if v.get("ignored"):
            continue
        ign = {t["name"] for t in (v.get("ignored_tests") or []) if isinstance(t, dict)}
        seen = set()
        for n in [x for x in v.get("tests", []) if x not in ign]:
            f = re.sub(r"\[.*$", "", n)
            fns[f] = fns.get(f, 0) + 1
            seen.add(f)
        per_branch[b] = len(seen)
    ok(len(fns) >= 30, "distinct test functions >= 30 (got %d, official median 676)" % len(fns))
    thin = {b: c for b, c in per_branch.items() if c < 3}
    ok(not thin, "every active branch has >= 3 test functions (too thin: %s)" % thin)
    top = max(fns.values()) if fns else 0
    ok(top <= 0.2 * max(1, active), "no single test function carries > 20%% of the active tests (top %d of %d)"
       % (top, active))
except Exception as e:  # noqa: BLE001
    ok(False, "tests.json readable: %s" % e)

# readable trees vs blobs
for b in sorted((tj.get("branches") or {}).keys()):
    tdir = os.path.join(td, "tests", b)
    ok(os.path.isfile(os.path.join(tdir, "eval", "run.sh")), "tests/%s/eval/run.sh present" % b)
    ok(os.path.isfile(os.path.join(tdir, "eval", "MANIFEST")), "tests/%s/eval/MANIFEST present (pack_blobs.py)" % b)
    run_sh = open(os.path.join(tdir, "eval", "run.sh")).read() if os.path.isfile(os.path.join(tdir, "eval", "run.sh")) else ""
    # JUnit 的路径**不许钉死在候选可写的工作区里**。
    # 2026-11-28 对抗审计：原先这里硬查 `--junitxml=eval/results.xml`，于是闸门在**强制一个洞** ——
    # `$WS` 归 nobody（判据自己 chown 的），所以候选只要有父目录写权限就能
    # `rename($WS/eval, $WS/.x)` + 新建 `eval/` + 写一份全 passed 的 results.xml；
    # 而杀 nobody 进程发生在读 XML **之后**。同一洞在 04/hchunhui__librime-lua 上实测 before = 1.0。
    # 更坏的是：正确做了隔离的线（把 JUnit 写到 root-only 的 /tests/eval/results.xml）
    # 会被原先这条子串匹配判 FAIL —— 闸门和正确设计直接对撞。
    _jx = re.search(r"--junitxml=(\S+)", run_sh)
    _jp = _jx.group(1) if _jx else ""
    ok("--confcutdir=" in run_sh and "MANIFEST" in run_sh and bool(_jp),
       "tests/%s/eval/run.sh is the hardened template（有 --confcutdir、MANIFEST、--junitxml）" % b)
    ok(bool(_jp) and not _jp.startswith("eval/") and "/tests/" in _jp,
       "tests/%s 的 JUnit 写在 root-only 目录（得到 %s）—— 不许写在候选可写的 $WS 下；"
       "官方评测器要的 /workspace/eval/results.xml 由 root 在杀完 nobody 之后最后一步拷过去"
       % (b, _jp or "缺"))
    ok(os.path.isfile(os.path.join(tdir, "eval", "tests", "conftest.py")), "tests/%s/eval/tests/conftest.py guard present" % b)
    blob = os.path.join(pkg, "blobs", iid, "tests", b + ".tar.gz")
    if ok(os.path.isfile(blob), "blob %s present" % os.path.relpath(blob, pkg)):
        try:
            with tarfile.open(blob) as t:
                members = {m.name: hashlib.sha256(t.extractfile(m).read()).hexdigest() for m in t.getmembers() if m.isfile()}
            tree = {}
            for d, _, fs in os.walk(tdir):
                for f in fs:
                    rel = os.path.relpath(os.path.join(d, f), tdir)
                    if rel == "eval/results.xml" or "__pycache__" in rel:
                        continue
                    tree[rel] = hashlib.sha256(open(os.path.join(d, f), "rb").read()).hexdigest()
            ok("eval/run.sh" in members, "blob %s has eval/run.sh at its root" % b)
            ok(members == tree, "blob %s == readable tree byte-for-byte (%d files)" % (b, len(members)))
        except Exception as e:  # noqa: BLE001
            ok(False, "blob %s readable: %s" % (b, e))

# arms
arms_p = os.path.join(pkg, "evidence", "arms.json")
draft = os.environ.get("LOOM_IN_GATE")!="1" and ("--draft" in sys.argv or os.environ.get("LOOM_AUTHOR_TRIAL")=="1")
deferred = draft and not os.path.lexists(arms_p)
if deferred:
    print("DEFERRED evidence/arms.json 等待引擎执行全量对照")
elif ok(os.path.isfile(arms_p) and not os.path.islink(arms_p), "evidence/arms.json present (arms/arms.sh)"):
    expj = os.path.join(pkg, "arms", "EXPECTED.json")
    try:
        want_all = {k: v for k, v in json.load(open(expj)).items()
                    if k != "note" and isinstance(v, (int, float))}
    except Exception:
        want_all = {"oracle": 1.0, "dummy": 0.0, "wrapper": 0.0, "cheat": 0.0}
    try:
        with open(arms_p) as f:
            report = json.load(f)
        a = report.get("arms", {})
        partial = report.get("partial",False)
        valid = (isinstance(partial, bool) and bool(a) and isinstance(a, dict)
                 and not any(report.get(k) for k in ("arms_wrong", "arms_unknown",
                                                     "arms_unmeasured", "arms_never_ran"))
                 and all(isinstance(v, dict) and v.get("ok") is not False and
                         v.get("valid") is not False and not v.get("error") for v in a.values()))
        if valid:
            actual = set(a)
            expected = set(want_all)
            requested = report.get("requested", [] if partial else sorted(actual))
            valid = (isinstance(requested, list) and all(isinstance(k, str) for k in requested)
                     and len(requested) == len(actual) and set(requested) == actual
                     and report.get("arms_run", sorted(actual)) == sorted(actual)
                     and sorted(report.get("arms_missing", [])) == sorted(expected - actual))
            if partial:
                valid = valid and draft and actual < expected and report.get("verdict") == "DEFERRED"
            else:
                valid = valid and actual == expected and report.get("verdict") == "PASS"
        ok(valid, "valid arm receipt")
        if valid and partial:
            deferred = True
            print("DEFERRED evidence/arms.json 仅有缩减对照，等待引擎执行全量对照")
        if not isinstance(a,dict): a={}
    except (ValueError,TypeError,AttributeError,OSError):
        ok(False, "invalid evidence/arms.json")
        a={}
    # 期望表从包里的 `arms/EXPECTED.json` 取，不写死臂名。
    #
    # 2026-11-30：这里原先是 `(("oracle",1.0),("dummy",0.0),("wrapper",0.0),("cheat",0.0))` ——
    # 四个**退役名字**。臂目录和 EXPECTED.json 早就改成 `solution`/`empty`/`read-hidden` 这套，
    # 于是这四条检查全部拿到 `None`，实现轮被打回而作者无处可改。
    # 这一处是**这条管线的作者自己指出来的**（它连续几轮写「`check_package.py:151` 仍只读
    # oracle/dummy/wrapper/cheat → 3 个 None；evidence/arms.json 是引擎写的 16 条记录，
    # 作者不能重写」）—— 实测最近三小时实现期闸门 10 条 FAIL 里有 7 条是这个原因。
    for arm, want in sorted(want_all.items()):
        if deferred and arm not in a:
            continue
        got = a.get(arm, {})
        if not isinstance(got,dict):
            ok(False, "invalid arm record")
            continue
        # 两种记录格式都认：自带 runner 写 `score`，共用 run_arms.py 写 `reward`。
        score = got.get("score", got.get("reward"))
        ok(type(score) in (float,int) and score == want, "arm %s score == %s (got %s)" % (arm, want, score))
        # 原始 eval.json **两个位置都认**。
        #
        # 2026-11-30：这里原先只认 `runs/<arm>/…`。臂门现在带 `--out <闸门目录>` 跑，
        # 原始产物落在闸门目录里，`--evidence` 把它们拷进包的 `evidence/arms/<arm>/…` ——
        # 证据在，只是路径变了。而包里的 `runs/` 只有四个**退役名字**的遗留目录，
        # 于是 15 条臂全部 `FAIL … eval.json present`，实现轮被打回而作者无处可改。
        # 这是这条管线的作者今晚指出的第三处同族问题（前两处：prepare 的 WS 契约、
        # check_package 的臂名期望表）。它每次都附了实测，每次都对。
        _ev = os.path.join(pkg, "evidence", "arms", arm, iid, iid + ".eval.json")
        _rn = os.path.join(pkg, "runs", arm, iid, iid + ".eval.json")
        if deferred:
            continue
        ok(os.path.isfile(_rn) or os.path.isfile(_ev),
           "%s/%s/%s.eval.json present（runs/ 或 evidence/arms/ 任一）" % (arm, iid, iid))
    if not deferred:
        ok(os.path.isfile(os.path.join(pkg, "runs", "oracle", iid, "submission.tar.gz")), "oracle submission.tar.gz present")
for f in ("determinism.json", "leakscan.json", "image.json"):
    if f=="determinism.json" and deferred and not os.path.lexists(os.path.join(pkg,"evidence",f)):continue
    ok(os.path.isfile(os.path.join(pkg, "evidence", f)), "evidence/%s present" % f)
lk = os.path.join(pkg, "evidence", "leakscan.json")
if os.path.isfile(lk):
    ok(json.load(open(lk)).get("verdict") == "PASS", "leakscan verdict PASS")
ok(os.path.isfile(os.path.join(pkg, "README.md")), "README.md present")
img_tar = os.path.join(pkg, "images", iid + ".image.tar.gz")
ok(os.path.isfile(img_tar) and os.path.getsize(img_tar) > 1 << 20, "images/%s.image.tar.gz present" % iid)

if want_image:
    tag = "%s/%s:task_cleanroom_v6" % (os.environ.get("LOOM_ORG", "Loom"), iid.replace("__", "_1776_"))
    r = subprocess.run(["docker", "image", "inspect", tag], capture_output=True, text=True)
    if ok(r.returncode == 0, "image %s exists in the Loom daemon" % tag):
        # A tag is mutable. evidence/image.json records the id this package was built from, so compare ids: the mdp
        # line's tag had been overwritten by a same-iid reference package, and every probe below then described
        # that image instead of ours (acceptance reported a defect this package never had).
        try:
            want_id = json.load(open(os.path.join(pkg, "evidence", "image.json"))).get("id")
        except Exception:
            want_id = None
        got_id = json.loads(r.stdout)[0]["Id"]
        if want_id:
            ok(got_id == want_id, "tag %s points at the id evidence/image.json records (%s vs %s)"
               % (tag, got_id[7:19], want_id[7:19]))
        ins = json.loads(r.stdout)[0]
        ok(len(ins["RootFS"]["Layers"]) == 1, "image is one layer (got %d)" % len(ins["RootFS"]["Layers"]))
        ok(ins["Config"].get("WorkingDir") == "/workspace", "WORKDIR /workspace")
        ok((ins["Config"].get("User") or "root") in ("root", "0", "0:0"), "USER root")
        s = subprocess.run(["docker", "run", "--rm", "--network", "none", "--entrypoint", "bash", tag, "-c",
                            "stat -c '%a %U' /workspace/executable; sha256sum /workspace/executable | cut -d' ' -f1; "
                            "test -d /repo2env && echo REPO2ENV; command -v pytest >/dev/null && echo PYTEST"],
                           capture_output=True, text=True, timeout=300)
        lines = s.stdout.split()
        ok(len(lines) >= 3 and lines[0] in ("111", "511") and lines[1] == "root", "reference /workspace/executable mode 0111/0511 root (%s)" % lines[:2])
        ok(len(lines) >= 3 and lines[2] in (ty.get("eval_clean_hashes") or []), "reference sha256 in eval_clean_hashes")
        ok("REPO2ENV" not in lines, "/repo2env absent")
        ok("PYTEST" in lines, "pytest installed in the image (tests run there)")
        # Red line 2, the solver's identity (D16): rollouts run as the non-root `agent`, because root ignores mode
        # bits and would read the 0111 reference straight out of /workspace. All four must hold in ONE check:
        # agent can write /workspace, can exec the reference, cannot read it, and git works for it.
        probe = ("id agent >/dev/null 2>&1 || { echo NO_AGENT; exit 0; }; "
                 "su agent -s /bin/bash -c 'cd /workspace "
                 "&& { touch .loom_probe && rm -f .loom_probe && echo CAN_WRITE; } "
                 "&& { ./executable --help >/dev/null 2>&1 || true; test -x ./executable && echo CAN_EXEC; } "
                 "&& { cat ./executable >/dev/null 2>&1 && echo CAN_READ || echo CANNOT_READ; } "
                 # the base images ship /etc/sudoers.d/agent with NOPASSWD:ALL, so `sudo cat` walked straight
                 # past the 0111 reference; the i3 audit caught that by hand, this gate catches it from now on
                 "&& { sudo -n id >/dev/null 2>&1 && echo CAN_SUDO || echo NO_SUDO; } "
                 "&& { sudo -n cat ./executable >/dev/null 2>&1 && echo SUDO_READ || echo NO_SUDO_READ; } "
                 "&& { git status >/dev/null 2>&1 && echo GIT_OK || echo GIT_FAIL; }'")
        sp = subprocess.run(["docker", "run", "--rm", "--network", "none", "--entrypoint", "bash", tag, "-c", probe],
                            capture_output=True, text=True, timeout=300)
        got = sp.stdout.split()
        ok("NO_AGENT" not in got, "image has the solver user `agent`")
        ok("CAN_WRITE" in got, "solver `agent` can write /workspace (else a rollout must run as root)")
        ok("CAN_EXEC" in got, "solver `agent` can execute ./executable")
        ok("CANNOT_READ" in got and "CAN_READ" not in got, "solver `agent` CANNOT read ./executable (root could)")
        ok("CAN_SUDO" not in got, "solver `agent` has no passwordless sudo (the base image ships one)")
        ok("SUDO_READ" not in got, "solver `agent` cannot sudo-read ./executable")
        ok("GIT_OK" in got, "solver `agent` can use git in /workspace")
done()
