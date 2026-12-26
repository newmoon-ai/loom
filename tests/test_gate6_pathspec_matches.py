# -*- coding: utf-8 -*-
"""闸门 6 的 pathspec 必须真的匹配到渲染产物（issue #170）。

`tools/bump_version.sh` 的闸门 6：

    python3 tools/render_prompts.py --force
    git diff --exit-code -- 'adapters/*/prompts' \\
      || die "提示词渲染产物过期，跑 tools/render_prompts.py --force 再提交"

那个 pathspec **匹配 0 个文件**。git 的 wildmatch 默认让 `*` 跨 `/`，于是
`adapters/*/prompts` 要求路径以 `/prompts` 结尾 —— 而渲染产物是
`adapters/<类>/prompts/implement/AUDITOR.md`。实测：

    实际有差异的文件: 1
      pathspec [adapters/*/prompts]     匹配 0 个   ← 闸门 6 用的那个
      pathspec [adapters/*/prompts/*]   匹配 1 个
      pathspec [adapters]               匹配 1 个

所以这道门从写出来那天起就没抓过任何东西。代价（今天实测）：提交 `ff94c96`
带着**十份**头还写 `loom-s2-audit-v18` 的陈旧渲染产物，而同一次调用报
`[bump] 七道全绿`。

**一道声称查陈旧产物的检查放过了十个陈旧产物，比没有这道检查更坏** ——
它让人以为查过了。

这一组**不比对字符串**：它从 `bump_version.sh` 里把 pathspec 抠出来，在一个临时
git 仓里造出真实的目录层级，然后要求 `git diff` 用那个 pathspec 真的列出那个文件。
钉的是行为，不是写法 —— 换成 `:(glob)` 或别的等价写法都应该过。
"""

import os
import re
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BV = os.path.join(REPO, "tools", "bump_version.sh")

REL = "adapters/09-test-eng/prompts/implement/AUDITOR.md"


def _pathspecs():
    """抠出闸门 6 那条 `git diff --exit-code -- <pathspec…>` 用的 pathspec。"""
    src = open(BV, encoding="utf-8").read()
    i = src.index("render_prompts.py --force")
    seg = src[i:i + 400]
    m = re.search(r"git diff --exit-code\s+--\s+([^\n\\]+)", seg)
    assert m, "闸门 6 里找不到 `git diff --exit-code --` —— 形状变了"
    return re.findall(r"'([^']+)'|\"([^\"]+)\"|(\S+)", m.group(1).strip())


def _flat():
    out = []
    for a, b, c in _pathspecs():
        v = a or b or c
        if v and not v.startswith("|"):
            out.append(v)
    return out


def _git(cwd, *args):
    return subprocess.run(("git",) + args, cwd=cwd, capture_output=True, text=True)


@pytest.fixture
def tiny(tmp_path):
    """造一个有真实层级的临时仓：工作区改了、index 里是旧的。"""
    r = tmp_path / "r"
    (r / os.path.dirname(REL)).mkdir(parents=True)
    f = r / REL
    f.write_text("loom-s2-audit-v18\n", encoding="utf-8")
    _git(str(r), "init", "-q")
    _git(str(r), "config", "user.email", "t@t")
    _git(str(r), "config", "user.name", "t")
    _git(str(r), "add", "-A")
    _git(str(r), "commit", "-qm", "x")
    f.write_text("loom-s2-audit-v19\n", encoding="utf-8")   # 工作区是新的
    return str(r)


def test_the_repo_itself_sees_the_change(tiny):
    """先证明这个夹具真的有差异 —— 否则下面那条测的是空集。"""
    out = _git(tiny, "diff", "--name-only").stdout.split()
    assert out == [REL], out


def test_gate6_pathspec_actually_matches_the_rendered_file(tiny):
    """闸门 6 的 pathspec 必须列出那个文件。

    `adapters/*/prompts` 匹配 0 个 —— 这条就是来抓它的。
    """
    ps = _flat()
    assert ps, "抠不出 pathspec"
    out = _git(tiny, "diff", "--name-only", "--", *ps).stdout.split()
    assert REL in out, (
        "闸门 6 的 pathspec %r 匹配不到 %s —— 这道门抓不住陈旧渲染产物。"
        "git 的 wildmatch 默认让 `*` 跨 `/`，所以 `adapters/*/prompts` 要求路径"
        "以 `/prompts` 结尾。" % (ps, REL))


def test_gate6_exit_code_is_nonzero_when_stale(tiny):
    """`--exit-code` 要真的返回非 0 —— 否则 `|| die` 那一支永远不走。"""
    ps = _flat()
    rc = _git(tiny, "diff", "--exit-code", "--", *ps).returncode
    assert rc != 0, "陈旧产物在场而 `git diff --exit-code` 返回 0，`|| die` 不会触发"


def test_the_gate_still_scopes_to_adapters(tiny):
    """别矫枉过正成「整棵树」—— 那会把无关改动也算成渲染过期。"""
    ps = _flat()
    other = os.path.join(tiny, "NOTES.md")
    open(other, "w").write("x\n")
    out = _git(tiny, "diff", "--name-only", "--", *ps).stdout.split()
    assert "NOTES.md" not in out, "pathspec 放得太宽，把 adapters 之外的改动也算进来了"
