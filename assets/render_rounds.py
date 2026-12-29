#!/usr/bin/env python3
"""Draw the LOOM review path. Run from anywhere with Python 3.11+.

    python3 assets/render_rounds.py
    python3 assets/render_rounds.py --check

The two layouts share the same evidence and labels. No external fonts or
libraries are fetched. Keep the committed SVGs usable as static documents.
"""
import argparse
import hashlib
from html import escape
from pathlib import Path

MEDIA = Path(__file__).resolve().parents[1] / "docs" / "media"
PALETTE = {
    # paper, ink, muted, line, fill, accent, stamp, reversed text, shadow
    "light": ("#FFFFFF", "#191F3B", "#485673", "#BEC7DA", "#F0F3FA",
              "#37458E", "#1B2344", "#FFFFFF", "#191F3B"),
    "dark": ("#141A30", "#F2F4FC", "#C0CBE7", "#435177", "#232D50",
             "#B8C7FF", "#D8E1FF", "#161F3D", "#080D20"),
}

# Each symbol uses a 56 × 56 drawing grid. Repeat an emblem when a role recurs.
PICTURES = {
    "repo": """
    <path d="M6 15v30l20 8 24-10V13L30 6z" fill="PAPER"/>
    <path d="M6 15l20 8 24-10M26 23v30M6 36l20 8 24-10" />
    <path d="M26 44l24-10v9L26 53z" fill="WASH"/>
    <path d="M34 23v14m0-6 9-5v-6"/>
    <g fill="PAPER"><circle cx="34" cy="23" r="2.5"/><circle cx="34" cy="37" r="2.5"/><circle cx="43" cy="20" r="2.5"/></g>
    <path d="M17 11l20 8" stroke="ACCENT"/>""",
    "author": """
    <path d="M8 7h26l9 9v33H8z" fill="PAPER"/>
    <path d="M34 7v10h9M15 18h10M15 25h15M15 32h8M15 40h7"/>
    <path d="M28 36l18-18 7 7-18 18-10 3z" fill="WASH"/>
    <path d="M28 36l7 7M43 21l7 7M26 42l3 3" stroke="ACCENT"/>""",
    "review": """
    <path d="M5 9h35v36H5z" fill="PAPER"/>
    <path d="M5 17h35M10 13h1m4 0h1M11 25h8m-8 7h5"/>
    <circle cx="34" cy="31" r="12" fill="WASH"/>
    <path d="M43 40l9 10" stroke-width="5"/>
    <path d="M29 31l3.5 3.5 6.5-7" stroke="ACCENT" stroke-width="2.8"/>""",
    "solver": """
    <rect x="5" y="9" width="46" height="37" rx="4" fill="PAPER"/>
    <path d="M5 19h46M11 14h1m4 0h1m4 0h1M14 26l7 6-7 6m13 0h11" />
    <path d="M34 46v-6a5 5 0 0 1 10 0v6"/>
    <rect x="31" y="43" width="16" height="11" rx="2" fill="WASH"/>
    <path d="M39 47v3" stroke="ACCENT"/>""",
    "replay": """
    <path d="M10 19a20 20 0 1 1 2 23M10 9v11h11"/>
    <rect x="19" y="19" width="19" height="21" rx="2" fill="WASH"/>
    <path d="M24 25h9M24 30h6M24 35h8" stroke="ACCENT"/>""",
    "seal": """
    <path d="M10 6h30v40H10z" fill="WASH"/>
    <path d="M16 12h30v39H16z" fill="PAPER"/>
    <path d="M22 20h18M22 25h12M21 34l4 4 6-7M33 34l4 4 6-7M22 44h18"/>
    """,
    "compare": """
    <path d="M4 16h18l4 5h25v25H4z" fill="WASH"/>
    <path d="M11 9h32v28H11z" fill="PAPER"/>
    <path d="M17 16h20M17 22h14M17 28h11"/>
    <path d="M4 46l5-15h43l-5 15z" fill="PAPER"/>
    <circle cx="36" cy="35" r="9" fill="WASH"/><path d="M43 42l8 8" stroke-width="4"/>""",
    "image": """
    <path d="M6 32l22-9 22 9v9l-22 9-22-9z" fill="WASH"/>
    <path d="M6 32l22 9 22-9M28 41v9"/>
    <path d="M6 15l22-9 22 9v9l-22 9-22-9z" fill="PAPER"/>
    <path d="M6 15l22 9 22-9M28 24v9M17 11l22 9v6" />""",
    "proof": """
    <rect x="10" y="8" width="36" height="43" rx="3" fill="PAPER"/>
    <path d="M21 6h14v8H21z" fill="WASH"/>
    <path d="M18 21l2 2 4-5M18 31l2 2 4-5M18 41l2 2 4-5" stroke="ACCENT"/>
    <path d="M29 21h10M29 31h10M29 41h10"/>""",
    "package": """
    <path d="M5 17l23-10 23 10v24L28 51 5 41z" fill="PAPER"/>
    <path d="M5 17l23 10 23-10M28 27v24M16 12l23 10v10M12 35l9 4"/>""",
    "runs": """
    <path d="M4 13h19l5 5h22v26H4z" fill="WASH"/>
    <path d="M4 44l4-19h45l-4 19z" fill="PAPER"/>
    <path d="M15 31h19M14 37h13" stroke="ACCENT"/>""",
}


class Drawing:
    def __init__(self, lang, theme, narrow):
        self.zh, self.narrow = lang == "zh", narrow
        (self.bg, self.ink, self.grey, self.line, self.wash,
         self.blue, self.stamp, self.reverse, self.shadow) = PALETTE[theme]
        self.w, self.h = (400, 1180) if narrow else (1120, 834)
        self.items = []
        title = self.tr("From repository to task", "从仓库到题目")
        description = self.tr(
            "A reviewer challenges the author's proposal. CONVERGED starts implementation. "
            "TRIAL authorizes one frozen package. The reference must score one and the starter zero. "
            "Regrade the isolated solver's submission, even when wrong. Both roles sign the evidence "
            "before READY. A changed task needs a new version and trial. The receiver rechecks the "
            "image, controls and submission before export.",
            "评审验证作者的方案。设计收敛后，作者封包，评审授权本版实测。参考解得一分，空提交得零分。"
            "求解器独立作答，同卷复判。答错可保留，改包要升版重测。作者和评审双签后，接收方复验再交付。")
        self.put(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                 f'xml:lang="{lang}" id="still" role="img" aria-labelledby="title description" '
                 f'width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" '
                 'stroke-linecap="round" stroke-linejoin="round">')
        self.put(f'  <title id="title">{escape(title)}</title>\n  <desc id="description">{escape(description)}</desc>')
        self.put("""  <style>
    text { font-family: Lato, -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Noto Sans CJK SC", "Microsoft YaHei", Arial, sans-serif }
    .mono { font-family: "SFMono-Regular", Consolas, "Liberation Mono", monospace }
    @media (prefers-reduced-motion:no-preference) {
      #still:not(:target) .packet { animation: send 1.25s ease-in-out var(--at) 1 both }
      @keyframes send { 0% {stroke-dashoffset:1.07;opacity:0} 18%,78% {opacity:1} 100% {stroke-dashoffset:0;opacity:0} }
    }
  </style>""")
        self.put("  <defs>")
        for name, color in (("forward", self.ink), ("revise", self.blue)):
            self.put(f'    <marker id="{name}" viewBox="0 0 10 10" refX="9" refY="5" '
                     f'markerWidth="5.2" markerHeight="5.2" orient="auto">'
                     f'<path d="M0 0 10 5 0 10z" fill="{color}"/></marker>')
        for name, art in PICTURES.items():
            content = art.rstrip().replace("PAPER", self.bg).replace("WASH", self.wash).replace("ACCENT", self.blue)
            self.put(f'    <g id="icon-{name}" stroke="{self.ink}" stroke-width="2.2" fill="none">{content}\n    </g>')
        self.put('  </defs>')
        self.rect(0, 0, self.w, self.h, self.bg)

    def put(self, markup):
        self.items.append(markup)

    def tr(self, en, zh):
        return zh if self.zh else en

    def rect(self, x, y, w, h, fill, stroke="none", radius=0, sw=2):
        self.put(f'  <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" '
                 f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

    def path(self, d, color=None, sw=2, extra=""):
        self.put(f'  <path d="{d}" stroke="{color or self.ink}" stroke-width="{sw}" fill="none"{extra}/>')

    def icon(self, name, x, y, size=50):
        self.put(f'  <use xlink:href="#icon-{name}" transform="translate({x-size/2:g} {y-size/2:g}) '
                 f'scale({size/56:.4f})"/>')

    def label(self, x, y, text, size=20, weight=400, color=None, anchor="middle", mono=False):
        kind = ' class="mono"' if mono else ""
        self.put(f'  <text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
                 f'font-weight="{weight}" fill="{color or self.ink}"{kind}>{escape(text)}</text>')

    def arrow(self, d, *, revise=False, at=None):
        color = self.blue if revise else self.ink
        tip = "revise" if revise else "forward"
        style = ' stroke-dasharray="6 6"' if revise else ""
        self.path(d, color, 1.8 if self.narrow else 2.2, style + f' marker-end="url(#{tip})"')
        if at is not None:
            self.path(d, "#D69C30", 4, ' class="packet" pathLength="1" opacity="0" '
                      f'stroke-dasharray=".105 1" style="--at:{at}s"')

    def section(self, y, num, en, zh):
        small = self.narrow
        self.put(f"\n  <!-- {num:02d} · {en} -->")
        self.rect(14 if small else 20, y-(21 if small else 27), 33 if small else 45,
                  26 if small else 34, self.stamp, radius=5)
        self.label(30.5 if small else 42.5, y-2, f"{num:02d}", 16 if small else 21, 700, self.reverse, mono=True)
        self.label(56 if small else 78, y, self.tr(en, zh), 20 if small else 27, 700, anchor="start")

    def badge(self, x, y, w, h, word, size=22):
        self.rect(x, y, w, h, self.stamp, radius=7)
        mid = y+h/2
        self.path(f"M{x+16} {mid}l5 5 10-12", self.reverse, 2.6)
        self.label(x+w/2+12, mid+size*.34, word, size, 700, self.reverse, mono=True)

    def shadow_panel(self, x, y, w, h, fill):
        self.rect(x+4, y+5, w, h, self.shadow, radius=11)
        self.rect(x, y, w, h, fill, self.ink, 11, 2.3)

    def handoff(self, y, sx, end, en, zh, width, at):
        self.arrow(f'M{sx} {y-(64 if y < 400 else 126)}V{y-10}Q{sx} {y} {sx-10} {y}H{end}', at=at)
        center = round((sx+end)/2)
        w = width[1] if self.zh else width[0]
        self.rect(center-w/2, y-14, w, 28, self.bg)
        self.label(center, y+6, self.tr(en, zh), 19, 700, self.grey)

    def as_svg(self):
        if self.narrow:
            self.mobile()
        else:
            self.desktop()
        return "\n".join(self.items) + "\n</svg>\n"

    def desktop(self):
        t, label = self.tr, self.label

        # The proposal and the archive have different revision targets.
        self.section(45, 1, "Task design", "任务设计")
        self.arrow("M739 36h40")
        label(791, 42, t("Handoff", "交接"), 19, 400, self.grey, "start")
        self.arrow("M917 36h40", revise=True)
        label(969, 42, t("REVISE", "修订"), 19, 400, self.blue, "start")
        for x, art, heading, detail in (
                (119, "repo", t("Repository", "仓库环境"), t("Environment + type", "核对来源，选择题型")),
                (371, "author", t("Author", "作者"), t("Propose task & checks", "实测行为，提出任务和判据")),
                (651, "review", t("Reviewer", "评审"), t("Test key assumptions", "独立验证，寻找反例"))):
            self.icon(art, x, 91, 58)
            label(x, 148, heading, 23, 700)
            label(x, 176, detail, 19, 400, self.grey)
        self.arrow("M185 102H307", at=.2)
        self.arrow("M436 102H585", at=1)
        self.arrow("M718 102H850", at=1.8)
        self.badge(868, 78, 212, 52, "CONVERGED", 23)
        label(974, 164, t("Design agreed", "方案达成一致"), 21, 700)
        self.arrow("M651 189v13q0 9-9 9H380q-9 0-9-9v-13", revise=True)
        w = 212 if self.zh else 186
        self.rect(511-w/2, 194, w, 32, self.bg)
        label(511, 217, t("Missing evidence", "证据不足，补充方案"), 19, 700, self.blue)
        self.handoff(247, 974, 323 if not self.zh else 243, "Approved design", "评审通过的方案", (184, 166), 2.7)

        self.section(256, 2, "Build & evaluate", "构建与评估")
        self.icon("author", 71, 315, 48)
        label(108, 312, t("Author", "作者"), 22, 700, anchor="start")
        label(108, 340, t("Freeze & rebuild", "封包并重建"), 19, 400, self.grey, "start")
        self.arrow("M71 352v32", at=3.5)
        label(107, 374, "task.tar", 19, 700, self.blue, "start", mono=True)
        self.icon("review", 71, 417, 48)
        label(108, 409, t("Reviewer", "评审"), 22, 700, anchor="start")
        label(108, 435, t("Review & permit", "核验后授权本版"), 19, 400, self.grey, "start")
        self.path("M71 451v19q0 8 8 8h33")
        self.rect(112, 457, 99, 40, self.wash, self.ink, 5)
        label(161, 484, "TRIAL", 21, 700, self.ink, mono=True)
        self.arrow("M211 478H253q9 0 9-9V370q0-10 10-10h9", at=4.15)

        # The controls use the same frozen archive as the blind attempt.
        self.shadow_panel(285, 285, 510, 271, self.bg)
        label(303, 319, "Harbor", 25, 700, anchor="start")
        label(776, 318, t("One frozen archive", "全程使用同一份题包"), 19, 400, self.grey, "end")
        self.rect(303, 335, 474, 49, self.wash, radius=6)
        label(319, 366, t("Reference", "参考解"), 20, 700, anchor="start")
        self.rect(467, 343, 34, 33, self.stamp, radius=5)
        label(484, 367, "1", 22, 700, self.reverse, mono=True)
        self.path("M537 345v29", self.line, 1.6)
        label(567, 366, t("Starter", "空提交"), 20, 700, anchor="start")
        self.rect(726, 343, 34, 33, self.stamp, radius=5)
        label(743, 367, "0", 22, 700, self.reverse, mono=True)
        self.icon("solver", 412, 419, 50)
        self.icon("replay", 664, 419, 50)
        self.arrow("M459 421H615", at=5.2)
        label(412, 471, t("Isolated solver", "独立求解器"), 21, 700)
        label(412, 498, t("Submit once offline", "断网独立作答一次"), 19, 400, self.grey)
        label(664, 471, t("Fresh verifier", "独立复判"), 21, 700)
        label(664, 498, t("Regrade the same files", "新环境复判同一答卷"), 19, 400, self.grey)
        self.path("M305 512H775", self.line, 1.3)
        label(540, 540, t("A wrong answer can still be graded correctly.", "求解器答错也可保留有效评分"), 19, 700, self.blue)
        self.arrow("M804 399h27q10 0 10-10v-71q0-10 10-10h73", at=6.1)
        self.icon("seal", 974, 308, 54)
        label(974, 361, t("Author + reviewer", "作者与评审"), 22, 700)
        label(974, 390, t("Check each result", "逐项核对实测依据"), 19, 400, self.grey)
        label(974, 415, t("Both sign", "双方签字"), 19, 700)
        self.arrow("M974 425v25", at=7.1)
        self.badge(888, 461, 172, 50, "READY", 24)

        # A fault in the assignment returns to the author. Solver mistakes can stand.
        self.path("M47 416H18", self.blue, 2.2, ' stroke-dasharray="6 6"')
        self.arrow("M886 414H870q-12 0-12 12v157q0 10-10 10H28q-10 0-10-10V325q0-10 10-10h12", revise=True)
        w = 466 if self.zh else 656
        self.rect(455-w/2, 574, w, 35, self.bg)
        label(455, 599, t("Task changed? Freeze a new version, review it and rerun the trial.",
                          "题面、判据或环境有改动，升版后重新初审和实测"), 19, 700, self.blue)
        self.handoff(641, 974, 318 if not self.zh else 243, "Signed task + run evidence",
                     "签字题包与实测证据", (263, 200), 8)
        self.section(650, 3, "Verify & deliver", "验证与交付")
        for x, art, head, detail in (
                (119, "compare", t("Check origin", "核对来源"), t("Check for overlap", "比对同仓题目")),
                (355, "image", t("Verify image", "验证镜像"), t("Rebuild & load", "重建并加载")),
                (600, "proof", t("Recheck scores", "接收方复验"), t("Answer + controls", "原答卷与两项对照"))):
            self.icon(art, x, 710, 57)
            label(x, 766, head, 22, 700)
            label(x, 794, detail, 19, 400, self.grey)
        self.arrow("M177 713H297", at=8.8)
        self.arrow("M415 713H538", at=9.6)
        self.arrow("M662 713H771", at=10.4)
        self.shadow_panel(780, 672, 311, 137, self.wash)
        for i, (art, file) in enumerate((("package", "task.tar"), ("image", "image.tar.gz"), ("runs", "rollout/"))):
            y = 700 + i*40
            self.icon(art, 813, y, 32)
            label(844, y+7, file, 21, 700, anchor="start", mono=True)

    def mobile(self):
        t, label = self.tr, self.label

        def step(y, art, heading, note):
            self.icon(art, 55, y, 40)
            label(94, y-3, heading, 18, 700, anchor="start")
            label(94, y+19, note, 16, 400, self.grey, "start")

        self.section(35, 1, "Task design", "任务设计")
        step(83, "repo", t("Repository + task type", "仓库环境与题型"), t("Verify the source and image", "核对来源和镜像"))
        self.arrow("M55 106v17", at=.4)
        step(151, "author", t("Author", "作者"), t("Propose a task and checks", "实测行为，提出任务和判据"))
        self.arrow("M55 174v17", at=1.2)
        step(219, "review", t("Reviewer", "评审"), t("Challenge the assumptions", "独立验证关键假设"))
        self.arrow("M30 218H18q-7 0-7-7v-54q0-7 7-7h12", revise=True)
        label(94, 262, t("Missing evidence? Revise.", "证据不足，退回补充方案"), 16, 700, self.blue, "start")
        self.arrow("M55 244v21", at=2.1)
        self.badge(23, 273, 165, 38, "CONVERGED", 18)
        label(201, 298, t("Approved design", "方案通过，进入实现"), 16, 700, self.grey, "start")
        self.arrow("M55 312v19", at=2.9)

        self.section(365, 2, "Build & evaluate", "构建与评估")
        step(414, "author", t("Author", "作者"), t("Freeze and rebuild task.tar", "封存题包，从包内重建"))
        self.arrow("M55 437v15", at=3.7)
        step(478, "review", t("Reviewer", "评审"), t("Check verifier and grant TRIAL", "核对判分器，仅批准本版 TRIAL"))
        self.arrow("M55 501v19", at=4.6)
        self.shadow_panel(30, 526, 350, 188, self.bg)
        label(46, 552, "Harbor", 19, 700, anchor="start")
        label(364, 552, t("One frozen archive", "同一份冻结题包"), 16, 400, self.grey, "end")
        self.rect(43, 564, 324, 34, self.wash, radius=4)
        label(205, 587, t("Reference  1     /     Starter  0", "参考解  1    /    空提交  0"), 16, 700)
        self.icon("solver", 67, 626, 34)
        label(94, 631, t("Solver submits once offline", "独立求解器断网作答一次"), 16, 700, anchor="start")
        self.icon("replay", 67, 661, 34)
        label(94, 666, t("Regrade the same submission", "新环境复判同一份答卷"), 16, 700, anchor="start")
        label(205, 696, t("A wrong answer can still be scored.", "求解器答错，仍可保留有效评分"), 16, 700, self.blue)
        self.put('  <g transform="translate(0 28)">')
        self.arrow("M55 692v10", at=5.6)
        step(729, "seal", t("Author + reviewer", "作者与评审"), t("Check each result and sign", "逐项对账，两方签字"))
        self.arrow("M30 729H18q-7 0-7-7V393q0-7 7-7h12", revise=True)
        self.path("M12 450H30", self.blue, 1.8, ' stroke-dasharray="6 6"')
        label(94, 774, t("Task changed? Repeat review", "题包有改动，升版后重新初审"), 16, 700, self.blue, "start")
        label(94, 794, t("and rerun the trial.", "并对新题包重新实测"), 16, 700, self.blue, "start")
        self.arrow("M55 754v45", at=6.7)
        self.badge(23, 805, 125, 38, "READY", 18)
        label(161, 829, t("Signed task + evidence", "签字题包和实测证据"), 16, 700, self.grey, "start")
        self.arrow("M55 844v17", at=7.4)

        self.section(895, 3, "Verify & deliver", "验证与交付")
        step(939, "compare", t("Provenance and overlap", "核对来源与重复情况"), t("Compare related tasks", "检查同仓题目的差异"))
        self.arrow("M55 963v11", at=8.2)
        step(1000, "proof", t("Receiver", "接收方"), t("Rebuild, load and recheck", "重建并加载，复验原答卷与对照"))
        if not self.zh:
            label(94, 1039, "the answer and both controls", 16, 400, self.grey, "start")
        self.arrow("M55 1024v29", at=9)
        self.shadow_panel(14, 1060, 369, 74, self.wash)
        for x, art, file in ((69, "package", "task.tar"), (199, "image", "image.tar.gz"), (331, "runs", "rollout/")):
            self.icon(art, x, 1084, 32)
            label(x, 1120, file, 15, 700, mono=True)

        self.put("  </g>")


def render():
    for language in ("en", "zh"):
        for theme in PALETTE:
            for narrow in (False, True):
                stem = f"rounds-{language}" + ("-mobile" if narrow else "")
                path = MEDIA / (stem + ("-dark" if theme == "dark" else "") + ".svg")
                yield path, Drawing(language, theme, narrow).as_svg().encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="report outdated files without writing")
    options = parser.parse_args()
    manifest = MEDIA / "SHA256SUMS"
    hashes = {name: digest for digest, name in
              (line.split("  ", 1) for line in manifest.read_text().splitlines())}
    output = dict(render())
    for path, data in output.items():
        hashes[path.name] = hashlib.sha256(data).hexdigest()
    output[manifest] = "".join(f"{hashes[key]}  {key}\n" for key in sorted(hashes)).encode()
    for path, data in output.items():
        if options.check:
            if not path.exists() or data != path.read_bytes():
                raise SystemExit(f"Regenerate {path.name} using assets/render_rounds.py")
        else:
            path.write_bytes(data)


if __name__ == "__main__":
    main()
