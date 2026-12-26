# -*- coding: utf-8 -*-
"""逐条回应探测器要找得到作者实际写的形状（issue #159）。

实测 **0/21 命中**（10 条线 31 份 `in/review-dN.txt` 里有 21 份含「没找到逐条回应」）。
而回应**是存在的**，只是形状不同 —— 四种，每种都有坐标：

* `04`：`work/out/pkg/README.md:527-528` 的**表格行**（`| **MF-i1-1** … | **RESOLVED** | …`），
  状态词在第二列；该线 `work/out/` 下没有任何 `*REPORT*.md`
* `04-4`：`work/out/IMPLEMENT-REPORT.md` 的 7 条全是 `### MF-1 · RESOLVED（…）`，
  旧前缀字符类 `[-*0-9.]*` 不含 `#` ⇒ 命中 0/7
* `04-5`：合规，但 `ls -t … | head -4` 同时命中 `IMPLEMENT-REPORT.md` 和
  `IMPLEMENT-REPORT-i1.md` ⇒ 同样三行被贴两遍
* `10-4`：`work/out/CANDIDATE.md:399` 用中文「已修」（这一种**本补丁没覆盖** ——
  见 `test_chinese_status_words_are_still_not_covered`，记为已知缺口）

这一组把 `audit_round.sh` 里**真正那段**探测器切出来跑，不复述它的正则。
"""

import os
import re
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
AUDIT = os.path.join(REPO, "core", "tools", "audit_round.sh")


def _detect(files, tmp_path):
    """用 audit_round.sh 里真正那段 `_st` + `_ans` 跑一遍，返回命中的行。

    `files` 是 {相对路径: 内容}，都放在 `$L/work/out/` 下。
    """
    src = open(AUDIT, encoding="utf-8").read()
    m = re.search(r"(    _st='\(RESOLVED.*?\n    _ans=\$\(\[ -n \"\$_rep\" \].*?\n)", src, re.S)
    assert m, "audit_round.sh 里找不到那段探测器 —— 形状变了"
    seg = m.group(1)

    L = tmp_path / "line"
    for rel, body in files.items():
        f = L / "work" / "out" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body, encoding="utf-8")

    script = tmp_path / "probe.sh"
    # `_rep` 用和脚本同样的 glob 形状列出来（这里直接给全部候选文件，
    # 因为这一组测的是**探测器**，不是 glob 的覆盖面）
    script.write_text(
        'L="%s"\nN=2\n' % str(L)
        + '_rep=$(ls -t "$L"/work/out/*REPORT*.md "$L"/work/out/CANDIDATE.md '
          '"$L"/work/out/pkg/README.md 2>/dev/null | head -6)\n'
        + seg
        + 'printf "%s\\n" "$_ans"\n', encoding="utf-8")
    out = subprocess.run(["bash", str(script)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return [x for x in out.stdout.split("\n") if x.strip()]


def test_the_subheading_shape_is_found(tmp_path):
    """04-4 的形状：`### MF-1 · RESOLVED（…）`，旧字符类命中 0/7。"""
    hits = _detect({"IMPLEMENT-REPORT.md":
                    "### MF-1 · RESOLVED（改了 arms.sh）\n正文\n"
                    "### MF-2 · DISPUTED（判据没问题）\n正文\n"
                    "### MF-3 · PARTIAL（只改了一半）\n"}, tmp_path)
    assert len(hits) == 3, hits
    assert any("MF-1" in h for h in hits)


def test_the_table_row_shape_is_found(tmp_path):
    """04 的形状：回应表在 pkg/README.md，状态词在**第二列**。"""
    hits = _detect({"pkg/README.md":
                    "# 包说明\n\n| 编号 | 处置 | 说明 |\n|---|---|---|\n"
                    "| **MF-i1-1** | **RESOLVED** | 掩码豁免集与形状分类同源 |\n"
                    "| **MF-i1-2** | **DISPUTED** | 静态审查路径字面量 |\n"}, tmp_path)
    assert len(hits) == 2, hits
    assert any("MF-i1-1" in h for h in hits)


def test_the_plain_line_start_shape_still_works(tmp_path):
    """原本就认的形状不许被改坏。"""
    hits = _detect({"IMPLEMENT-REPORT.md":
                    "RESOLVED MF-1 已修\n- DISPUTED MF-2\n1. PARTIAL MF-3\n"}, tmp_path)
    assert len(hits) == 3, hits


def test_duplicate_lines_from_sibling_reports_are_deduped(tmp_path):
    """04-5 的形状：同名不同轮的报告被贴两遍。"""
    body = "### MF-1 · RESOLVED（同一句话）\n### MF-2 · RESOLVED（同一句话二）\n"
    hits = _detect({"IMPLEMENT-REPORT.md": body,
                    "IMPLEMENT-REPORT-i1.md": body}, tmp_path)
    assert len(hits) == 2, "同样的行被贴了多遍：%r" % (hits,)


def test_prose_mentioning_the_word_is_not_a_hit(tmp_path):
    """行中间提到这个词不算回应 —— 否则探测器会把散文当成交接契约。"""
    hits = _detect({"IMPLEMENT-REPORT.md":
                    "我认为上一轮那条应当记成 RESOLVED，但还没动手。\n"
                    "The auditor marked it UNRESOLVED in passing.\n"}, tmp_path)
    assert hits == [], hits


def test_chinese_status_words_are_still_not_covered(tmp_path):
    """**已知缺口**：10-4 用的是表格单元里的中文「已修」，这个补丁没覆盖。

    不假装覆盖了 —— `10-4/work/out/CANDIDATE.md` 里 `已修|已关闭|FIXED` 命中 29 处，
    而探测器只认那五个英文状态词。要覆盖它得先定一张中英对照表，那是另一件事
    （而且得先问清楚「已修」和 `RESOLVED` 是不是同一个承诺）。
    """
    hits = _detect({"CANDIDATE.md":
                    "| 1 | 四处静默截断… | **已修**：fds[:512] 全部删除 |\n"}, tmp_path)
    assert hits == [], "如果这条绿了说明中文也覆盖了，把这条测试改掉"


def test_the_fallback_no_longer_excuses_old_lines():
    """fallback 不许再说「老线可能还没写到」，也不许明令「不要把它当必修」。

    `04/review/COORD-NEEDED.md:1479` 证明审计方**找到了**那张表，却因为这句话照办了
    不计 —— 于是「作者侧必修 0 条」对这一整类事情在口径上被排除在外。
    """
    src = open(AUDIT, encoding="utf-8").read()
    assert "老线可能还没写到" not in src, "还在为一个不存在的情形开脱"
    assert "**不要**把它当必修、更不要当必修第一条" not in src, "还在明令不计"
    assert "这不等于作者没写" in src, "没有说清「可能是探测器没找到」"
    assert "pkg/README.md" in src, "没告诉审计方该去哪儿翻"
