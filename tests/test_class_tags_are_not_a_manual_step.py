# -*- coding: utf-8 -*-
"""类版本的标签和指纹，两件事都得由工具自己做，不许退回成「下一步」。

2026-12-12 的两个毛病（#89 / #88）出自 `class_version.py bump` 的同一段输出 ——
它印两条「下一步」，而两条的约束力不对等：

  * 重渲染有闸门盯着（七道里的「渲染是最新的」），忘了就红 ⇒ 每次都被执行；
  * `git tag` 什么都不盯，忘了毫无后果 ⇒ 被系统性跳过，十类台账全部领先标签、共缺 30 个。

**为什么这几条测试不去断言「标签真的存在」**：那要看本地 fetch 到哪一步，在不同机器上
结论不同 —— 会变成一条看环境说话的测试。所以这里钉的是**机制**：
产生标签的那一步在不在、并且它有没有保持那两条不许丢的性质。

对应的裁定在 `docs/RELEASES.md`：`loom-20261212-2`（旧标签轴作废、不补历史）。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CV = open(os.path.join(ROOT, "tools", "class_version.py"), encoding="utf-8").read()
BV = open(os.path.join(ROOT, "tools", "bump_version.sh"), encoding="utf-8").read()


def test_bump_renders_before_it_fingerprints():
    """#89：指纹必须在重渲染**之后**取。

    `render_prompts.py` 会重写 `adapters/<类>/prompts/` 下的在册文件，而那些文件在类指纹里。
    先 bump 后 render（它原来的「下一步」就是这个顺序）会让刚记下的指纹立刻过期 ——
    实测七道红在 `test_class_content_matches_its_recorded_fingerprint`。
    """
    assert "render_prompts.py" in CV, "bump 不再自己重渲染了 —— 指纹会记在过期的渲染产物上"
    i_render = CV.index("render_prompts.py")
    i_sha = CV.index("new_sha = class_sha(cat)")
    assert i_render < i_sha, "重渲染排在算指纹之后了 —— 指纹会立刻过期（#89）"


def test_bump_refuses_when_rendering_fails():
    """渲染失败不许继续 bump —— 否则指纹记在一份半成品上，而台账看起来是正常的。"""
    seg = CV[CV.index("render_prompts.py"):CV.index("new_sha = class_sha(cat)")]
    assert "returncode" in seg, "没有看重渲染的退出码"
    assert "return 2" in seg, "重渲染失败了还往下走"


def test_bump_does_not_tell_a_human_to_tag():
    """#88：打标不许退回成一句让人手工跑的「下一步」。

    它可以告诉人「去跑发布脚本」，但不该直接给出 `git tag -a loom-...` 让人自己敲 ——
    那正是 30 个标签丢掉的方式。
    """
    assert "git tag -a loom-" not in CV, (
        "bump 又在印手工 git tag 命令了 —— 这条「下一步」没有任何闸门盯着，会被系统性跳过（#88）")


def test_the_release_script_tags_class_versions():
    """产生类标签的那一步必须在发布脚本里（七道全绿之后、在被验过的 HEAD 上）。"""
    assert "loom-${_cat}-v${_added}" in BV, "发布脚本里没有打类标签这一步了（#88）"
    i_gates = BV.index('git tag -a "gates-${VER}"')
    i_cls = BV.index("loom-${_cat}-v${_added}")
    assert i_gates < i_cls, "类标签排在 gates- 凭据之前了 —— 它应当在七道全绿之后才打"


def test_it_only_tags_what_this_commit_introduced():
    """不许补历史：只打**这个提交**引入的版本。

    裁定 `loom-20261212-2`：旧标签轴作废、不补历史。把积压的那 30 个打在当前 HEAD 上
    会让标签指向一份不是它的内容 —— **标签说谎比缺标签更坏**。
    """
    seg = BV[BV.index("# ---- 5."):]
    assert "git show --format= HEAD" in seg, (
        "不再按「这个提交改了哪一行 class-version」来决定打哪个标签了 —— 会开始补历史（#88）")
    assert re.search(r"class-version", seg), "没有在看台账的 class-version 那一行"
    assert "rev-parse -q --verify" in seg, "没有先查标签是否已存在，会重复打或报错"


def test_the_ruling_is_written_down():
    """这几条测试守的是一条裁定，裁定得有书面落点，否则下一个人看不到理由。"""
    rel = open(os.path.join(ROOT, "docs", "RELEASES.md"), encoding="utf-8").read()
    assert "loom-20261212-2" in rel, "RELEASES.md 里找不到类标签那条裁定"
    i = rel.index("loom-20261212-2")
    assert "不补历史" in rel[i:i + 1200], "那条裁定不再写明「不补历史」了，这几条测试要重新裁定"


def test_every_tag_is_pinned_to_the_verified_commit():
    """三处 `git tag -a` 都必须显式钉提交，不许隐式取 HEAD。

    2026-12-12：一次真打标的运行跑到 pytest 40% 时我在同一棵树上提交了新文件。
    `git tag -a "$CAND"`（不带提交参数）钉的是**打标那一刻的 HEAD** ——
    差一点造出一张「说这个提交七道全绿」而它从没被验过的 `gates-V40`。
    赶在打标前按显式 PID 杀掉了，损害为零；但那是靠我恰好去查，不是靠工具挡住。
    """
    import re
    loose = [l.strip() for l in BV.split("\n")
             if re.search(r'git tag -a "[^"]+" -m', l)]
    assert not loose, (
        "这些 git tag 没有显式钉提交，会钉到打标那一刻的 HEAD 上：\n  "
        + "\n  ".join(loose))
    assert BV.count('"$_HEAD0"') >= 3, "三处打标没有都钉 $_HEAD0"


def test_it_refuses_to_certify_a_commit_it_did_not_verify():
    """闸门跑完之后 HEAD 若动过，必须拒发凭据，而不是照打。"""
    assert "_HEAD0=$(git rev-parse HEAD)" in BV, "没有在开跑前记下被验的提交"
    i0 = BV.index("_HEAD0=$(git rev-parse HEAD)")
    i_gates = BV.index('say "闸门 7/7')
    assert i0 < i_gates, "_HEAD0 记在跑闸门之后了 —— 那就不是「被验的那个提交」"
    seg = BV[BV.index('say "七道全绿"'):]
    assert '[ "$(git rev-parse HEAD)" = "$_HEAD0" ]' in seg, \
        "七道之后没有核对 HEAD 没动过 —— 会给没验过的提交发凭据"
    assert "不给没验过的提交发凭据" in seg, "核对失败时的说明不见了"
