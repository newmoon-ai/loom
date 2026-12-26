"""救判决可以，猜判决不行。

背景：2026-11-28 16:01–17:14 端点中断 73 分钟，杀掉 239 个在飞的轮次。复核/审计轮的判决是
`touch review/<轮>-<判决>` 这一下落的，而它在报告写完**之后** —— 于是出现一批「33 KB 的 findings
已经写完、`## VERDICT` 段明明白白写着 REVISE，但标记文件没有」的轮次，引擎记成 NOVERDICT，
重试两次之后永久停摆（20+ 条线停了 13.5 小时）。

救它是对的，但救的边界必须硬：猜错一个 READY 就是**交付一个没验过的包**。
所以这个测试钉的是「什么时候不许救」，而且全部是真跑 salvage_verdict.py：
  * 没有 findings（轮次死在写报告之前）⇒ 拒；
  * findings 太小（半截报告）⇒ 拒；
  * 判决段里同时出现两个判决词 ⇒ 拒（不选一个）；
  * ABANDON（停线、不可逆）⇒ 拒，只能人来；
  * 判决词只在正文里被**提及**（「上一轮判了 REVISE」）而不在判决段里 ⇒ 拒；
  * 判决段写得明明白白、唯一 ⇒ 救，并留下 SALVAGED.md 写清依据。
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "core", "tools", "salvage_verdict.py")
BIG = "细节 " * 900          # >2000 字节的「真报告」填充


def run(root, stage="i", n=3):
    e = dict(os.environ, P=root, LOOM_ROOT=root, CODE=os.path.join(ROOT, "core"))
    r = subprocess.run([sys.executable, "-I", TOOL, "demo", stage, str(n), "--apply"],
                       capture_output=True, text=True, env=e, cwd=root)
    return (r.stdout + r.stderr).strip()


def mk(root, findings=None, state="IDONE i3 audited=NOVERDICT rc=1"):
    L = os.path.join(root, "lines", "demo")
    os.makedirs(os.path.join(L, "review"), exist_ok=True)
    os.makedirs(os.path.join(L, "in"), exist_ok=True)
    open(os.path.join(L, "STATE"), "w").write(state + "\n")
    if findings is not None:
        open(os.path.join(L, "review", "i3-findings.md"), "w").write(findings)
    return L


def _case(tmp_path, findings, want, state="IDONE i3 audited=NOVERDICT rc=1"):
    # 用 pytest 的 tmp_path，不要用 TemporaryDirectory 的 with ——
    # 第一版就踩了：with 一出作用域目录就被删，返回的 root 指向空气，断言「标记没落」是假阳性。
    root = str(tmp_path)
    mk(root, findings, state)
    out = run(root)
    assert out.startswith(want), "期望 %s，实际：%s" % (want, out[:160])
    return root, out


def test_no_findings_is_refused(tmp_path):
    _case(tmp_path, None, "REFUSE")


def test_a_stub_report_is_refused(tmp_path):
    _case(tmp_path, "## VERDICT\n\n**REVISE。**\n", "REFUSE")


def test_two_verdict_words_in_the_verdict_block_is_refused(tmp_path):
    _case(tmp_path, "# 审计\n" + BIG + "\n## VERDICT\n\n离 READY 还差两条，所以这一轮判 REVISE。\n", "REFUSE")


def test_abandon_is_never_salvaged(tmp_path):
    _case(tmp_path, "# 复核\n" + BIG + "\n## VERDICT\n\n**ABANDON。** 这个仓没有可用的判别面。\n", "REFUSE")


def test_a_verdict_only_mentioned_in_prose_is_refused(tmp_path):
    _case(tmp_path, "# 审计\n上一轮我判了 REVISE，这一轮作者改了三处。\n" + BIG + "\n## 结论\n还在看。\n", "REFUSE")


def test_a_clear_unique_verdict_is_salvaged_with_provenance(tmp_path):
    root, out = _case(tmp_path, "# 审计 i3\n" + BIG + "\n## VERDICT\n\n**REVISE。** 五个必须修的点，见下。\n", "SALVAGED")
    L = os.path.join(root, "lines", "demo")
    assert os.path.exists(os.path.join(L, "review", "i3-REVISE")), "判决标记没落"
    prov = open(os.path.join(L, "review", "i3-SALVAGED.md")).read()
    assert "REVISE" in prov and "救回来" in prov, prov[:200]
    assert "VERDICT" in prov, "留痕里必须有判决原文，否则事后分不清是谁判的"
    assert "rc=1" in open(os.path.join(L, "STATE")).read(), \
        "救回判决不该把 rc 洗成 0 —— 那一轮确实是死掉的，记录要留着"


def test_an_existing_marker_is_left_alone(tmp_path):
    if True:
        root = str(tmp_path)
        L = mk(root, "# 审计\n" + BIG + "\n## VERDICT\n\n**REVISE。**\n")
        open(os.path.join(L, "review", "i3-READY"), "w").close()
        out = run(root)
        assert out.startswith("NOTHING-TO-DO"), out
        assert os.path.exists(os.path.join(L, "review", "i3-READY")), "已有的判决不许被覆盖"
        assert not os.path.exists(os.path.join(L, "review", "i3-REVISE"))


def test_a_marker_name_mentioned_mid_sentence_is_not_a_verdict(tmp_path):
    """2026-11-29：这条是我那句「它不猜」被当面推翻的地方。

    原先判决上下文把整篇报告里 findall 出来的 `i3-READY` 形态也算进去，于是正文里一句
    「我已经把 review/i3-READY 这个标记挪开了」就被当成判决 ⇒ 救出一个 **READY**。
    猜错一个 READY 的代价是交付一个没判过的包（settle 的 READY 支只重 grep 已有的闸门文件，
    不重跑闸门）。一个文件名被顺口提到，不是一个判决。
    """
    _case(tmp_path,
          "# 审计\n我已经把 review/i3-READY 这个标记挪开了，请不要再 touch i3-READY。\n" + BIG
          + "\n## 结论\n还在看。\n", "REFUSE")


def test_a_marker_name_at_line_start_still_counts(tmp_path):
    """反面：标记名**行首**出现仍然算判决（这是它本来要支持的写法）。"""
    _case(tmp_path, "# 审计\n" + BIG + "\n\ni3-REVISE\n\n理由见上。\n", "SALVAGED")
