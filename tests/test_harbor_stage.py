# -*- coding: utf-8 -*-
"""READY 和交付之间那一段（harbor 三连）的契约。

用户 2026-12-04 裁定：「ready 和交付你要不给它分开」。
分开之后有四条性质必须成立，每一条都对应一次真实的代价：

1. **没有 harbor/OK 就不许冻结**。以前「转官方布局 → 重建镜像重跑 → 真解」挤在冻结那一刻，
   01/angular 三门全过、审计 READY，交付门才挂在 instruction-network。
2. **OK 不是作者自己写的**。和判决同一个毛病：产出方不能自己签收
   （06/arx 的 review/i3-READY 就是作者自己 touch 的，线空转 5.5 小时）。
3. **三连的结论要被复用**。一次真解一个多小时；harbor 的 rollout 和交付门的盲解是同一件事，
   跑两遍纯属浪费。
4. **harbor 轮也有上限**。另外两段都有了（候选 6、实现 8），这一段漏掉就会在新地方空转。
"""
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARBOR = open(os.path.join(ROOT, "core", "tools", "harbor.sh"), encoding="utf-8").read()
ROUND = open(os.path.join(ROOT, "core", "tools", "harbor_round.sh"), encoding="utf-8").read()
DELIVER = open(os.path.join(ROOT, "core", "tools", "deliver.sh"), encoding="utf-8").read()
LOOMD = open(os.path.join(ROOT, "core", "tools", "loomd.py"), encoding="utf-8").read()

_PROSE = ('#', '"' * 3, "'" * 3)


def code_only(text):
    """剥掉注释和文档字符串再断言。

    这个文件已经两次被**自己的注释**绊倒：一次是 `--agent-timeout` 这个字样在说明里
    先出现过一次，一次是「原先这一行直接 return None」里的那个 `return None`。
    按源码字样断言的测试必须先把散文去掉，否则测的是文档而不是代码。
    """
    keep = []
    for ln in text.split("\n"):
        if ln.strip().startswith(_PROSE):
            continue
        keep.append(ln.split("  # ")[0])
    return "\n".join(keep)


def test_delivery_refuses_without_the_marker():
    """交付门必须在没有 harbor/OK 时退出，而且要把怎么补说清楚。"""
    i = DELIVER.index('[ ! -f "$_L/harbor/OK" ]') if '[ ! -f "$_L/harbor/OK" ]' in DELIVER \
        else DELIVER.index('harbor/OK')
    blk = DELIVER[i:i + 1200]
    assert "exit 2" in blk, "没有 harbor/OK 时必须拒绝冻结"
    assert "harbor.sh all" in blk, "拒绝的时候要告诉作者怎么补"
    # 绕过必须是显式的、而且留痕
    assert "LOOM_SKIP_HARBOR" in blk
    assert "HARBOR_NOTE" in DELIVER and "harbor 三连" in DELIVER


def test_the_marker_is_only_written_after_all_three_steps():
    """OK 只能写在三步都跑完之后 —— 任何一步 fail 都 exit 1，走不到写文件那行。"""
    m = re.search(r"  all\)\n(.*?)\n\s*esac", HARBOR, re.S)
    assert m, "harbor.sh 里没有 all 分支"
    body = m.group(1)
    # 顺序：up → verify → rollout。verify 装镜像，rollout 才有东西可解（见下面那条测试）。
    assert body.index("step_up") < body.index("step_verify") < body.index("step_rollout")
    assert body.index("step_verify") < body.index("maybe_ok"), "判标记必须在三步之后"
    # 任一步失败都清掉旧的 OK，不能留着上一次的签收
    # 任何一步失败都要清掉总标记（写法可以变，性质不能变）
    m2 = re.search(r"^bad\(\)(.*?)\n\n", HARBOR, re.S | re.M)
    assert '"$H/OK"' in m2.group(1) and "rm -f" in m2.group(1), "失败必须清掉 harbor/OK"


def test_the_author_is_told_not_to_forge_the_marker():
    assert "不要自己造这个文件" in ROUND
    assert "产出方不能自己签收" in ROUND


def test_the_author_may_not_fix_it_by_editing_the_gate():
    """规矩写在输入里：改题包，不改闸门/引擎/harbor.sh。"""
    assert "不许改闸门" in ROUND and "harbor.sh" in ROUND


def test_a_real_solve_is_not_run_twice():
    """harbor 的 rollout 留了结论，交付门就复用它。"""
    i = DELIVER.index("BLIND=skipped")
    blk = DELIVER[i:i + 900]
    assert "harbor/LAST" in blk, "交付门要先看 harbor 的 rollout 结论"
    assert blk.index("harbor/LAST") < blk.index("blind_solve.sh"), "复用要在重新解题之前"
    assert "source=harbor" in blk, "复用的那条事件要标明来源，别和新解的混在一起"


def test_rollout_blocks_only_on_unfair_or_unmeasured():
    """解不出来（难）不挡；解了却判 0（可能不公平）和量不到都挡。"""
    m = re.search(r"step_rollout\(\) \{(.*?)\n\}", HARBOR, re.S)
    body = m.group(1)
    assert re.search(r"blind=ok\*\|blind=easy\*\) :", body), "解出来了就放行"
    assert "capped" in body and "bad rollout" not in body.split("capped")[1].split(";;")[0], \
        "用满轮数是难，不是不公平，不该挡"
    assert "suspect-unfair" in body and "bad rollout" in body
    assert "28/3b" in body, "判 0 时要指向规则 28/3b 的核对口径"


def test_the_round_records_a_verdict_either_way():
    for want in ("HDONE h$N harbor=OK", "HDONE h$N harbor=FAIL"):
        assert want in ROUND, want
    assert "HROUND" in ROUND, "轮号要落盘，否则上限算不出来"


def test_the_daemon_dispatches_and_caps_the_stage():
    assert "def harbor_next" in LOOMD and "def harbor_cap_hold" in LOOMD
    assert 'if v == "READY":\n            return harbor_next(lid, L)' in LOOMD, \
        "READY 之后必须走 harbor，不能直接停下等交付"
    assert 'if head == "HDONE":' in LOOMD, "三连没过要能再派一轮"
    assert "CAP-OVERRIDE-H" in LOOMD, "和另外两段一样，协调方要能加额度（绝对轮号）"
    m = re.search(r'HARBOR_CAP = int\(os\.environ\.get\("LOOM_HARBOR_ROUND_CAP", "(\d+)"\)\)', LOOMD)
    assert m and 1 <= int(m.group(1)) <= 8, "上限要有且合理"


def test_the_marker_file_is_what_the_daemon_trusts():
    """守护判这一段过没过，只看 harbor/OK 这个文件，不看 STATE 里的字样（字样是作者能写的）。"""
    m = re.search(r"def harbor_next\(lid, L\):(.*?)\n\ndef |\Z", LOOMD, re.S)
    body = m.group(1)
    assert 'os.path.join(L, "harbor", "OK")' in body
    assert "harbor=OK" not in body, "不要靠 STATE 里的字样判过关"


def test_both_scripts_are_syntactically_valid():
    for f in ("harbor.sh", "harbor_round.sh", "deliver.sh"):
        r = subprocess.run(["bash", "-n", os.path.join(ROOT, "core", "tools", f)],
                           capture_output=True, text=True)
        assert r.returncode == 0, "%s: %s" % (f, r.stderr)


# ---- 盲解的预算（2026-12-04 沉淀）----
BLIND = open(os.path.join(ROOT, "core", "tools", "blind_solve.sh"), encoding="utf-8").read()


def test_the_solve_budget_comes_from_the_package():
    """预算要读题包声明的 agent.timeout_sec —— 那是对方真会给解题者的时限。

    代价：12-04 时 21 道有测量的交付里 6 道判 capped，墙钟全在 5407–5420 秒（整 90 分钟），
    因为这里写死了 5400。那 6 条对难度和公平性都不构成证据，而当时的结论行看不出这一点。
    """
    assert "agent" in BLIND and "timeout_sec" in BLIND, "要从 task.toml 读声明的时限"
    assert "DECL_TO" in BLIND and "CAP_TO" in BLIND
    # 注意：`--agent-timeout` 这个字样在上面的注释里也出现过一次，
    # 所以要按**真正的调用**定位，不是按字样（12-04 这条测试自己先踩了一次）。
    i = BLIND.index("DECL_TO=")
    assert BLIND.index('--agent-timeout "$SOLVE_TO"') > i, "读声明必须在传参之前"


def test_a_short_budget_is_not_evidence_about_the_task():
    assert "capped-short-budget" in BLIND
    m = re.search(r'if ae == "agent_timeout" and decl > used > 0:', BLIND)
    assert m, "只有「我们给的 < 声明的」才算预算没给够"
    blk = BLIND[m.start():m.start() + 500]
    assert "不是难度证据" in blk


def test_the_budget_is_printed_so_capped_is_readable():
    assert "budget=%s/%s" in BLIND, "结论行要同时带上用的预算和声明的预算"


def test_a_short_budget_does_not_block_the_author():
    """预算没给够是我们的事，不能拿它拦作者。"""
    m = re.search(r"step_rollout\(\) \{(.*?)\n\}", HARBOR, re.S)
    body = m.group(1)
    # 只看这一支自己的 case arm（到 `;;` 为止）—— 窗口放宽就会吃到后面的兜底支。
    i = body.index("capped-short-budget")
    arm = body[i:body.index(";;", i)]
    assert "bad rollout" not in arm, "不该拦"
    assert body.index("capped-short-budget") < body.index("blind=capped*"), \
        "更具体的判语要排在前面，否则被 capped* 吃掉"


def test_the_three_steps_may_be_run_separately():
    """输入里明写三条命令可以分开跑 —— 那分开跑也必须能攒出标记。

    2026-12-04 自己踩的：标记原先只在 `all` 那一支写。我分三次跑完三步、全绿，
    `harbor/LAST` 里三条 OK 齐全，**标记没写** —— 作者照着输入分开跑就永远交不了。
    """
    for cmd in ("up) step_up; maybe_ok", "rollout) step_rollout; maybe_ok",
                "verify) step_verify; maybe_ok"):
        assert cmd in HARBOR, cmd
    # 只有一条路写标记
    assert HARBOR.count('> "$H/OK"') == 1, "写标记只许有一处，否则两条路会漂移"


def test_editing_the_package_invalidates_earlier_steps():
    """某一步过了之后改了包、只重跑另一步 —— 旧的 OK 不许算数。"""
    assert "fp()" in HARBOR and "FP=$(fp)" in HARBOR
    m = re.search(r"maybe_ok\(\) \{(.*?)\n\}", HARBOR, re.S)
    body = m.group(1)
    assert '"$H/ok-$s"' in body, "按每步的标记文件判，内容是当时的指纹"
    assert "up rollout verify" in body, "三步都要齐"


def test_the_fingerprint_is_computed_not_read():
    """指纹现算（作者改不了）；不是从包里某个文件读出来的。"""
    m = re.search(r"^fp\(\) \{(.*)$", HARBOR, re.M)
    assert "pkg_fp.sh" in m.group(1), "现算（调脚本），不是从包里某个文件读出来的"
    assert "cksum" in FP and "find" in FP, "配方在 pkg_fp.sh 里"


def test_a_ready_line_is_not_treated_as_finished():
    """线根有 READY + STATE 有 audited=READY 时，守护必须走 harbor，不能当终点。

    2026-12-04 实测：release 40 上线后 01/apache__kafka（READY 自 00:52）五分钟零事件、
    一轮 harbor 都没派 —— 因为 step() 在第 567 行就 `return None` 了，状态机根本没走到
    IDONE 那一支。这正是这个文件上方注释里描述过的那种「整条线不再被调度」的洞，
    只是这次是 harbor 段踩的。
    """
    i = LOOMD.index('if os.path.exists(os.path.join(L, "READY")):')
    blk = code_only(LOOMD[i:LOOMD.index("say_once", i)])
    assert "harbor_next" in blk, "READY 不是终点：要把线交给 harbor 段"
    assert "return None" not in blk, "直接 return None 会让 READY 线不再被调度"


def test_the_harbor_round_gets_an_engine_lock():
    """同一轮的作者和闸门必须是同一份引擎 —— harbor 轮也不例外。"""
    m = re.search(r'_ROUND_RE = re\.compile\(r"(.*?)"\)', LOOMD)
    assert m, "找不到轮号正则"
    import re as _re
    rx = _re.compile(m.group(1).replace("\\\\", "\\"))
    for name, want in (("harbor-h1", "h1"), ("impl-i16", "i16"), ("review-d2", "d2")):
        got = rx.search(name)
        assert got and got.group(1) == want, "%s 解不出轮号" % name


def test_the_image_is_loaded_before_the_solve():
    """真解之前镜像必须在 —— 装镜像是我们的事，不是题的缺陷。

    2026-12-04 harbor 段上线当晚 38 次真解判 not-measured，`result.json` 里写的是
    `invalid_reason=image_missing`。根因是步骤顺序：`all` 原先 up → rollout → verify，
    而装镜像是 verify（official_rollout）干的活，真解永远跑在它前面。
    手工测那次恰好先跑了 verify 才成功，所以没暴露。
    """
    m = re.search(r"step_rollout\(\) \{(.*?)\n\}", HARBOR, re.S)
    body = m.group(1)
    assert "ensure_image.sh" in body, "rollout 自己也要保证镜像在（单步跑的时候没有 verify 兜着）"
    assert body.index("ensure_image.sh") < body.index("blind_solve.sh"), "装镜像要在解题之前"


def test_a_transient_miss_is_retried_once():
    m = re.search(r"step_rollout\(\) \{(.*?)\n\}", HARBOR, re.S)
    body = m.group(1)
    assert "for try in 1 2" in body, "并发下瞬时失败是常事，要重试一次"
    assert "not-measured" in body


def test_rollout_reports_why_instead_of_a_traceback():
    """一次有效测量都没有时，要说清是哪一步挂的。"""
    R = open(os.path.join(ROOT, "core", "tools", "rollout.py"), encoding="utf-8").read()
    i = R.index('idx = os.path.join(out_root, "index.jsonl")')
    blk = R[i:i + 1600]
    assert "invalid_reason" in blk, "要把尝试自己写的原因捞上来"
    assert "image_missing" in blk, "最常见的那一种要给出自救办法"
    assert "return 1" in blk, "没量到就是没量到，退出码要非零"


def test_one_failed_step_does_not_erase_the_others():
    """一步失败只删自己那一步的标记 —— verify 要跑 47 分钟，不能被 rollout 的失败连坐。"""
    m = re.search(r"^bad\(\)(.*?)\n\n", HARBOR, re.S | re.M)
    body = m.group(1)
    assert 'rm -f "$H/ok-$1"' in body, "只删自己那一步"
    assert ">> \"$H/LAST\"" in body, "LAST 要追加，不能截断（截断会擦掉别的步骤）"
    assert '> "$H/LAST"' not in body.replace('>> "$H/LAST"', ''), "不许截断 LAST"


def test_a_solver_that_barely_tried_is_not_a_fairness_signal():
    """判 0 之前先问解题者动手了没有。

    2026-12-04：harbor 段一晚抓到 7 次 suspect-unfair，其中 09/angular 两次是 tools=9 / tools=18
    （真解出来的那些是 55–166 次）。那是关于解题者的数据，按 suspect-unfair 记会把人引去翻题面。
    """
    i = BLIND.index('elif r.get("reward") == 0:')
    blk = BLIND[i:i + 1400]
    assert '"gave-up"' in blk and "LOOM_BLIND_MIN_TOOLS" in blk
    # 2026-12-14：顺序这一条原先在上面那个**定长 1400 字符**的窗口里断言，
    # 于是在 gave-up 和 suspect-unfair 之间加几行注释就会把后者挤出窗口 ——
    # 测试变红，而它要守的性质（先判 gave-up）一点没变（实测：#167 加
    # zero-by-global-branch 那一支时撞上）。顺序断言改成在**全文**上取下标，
    # **不依赖窗口大小**。
    assert BLIND.index('"gave-up"') < BLIND.index('"suspect-unfair"', i), \
        "先判 gave-up，再落 suspect-unfair"


def test_an_unknown_tool_count_keeps_the_louder_verdict():
    """字段缺了不许往 gave-up 判 —— 那会把真的不公平藏起来。"""
    i = BLIND.index('elif r.get("reward") == 0:')
    blk = BLIND[i:i + 1400]
    assert "isinstance(_tc, int)" in blk


def test_a_gave_up_solve_does_not_block_the_author():
    m = re.search(r"step_rollout\(\) \{(.*?)\n\}", HARBOR, re.S)
    body = m.group(1)
    i = body.index("blind=gave-up")
    assert "bad rollout" not in body[i:body.index(";;", i)]


# ---- 指纹（2026-12-04：harbor verify 说 arms=PASS，几十分钟后交付门判参考解不满分）----
FP = open(os.path.join(ROOT, "core", "tools", "pkg_fp.sh"), encoding="utf-8").read()


def test_the_fingerprint_recipe_lives_in_one_place():
    """harbor 写指纹、deliver 核指纹 —— 配方必须是同一份，否则同一个包算出两个值。"""
    assert "pkg_fp.sh" in HARBOR and "pkg_fp.sh" in DELIVER
    for f in (HARBOR, DELIVER):
        assert "-printf" not in f, "不许各自再抄一遍配方"


def test_an_uncomputable_fingerprint_is_an_error_not_a_zero():
    """算不出来要吼（常设规则 29）。

    第一版直接 `find -printf … | cksum`，而 BSD find 没有 -printf —— 输出是空的，
    cksum 照样给出 4294967295 这个看着像答案的常数。那样所有包指纹相等，
    保护静默失效，改过的包会被当成没改过放过去。
    """
    assert "exit 3" in FP and "不要把它当成 0" in FP
    assert "LC_ALL=C sort" in FP, "排序要定死，否则 find 的顺序会让同一个包算出两个值"


def test_delivery_refuses_a_stale_marker():
    """三连之后改过包，那次三连就不作数。

    实测 03/rust-lang__cargo、02/etcd-io__etcd：harbor verify 都报 arms=PASS，
    交付门判 FAIL(solution, solution-alt, reward-write, determinism) —— 参考解自己都没满分。
    两道门之间唯一变过的东西就是题包。
    """
    i = DELIVER.index("_ofp=")
    blk = DELIVER[i:i + 1200]
    assert "exit 2" in blk and "改过了" in blk
    assert "算不出来" in blk, "核不出来也要挡，不能当成一致"


def test_harbor_will_not_sign_off_without_a_fingerprint():
    m = re.search(r"maybe_ok\(\) \{(.*?)\n\}", HARBOR, re.S)
    body = code_only(m.group(1))
    assert '[ -n "$FP" ]' in body, "指纹算不出来就不许写标记"


# ---- 负载造成的假阴性（2026-12-04：同一个包，负载 2275 时 solution=0.0，降下来 1.0）----
ARMS = open(os.path.join(ROOT, "core", "tools", "run_arms.py"), encoding="utf-8").read()
SLOT = open(os.path.join(ROOT, "core", "tools", "slot.sh"), encoding="utf-8").read()


def test_the_reference_arm_is_remeasured_before_failing():
    """参考解没达期望时要重测一次 —— 否则是拿负载去退作者。

    实测：03/rust-lang__cargo 交付闸门判 FAIL(solution,…)，当时 853 个容器、
    2082 个运行态进程 / 256 核。同包同判据同镜像，低负载重跑 reward=1.0 PASS。
    """
    i = ARMS.index('if not ok:')
    blk = ARMS[i:ARMS.index("bad.append(", i)+len("bad.append(")]
    assert 'arm.startswith("solution")' in blk, "参考解一族要重测"
    assert "retry_reward" in blk and "LOOM_ARMS_NO_RETRY" in blk
    assert blk.index("measure(pkg, p, arm, out, tag") < blk.index("bad.append("), "重测要在落 bad 之前"


def test_a_measured_cheat_that_scored_is_not_retried():
    """**量到了**却拿到分的作弊臂不重测 —— 那是真缺陷，重测只会掩盖它。

    12-04 先只重测 solution 一族（作弊臂期望拿 0，环境不好反而更容易「如期拿 0」）；
    当天晚上发现另一种：作弊臂 `valid=False`（prepare 挂了、判据没跑完）**根本没量到**，
    那一种要重测。所以条件是「参考解一族 或 没量到」，不是「所有臂」。
    """
    assert '_retry = arm.startswith("solution") or valid is False' in ARMS
    # 量到了的非 solution 臂不在重测范围里
    i = ARMS.index("_retry = arm")
    assert "or valid is True" not in ARMS[i:i + 200]


def test_the_heavy_steps_go_through_a_global_slot():
    for step, var in (("official_rollout.sh", "LOOM_VERIFY_SLOTS"), ("blind_solve.sh", "LOOM_SOLVE_SLOTS")):
        i = HARBOR.index(step)
        assert "slot.sh" in HARBOR[max(0, i - 200):i], "%s 要过并发闸" % step
        assert var in HARBOR


def test_the_slot_never_deadlocks():
    """卡死比慢更坏：等太久就放行，并且持有者死了要能回收槽。"""
    assert "LOOM_SLOT_MAX_WAIT" in SLOT and "宁可慢，不要卡死" in SLOT
    assert "/proc/$pid" in SLOT, "持有者进程没了要把槽还回来"
    assert "mkdir" in SLOT, "用目录当锁（原子），不依赖 flock —— 闸门容器里不一定有"


def test_a_gate_without_a_verdict_does_not_reopen_the_line():
    """闸门一条判决行都没有时，不许当成「没过」去退回作者（常设规则 29）。

    2026-12-04：这天换了六次引擎，run_gates.sh 会先打一句版本不一致的提醒。
    某些尝试的 $DSUM 里**只有这句话**（闸门没跑完、没留下 check= 行），
    而 case 落到 `*)` ⇒ 退回作者 + 抹掉 READY 标记。一批 11 条交付里 5 条这么被挡，
    包本身没有任何问题。
    """
    i = DELIVER.index('DCHK=$(printf')
    blk = DELIVER[i:DELIVER.index("case \"$DCHK\" in", i + 10)]
    assert '[ -z "$DCHK" ]' in blk, "要先分出「没有判决」这一种"
    assert "COORD-NEEDED" in blk and "没量到" in blk
    assert "exit 3" in blk, "退出码要和「没过」区分开"
    # 不许在这一支里退回作者
    assert "reopen" not in blk and "in/i" not in blk


# ---- 磁盘（2026-12-04：两个盘到 93%，所有臂一起挂，一批交付里 5 条被退回作者）----
GUARD = open(os.path.join(ROOT, "core", "tools", "disk_guard.sh"), encoding="utf-8").read()
OFFICIAL = open(os.path.join(ROOT, "core", "tools", "official_rollout.sh"), encoding="utf-8").read()


def test_the_gate_checks_disk_before_running():
    """盘快满时不开闸门：那种水位下容器建不了层，所有臂会一起挂。

    实测 05/fastapi 的闸门原文：
    verdict=FAIL(solution, envforge, image-residue, preinstalled, forge-stdout, reward-write, mem-scan, …)
    —— 连期望拿 0 的作弊臂都在失败列表里。包真有问题不会所有臂同时挂。
    """
    assert "disk_guard.sh" in OFFICIAL
    i = OFFICIAL.index("disk_guard.sh")
    blk = OFFICIAL[i:i + 600]
    assert "不可判定" in blk, "盘满要报不可判定，不是 FAIL"
    assert "COORD-NEEDED" in blk, "作者改不了磁盘，要报协调方"
    # 核盘必须在跑臂之前
    assert OFFICIAL.index("disk_guard.sh") < OFFICIAL.index("run_arms.py")


def test_the_guard_separates_warn_from_stop():
    assert "LOOM_DISK_WARN" in GUARD and "LOOM_DISK_STOP" in GUARD
    assert "exit $rc" in GUARD and "rc=9" in GUARD, "红线要用独立退出码，别和「跑完了」混在一起"


def test_the_guard_explains_what_to_reclaim():
    """报错要能让人直接动手，不是只说「盘满了」。"""
    assert "悬空镜像" in GUARD and "已放弃线的工作树" in GUARD


def test_an_unmeasured_arm_is_retried_and_labelled():
    """没量到 ≠ 不符期望（常设规则 29，这次在 run_arms 里面）。

    2026-12-04 实测：10/etcd 的交付闸门判 `FAIL(prebuilt-dist, stub-artifact, src-outside)`，
    看着像「作弊臂拿到了分」，实际三条全是 valid=False（两条 prepare_failed_rc2、
    一条 judge_incomplete）—— 根本没量到，而同一轮 solution=1.0。
    整包因此判 FAIL、线被退回作者。
    """
    assert "_retry = arm.startswith(\"solution\") or valid is False" in ARMS
    i = ARMS.index("_retry = arm")
    blk = ARMS[i:i + 1200]
    assert "没量到" in blk
    # 判决里要能一眼看出是谁的问题
    assert '("没量到:" if res[arm].get("valid") is False else "")' in ARMS


def test_blind_solve_ensures_the_image_itself():
    """装镜像要在源头做 —— blind_solve 还被交付门和协调方直接调用。

    2026-12-05：这一条原先只在 harbor 的 rollout 步骤里做。清欠债时我手工重跑
    10/apache__kafka 的盲解，回来又是 `blind=not-measured`，日志里 `valid=False image_missing`。
    同一个坑第三次（前两次：harbor 步骤顺序、泄漏闸门找超集镜像）。
    """
    B = open(os.path.join(ROOT, "core", "tools", "blind_solve.sh"), encoding="utf-8").read()
    assert "ensure_image.sh" in B
    assert B.index("mkdir -p") < B.index("ensure_image.sh") < B.index("rollout.py"), \
        "顺序：建目录 → 装镜像 → 解题（日志要有地方落）"


def test_ensure_image_gets_the_solve_daemon():
    """ensure_image 要装到**解题 daemon** 上。

    env.sh 无条件重设 DOCKER_HOST=${LOOM_DOCKER_HOST:-…}，所以直接调 ensure_image
    会把镜像装到作者 daemon 上。12-05 实测这组矛盾两次把我绕进去：
    同一次运行里 ensure.log 写 `image present`、run.log 写 `No such image`。
    """
    B = open(os.path.join(ROOT, "core", "tools", "blind_solve.sh"), encoding="utf-8").read()
    # 按**真正的调用**定位：注释里也写了这个文件名（这个文件已经两次被自己的散文绊倒）
    i = B.index('bash "$CODE/tools/ensure_image.sh"')
    pre = B[max(0, i - 600):i]
    # 传 LOOM_DOCKER_HOST 是无效的：env.sh 会**重新 source loom.env**，把它覆盖回文件里的值
    # （12-05 为此做了三次实验）。所以用约定好不被重读覆盖的 LOOM_FORCE_DOCKER_HOST。
    assert 'LOOM_FORCE_DOCKER_HOST="$DOCKER_HOST"' in pre, "要用能活过 env.sh 的强制钩子"
    E = open(os.path.join(ROOT, "core", "tools", "env.sh"), encoding="utf-8").read()
    assert "LOOM_FORCE_DOCKER_HOST" in E, "env.sh 要认这个钩子"
    i2 = E.index("LOOM_FORCE_DOCKER_HOST")
    assert E.index("LOOM_GATE_DOCKER_HOST") < i2, "强制钩子必须排在所有推导之后"


def test_a_failed_container_start_is_classified():
    """不是所有起容器失败都叫 image_missing —— 名字不对会把人引到错的地方。"""
    R = open(os.path.join(ROOT, "core", "tools", "rollout.py"), encoding="utf-8").read()
    i = R.index("_why = (")
    blk = R[i:i + 700]
    for k in ("image_missing", "network_missing", "name_conflict", "no_space", "container_start_failed"):
        assert k in blk, "缺一种分类：%s" % k
    assert "detail=r.stderr" in R, "原始 stderr 必须留着"


# ---- 三连过了要自动起交付（2026-12-05：52 条线堆在这一步，全天 0 交付）----
def test_the_daemon_delivers_after_the_harbor_stage():
    """harbor 过了之后不能停下等人工。

    2026-12-05：harbor 段是当天加的，只接了「READY → harbor」，没接「harbor 过 → 交付」。
    那天 163 条线里 52 条堆在这一步、闸门全绿、全天 0 道交付 ——
    一个人工动作塞在自动流程中间就是这个结果。
    """
    assert "def deliver_next" in LOOMD
    i = LOOMD.index('if os.path.exists(os.path.join(L, "harbor", "OK")):')
    blk = code_only(LOOMD[i:i + 300])
    assert "deliver_next" in blk, "OK 之后要走交付，不是 return None"


def test_auto_delivery_cannot_fire_twice():
    """这一支不写 STATE，守护每 30 秒还会看到同一个 HDONE —— 必须有防重。"""
    m = re.search(r"def deliver_next\(lid, L\):(.*?)\ndef ", LOOMD, re.S)
    body = m.group(1)
    assert ".deliver-dispatched-i%d" in body, "要有「这一轮派过了」的标记"
    assert "pgrep" in body, "标记丢了也不能重复起：再核一次进程"
    assert "DELIVERED" in body, "已经交过这一轮就不再派"


def test_auto_delivery_goes_through_the_slot_gate():
    m = re.search(r"def deliver_next\(lid, L\):(.*?)\ndef ", LOOMD, re.S)
    body = m.group(1)
    assert "slot.sh" in body and "DELIVER_SLOTS" in body, "交付是重活，要过并发闸"
    assert "853" in body, "把那次假阴性的代价写在旁边"
