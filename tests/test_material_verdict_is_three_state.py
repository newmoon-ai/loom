# -*- coding: utf-8 -*-
"""原料红线「量不到」时也得留痕 —— 退出码分不出「验过」和「没法验」。

`core/tools/check_material.py` 有三条路径在量不到时 `return 0`：

  * inventory 里没有该仓的 `image_uri`；
  * `census()` 抛异常；
  * 镜像里数不出语言分布。

**那个取向是对的** —— 代码自己写着「不把『不知道』当成『违规』」，探不到不该拦住开线。
问题在于 `new_line.sh` 只看退出码：`return 0` 对它就是「通过」，于是线开出来了，
**而没有任何地方记下这条红线其实一次都没量到**。事后分不开「料验过」和「料没法验」。

这正是这个仓已经为 `run_arms.py` / `run_gates.sh` 引入第三态要解决的那件事
（PASS / FAIL / **UNDECIDABLE**，「量不到 ≠ 通过，也 ≠ 不合格」），以及反复付过代价的
「fallback 别和『没生效』一样」。

所以改法是：**一个退出码都不动**（行为完全不变），只多打一行 `MATERIAL-VERDICT:`，
由 `new_line.sh` 落到 `<line>/MATERIAL`。

这里查三件事：
  1. 真跑一遍「inventory 里没有 image_uri」那条路 —— 它必须报 UNDECIDABLE 且 **rc 仍是 0**；
  2. **静态**查 `main()` 里每个 `return` 前面都有 `verdict(...)` —— 这条才是防住
     「以后又加一条静默路径」的那道闸，因为 PASS/FAIL 两条路要真镜像，单测里跑不了；
  3. `new_line.sh` 必须在 `mkdir` **之后**写 `MATERIAL`，而且判决行缺失时也要留痕
     （版本不匹配时就会缺）。
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CM = os.path.join(ROOT, "core", "tools", "check_material.py")
NL = os.path.join(ROOT, "core", "tools", "new_line.sh")


def test_unmeasurable_says_undecidable_and_still_exits_zero(tmp_path):
    """没有 image_uri ⇒ UNDECIDABLE，而且**退出码仍是 0**（行为不许变）。"""
    adir = tmp_path / "adapters" / "04-x"
    adir.mkdir(parents=True)
    (adir / "ADAPTER.toml").write_text(
        '[material]\nlanguages = ["c", "cpp", "rust", "go"]\n', encoding="utf-8")
    # inventory 里有这个仓，但**没有** image_uri —— 正是那条跳过路径
    inv = tmp_path / "inventory.json"
    inv.write_text(json.dumps([{"repo": "some__repo"}]), encoding="utf-8")

    env = dict(os.environ, ADAPTER=str(adir), LOOM_INVENTORY=str(inv))
    r = subprocess.run([sys.executable, CM, "some__repo"],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0, (
        "量不到不该拦住开线（行为必须和改之前一样），实得 rc=%d\n%s"
        % (r.returncode, r.stdout + r.stderr))
    line = [x for x in r.stdout.split("\n") if x.startswith("MATERIAL-VERDICT:")]
    assert line, ("没打印 MATERIAL-VERDICT 行 —— 那么「红线一次没量」和「料验过」在\n"
                  "`<line>/MATERIAL` 里就长得一样了。实际输出：\n" + r.stdout)
    assert "UNDECIDABLE" in line[0], (
        "量不到必须报 UNDECIDABLE，不能报 PASS（量不到 ≠ 通过）。实得：%s" % line[0])


def test_no_declared_languages_is_not_applicable(tmp_path):
    """没声明 [material].languages 的类 ⇒ NOT-APPLICABLE，别混进 PASS 里。

    「这一类不查」和「查了而且过了」是两件事。混在一起，统计通过率时就会把前者算成后者。
    """
    adir = tmp_path / "adapters" / "02-y"
    adir.mkdir(parents=True)
    (adir / "ADAPTER.toml").write_text("[existence]\narms = []\n", encoding="utf-8")
    env = dict(os.environ, ADAPTER=str(adir), LOOM_INVENTORY="")
    r = subprocess.run([sys.executable, CM, "whatever__repo"],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0
    got = [x for x in r.stdout.split("\n") if x.startswith("MATERIAL-VERDICT:")]
    assert got and "NOT-APPLICABLE" in got[0], (
        "没声明红线的类应报 NOT-APPLICABLE。实际输出：\n" + r.stdout)
    assert "PASS" not in (got[0] if got else ""), "别把「不查」写成 PASS"


def _main_body():
    src = open(CM, encoding="utf-8").read()
    i = src.index("\ndef main(")
    j = src.index('\nif __name__', i)
    return src[i:j]


def test_every_return_in_main_carries_a_verdict():
    """`main()` 里每个 `return` 之前都要有 `verdict(...)`。

    PASS / FAIL 两条路要真镜像才跑得到，单测里跑不了 —— 所以防「以后又加一条静默路径」
    只能靠这条静态检查。它不查语义，只查「这一条出口有没有留痕」。
    """
    body = _main_body()
    lines = body.split("\n")
    missing = []
    for n, ln in enumerate(lines):
        m = re.match(r"\s*return\s+(\d+)", ln)
        if not m:
            continue
        if m.group(1) == "2":            # 用法错误那条，还没进入判定，不算出口
            continue
        window = "\n".join(lines[max(0, n - 6):n])
        if "verdict(" not in window:
            missing.append("第 %d 行附近：%s" % (n + 1, ln.strip()))
    assert not missing, (
        "这些出口没有打三态判决 —— 它们会让「量不到」和「通过」在记录里同形：\n  "
        + "\n  ".join(missing)
        + "\n每条出口前面加一句 verdict(<PASS|FAIL|UNDECIDABLE|FORCED|NOT-APPLICABLE>, repo, 原因)")


def test_the_static_check_can_actually_fail():
    """反例自检：把 verdict 从窗口里拿掉，上面那条必须报。

    一条永远不会报的检查比没有检查更坏 —— 它会训练人忽略它。
    """
    body = "def main():\n    if x:\n        print('skip')\n        return 0\n"
    lines = body.split("\n")
    hit = []
    for n, ln in enumerate(lines):
        m = re.match(r"\s*return\s+(\d+)", ln)
        if m and m.group(1) != "2":
            if "verdict(" not in "\n".join(lines[max(0, n - 6):n]):
                hit.append(n)
    assert hit, "静态检查对「没留痕的出口」是瞎的 —— 它测不出任何东西"


def test_new_line_records_the_verdict_after_mkdir():
    """`new_line.sh` 要把判决落到 `<line>/MATERIAL`，而且必须在 `mkdir` 之后。

    `check_material.py` 跑在 `mkdir` 之前（它的职责就是别等作者烧掉一轮才判），
    所以判决只能先捕获、后落盘。顺序反了就是写进一个还不存在的目录。
    """
    s = open(NL, encoding="utf-8").read()
    assert "MATERIAL-VERDICT:" in s, "new_line.sh 没有记录判决行"
    assert '"$L/MATERIAL"' in s, "没有写 <line>/MATERIAL"
    i_mkdir = s.index('mkdir -p "$L"')
    i_write = s.index('> "$L/MATERIAL"')
    assert i_write > i_mkdir, "写 MATERIAL 排在 mkdir 之前 —— 目录还不存在"
    assert "UNRECORDED" in s, (
        "判决行缺失时没有留痕 —— 「没打印」和「通过」必须长得不一样（版本不匹配就会缺）")
    # 退出码必须照原样传递，不能被捕获输出吃掉
    assert 'exit "$MAT_RC"' in s or "exit $MAT_RC" in s, (
        "捕获了输出却没把退出码传出去 —— 那会把原料不合格报成开线成功"
        "（包装的退出码不是命令的，这个仓踩过）")


# ---------------------------------------------------------------- 锚点为空不许派单

ANCHOR_SED = r"""grep -a '超集镜像 id' "$1" | sed -n 's/.*| *`\([^`]*\)`.*/\1/p' | head -1"""


def _extract_anchor(tmp_path, row):
    brief = tmp_path / "BRIEF.md"
    brief.write_text(row, encoding="utf-8")
    r = subprocess.run(["bash", "-c", ANCHOR_SED, "_", str(brief)],
                       capture_output=True, text=True)
    return r.stdout.strip()


def test_anchor_extraction_reads_a_filled_row(tmp_path):
    """填了 id 的那一行要能取出来 —— 不然守卫会把所有线都当成没锚点。"""
    row = ("| **超集镜像 id** | `sha256:1364f150b37de3a8` ← **统一输入就是它**，"
           "候选与交付都要对上这个 id |\n")
    assert _extract_anchor(tmp_path, row) == "sha256:1364f150b37de3a8"


def test_anchor_extraction_reports_empty_for_the_empty_row(tmp_path):
    """空的那一行必须取成空 —— 这是真实踩到的形状（实测 50 条线全是这样）。"""
    row = ("| **超集镜像 id** | `` ← **统一输入就是它**，"
           "候选与交付都要对上这个 id |\n")
    assert _extract_anchor(tmp_path, row) == "", (
        "空锚点被读成了非空 —— 那守卫就永远不会触发，和没有守卫一样")


def test_anchor_guard_runs_before_state_is_marked_new():
    """锚点检查必须排在写 `STATE=NEW` 之前。

    顺序反了，线就会先被标成可派的 NEW，守卫再去改 —— 中间那一刻别的驱动可能已经把它派出去了。
    """
    s = open(NL, encoding="utf-8").read()
    i_guard = s.index("UNSUITABLE-NO-ANCHOR")
    i_new = s.index("date '+NEW ")
    assert s.index('mv ',i_new)>i_new
    assert i_guard < i_new, "锚点守卫排在 STATE=NEW 之后 —— 中间那一刻线是可派的"


def test_anchor_guard_has_an_explicit_escape_and_leaves_a_trace():
    """强开要留痕，而且强开和「合格」必须长得不一样。"""
    s = open(NL, encoding="utf-8").read()
    assert "LOOM_FORCE_LINE" in s, "没有显式强开的出口 —— 运维会去改脚本，那更糟"
    assert "MATERIAL-VERDICT: FORCED" in s, "强开没留痕"
    assert "MATERIAL-VERDICT: UNSUITABLE" in s, "拒派没留痕"
    assert "exit 4" in s, "拒派要有自己的退出码，别和别的失败混在一起"
