# -*- coding: utf-8 -*-
"""调用方显式传入的旋钮必须跨过 `loom.env` 的 source 活下来（issue #136）。

## 实测代价（2026-12-13）

`core/tools/env.sh` 对每个旋钮用的是**尊重已有值**的写法：

    export LOOM_MODEL=${LOOM_MODEL:-}

**而它在这之前会无条件重新 source 车道根的 `loom.env`**，而那份文件常常是裸赋值
（`loom.env.example` 教的就是 `LOOM_MODEL=<model-id>`，在 `set -a` 下即 export）。

于是：先把调用方显式传入的值冲掉，再把被冲掉的值「保留」一遍。
**两行各自都对，组合起来让「显式传入」静默失效。**

要把一批新线换模型时传了 `LOOM_MODEL=deepseek-v4.1-flash`：
9 个守护正常起、9 条线正常跑、`.err` 里真错 0 ——
**而轨迹里的 `model` 字段是 `qwen4-max`**。

没有任何一处报错。「生效」和「被静默丢弃」在日志、进程表、线状态、错误文件上
**全部同形**，要读轨迹里的 `model` 字段才看得出来。我因此发了一轮假结论。

而这个机制此前已被记过一次（`env.sh` 里那条「2026-12-05，查了三轮才查明白：
第 16 行会重新 source loom.env」）—— 记下的是那一次的症状，没改写法，
所以同一个机制又咬了一次。

## 这个文件钉什么

**钉行为，不钉写法** —— 部署出来的 `loom.env` 怎么写不受我们控制，
所以 `env.sh` 必须在任何写法下都让优先级成立：

    显式传入  >  车道配置（loom.env）  >  内置默认

1. 白名单里的旋钮：显式传入必须赢，即使 `loom.env` 用裸赋值硬覆盖；
2. 没有显式传入时：车道配置必须生效（不能反过来被「保住空值」挡掉）；
3. 车道该管的东西（路径、组织前缀、docker socket）**不在白名单里**，不受影响；
4. 每轮要**打印实际生效的值**（走 stderr）——
   这是 #136 的另一半，和 #119 同一条纪律：生效与被丢弃必须在输出上长得不一样。
"""
import os
import subprocess
import sys
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = os.path.join(ROOT, "core", "tools", "env.sh")
EXAMPLE = os.path.join(ROOT, "core", "loom.env.example")

# 故意用**出事的那种写法**：裸赋值。守卫的价值全在这里 ——
# 如果夹具用安全写法，它就测不到本缺陷。
LANE_ENV = textwrap.dedent("""\
    LOOM_MODEL=qwen4-max
    LOOM_MODEL_URL=http://lane.example/v1
    LOOM_CAND_ROUND_CAP=6
    LOOM_ORG=LaneOrg
    """)


def _run(tmp_path, extra_env, script, env_sh=None):
    lane = tmp_path / "lane"
    (lane / "code" / "core" / "tools").mkdir(parents=True, exist_ok=True)
    (lane / "loom.env").write_text(LANE_ENV, encoding="utf-8")
    (lane / "code" / "core" / "tools" / "env.sh").write_text(
        env_sh if env_sh is not None else open(ENV, encoding="utf-8").read(), encoding="utf-8")
    e = dict(os.environ)
    e.pop("LOOM_MODEL", None)
    e.pop("LOOM_CAND_ROUND_CAP", None)
    e.update({"LOOM_ROOT": str(lane), "LOOM_CORE": str(lane / "code" / "core"),
              "LOOM_ADAPTER": str(lane / "code" / "adapters" / "07-migration")})
    e.update(extra_env)
    # **夹具必须开 `set -e`** —— 真正 source env.sh 的那些脚本（deliver.sh 等）都开着它。
    # 第一版没开，于是「`[ cond ] && 赋值` 在条件为假时返回 1 会杀掉调用方」这个缺陷
    # 在本地全绿、到七道上红了 127 个。假实现要照真调用形状。
    r = subprocess.run(["bash", "-e", "-c", ". code/core/tools/env.sh; " + script],
                       cwd=str(lane), capture_output=True, text=True, env=e, timeout=120)
    return r


def test_explicit_wins_over_hard_assignment_in_lane_env(tmp_path):
    """显式传入必须赢 —— 即使 loom.env 用裸赋值硬覆盖。"""
    r = _run(tmp_path, {"LOOM_MODEL": "deepseek-v4.1-flash", "LOOM_CAND_ROUND_CAP": "10"},
             'printf "M=%s CAP=%s\\n" "$LOOM_MODEL" "$LOOM_CAND_ROUND_CAP"')
    assert "M=deepseek-v4.1-flash" in r.stdout, (
        "显式传入的模型被 loom.env 冲掉了 —— 这正是 #136：\n" + r.stdout + r.stderr)
    assert "CAP=10" in r.stdout, "显式传入的轮次上限被冲掉了：\n" + r.stdout


def test_lane_config_still_applies_when_nothing_is_passed(tmp_path):
    """没有显式传入时，车道配置必须生效 —— 别把一个洞补成另一个洞。"""
    r = _run(tmp_path, {}, 'printf "M=%s CAP=%s\\n" "$LOOM_MODEL" "$LOOM_CAND_ROUND_CAP"')
    assert "M=qwen4-max" in r.stdout, (
        "车道配置不生效了（可能把「未设」也当成了要保住的空值）：\n" + r.stdout + r.stderr)
    assert "CAP=6" in r.stdout, "车道的轮次上限不生效了：\n" + r.stdout


def test_lane_owned_settings_are_not_hijacked(tmp_path):
    """车道该管的东西不在白名单里，不受影响。"""
    r = _run(tmp_path, {"LOOM_ORG": "CallerOrg"},
             'printf "ORG=%s\\n" "$LOOM_ORG"')
    assert "ORG=LaneOrg" in r.stdout, (
        "LOOM_ORG 被纳入了白名单 —— 它是宿主配置该管的（组织/镜像前缀），"
        "调用方覆盖它会让镜像命名在一条车道内不一致：\n" + r.stdout)


def test_it_prints_the_effective_values(tmp_path):
    """要打印**实际生效**的值，而且走 stderr（stdout 有工具在解析）。"""
    r = _run(tmp_path, {"LOOM_MODEL": "deepseek-v4.1-flash"}, 'true')
    assert "[env]" in r.stderr, (
        "没有打印生效值 —— 「生效」和「被静默丢弃」就还是同形的：\n" + r.stderr)
    assert "LOOM_MODEL=deepseek-v4.1-flash" in r.stderr, (
        "打印的不是生效值：\n" + r.stderr)
    assert "[env]" not in r.stdout, (
        "打到了 stdout —— 会污染解析 env.sh 之后 stdout 的工具，要走 stderr")


def test_negative_control_the_guard_can_fail(tmp_path):
    """反向对照：把保活那段去掉，第一条断言必须红。

    没有这条，一个恒真的守卫和一个真守卫在报表上同形。
    """
    src = open(ENV, encoding="utf-8").read()
    assert "_LOOM_KEEP" in src, "保活白名单不在了"
    broken = src.replace("_LOOM_KEEP=", "_LOOM_KEEP_DISABLED=")
    r = _run(tmp_path, {"LOOM_MODEL": "deepseek-v4.1-flash"},
             'printf "M=%s\\n" "$LOOM_MODEL"', env_sh=broken)
    assert "M=qwen4-max" in r.stdout, (
        "去掉保活之后居然还是显式值赢 —— 说明这个守卫没在测它以为在测的东西：\n"
        + r.stdout + r.stderr)


def test_example_models_the_safe_form():
    """示例是给人照抄的 —— 它必须示范安全写法，并说明为什么。"""
    t = open(EXAMPLE, encoding="utf-8").read()
    for k in ("LOOM_MODEL", "LOOM_MODEL_URL", "LOOM_MODEL_KEY"):
        assert "%s=${%s:-" % (k, k) in t, (
            "%s 在示例里还是裸赋值 —— 照抄它的人会把陷阱抄到白名单外的变量上" % k)
    assert "每轮重新 source" in t, "示例没说明为什么要这么写"
