# -*- coding: utf-8 -*-
"""上游自带的补丁文件不是残留 —— 这条规则按**来源**判，不按名字判。

2026-12-02 的代价：10/TryGhost__Ghost 的 `/workspace/patches/*.patch` 是 pnpm `patchedDependencies`
的原料（`pnpm-workspace.yaml` 逐条引用、在上游超集镜像里哈希相同、git 里是 blob）。
而 `*.patch` 按名字命中 ⇒ `LEAKSCAN FAIL` ⇒ 必过闸门过不去 ⇒ 作者改不了、协调方没答 ⇒ **这条线跑了 60 轮**。

这里把 leakscan.sh 里那段探针脚本**原样抽出来**在真的 git 仓库上跑：
测的是会发到容器里执行的那段文本本身，不是它的复述。
"""
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SH = open(os.path.join(ROOT, "core", "tools", "leakscan.sh"), encoding="utf-8").read()


def _probe_script(ws):
    m = re.search(r"# --- junk-probe begin.*?\n(.*?)# --- junk-probe end ---", SH, re.S)
    assert m, "leakscan.sh 里找不到 junk 探针的标记段"
    body = m.group(1)
    # 脚本在 shell 里经 heredoc 展开：`$WS` 已展开，`\$f` / `\${...}` 的反斜杠被吃掉
    body = body.replace("$WS", ws).replace("\\$", "$")
    # 探针在容器里从 / 开始扫；测试里把扫描根收到临时目录（-xdev 在 tmpfs 上会切走）
    return body.replace("find / -xdev -maxdepth 4", "find %s -maxdepth 6" % ws)


def _git(ws, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", ws] + list(a),
                   check=True, capture_output=True)


def _run(ws):
    r = subprocess.run(["bash", "-c", _probe_script(ws)], capture_output=True, text=True)
    return [x for x in r.stdout.split() if x]


def test_tracked_upstream_patches_are_not_residue(tmp_path):
    ws = str(tmp_path / "workspace")
    os.makedirs(os.path.join(ws, "patches"))
    for n in ("aria-hidden@1.2.6.patch", "juice@11.1.1.patch"):
        open(os.path.join(ws, "patches", n), "w").write("--- a\n+++ b\n")
    open(os.path.join(ws, "pnpm-workspace.yaml"), "w").write("patchedDependencies:\n")
    _git(ws, "init", "-q")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-qm", "Initial commit")
    assert _run(ws) == []


def test_an_untracked_patch_in_the_workspace_is_still_a_hit(tmp_path):
    ws = str(tmp_path / "workspace")
    os.makedirs(ws)
    _git(ws, "init", "-q")
    open(os.path.join(ws, "keep.txt"), "w").write("x")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-qm", "Initial commit")
    open(os.path.join(ws, "injected.patch"), "w").write("--- a\n")      # 注入的残留：git 不认它
    assert _run(ws) == [os.path.join(ws, "injected.patch")]


def test_a_patch_outside_the_workspace_is_a_hit(tmp_path):
    ws = str(tmp_path / "workspace")
    os.makedirs(ws)
    _git(ws, "init", "-q")
    open(os.path.join(ws, "a"), "w").write("x")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-qm", "Initial commit")
    # 探针扫的是整台机器；工作区之外的补丁照旧算残留
    out = os.path.join(str(tmp_path), "stray.orig")
    open(out, "w").write("x")
    r = subprocess.run(["bash", "-c", _probe_script(ws).replace(
        "find %s -maxdepth 6" % ws, "find %s -maxdepth 6" % tmp_path)], capture_output=True, text=True)
    assert out in r.stdout


def test_the_env_build_tool_never_gets_the_exemption(tmp_path):
    """`repo2env` 是我们自己的工具，被 git 跟踪也还是残留（它正是夹带上游源码的那个）。"""
    ws = str(tmp_path / "workspace")
    os.makedirs(os.path.join(ws, "repo2env"))
    open(os.path.join(ws, "repo2env", "x"), "w").write("x")
    _git(ws, "init", "-q")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-qm", "Initial commit")
    assert _run(ws) == [os.path.join(ws, "repo2env")]


def test_without_git_everything_still_gets_reported(tmp_path):
    """没有 .git（或 git 拒绝回答）时不许静默放过 —— 那会把真残留变成假 PASS。"""
    ws = str(tmp_path / "workspace")
    os.makedirs(ws)
    open(os.path.join(ws, "x.patch"), "w").write("x")
    assert _run(ws) == [os.path.join(ws, "x.patch")]


def test_the_message_says_what_the_rule_is_now():
    assert "上游自带的不算：git 跟踪的，或与超集镜像同路径同内容的" in SH


def _upstream_filter_script():
    """把 leakscan.sh 里的 upstream_filter 原样抽出来，接上假的 docker/probe 跑。"""
    m = re.search(r"^upstream_filter\(\) \{\n.*?^\}\n", SH, re.S | re.M)
    assert m, "leakscan.sh 里没有 upstream_filter"
    return m.group(0)


def _run_filter(tmp_path, hits, base_rows, cand_rows, base_img="sha256:base"):
    """base_rows / cand_rows: {路径: 哈希}；返回过滤后仍算残留的路径列表。"""
    import json
    b = tmp_path / "bin"
    b.mkdir(exist_ok=True)
    (b / "docker").write_text(
        "#!/bin/bash\n"
        'if [ "$1" = "image" ]; then [ -n "%s" ] && exit 0 || exit 1; fi\n'
        'if [ "$1" = "run" ]; then python3 -c \'\nimport json,sys\nrows=json.load(open("%s"))\nfor p,h in rows.items(): print(h+"  "+p)\n\'; fi\n'
        % (base_img, tmp_path / "base.json"))
    (b / "docker").chmod(0o755)
    (tmp_path / "base.json").write_text(json.dumps(base_rows))
    (tmp_path / "cand.json").write_text(json.dumps(cand_rows))
    script = (
        'probe() { python3 -c \'\nimport json,sys\nrows=json.load(open("%s"))\nfor p,h in rows.items(): print(h+"  "+p)\n\'; }\n'
        'BASEIMG=%s\nUPSTREAM_N=0\n%s\nupstream_filter "%s"\necho\necho "N=$UPSTREAM_N"\n'
        % (tmp_path / "cand.json", base_img, _upstream_filter_script(), " ".join(hits)))
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                       env=dict(os.environ, PATH="%s:%s" % (b, os.environ["PATH"])))
    out = r.stdout.split("\n")
    return [x for x in out[0].split() if x], r.stdout


def test_a_patch_identical_to_the_superset_image_is_upstream(tmp_path):
    """任务镜像里常常没有 .git（实测 10/TryGhost__Ghost），只能拿超集镜像比内容。"""
    hits = ["/workspace/patches/a.patch", "/workspace/patches/b.patch"]
    rows = {hits[0]: "h1", hits[1]: "h2"}
    keep, out = _run_filter(tmp_path, hits, rows, rows)
    assert keep == [] and "N=2" in out


def test_a_modified_or_new_patch_stays_a_hit(tmp_path):
    hits = ["/workspace/patches/a.patch", "/workspace/injected.patch"]
    base = {"/workspace/patches/a.patch": "h1"}                 # 上游只有第一个
    cand = {"/workspace/patches/a.patch": "CHANGED", "/workspace/injected.patch": "hx"}
    keep, out = _run_filter(tmp_path, hits, base, cand)
    assert keep == hits and "N=0" in out                        # 内容变了也不算上游


def test_without_a_base_image_nothing_is_excused(tmp_path):
    hits = ["/workspace/patches/a.patch"]
    rows = {hits[0]: "h1"}
    keep, _ = _run_filter(tmp_path, hits, rows, rows, base_img="")
    assert keep == hits


def test_the_filter_runs_before_the_verdict():
    i_filter = SH.index('JUNK=$(upstream_filter "$JUNK")')
    i_say = SH.index("没有补丁/环境构建工具残留")
    assert i_filter < i_say
