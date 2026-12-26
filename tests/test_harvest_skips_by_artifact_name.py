"""收割要按**题包产出的实物名**跳过，不按线名 —— 否则会重复冻结几小时。

2026-11-30 实测的代价：即席脚本按「这条线是否已有实物」跳过，抓不到
`<线>-smoke` 和 `<线>` 这种配对 —— 两条线 `task.toml` 里的 `name =` 是**同一个**
（`06/arx__arxlibertatis-smoke` 产出的是 `arxlibertatis-archive-abstraction`，
而那个早就交付过了）。那一轮**跑了 3 小时、交付 3 个包、新增 0 道题**：
每个包都要在成品镜像上重跑全量臂（十几到三十几分钟），全烧在重复冻结上。

题包自己的 `task.toml` 里就写着它会产出什么名字，交付前读一下就能跳过。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SH = os.path.join(ROOT, "tools", "harvest_ready.sh")


def test_the_tool_exists_in_the_repo():
    """即席脚本写了两版、两版的跳过规则都错 —— 所以它该在仓库里，规则写对一次。"""
    assert os.path.exists(SH), "收割没有仓库里的工具，只有一次性脚本"


def preview(tmp_path, task_name, *frozen_names):
    category = tmp_path / "01-fixture"
    line = category / "lines/line-with-a-different-name"
    pkg = line / "work/out/pkg"
    pkg.mkdir(parents=True, exist_ok=True)
    (category / "loom.env").write_text(f"LOOM_PY={sys.executable}\n")
    (line / "STATE").write_text("IDONE i3 audited=READY\n")
    (pkg / "task.toml").write_text(f'name = "top-level-name"\n[task]\nname = "{task_name}"\n')
    for name in frozen_names:
        frozen = category / "delivery/first" / name
        frozen.mkdir(parents=True, exist_ok=True)
        (frozen / "payload").write_text("original")
    result = subprocess.run(
        ["bash", SH, "--dry-run", "second"],
        env=dict(os.environ, LOOM_LANES=str(tmp_path)),
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def test_it_skips_by_the_artifact_name_from_task_toml(tmp_path):
    output = preview(
        tmp_path, "actual-artifact", "top-level-name", "line-with-a-different-name",
    )
    assert "会交付：" in output

    output = preview(tmp_path, "actual-artifact", "actual-artifact")
    assert "delivery/first/actual-artifact" in output
    assert "会交付：" not in output


def test_it_refuses_to_guess_the_lane_root():
    """缺 LOOM_LANES 就报错退出，不去猜 —— 猜错会往别的车道写交付。"""
    t = open(SH, encoding="utf-8").read()
    assert "LOOM_LANES:?" in t, "LOOM_LANES 没设时不会明确失败"

# 原先这里还有一条 test_it_has_no_internal_paths —— 删了，两个理由：
#   1. 它把内部路径/账号当**字面量**写进断言列表，于是这个文件本身就含有它们，
#      `tools/check_desensitized.py` 当场把这条测试本身判为泄露（它判得对）；
#   2. 它是多余的：仓库里已有的 `test_repo_is_desensitized` 全仓扫描，
#      新加的 tools/harvest_ready.sh 自动在覆盖范围内。
# 要查「某文件有没有内部标识符」，加到那个检查器的规则里，别在测试里复写字面量。


def test_it_has_a_dry_run():
    """没有空跑模式的工具会被人编个批次名去「预览」—— 那会真的交付。

    2026-11-30：我想预览一遍要收哪些，工具没有 `--dry-run`，
    于是用了个假批次名 `DRYRUN-CHECK` 调它 —— 它会**真的**往那个垃圾批次交付，
    每个包都要在成品镜像上重跑全量臂（十几到三十几分钟）。停得够早、没建出批次，
    但这不该靠「停得及时」兜着。
    """
    t = open(SH, encoding="utf-8").read()
    assert '"--dry-run"' in t, "没有 --dry-run"
    assert 'DRY=1' in t and 'if [ "$DRY" = 1 ]' in t, "有参数但没有真的分支"
    i = t.find('bash "$CODE/core/tools/deliver.sh"')
    assert i > 0
    assert 'if [ "$DRY" = 1 ]' in t[max(0, i - 400):i], "空跑时仍会调 deliver.sh"


def test_the_slash_becomes_two_underscores(tmp_path):
    output = preview(tmp_path, "fictional_suite/paper__clock", "fictional_suite_paper__clock")
    assert "会交付：" in output

    output = preview(tmp_path, "fictional_suite/paper__clock", "fictional_suite__paper__clock")
    assert "delivery/first/fictional_suite__paper__clock" in output
    assert "delivery/first/fictional_suite_paper__clock" not in output
    assert "会交付：" not in output
