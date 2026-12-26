# -*- coding: utf-8 -*-
"""04 的臂判分必须走仓内的 `grade/grade_fresh.py`，不许依赖外部评测器。

## 为什么

**一、这条流水线只从外部基准借题型，产物不该依赖它的运行时。**
实测代价：一批 50 条线里，04 这一类 **5/5 全部 `audited=BLOCKED`**，而审计判词写的是
「作者侧必修 0 条；阻断全在协调方侧的评测器缺失」。

**2026-12-13 更正**：我原先在这里照抄了判词里的「臂矩阵 17 条全 OK」。
独立复核后那句话只对 **04-2 / 04-3 / 04-4 / 04-5** 成立（17 / 16 / 17 / 16 条真分数，
无 `prepare_failed`、无 `no eval.json`），**对线 04 不成立** ——
它的 `solution` 两次都是 0.0（期望 1.0）、`env-hostile` 0.0、
`wrapper-planted` 是 `null / prepare_failed_rc1`，其余 14 个 0 全部来自
`build_failed: the public workload /opt/corpus is missing`
（`build_failed=42/50/54/57`，正好是四个分支各自的用例数 —— 即一个产物都没构建出来）。
审计正文自己写着「『参考 ⇒ 1.0』是**强推断，不是实测**」，但 VERDICT 标题没把这点带出来。

所以准确的说法是：**四道题核得下来、一道（线 04）量不到**，
而这一类被一个不该存在的依赖整体锁死。「量不到」既不是通过也不是不合格。

**二、那条外部路径有已知漏洞，而仓里这个修了它。**
`grade_fresh.py` 的文档头记着实测：官方流程把 compile 容器 commit 进判分镜像，
于是在 `compile.sh` 里替换 pytest 的提交，作弊会存活到每个分支 ——
**官方 CLI 给那种提交打了 1.0，而日志里六个测试全挂**（`docs/EVIDENCE.md`）。
`grade_fresh.py` 丢弃 compile 容器、只让产物过境，同一提交得 **0**。

**三、而此前文档和实现是反的。** SUPERDOC §5 写着「以 grade_fresh.py 为准，
官方评测器只作交叉核对」，代码里却反过来：`arms.sh` 里 `grade_fresh` 出现 **0 次**，
判分全走官方评测器。也就是说这一类的臂判分一直走在一条已知可被攻破的路径上，
**而「17 条臂全 OK」正是用那条路径判出来的。**

## 这个文件钉什么

* `arms.sh` 调仓内判分器，**不出现可执行的外部评测器调用**（注释里提它是可以的 ——
  去掉的理由需要被记下来）；
* 输出文件名仍是 `<iid>.eval.json` —— 那是和 `gate/check_package.py` 的契约
  （它硬要求这个名字在 runs/ 或 evidence/arms/ 里；注释记着上次改动曾让
  「15 条臂全部 FAIL … eval.json present」）。**换的是内容不是名字。**
* 聚合段按 `path == "grade_fresh"` 分流，并且**三条守卫原样保留**：
  提交没造出来 ⇒ score None（不是 0）、输出缺失 ⇒ None、「没跑起来」的 error_code ⇒ 不算证据。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARMS = os.path.join(ROOT, "adapters", "04-program-rebuild", "arms", "arms.sh")
GRADER = os.path.join(ROOT, "adapters", "04-program-rebuild", "grade", "grade_fresh.py")


def _src():
    return open(ARMS, encoding="utf-8").read()


def _code_lines():
    """只要非注释行 —— 注释里提外部评测器是允许的（要记下为什么去掉它）。"""
    out = []
    for ln in _src().split("\n"):
        s = ln.strip()
        if s and not s.startswith("#"):
            out.append(ln)
    return out


def test_the_in_repo_grader_exists():
    assert os.path.exists(GRADER), "仓内判分器不在了 —— 那这一类又会回到依赖外部评测器"


def test_no_executable_dependency_on_the_external_evaluator():
    """非注释行里不许出现外部评测器的调用或 import。

    这是本单的核心：`import programbench` 在包没装时直接炸，
    而那正是 5 条 04 线全部 BLOCKED 的阻塞点。
    """
    bad = [ln for ln in _code_lines() if "programbench" in ln]
    assert not bad, (
        "非注释行里还在用外部评测器：\n  " + "\n  ".join(l.strip()[:100] for l in bad)
        + "\n判分要走仓内的 grade/grade_fresh.py —— 实测 5 道合格的题曾因这条依赖全部 BLOCKED。")


def test_arms_actually_invokes_the_in_repo_grader():
    """光是「不调外部的」还不够 —— 必须真的调了仓内那个。

    只删不换会变成「谁都不判分」，而那在报表上和「判分通过」一样看不出来。
    """
    s = _src()
    assert "grade/grade_fresh.py" in s, "arms.sh 没有调 grade/grade_fresh.py"
    assert re.search(r'grade_fresh\.py"?\s*\\?\s*\n?\s*"\$PKG"', s) or '"$PKG" "$RD' in s, (
        "判分器的第一个参数要是包目录 $PKG —— grade_fresh.py 自己解析 "
        "$PKG/tasks/<iid> 与 $PKG/blobs/，传 $TD 会找不到 blobs（我第一版就传错了）")


def test_output_filename_is_still_the_gate_contract():
    """文件名必须仍是 `<iid>.eval.json` —— 那是和打包闸门的契约。"""
    s = _src()
    assert "$IID.eval.json" in s, (
        "输出文件名不是 <iid>.eval.json 了 —— `gate/check_package.py` 硬要求这个名字，"
        "改名会让「臂的原始记录缺失」而整包判不过（注释里记着上次 15 条臂全 FAIL）")


def test_aggregator_branches_on_the_grader_marker():
    """聚合段要按 `path == "grade_fresh"` 分流，让两种形状都读得出来。"""
    s = _src()
    assert 'e.get("path") == "grade_fresh"' in s, (
        "聚合段没有按判分器标记分流 —— 旧轮次的记录会变成「读不出来」")
    assert "test_results" in s, (
        "旧形状的解析被整段删了 —— 历史轮次的记录就读不出来了，"
        "而「读不出来」和「没有记录」在报表上同形")


def test_the_three_guards_survive_the_swap():
    """换判分器不许弄丢那三条守卫。

    「提交没造出来的臂，它的 0 分不是证据」——2026-11-30 实测 16 条臂里 14 条
    就是因为「空提交得 0」而假通过的。这条和判分器无关，必须活下来。
    """
    s = _src()
    assert "prepare_failed" in s, "PREPARE_FAILED 那条守卫丢了"
    assert '"score": None' in s, "「不算证据」时要写 score None，不能写 0"
    i = s.index('e.get("path") == "grade_fresh"')
    blk = s[i:i + 1800]
    assert '"score": None' in blk, "grade_fresh 分支里没有 None 这一档 —— 没跑起来会被当成 0 分证据"
    assert "error_code" in blk, "grade_fresh 分支没有读 error_code"


def test_no_external_benchmark_distribution_as_threshold_rationale():
    """阈值的依据不许是外部题库的分布数字。

    用户的裁定：题型可以借，其他不要跟它相同。
    「官方中位 755」这种依据会把本流水线的门槛绑在别人的题库上。
    """
    q = open(os.path.join(ROOT, "adapters", "04-program-rebuild", "quality.toml"),
             encoding="utf-8").read()
    for bad in ("官方中位", "官方 200 题"):
        assert bad not in q, "quality.toml 里还把阈值依据写成外部题库分布：%s" % bad
