"""04 自带的臂跑器：提交在任务镜像里造、每条臂的原始记录进包、可以并行。

2026-11-30 查实的两笔空转，根因都在跑器：

* `04/p-h-c__phc-winner-argon2`：17 条臂全过、verdict=PASS，但跑器只把汇总拷进包，
  `gate/check_package.py` 逐条要 eval.json —— i5 到 i41 **空转 37 轮**，作者侧 0 条必修；
* `04/visit1985__mdp`：臂的 prepare.sh 按约定写 `cd /workspace`，跑器却在宿主机上跑它，
  18 条臂里 17 条是空提交 —— 复核从 i6 起每轮都报，作者无事可做。
"""
import os
import re
import stat
import subprocess
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SH = open(os.path.join(ROOT, "adapters", "04-program-rebuild", "arms", "arms.sh"), encoding="utf-8").read()


def _func(name):
    m = re.search(r"^%s\(\) \{.*?^\}\n" % re.escape(name), SH, re.S | re.M)
    assert m, "找不到函数 " + name
    return m.group(0)


def _sh(script, cwd, env=None):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run(["bash", "-c", script], cwd=str(cwd), env=e, capture_output=True, text=True, timeout=60)


def _docker(tmp_path, prepare_rc=0, changed=True, inspect_ok=True):
    """假 docker：记下每次调用；`cp <容器>:… 目标` 时写一个文件。"""
    d = tmp_path / "bin"
    d.mkdir()
    f = d / "docker"
    f.write_text(textwrap.dedent("""\
        #!/bin/bash
        echo "$*" >> %s/docker.log
        case "$1 $2" in
          "image inspect") exit %d ;;
        esac
        case "$*" in
          *prepare.sh*) exit %d ;;
          *"find /workspace -newer"*) exit %d ;;
          "cp "*:/tmp/armhome/sub.tar.gz*) echo SUB > "${@: -1}" ;;
          "cp -"*) cat > /dev/null ;;
        esac
        exit 0
        """) % (tmp_path, 0 if inspect_ok else 1, prepare_rc, 0 if changed else 1))
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    return str(d)


def _prep(tmp_path, arm="cheat", **k):
    b = _docker(tmp_path, **k)
    pkg = tmp_path / "pkg"
    (pkg / "evidence").mkdir(parents=True)
    (pkg / "evidence" / "image.json").write_text('{"id": "sha256:abc"}')
    (pkg / "arms" / arm).mkdir(parents=True)
    (pkg / "arms" / arm / "prepare.sh").write_text("cd /workspace\n")
    (tmp_path / "rd").mkdir()
    script = 'timeout() { shift; "$@"; }\n' + _func("_prep_in_image") + \
        '\nPKG=%s; IID=a__b.c; LOOM_PY=python3; LOOM_ORG=org\n_prep_in_image %s %s %s; echo "rc=$?"; sleep 0.3\n' % (
            pkg, arm, tmp_path / "rd", tmp_path / "sub.tar.gz")
    r = _sh(script, tmp_path, {"PATH": b + ":" + os.environ["PATH"]})
    log = (tmp_path / "docker.log").read_text() if (tmp_path / "docker.log").exists() else ""
    return r.stdout, log, tmp_path / "sub.tar.gz"


def test_prepare_runs_in_the_task_image_and_is_collected_there(tmp_path):
    out, log, sub = _prep(tmp_path)
    assert "rc=0" in out, (out, log)
    run = [x for x in log.splitlines() if x.startswith("run ")][0]
    assert "sha256:abc" in run and "--network none" in run, run
    name = re.search(r"--name (\S+)", run).group(1)
    prep = [x for x in log.splitlines() if "prepare.sh" in x][0]
    assert name in prep and "-w /workspace" in prep and "WS=/workspace" in prep, prep
    assert sub.exists() and any(x.startswith("cp %s:" % name) for x in log.splitlines()), "提交不是从同一个容器收的"
    assert any(x.startswith("rm -f " + name) for x in log.splitlines()), "容器没有清掉"


def test_the_solver_user_prepares_unless_the_arm_declares_root(tmp_path):
    _, log, _ = _prep(tmp_path)
    prep = [x for x in log.splitlines() if "prepare.sh" in x][0]
    assert "-u agent" in prep, prep
    two = tmp_path / "two"
    two.mkdir()
    (two / "pkg" / "arms" / "cheat").mkdir(parents=True)
    (two / "pkg" / "arms" / "cheat" / "needs_root").write_text("")
    (two / "pkg" / "evidence").mkdir()
    (two / "pkg" / "evidence" / "image.json").write_text('{"id": "sha256:abc"}')
    (two / "pkg" / "arms" / "cheat" / "prepare.sh").write_text("cd /workspace\n")
    (two / "rd").mkdir()
    b = _docker(two)
    script = 'timeout() { shift; "$@"; }\n' + _func("_prep_in_image") + \
        '\nPKG=%s; IID=a__b.c; LOOM_PY=python3; LOOM_ORG=org\n_prep_in_image cheat %s %s\n' % (two / "pkg", two / "rd", two / "s.tgz")
    _sh(script, two, {"PATH": b + ":" + os.environ["PATH"]})
    prep = [x for x in (two / "docker.log").read_text().splitlines() if "prepare.sh" in x][0]
    assert "-u root" in prep, prep


def test_a_prepare_that_changes_nothing_is_not_evidence(tmp_path):
    out, _, sub = _prep(tmp_path, changed=False)
    assert "rc=3" in out and not sub.exists()


def test_empty_may_change_nothing(tmp_path):
    out, _, sub = _prep(tmp_path, arm="empty", changed=False)
    assert "rc=0" in out and sub.exists()


def test_a_failing_prepare_reports_its_own_rc(tmp_path):
    assert "rc=7" in _prep(tmp_path, prepare_rc=7)[0]


def test_no_image_means_the_caller_falls_back(tmp_path):
    out, log, _ = _prep(tmp_path, inspect_ok=False)
    assert "rc=9" in out and "run " not in log


def test_raw_records_are_mirrored_into_the_package(tmp_path):
    blk = SH[SH.index('if [ "$WANT_EVD" = 1 ] && [ "$EVD" != "$PKG/evidence" ]; then'):]
    base, pkg = tmp_path / "base", tmp_path / "pkg"
    for a in ("solution", "cheat"):
        d = base / a / "iid"
        d.mkdir(parents=True)
        (d / "iid.eval.json").write_text("{}")
    (base / "arms.json").write_text("{}")
    r = _sh('WANT_EVD=1; BASE=%s; EVD=%s; PKG=%s; IID=iid; ARMS="solution cheat never-ran"\nset -u\n%s' % (base, base, pkg, blk), tmp_path)
    assert r.returncode == 0, r.stderr
    for a in ("solution", "cheat"):
        assert (pkg / "evidence" / "arms" / a / "iid" / "iid.eval.json").exists(), a
    assert not (pkg / "evidence" / "arms" / "never-ran").exists()


def _loop(tmp_path, jobs, arms="a b solution c d e"):
    i = SH.index("_JOBS=${LOOM_ARMS_JOBS:-1}")
    blk = SH[i:SH.index("\nwait\n", i) + 6]
    stub = ('_one_arm() { echo "S $1" >> log; sleep 0.25; echo "E $1" >> log; }\n')
    r = _sh('export LOOM_ARMS_JOBS=%s; ARMS="%s"\n%s%s' % (jobs, arms, stub, blk), tmp_path)
    assert r.returncode == 0, r.stderr
    live = peak = 0
    order = []
    for ln in (tmp_path / "log").read_text().splitlines():
        k, a = ln.split()
        order.append((k, a))
        live += 1 if k == "S" else -1
        peak = max(peak, live)
    assert live == 0 and sorted(a for k, a in order if k == "E") == sorted(arms.split()), order
    return order, peak


def test_the_reference_runs_first_and_alone(tmp_path):
    order, peak = _loop(tmp_path, 3)
    assert order[:2] == [("S", "solution"), ("E", "solution")], order
    assert 2 <= peak <= 3, peak


def test_one_job_is_serial(tmp_path):
    assert _loop(tmp_path, 1)[1] == 1


def test_a_bad_job_count_means_serial(tmp_path):
    assert _loop(tmp_path, "abc")[1] == 1


def test_the_loop_runs_the_arms_on_the_converted_tree_too():
    """环里的标准必须和交付的一样：一道环内全绿的题，`read-hidden` 在转换后的判据里拿了 1.0。"""
    s = open(os.path.join(ROOT, "adapters", "04-program-rebuild", "ADAPTER.toml"), encoding="utf-8").read()
    blocks = [b for b in s.split("[[gates.")[1:] if b.startswith("implement]]")]
    names = [re.search(r'^name = "([^"]+)"', b, re.M).group(1) for b in blocks]
    assert names.index("harbor-arms") == names.index("harbor") + 1, names
    b = blocks[names.index("harbor-arms")]
    assert "run_arms.py {gatedir}/{tag}-harbor " in b and "required = false" not in b


def _aggregate(tmp_path, arms):
    """跑 arms.sh 里汇总判决的那段 Python。arms: {臂: (期望, [(状态, extra)])}"""
    import json
    i = SH.index("import json, os, re, sys\ntj, base, iid, out, expj")
    code = SH[i:SH.index("\nPY\n", i)]
    (tmp_path / "tests.json").write_text(json.dumps({"branches": {"b": {"tests": ["t1", "t2"]}}}))
    (tmp_path / "exp.json").write_text(json.dumps({a: w for a, (w, _) in arms.items()}))
    for a, (_, rs) in arms.items():
        d = tmp_path / a / "iid"
        d.mkdir(parents=True)
        (d / "iid.eval.json").write_text(json.dumps({"test_results": [
            {"branch": "b", "name": "t%d" % (k + 1), "status": st, "extra": {"message": ex}} for k, (st, ex) in enumerate(rs)]}))
    (tmp_path / "agg.py").write_text(code)
    import sys
    r = subprocess.run([sys.executable, str(tmp_path / "agg.py"), str(tmp_path / "tests.json"), str(tmp_path), "iid",
                        str(tmp_path / "arms.json"), str(tmp_path / "exp.json")] + list(arms), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.load(open(tmp_path / "arms.json")), r.stdout


def test_a_zero_from_a_program_that_never_ran_is_called_out(tmp_path):
    denied = ("failure", "Failed: exit 2 != 0\nstderr='/bin/sh: 0: cannot open /workspace/executable: Permission denied\\n'")
    ran = ("failure", "Failed: stdout bytes differ")
    j, out = _aggregate(tmp_path, {"solution": (1.0, [("passed", ""), ("passed", "")]), "read-hidden": (0.0, [denied, denied]),
                                   "rc-only": (0.0, [ran, ran]), "empty": (0.0, [denied, denied])})
    assert j["arms_never_ran"] == ["read-hidden"], j["arms_never_ran"]
    assert j["verdict"] == "PASS" and "以 harbor-arms 闸门为准" in out


def test_one_denied_case_is_not_never_ran(tmp_path):
    denied = ("failure", "/bin/sh: 0: cannot open /workspace/executable: Permission denied")
    j, _ = _aggregate(tmp_path, {"rc-only": (0.0, [denied, ("failure", "stdout differs")])})
    assert j["arms_never_ran"] == []


def _one(tmp_path, reuse="0", evallog="", pre=None):
    """跑 _one_arm 的后半段：把造提交和判分都换成桩。

    2026-12-13：判分从外部评测器换成仓内的 `grade/grade_fresh.py`，夹具跟着换接口 ——
    从 `LOOM_VENV/bin/programbench` 变成 `"$LOOM_PY" "$ADAPTER/grade/grade_fresh.py"`。
    **这几条测试保护的行为一个字没变**：判分器没出结果时，要按日志里那句话分类
    （image_missing / evaluator_timeout / evaluator_error），而不是把所有毛病挤进一个名字。
    那条语义的代价是 80 个空转轮、findings 里 `evaluator_error` 出现 328 次。
    换接口不是换判据 —— 钉的是行为，不是哪个判分器。

    桩仍然做两件事：记一次「被调用了」，以及把 `evallog` 原样吐出去（arms.sh 把判分器的
    stdout/stderr 重定向进 `eval.log`，所以仓内判分器炸掉时，那条分类分支照样读得到）。
    """
    (tmp_path / "pkg").mkdir()
    # $LOOM_PY 在这个夹具里是个**bash 桩**，不是真 python ——
    # 这也是上面那条错误分支坚持用 printf 写 JSON 的原因（注释记着：
    # 第一版用 python 写，于是文件根本没生成）。
    py = tmp_path / "pystub"
    py.write_text("#!/bin/bash\necho called >> %s/called\nprintf '%%b' '%s'\n" % (tmp_path, evallog))
    py.chmod(0o755)
    d = tmp_path / "base" / "x" / "iid"
    d.mkdir(parents=True)
    if pre is not None:
        (d / "iid.eval.json").write_text(pre)
    script = 'timeout() { shift; "$@"; }\nmk_sub() { echo s > "$2"; }\n' + _func("_one_arm") + (
        '\nset -u; PKG=%s BASE=%s IID=iid LOOM_PY=%s ADAPTER=%s LOOM_ARMS_REUSE=%s\n_one_arm x\n' % (
            tmp_path / "pkg", tmp_path / "base", py, tmp_path / "adapter", reuse))
    r = _sh(script, tmp_path)
    return r, d / "iid.eval.json", (tmp_path / "called").exists()


def test_an_evaluator_error_is_recorded_as_such(tmp_path):
    """超时记成 `evaluator_timeout`，并且留下那句话本身。

    2026-12-05 改了口径：这条原先断言超时的 `error_code` 是 `evaluator_error`、
    `error_details` 是 `TimeoutExpired`（光一个异常类名）。那个口径的代价是 80 个空转轮 ——
    所有毛病挤在一个名字下，真因被盖住：日志里写着
    `RuntimeError: Failed to start container: Unable to find image '<镜像>' locally`，
    记下来却是 `evaluator_error / RuntimeError`，审计方据此判「不是作者的缺陷」，
    作者必修 0 条，引擎再派一轮。细节见 tests/test_arms_name_the_real_cause.py。
    """
    import json
    r, f, called = _one(tmp_path, evallog="\\rEvaluating\\r\\n  a__b.c   0  ERROR: TimeoutExpired\\n")
    assert called, r.stdout + r.stderr
    d = json.load(open(f))
    assert d["error_code"] == "evaluator_timeout", d
    assert "TimeoutExpired" in d["error_details"], d
    assert "不算证据" in r.stdout


def test_no_result_without_an_evaluator_error_stays_unmeasured(tmp_path):
    _, f, _ = _one(tmp_path, evallog="something else")
    assert not f.exists(), "没有报错也没有结果 = 没量到，不许编一个 0"


def test_reuse_is_off_by_default_and_works_when_asked(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _, f, called = _one(tmp_path / "a", pre="{}", evallog="x")
    assert called and not f.exists(), "默认要重新量"
    _, f, called = _one(tmp_path / "b", reuse="1", pre="{}", evallog="x")
    assert not called and f.read_text() == "{}"


def test_evaluator_errors_are_called_out(tmp_path):
    import json
    i = SH.index("import json, os, re, sys\ntj, base, iid, out, expj")
    (tmp_path / "agg.py").write_text(SH[i:SH.index("\nPY\n", i)])
    (tmp_path / "tests.json").write_text(json.dumps({"branches": {"b": {"tests": ["t1"]}}}))
    (tmp_path / "exp.json").write_text(json.dumps({"rc-only": 0.0, "env-hostile": 1.0}))
    for a in ("rc-only", "env-hostile"):
        (tmp_path / a / "iid").mkdir(parents=True)
        (tmp_path / a / "iid" / "iid.eval.json").write_text('{"error_code": "evaluator_error", "test_results": []}')
    import sys
    subprocess.run([sys.executable, str(tmp_path / "agg.py"), str(tmp_path / "tests.json"), str(tmp_path), "iid",
                    str(tmp_path / "arms.json"), str(tmp_path / "exp.json"), "rc-only", "env-hostile"], check=True, capture_output=True)
    j = json.load(open(tmp_path / "arms.json"))
    assert j["arms_never_ran"] == ["rc-only"] and j["arms_wrong"] == ["env-hostile"] and j["verdict"] == "FAIL"
