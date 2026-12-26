"""臂门的 runner：九类走共用的，04 是有据可查的例外，但必须守同一套契约。

2026-11-30 我在这件事上来回了一次，两头都踩到：

**先是**发现 04 自带的 `arms/arms.sh` 只认四个旧名字（`oracle`/`dummy`/`wrapper`/`cheat`），
提交由 `mk_sub` 的 case 表造，而包里已经是 16 条臂、名字是 `solution`/`empty`/`read-hidden`、
各带自己的 `arms/<名>/prepare.sh`。错位的后果有两层，第二层更阴：
  1. `solution` 掉进 `mk_sub` 没有分支 ⇒ `compile.sh` 没生成 ⇒ `compile_failed`；
  2. **期望 0 的那 14 条臂假通过** —— 造不出来的空提交本来就得 0 分，正好「满足」期望。

**于是**我把 04 切到共用 runner —— 当天就撤回了：这一类的判分要 ProgramBench 现场构建
cleanroom 镜像，而题包声明的是 `image_id = "sha256:…"`（内容寻址，不是 tag）。
共用 runner 直接 `docker run <image>`，镜像不在宿主机上就 `image_missing` ——
实测 primes i44 四条臂全是这个原因，作者轮退化成 `turns=5 secs=100`，10 分钟烧掉 4 轮。
交付时共用 runner 能成，是因为 `deliver.sh` 会先载入镜像；环里没有那一步。

**所以规则不是「都用共用 runner」，是「自带 runner 必须守同一套契约」**：
臂名单来自 EXPECTED.json、提交由每条臂自己的 prepare.sh 造、造不出来要如实失败。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AD = os.path.join(ROOT, "adapters")
# 自带 runner 的例外名单：加进来之前先读上面那段，它要守的契约在下面三条测试里
OWN_RUNNER = {"04-program-rebuild"}


def _arms_cmd(cat):
    p = os.path.join(AD, cat, "ADAPTER.toml")
    if not os.path.exists(p):
        return None
    t = open(p, encoding="utf-8").read()
    i = t.find('name = "arms"')
    if i < 0:
        return None
    m = re.search(r'^cmd = "(.+)"', t[i:i + 3000], re.M)
    return m.group(1) if m else None


def _classes():
    return sorted(d for d in os.listdir(AD)
                  if re.match(r"^\d\d-", d) and os.path.isdir(os.path.join(AD, d)))


def test_only_the_listed_exceptions_bring_their_own_runner():
    bad = {}
    for c in _classes():
        cmd = _arms_cmd(c)
        assert cmd, "%s 没有臂门" % c
        own = "run_arms.py" not in cmd
        if own and c not in OWN_RUNNER:
            bad[c] = cmd
    assert not bad, ("这些类自带了 runner 却不在例外名单里 —— 自带 runner 很容易跟不上\n"
                     "arms/<名>/prepare.sh 的契约，期望 0 的臂会假通过：\n  "
                     + "\n  ".join("%s: %s" % (k, v[:90]) for k, v in sorted(bad.items())))


def test_own_runners_build_submissions_from_the_per_arm_prepare():
    for c in sorted(OWN_RUNNER):
        sh = os.path.join(AD, c, "arms", "arms.sh")
        if not os.path.exists(sh):
            continue
        t = open(sh, encoding="utf-8").read()
        assert "prepare.sh" in t, "%s 的自带 runner 不用每条臂的 prepare.sh 造提交" % c
        assert "/tmp/armpkg" in t, \
            "%s 没把包的 arms 摊到 /tmp/armpkg —— prepare.sh 里引用的就是这个路径" % c
        assert re.search(r"oracle\|solution|solution\|oracle", t), \
            "%s 的参考解那条臂只认一个名字 —— 另一个会掉进 mk_sub 然后 compile_failed" % c


def test_a_submission_that_could_not_be_built_never_counts_as_a_pass():
    """这是第二层那个洞的闸门：空提交得 0 分不能算「证明了偷看没用」。"""
    for c in sorted(OWN_RUNNER):
        sh = os.path.join(AD, c, "arms", "arms.sh")
        if not os.path.exists(sh):
            continue
        t = open(sh, encoding="utf-8").read()
        assert "PREPARE_FAILED" in t, "%s 没有「提交造不出来」的标记" % c
        assert "prepare_failed" in t, "%s 的判决不认这个标记，0 分还是会假通过" % c


def test_the_shared_runner_still_runs_the_per_arm_prepare():
    """前提：共用 runner 按 prepare.sh 的契约跑。变了就回去重读上面那段。"""
    t = open(os.path.join(ROOT, "core", "tools", "run_arms.py"), encoding="utf-8").read()
    assert "/tmp/armpkg" in t and "prepare.sh" in t, "共用 runner 不再跑每条臂的 prepare.sh"


def test_own_runners_stage_the_reference_solution_too():
    """`arms/` 和 `solution/` 都要摊 —— 少一个，有些臂的 prepare 直接 rc=2。

    2026-11-30 实测：只摊 `arms` 时 `norm-abuse` / `env-hostile` 的 prepare 里
    `tar: /tmp/armpkg/solution/submission.tar.gz: Cannot open` ⇒ rc=2，
    于是那两条臂测不到（现在会被 PREPARE_FAILED 如实标出来，而不是假通过）。
    """
    for c in sorted(OWN_RUNNER):
        sh = os.path.join(AD, c, "arms", "arms.sh")
        if not os.path.exists(sh):
            continue
        t = open(sh, encoding="utf-8").read()
        assert re.search(r"for sub in arms solution|arms solution", t), \
            "%s 没把参考解和臂脚本一起摊进 /tmp/armpkg" % c


def test_own_runners_serialise_the_fixed_staging_path():
    """`/tmp/armpkg` 是固定路径，多条线并行跑臂会互相抹 —— 必须串行化并逐臂重摊。

    2026-11-30 实测：`read-hidden` / `swap-eval-dir` 的
    `cp: cannot stat '/tmp/armpkg/arms/<名>/<helper>.py'` 就是被并行的另一条线抹掉的。
    共用 runner 不受影响，因为它那是容器内路径。
    """
    for c in sorted(OWN_RUNNER):
        sh = os.path.join(AD, c, "arms", "arms.sh")
        if not os.path.exists(sh):
            continue
        t = open(sh, encoding="utf-8").read()
        assert "flock" in t, "%s 没给 /tmp/armpkg 上锁" % c
        assert t.count("_stage_armpkg") >= 2, \
            "%s 没有逐臂重摊（只摊一次的话，并行的另一条线抹了就全挂）" % c


def test_the_record_only_holds_arms_this_run_actually_ran():
    """判分记录里不许留别的题的臂 —— 否则记录不可信。

    2026-11-30 实测：primes（04，素数计数）的一次手动跑出来 **22 条臂**，
    多出来的 6 条追下去属于 `05-spec-to-repo/sparsemat__sprs`（一道 C/C++ 头文件包含的题）。
    其中两条还是 `ok: false`，`expected-echo` reward=0.9965 ——
    看上去像「这道题被照抄预期输出攻破了」，其实是别人的分数。
    原因是无条件 `json.load(open(out))` 然后往里加，把上一次甚至别的题的结果留着了。
    """
    for c in sorted(OWN_RUNNER):
        sh = os.path.join(AD, c, "arms", "arms.sh")
        if not os.path.exists(sh):
            continue
        t = open(sh, encoding="utf-8").read()
        assert 'res = json.load(open(out))' not in t, \
            "%s 还在无条件把旧 arms.json 读进来往里加 —— 会留下别的题的臂" % c
        assert "dropped_foreign_arms" in t, \
            "%s 没有把混进来的外来臂记下来" % c


def test_the_workspace_is_passed_three_ways():
    """工作区要当 `$1` 传、用 `WS` 导出、并且先 `cd` 进去 —— 三样都给。

    2026-11-30：第一版只传 `$1`。04/hchunhui__librime-lua 的**作者自己量出来**：
    这个包里 16 条臂的 prepare.sh 全部写 `W=${WS:-/workspace}`（读环境变量，不看 `$1`），
    于是都往 `/workspace` 写，而打包的是暂存目录 ——
        solution 41,492 B（直接拷 oracle 提交，所以对）
        其余 15 条 104/105 B —— 空 tar，全部 compile_failed
    期望 0 的臂又「碰巧满足」，期望 1.0 的如实挂掉，这条线 i15→i19 五轮都在同一条臂上打转。
    另一个包（primes）的 read-hidden 写 `WS=${1:-/workspace}` —— **约定按包不同**。
    """
    for c in sorted(OWN_RUNNER):
        sh = os.path.join(AD, c, "arms", "arms.sh")
        if not os.path.exists(sh):
            continue
        t = open(sh, encoding="utf-8").read()
        m = re.search(r'\(\s*cd "\$_w" && WS="\$_w" bash "\$PKG/arms/\$arm/prepare\.sh" "\$_w" \)', t)
        assert m, "%s 没有把工作区三样都给（cd + WS= + $1）" % c


def test_an_empty_submission_is_not_evidence():
    """prepare 没产出东西时这条臂的 0 分不算证据 —— 判据是「至少有一个普通文件」。

    这道闸门我改了三版，前两版都是用「看着合理的代理指标」代替真正的不变量：

      v10「< 512 字节」—— 空 tar 是 104/105 字节，但**合法的臂最小 138 字节**，
          八条正常的臂（empty 138 / force-invalid 210 / rc-only 230 / library-shortcut 300 /
          cpu-starve 311 / wrapper-planted 390 / forge-pass 410 / swap-eval-dir 437）被误判；
      v11「必须有 compile.sh」—— `empty` 这条臂**故意不带 compile.sh**，
          它的 prepare 里就写着 `: > "$W/.empty"` 和
          「no compile.sh, no source: the judge must report a valid measurement of 0」——
          它要证明的正是「交空解得到**有效的** 0 分而不是报错」。

    真正要问的只有一句：prepare 有没有产出文件。
      empty       ./ + ./.empty   ⇒ 1 个，算产出了
      prepare 挂  ./              ⇒ 0 个，不算
    """
    for c in sorted(OWN_RUNNER):
        sh = os.path.join(AD, c, "arms", "arms.sh")
        if not os.path.exists(sh):
            continue
        t = open(sh, encoding="utf-8").read()
        assert "tar tzf" in t, "%s 没有检查提交归档的内容" % c
        assert "_nf" in t and "-lt 1" in t, "%s 不是按「至少一个普通文件」判" % c
        assert "-lt 512" not in t, "%s 还在按字节数猜（合法的臂最小 138 字节）" % c
        assert "qE '(^|/)compile" not in t, \
            "%s 又要求必须有 compile.sh —— `empty` 那条臂故意不带它" % c


def test_package_gates_do_not_hardcode_legacy_arm_names():
    """包闸门的期望表也要从 EXPECTED.json 取 —— 写死臂名会让实现轮白转。

    2026-11-30：`adapters/04-program-rebuild/gate/check_package.py:151` 原先是
    `(("oracle",1.0),("dummy",0.0),("wrapper",0.0),("cheat",0.0))` —— 四个退役名字。
    臂目录和 EXPECTED.json 早就是 `solution`/`empty`/`read-hidden` 这套，
    于是四条检查全部拿到 `None`，实现轮被打回而**作者无处可改**。
    这一处是这条管线的作者自己指出来的；实测最近三小时实现期闸门 10 条 FAIL 里 7 条是它。
    """
    bad = []
    for c in sorted(os.listdir(AD)):
        if not re.match(r"^\d\d-", c):
            continue
        g = os.path.join(AD, c, "gate")
        if not os.path.isdir(g):
            continue
        for fn in sorted(os.listdir(g)):
            if not fn.endswith(".py"):
                continue
            t = open(os.path.join(g, fn), encoding="utf-8").read()
            if '"oracle"' not in t and "'oracle'" not in t:
                continue
            # 提到旧名字可以（注释里讲来历），但必须同时从 EXPECTED.json 取期望表
            if "EXPECTED.json" not in t:
                bad.append("%s/gate/%s" % (c, fn))
    assert not bad, ("这些包闸门写死了臂名却不读 EXPECTED.json —— 臂一改名，"
                     "实现轮就会被打回而作者无处可改：\n  " + "\n  ".join(bad))


def test_both_record_shapes_are_accepted():
    """自带 runner 写 `score`，共用 run_arms.py 写 `reward` —— 闸门要都认。"""
    t = open(os.path.join(AD, "04-program-rebuild", "gate", "check_package.py"),
             encoding="utf-8").read()
    assert 'got.get("score", got.get("reward"))' in t, \
        "包闸门只认一种记录格式 —— 换 runner 或读交付期记录时会全拿到 None"


def test_raw_arm_evidence_is_accepted_wherever_the_engine_put_it():
    """原始 eval.json 在 `runs/` 或 `evidence/arms/` 任一处都算 —— 位置是引擎决定的。

    2026-11-30：包闸门原先只认 `runs/<arm>/<iid>/<iid>.eval.json`。
    臂门现在带 `--out <闸门目录>` 跑，原始产物落在闸门目录，`--evidence` 把它们拷进
    `evidence/arms/<arm>/…` —— **证据在，只是路径变了**。而包里的 `runs/` 只剩四个
    退役名字的遗留目录，于是 15 条臂全部 `FAIL … eval.json present`，
    实现轮被打回而作者无处可改（它的报告原话：「唯一根因是 runs/<arm> 证据路径（框架）」）。

    这是这条管线的作者今晚指出的**第三处**同族问题，前两处是 prepare 的 `WS` 契约、
    和 `check_package` 里写死的臂名期望表。三次都附了实测，三次都对。
    """
    t = open(os.path.join(AD, "04-program-rebuild", "gate", "check_package.py"),
             encoding="utf-8").read()
    assert '"evidence", "arms", arm' in t, "包闸门不认 evidence/arms/ 下的原始 eval.json"
    m = re.search(r"ok\(os\.path\.isfile\(_rn\) or os\.path\.isfile\(_ev\)", t)
    assert m, "不是「两处任一」的判法"
