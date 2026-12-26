# -*- coding: utf-8 -*-
"""文档里点名的工具和旗标必须真的存在（issue #177 的推广）。

实测起因：给 `UNPROBED` 的 rc=124 判词写了「加大 probe_material.sh 里的 timeout
再探一次」，而那时 timeout 是**写死的** —— 一条读的人做不到的建议。
`LOOM_PROBE_TIMEOUT` 在仓里 0 处。

**给出的办法必须是工具真的提供的。** 这一组把那条教训从「那一句判词」推广到
「所有文档」：每个被文档归给某个工具的 `--旗标`，都要在那个工具里找得到。

不查的两类（会把正确的文档判红）：
  * 代码块里**示例输出**的那些横线（`---` 之类）；
  * 第三方命令的旗标（`git clone --depth 1`、`rclone copy --transfers`）——
    这些不是本仓工具的旗标，本仓也不该替它们背书。
"""

import os
import re

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DOCS = os.path.join(REPO, "docs")

# 只认「本仓自己的工具」：`python3 tools/x.py … --flag` / `bash tools/x.sh … --flag`
_CALL = re.compile(
    r"(?:python3|bash|sh)\s+((?:tools|core/tools)/[\w./-]+)((?:\s+[^\n`]*)?)")


def _docs():
    out = []
    for base, _d, files in os.walk(DOCS):
        for f in sorted(files):
            if f.endswith(".md"):
                out.append(os.path.join(base, f))
    return out


def test_there_are_docs_to_check():
    """先证明被查的集合非空 —— 否则下面几条在拿空集对空集。"""
    assert len(_docs()) > 3, _docs()


def test_every_tool_named_in_the_docs_exists():
    bad = []
    for p in _docs():
        for m in _CALL.finditer(open(p, encoding="utf-8").read()):
            tool = m.group(1)
            if not os.path.exists(os.path.join(REPO, tool)):
                bad.append("%s 点名了不存在的 %s" % (os.path.basename(p), tool))
    assert not bad, "\n  ".join(bad)


def test_every_flag_attributed_to_a_tool_exists_in_it():
    """文档把某个 `--旗标` 写在某个本仓工具的调用里 ⇒ 那个工具里必须有它。

    这一条就是来抓「判词让人去设一个不存在的旋钮」那种事的。
    """
    bad = []
    for p in _docs():
        txt = open(p, encoding="utf-8").read()
        for m in _CALL.finditer(txt):
            tool, rest = m.group(1), m.group(2) or ""
            fp = os.path.join(REPO, tool)
            if not os.path.exists(fp):
                continue            # 上一条已经管了
            src = open(fp, encoding="utf-8", errors="replace").read()
            for flag in re.findall(r"(?<![\w-])--[a-z][a-z0-9-]+", rest):
                if flag not in src:
                    bad.append("%s：%s 里没有 %s" % (os.path.basename(p), tool, flag))
    assert not bad, "\n  ".join(sorted(set(bad)))


def test_the_runtime_tree_doc_exists_and_names_the_three_steps():
    """这一轮加的那份文档：取树 / 产清单 / 判树，三步都要在。"""
    p = os.path.join(DOCS, "RUNTIME-TREE.md")
    assert os.path.exists(p), "docs/RUNTIME-TREE.md 不在"
    s = open(p, encoding="utf-8").read()
    for need in ("--emit-manifest", "--manifest", "mv -T"):
        assert need in s, "少了 %s" % need


def test_the_runtime_tree_doc_keeps_the_exit_code_rule():
    """退出码不经管道取 —— 这条规矩必须写在文档里，它被反复踩过。"""
    s = open(os.path.join(DOCS, "RUNTIME-TREE.md"), encoding="utf-8").read()
    assert "echo $?" in s, "没给出取退出码的写法"
    assert "不经管道" in s or "管道" in s, "没写明不能把判据接在管道里"


def test_the_runtime_tree_doc_forbids_checkout_on_a_live_tree():
    """绝不对正在被使用的树做 checkout/stash —— 实测过三种形态的事故。"""
    s = open(os.path.join(DOCS, "RUNTIME-TREE.md"), encoding="utf-8").read()
    assert "checkout" in s and "stash" in s, "没写明禁止 checkout/stash"
    assert "原子" in s, "没写明原子替换才是正解"


def test_the_offline_escape_route_is_documented():
    """断网时怎么把提交弄出去 —— 实测过的路径，写下来省得下次现推。"""
    s = open(os.path.join(DOCS, "RUNTIME-TREE.md"), encoding="utf-8").read()
    for need in ("git bundle create", "git bundle verify", "git push origin"):
        assert need in s, "少了 %s" % need


def test_the_offline_route_forbids_smuggling_a_credential():
    """**凭据不能这样绕。**

    手工在另一台机器上打一个同名标签，造出来的是一个不由闸门运行产出的凭据，
    外观和真凭据完全一样。这一条是这份文档里最要紧的一句，不许被删掉。
    """
    s = open(os.path.join(DOCS, "RUNTIME-TREE.md"), encoding="utf-8").read()
    assert "凭据不能这样绕" in s, "没写明凭据不能绕"
    assert "不由闸门运行产出" in s, "没说清为什么不能绕"
    assert "不是手推标签" in s or "而不是手推标签" in s, "没给出正确做法"


def test_the_offline_route_verifies_before_transporting():
    """`git bundle verify` 要在传之前 —— 传一个坏 bundle 过去，错会归到别处。"""
    s = open(os.path.join(DOCS, "RUNTIME-TREE.md"), encoding="utf-8").read()
    i = s.index("git bundle verify")
    j = s.index("git clone --branch main")
    assert i < j, "verify 写在了传输之后"
