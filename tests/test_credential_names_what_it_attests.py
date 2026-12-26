# -*- coding: utf-8 -*-
"""闸门凭据必须点名它证明的那个提交；`--no-fetch` 下不许铸新号。

2026-12-13 的实账（两个人同时在 main 上发布）：

1. 甲推了提交 A；乙在 A 之上推了提交 B，并把 `V50` 打在 B 上。
2. 甲用 `tools/bump_version.sh --no-fetch v` 算号 —— 那个标志会把「版号是否被远端占用」
   的检查整个关掉（代码里写着 `[ "$NO_FETCH" = 0 ] && …`），而用法头只说它
   「不校验 HEAD == origin/main，也不推标签」，**没说它还会关掉占用检查**。
   于是甲把 `V50` 和 `gates-V50` 都打在了自己的提交 A 上。
3. `git push origin V50 gates-V50`：`V50` 被拒（远端已存在且不同），
   而 **`gates-V50` 推上去了** —— 远端从此有一个指向错提交的凭据。

**真正的伤害在第 4 步**：之后在 B 上打号，幂等检查只问「`gates-V50` 这个 ref 存不存在」，
存在就打印「V50 已经有闸门记录，不重跑」并**整个跳过七道**。
于是 **B 永远验不了** —— 一个指着别人提交的凭据挡在那里。
把那个错标签从本地删掉再跑，B 立刻跑完并且全绿（797 passed），所以 B 本身没问题，
**是假凭据在压制验证**。

一个会说谎的凭据比没有凭据更坏；一个还能关掉「会抓出它」的那道闸门的，更坏。

这个文件钉两条：
  * 幂等检查按**指向**核对，不一致就报错停下；
  * `--no-fetch` 下**拒绝铸新号**（铸号要先知道远端占了哪些号）。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUMP = os.path.join(ROOT, "tools", "bump_version.sh")


def _src():
    return open(BUMP, encoding="utf-8").read()


def test_the_script_exists_and_has_the_idempotence_branch():
    s = _src()
    assert "已经有闸门记录" in s, "找不到幂等那一支 —— 脚本结构变了，这条测试要跟着改"


def test_idempotence_compares_the_pointer_not_just_the_name():
    """`gates-V<N>` 存在还不够，必须和被验的提交指向同一个。

    只按名字判会让一个指错提交的凭据把七道整个关掉 —— 那是这条测试要防的那件事。
    """
    s = _src()
    i = s.index("已经有闸门记录")
    # 取这一支前后的窗口：核对指向的动作必须在「不重跑」之前发生
    head = s[max(0, i - 2000):i]
    assert re.search(r'gates-\$\{VER\}\^\{commit\}', head), (
        "幂等那一支没有解析 gates-${VER}^{commit} —— 它只看了名字存不存在。\n"
        "2026-12-13 实测：这会让一个指向别人提交的凭据把七道整个跳过，"
        "而被验的提交本身其实是绿的。")
    assert 'git rev-parse HEAD' in head, "没有取当前提交来比对"
    assert re.search(r'if \[ "\$_gc" != "\$_hc" \]', head), (
        "没有在指向不一致时分叉 —— 必须报错停下，不能继续走到「不重跑」")


def test_pointer_mismatch_is_fatal_not_a_skip():
    """指向不一致必须 die，不能只是 say 一句然后跳过。

    「打印了一句警告然后照样跳过」和「没有这条检查」在后果上是一样的。
    """
    s = _src()
    i = s.index('if [ "$_gc" != "$_hc" ]')
    branch = s[i:i + 1200]
    assert "die " in branch, (
        "指向不一致时没有 die —— 那么这条检查只是多打印了一行，七道照样被跳过")
    # 报错里要说清「这不等于已经验过」，否则读的人会以为只是命名问题
    assert "从没在当前提交上跑过" in branch or "不要把它当成" in branch, (
        "报错没有说清「这个状态下七道从没在当前提交上跑过」—— "
        "否则运维会把它读成一个命名小问题而强行绕过")


def test_no_fetch_refuses_to_mint_a_new_number():
    """`--no-fetch` 只能验已有的号，不能铸新号。

    铸号要先知道远端占了哪些号，而这个标志的含义就是不问远端。
    原先它只是把占用检查静默关掉 —— 失败模式不是报错，是**推出一个假凭据**。
    """
    s = _src()
    i = s.index('if [ -z "$VER" ]; then')
    block = s[i:i + 2500]
    assert re.search(r'if \[ "\$NO_FETCH" = 1 \]', block), (
        "铸号那一段没有对 --no-fetch 分叉 —— 它会在不知道远端状态的情况下铸号")
    assert "die " in block, "--no-fetch 下没有拒绝铸号"


def test_usage_header_documents_the_restriction():
    """用法头必须写明 `--no-fetch` 不铸新号。

    一个标志**关掉了它没有声明要关的东西**，这本身就是缺陷的一半 ——
    运维按文档理解它的作用范围。
    """
    s = _src()
    head = s[:s.index("set -")] if "set -" in s else s[:4000]
    assert "--no-fetch" in head, "用法头里没有这个标志"
    assert "不铸新号" in head, (
        "用法头没写明 --no-fetch 不铸新号 —— 它原先只说「不校验 HEAD、不推标签」，"
        "而实际还关掉了版号占用检查")


def test_the_checks_can_actually_fail():
    """反例自检：构造「只按名字判」和「--no-fetch 照样铸号」两段代码，检查必须报。

    一条永远不会报的检查比没有检查更坏 —— 它会训练人忽略它。
    """
    bad1 = 'if [ -n "$VER" ] && git rev-parse -q --verify "refs/tags/gates-${VER}" >/dev/null; then\n  say "已经有闸门记录"\n'
    assert not re.search(r'gates-\$\{VER\}\^\{commit\}', bad1), "反例构造错了"
    bad2 = 'if [ -z "$VER" ]; then\n  for attempt in 1 2 3; do\n'
    assert not re.search(r'if \[ "\$NO_FETCH" = 1 \]', bad2), "反例构造错了"
