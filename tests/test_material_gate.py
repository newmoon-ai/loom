# -*- coding: utf-8 -*-
"""开线时的原料红线：适配器声明了允许的语言，就在开线那一秒核，别等作者烧掉一个候选轮。

2026-12-03：给 04-program-rebuild 配了 5 个 TS/Python 的仓，而那张卡写死只做 C/C++/Rust/Go
（判据要跑编出来的原生程序）。每条线各烧一个候选轮才被判 UNSUITABLE。
"""
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "core", "tools", "check_material.py")


def _env(tmp_path, langs, counts, image="img:v1"):
    ad = tmp_path / "adapter"
    ad.mkdir(exist_ok=True)
    (ad / "ADAPTER.toml").write_text(
        'id = "t"\n[material]\nlanguages = %s\n' % json.dumps(langs) if langs else 'id = "t"\n')
    inv = tmp_path / "inv.json"
    inv.write_text(json.dumps([{"repo": "r", "image_uri": image}]))
    b = tmp_path / "bin"
    b.mkdir(exist_ok=True)
    (b / "docker").write_text(
        "#!/bin/bash\n" + "".join('echo "%s %d"\n' % (k, v) for k, v in counts.items()))
    (b / "docker").chmod(0o755)
    return dict(os.environ, ADAPTER=str(ad), LOOM_INVENTORY=str(inv),
                PATH="%s:%s" % (b, os.environ["PATH"]))


def _run(tmp_path, langs, counts, **kw):
    e = _env(tmp_path, langs, counts)
    e.update(kw)
    r = subprocess.run([sys.executable, TOOL, "r"], capture_output=True, text=True, env=e)
    return r.returncode, r.stdout


def test_a_repo_in_the_wrong_language_is_blocked(tmp_path):
    rc, out = _run(tmp_path, ["c", "cpp", "rust", "go"], {"typescript": 900, "c": 0, "go": 2})
    assert rc == 3 and "不通过" in out and "typescript=900" in out


def test_a_repo_in_an_allowed_language_passes(tmp_path):
    rc, out = _run(tmp_path, ["c", "cpp", "rust", "go"], {"c": 120, "python": 4})
    assert rc == 0 and "通过" in out


def _shell_census(tmp_path, workspace):
    env = _env(tmp_path, [], {})
    env.pop("LOOM_FORCE_LINE", None)
    env["ADAPTER"] = os.path.join(ROOT, "adapters", "04-program-rebuild")
    env["CENSUS_WORKSPACE"] = str(workspace)
    raw_counts = tmp_path / "counts"
    env["CENSUS_OUTPUT"] = str(raw_counts)
    # 将镜像里的 /workspace 映射到临时目录，执行生产代码传入的完整命令体。
    (tmp_path / "bin" / "docker").write_text(
        '#!/bin/sh\n'
        'shift 7\n'
        '[ "$1" = -c ] || exit 2\n'
        'sh -c \'cd() { [ "$1" = /workspace ] && command cd "$CENSUS_WORKSPACE"; }\n'
        '\'"$2" > "$CENSUS_OUTPUT" || exit $?\n'
        'cat "$CENSUS_OUTPUT"\n'
    )
    return env, raw_counts


@pytest.mark.parametrize(
    "ext, language, count, status, verdict",
    [("ts", "typescript", 900, 3, "不通过"), ("c", "c", 120, 0, "原料检查通过")],
    ids=["typescript-rejected", "c-accepted"],
)
def test_generated_census_drives_material_gate(tmp_path, ext, language, count, status, verdict):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    for i in range(count):
        (workspace / f"source_{i}.{ext}").touch()

    env, raw_counts = _shell_census(tmp_path, workspace)
    result = subprocess.run([sys.executable, TOOL, "r"], capture_output=True, text=True, env=env)
    assert f"{language} {count}" in raw_counts.read_text().splitlines()
    assert result.returncode == status
    assert verdict in result.stdout and f"{language}={count}" in result.stdout


def test_generated_census_counts_a_name_with_newline_once(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "src.c").touch()
    (workspace / "fixture\nname.ts").touch()
    env, raw_counts = _shell_census(tmp_path, workspace)

    result = subprocess.run([sys.executable, TOOL, "r"], capture_output=True, text=True, env=env)
    assert {"c 1", "typescript 1"} <= set(raw_counts.read_text().splitlines())
    assert result.returncode == 0
    assert "原料检查通过" in result.stdout and "c=1" in result.stdout and "typescript=1" in result.stdout


def test_generated_census_skips_when_find_fails(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    env, _ = _shell_census(tmp_path, workspace)
    find = tmp_path / "bin" / "find"
    find.write_text("#!/bin/sh\nexit 1\n")
    find.chmod(0o755)

    result = subprocess.run([sys.executable, TOOL, "r"], capture_output=True, text=True, env=env)
    assert result.returncode == 0 and "镜像里数不出语言分布，跳过" in result.stdout


def test_no_declared_rule_means_no_check(tmp_path):
    """没声明 `[material].languages` 的类不查 —— 但要留痕，而且不能留成 PASS。

    这一条原先断言 `out.strip() == ""`。**「不查」这件事没变**（`return 0` 仍在任何
    census 之前），空输出只是「什么都没发生」的顺手代理。
    2026-12-13 加 MATERIAL-VERDICT 三态后它开始打一行 `NOT-APPLICABLE`，于是这条红了。

    改成断言意图而不是断言「没输出」：`NOT-APPLICABLE` 必须和 `PASS` 分开 ——
    混在一起，统计通过率时会把「这一类不查」算成「查了而且过了」。
    """
    rc, out = _run(tmp_path, [], {"typescript": 900})
    assert rc == 0, "没声明红线不该拦住开线"
    assert "语言分布" not in out and "主语言" not in out, (
        "没声明红线却跑了语言判定 —— 「不查」变成「查了」：\n" + out)
    assert "MATERIAL-VERDICT: NOT-APPLICABLE" in out, (
        "没留痕 —— 那么 `<line>/MATERIAL` 里「这一类不查」和「查了且过了」就同形了：\n" + out)
    assert "MATERIAL-VERDICT: PASS" not in out, "别把「不查」写成 PASS"


def test_force_opens_it_but_says_so(tmp_path):
    rc, out = _run(tmp_path, ["c"], {"typescript": 900}, LOOM_FORCE_LINE="1")
    assert rc == 0 and "已强开" in out


def test_unknown_is_not_treated_as_violation(tmp_path):
    """数不出来（镜像不在、docker 挂了）不等于违规 —— 那会把开线卡死在基础设施问题上。"""
    e = _env(tmp_path, ["c"], {})
    b = tmp_path / "bin"
    (b / "docker").write_text("#!/bin/bash\nexit 1\n")
    (b / "docker").chmod(0o755)
    r = subprocess.run([sys.executable, TOOL, "r"], capture_output=True, text=True, env=e)
    assert r.returncode == 0 and "跳过" in r.stdout


def test_new_line_refuses_when_the_check_fails():
    """原料检查不过就不许建线，而且检查要排在建目录之前。

    这一条原先钉的是字面量 `check_material.py" "$RID" || exit $?` —— **钉的是实现形状，
    不是行为**。2026-12-13 把那一行改成「捕获输出 + 显式传退出码」（为了能把判决落到
    `<line>/MATERIAL`），行为一点没变，这条却红了。这个仓为「判据钉接口」付过账，
    所以这里改成钉行为：**检查在建目录之前跑**，且**它的退出码会被传出去**。

    退出码这一条是承重的：捕获了输出就必须自己把码传出去，否则原料不合格会被报成
    开线成功（「包装的退出码不是命令的」——`$(...)` 的码不会自动变成脚本的码）。
    """
    body = open(os.path.join(ROOT, "core", "tools", "new_line.sh"), encoding="utf-8").read()
    assert "check_material.py" in body, "new_line.sh 根本没调原料检查"
    assert body.index("check_material.py") < body.index("mkdir -p"), (
        "原料检查排在建目录之后 —— 那就等于让作者先烧掉一个候选轮再判 UNSUITABLE")
    # 退出码必须传出去：要么是老的 `|| exit $?`，要么是捕获后显式 exit 捕到的那个码。
    propagates = ('|| exit $?' in body
                  or 'exit "$MAT_RC"' in body
                  or "exit $MAT_RC" in body)
    assert propagates, (
        "原料检查的退出码没有传给 new_line.sh —— 不合格的料会被报成开线成功。\n"
        "要么 `check_material.py … || exit $?`，要么捕获后 `exit \"$MAT_RC\"`。")


@pytest.mark.parametrize("markers,real,cpp,status,left",[
    (True,0,1,0,0),
    (True,2,1,3,2),
    (False,0,1,3,7),
    (True,0,0,3,0),
])
def test_doxygen_search_is_not_project_code(tmp_path,markers,real,cpp,status,left):
    workspace=tmp_path/"workspace"
    doc=workspace/"docs"
    (doc/"search").mkdir(parents=True)
    (doc/"doxygen.css").touch()
    if markers:
        (doc/"doxygen.svg").touch()
    for name in ("jquery.js","cookie.js","menu.js","search/all_0.js",
                 "search/functions_a.js","search/variables_10.js","search/searchdata.js"):
        (doc/name).touch()
    for i in range(real):
        (doc/"search"/f"editor_{i}.js").touch()
    if cpp:
        (workspace/"api.cpp").touch()
    env,raw_counts=_shell_census(tmp_path,workspace)
    result=subprocess.run([sys.executable,TOOL,"r"],capture_output=True,text=True,env=env)
    assert f"javascript {left}" in raw_counts.read_text().splitlines()
    assert result.returncode==status
    expected="FAIL" if status else "PASS"
    assert "MATERIAL-VERDICT: "+expected in result.stdout
