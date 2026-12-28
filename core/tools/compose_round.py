#!/usr/bin/env python3
"""compose_round.py <line_id> <d|i> <K>

d K  : next candidate round in/d(K+1).txt from the reviewer's dK request + findings + every gate report.
i 0  : first implement round in/i1.txt (the adapter's implement brief + the converged candidate + what the
       reviewer said to keep).
i N  : next implement round in/i(N+1).txt from the auditor's iN request + findings + gates.

Reviewer text is copied verbatim -- summarising it is how a line loses the one finding that mattered.

The standing rules are two files, in this order: the SHARED ones (prompts/base/STANDING.md, which every
category points `prompts.standing` at) and then this category's own appendix, if it has one
(`prompts.standing_extra`, default `prompts/STANDING-EXTRA.md`). The split matters: a category that keeps
its own copy of the shared rules drifts silently. 04 did exactly that -- its copy still named the native
gate paths and was missing three rules the other nine had (no network, a judging step whose failure raises
the score must be fatal, and what to do after a compaction). Only the appendix may differ.
"""
import glob
import hashlib
import os
import subprocess
import sys

P = os.environ["P"]
CODE = os.environ["CODE"]
A = os.environ["LOOM_ADAPTER"]
PY = os.environ.get("LOOM_PY", "python3")
lid, stage, k = sys.argv[1], sys.argv[2], int(sys.argv[3])
L = os.path.join(P, "lines", lid)
R = os.path.join(L, "review")


def read(path, limit=60000):
    try:
        s = open(path, errors="replace").read()
    except FileNotFoundError:
        return "(缺:%s)" % path
    return s if len(s) <= limit else s[:limit] + "\n…(截断,全文见 %s)" % path


def ad(key, default=None):
    """read one key out of the adapter manifest; no default means the engine refuses to guess"""
    out = subprocess.run([PY, os.path.join(CODE, "tools", "adapter.py"), "get", key],
                         capture_output=True, text=True).stdout.strip()
    if out:
        return out
    if default is None:
        sys.exit("ADAPTER.toml is missing %s" % key)
    return default


def doc_section(name, start=None, end=None, limit=20000):
    """把共用文档的一段原样嵌进轮次输入。

    实现阶段的产物就是最终交付物，所以**交付格式必须随输入一起到场**，不能只给一个路径:
    路径会错(我们按 $P/code/docs 写过一次,那个文件在 campaign 根下根本不存在),
    而且长期会话不会回头去读文件。
    """
    p = os.path.join(os.environ.get("DOCS", ""), name)
    s = read(p, 1 << 20)
    if start and start in s:
        s = s[s.index(start):]
        if end and end in s:
            s = s[:s.index(end)]
    return s[:limit]


def gate_sections(tag, limit=12000):
    """每道闸门这一轮的报告 —— 只摘**结论行和 FAIL/WARN 行**，不塞全文。

    2026-11-29 实测：`i9-pkg.txt` 全文 13.4 KB 进了每一轮的输入，而真正有用的是其中
    `OVERALL` 那一行加几条 FAIL。全文留在盘上，路径给出去，要看自己 cat ——
    每一步都把 13 KB 重读一遍换不来任何信息。
    """
    out = []
    gates = os.path.join(L, "gates")
    for name in sorted(glob.glob("%s-*.txt" % tag, root_dir=gates)):
        g = os.path.join(gates, name)
        t = read(g, 1 << 20)
        keep = [x for x in t.splitlines()
                if x.startswith(("FAIL", "WARN", "OVERALL", "LEAKSCAN", "== ", "verdict="))
                or "verdict=" in x[:40]]
        body = "\n".join(keep[:80]) if keep else t[:1500]
        out += ["## 闸门 %s（只摘结论与 FAIL/WARN；全文 `%s`）" % (name, g),
                "", body, ""]
    for name in sorted(glob.glob("%s-*.json" % tag, root_dir=gates)):
        out += ["## 协调方独立重跑 %s" % name, "", read(os.path.join(gates, name), 6000), ""]
    return out or ["## 闸门", "", "(本轮没有闸门产物)", ""]


# Both normal settlement and recovery of a missing input call this composer.
# Keep the reviewer's original decision. A real d1 revision already produces d2.
if (stage == "i" and k == 0 and os.environ.get("LOOM_BATCH") == "P19-checkpoint"
        and read(os.path.join(L, "in", "design-pass")).strip() in ("interaction-v1", "interaction-v2")
        and read(os.path.join(L, "ROUND")).strip() == "1"
        and read(os.path.join(L, "IROUND")).strip() == "0"
        and not os.path.lexists(os.path.join(L, "in", "i1.txt"))):
    stage, k = "d", 1

# 上限原先是 20000，而 STANDING 2026-11-28 已经 16882 字节 —— 再加两条规则就**静默截断**，
# 而截断掉的恰好是最新沉淀的那几条。提到 40000。
# 静态那一大块（常设规则 + 已修清单 + 判据契约 + 臂库）先拼好，最后按**哈希是否变过**决定
# 是整份重发还是只发一句指针。见本文件顶部的说明。
STANDING = read(os.path.join(A, ad("prompts.standing")), 40000)
# 已修清单也要发给**作者**。2026-11-29：它原先只经 review_round.sh / audit_round.sh 的
# prompt_delta 发给判决方，compose_round.py 零引用 —— 于是「逐条回应是硬要求」这条写在判决方手里，
# 而作者看不到，判决方据此指控作者违规、作者无从知道。
_fixed = read(os.path.join(os.environ.get("DOCS", ""), "FIXED.md"), 20000)
if _fixed.strip():
    STANDING = STANDING + "\n\n---\n\n## 已修的框架问题（$DOCS/FIXED.md，原样附上）\n\n" + _fixed.strip()
# 本类的判据契约（adapters/<类>/JUDGING.md）也要进每一轮的输入。
# 它原先只在「角色第一轮的提示词」里，而那份提示词只发一次 ⇒ 已存在的线永远读不到更新。
_judging = os.path.join(A, "JUDGING.md")
if os.path.exists(_judging):
    STANDING = ("## 这一类的判据契约（JUDGING.md，原样附上）\n\n"
                "> 每条「实测」都是对抗审计真量出来的。**写判据前先过一遍。**\n\n"
                + read(_judging, 40000).strip() + "\n\n---\n\n" + STANDING)
# 共用臂库（core/arms/CATALOG.md）也要进每一轮的输入。
#
# 2026-11-28：05/sparsemat__sprs 的作者报「协调方前后两轮对同一条臂给了矛盾口径」——
# 而那条矛盾**早就裁过并写进了 CATALOG.md**，那一节的「来处」写的就是这条线。
# 也就是说沉淀进了仓库，却从来没到达 agent：轮次输入里有 STANDING、JUDGING、规则卡、
# 闸门原文、BRIEF —— **没有臂库**。于是必挂臂的口径只能靠路径引用，而没人会去读。
# 「臂库前置」这件事此前只做了一半（骨架生成了，口径没送到）。
_catalog = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "arms", "CATALOG.md")
if os.path.exists(_catalog):
    STANDING = ("## 共用臂库（core/arms/CATALOG.md，原样附上）\n\n"
                "> 必挂臂的口径、每条臂要证明什么、怎么构造、期望值怎么写，**都在这里**。\n"
                "> 期望值和臂本身是两件事：同一条臂在「空解基座」和「必须跑起来的语言」下\n"
                "> 期望值不同（后者写相对断言 `<=<基座臂名>`）。**动手前先过一遍这一节。**\n\n"
                + read(_catalog, 20000).strip() + "\n\n---\n\n" + STANDING)
_extra_rel = ad("prompts.standing_extra", "prompts/STANDING-EXTRA.md")
_extra = os.path.join(A, _extra_rel)
if os.path.exists(_extra):
    STANDING = STANDING.rstrip() + "\n\n" + read(_extra, 8000).strip() + "\n"

# ── 作者的**角色提示词**也进这个哈希包 ──
#
# 2026-11-30：作者那一侧的角色提示词原先**每个会话只发一次** ——
# 候选作者在开线的 `d1.txt`（new_line.sh 写的），实现作者在 `i1.txt`
# （下面那个 `stage == "i" and k == 0` 分支）。于是改了 `prompts/base/implement-author.md`
# 之后，**已经过了 i1 的线一条都读不到**。复核方和审计方早就有 prompt_delta.sh 解决这件事，
# 作者侧当初只补了半截（prompt_delta.sh 的文件头里就写着「实现作者：每轮拿 STANDING，
# 但从不拿本类的 JUDGING」）。
#
# 实测后果：`-13` 把「全量臂你一次都不用跑」写进了 implement-author.md，而 16 条在飞的线
# （多在 i4–i12）的角色提示词还是旧的，收到的是**矛盾的两份** ——
# 角色提示词说「收尾跑一次全量臂」，FIXED.md 说「别跑，引擎跑」。
#
# 放进同一个哈希包，而不是再加第四套机制：变了就整份重发并带「规则有更新」，没变只发指针。
_role_rel = ad("prompts.implement_author") if stage == "i" else ad("prompts.candidate_author")
if _role_rel:
    _role = os.path.join(A, _role_rel)
    if os.path.exists(_role):
        STANDING = ("## 你这个角色的提示词（%s，原样附上）\n\n" % os.path.basename(_role_rel)
                    + read(_role, 40000).strip() + "\n\n---\n\n" + STANDING)

# ── 静态规则：哈希变了才重发（和复核方那一侧的 prompt_delta.sh 同一个机制）──
#
# 实测（01/jinzhu__copier 的 in/i10.txt，132 KB；整份喂给 CLI 的 175 KB）：常设规则 27.5 KB
# + 累加 STANDING RULES 18.1 KB + JUDGING 14.8 KB + 规则卡 17.4 KB + 臂库 8.7 KB
# = **86.5 KB 是静态的，每轮重发一遍**。而 run_agent.sh 对每个角色是 --resume 同一个会话，
# 所以第 10 轮时这 86.5 KB 在会话里躺着 10 份；观测到的上下文 181k token、每步 25–60 秒。
#
# 为什么不是改回「只发一次」：上面每一条内联都有注释记着它为什么必须到达 agent
# （「沉淀进了仓库，却从来没到达 agent」「那份提示词只发一次 ⇒ 已存在的线永远读不到更新」）。
# 哈希机制两头都保住：第一轮发、规则更新了也发、没变就只发一句指针。
_SHAF = os.path.join(L, ".prompt-author.sha")
_sha = hashlib.sha256(STANDING.encode("utf-8")).hexdigest()
_same = os.path.exists(_SHAF) and open(_SHAF).read().strip() == _sha
if _same:
    STANDING = ("## 常设规则 / 判据契约 / 臂库 / 已修清单：**和上一轮一字未变**\n\n"
                "整份就在这个会话里（这条线的第一轮发过），不再重复贴。要逐字查就读这几个文件：\n"
                "- `$DOCS/STANDING.md`（十类共用的常设规则）\n"
                "- `$ADAPTER/JUDGING.md`（这一类的判据契约）\n"
                "- `$CODE/arms/CATALOG.md`（共用臂库：必挂臂口径、期望值怎么写）\n"
                "- `$DOCS/FIXED.md`（已修的框架问题，看见复发带版本号报一次就够，别连轮重报）\n")
else:
    try:
        open(_SHAF, "w").write(_sha)
    except OSError:
        pass
    STANDING = "> ⚠ 规则有更新，下面是整份最新的（没变的轮次只会看到一句指针）。\n\n" + STANDING


if stage == "d":
    out = os.path.join(L, "in", "d%d.txt" % (k + 1))
    body = ["# 出候选第 %d 轮 · %s" % (k + 1, lid), "",
            "复核方看了你第 %d 轮的候选,下面是它的修改指令(原文)和完整意见(原文)。逐条处理,结尾照旧写 `%s`,"
            "并逐条说明每个编号怎么处理的。" % (k, ad("report.candidate")), "",
            "## 修改指令(review/d%d-request.md)" % k, "", read(os.path.join(R, "d%d-request.md" % k)), "",
            "## 完整意见(review/d%d-findings.md)" % k, "", read(os.path.join(R, "d%d-findings.md" % k)), ""]
    body += gate_sections("d%d" % k, 8000) + [STANDING]
elif stage == "i" and k == 0:
    out = os.path.join(L, "in", "i1.txt")
    kc = int(open(os.path.join(L, "ROUND")).read().strip() or 0)
    snapshot = os.path.join(L, "snap", "d%d" % kc)
    body = ["# 实现第 1 轮 · %s" % lid, "",
            "候选第 %d 轮已被复核收敛(`review/d%d-CONVERGED`)。现在进入实现阶段,还是你、还是这个会话。" % (kc, kc), "",
            "你这个角色的提示词在本轮输入的**规则那一块**里原样附着（见下方「你这个角色的提示词」一节）；"
            "它和常设规则走同一个哈希，改了会整份重发、没改只给一句指针。", "",
            "## 统一交付格式(原文,来自 $DOCS/FORMAT.md —— 这一阶段的产物就是最终交付物)", "",
            doc_section("FORMAT.md", start="## 目录", end="# verifier 契约"), "",
            "## verifier 契约(原文,判据怎么被调用、输出什么)", "",
            doc_section("FORMAT.md", start="# verifier 契约", end="# rollout 契约", limit=14000), "",
            "## 收敛时复核方的意见(review/d%d-findings.md,原文)" % kc, "", read(os.path.join(R, "d%d-findings.md" % kc)), "",
            "## 本线原料(统一输入)", "",
            ("超级 Docker 用于选材。按当前工作区规则生成最终包，environment/ 仅含 Dockerfile 和 workspace/。"
             if os.environ.get("LOOM_BATCH") == "P19-checkpoint" else
             "**唯一的输入是一个超集 docker 镜像**。任务镜像由你在这一阶段从它派生出来;交付包的 "
             "`environment/IMAGE.json` 要记下成品镜像的 id 和 `derived_from`(这个超集的 id)。"
             "不许引入别的基底镜像,不许在镜像里联网安装。细节见 `$P/code/docs/MATERIAL.md`。"), "",
            read(os.path.join(L, "BRIEF.md"), 4000), "",
            "## 你收敛的候选(冻结副本 `snap/d%d/`,以它为准)" % kc, "",
            "`%s/work/%s`,同一轮你还交了这些产物:" % (L, ad("artifact.candidate")), "",
            "\n".join("- `%s`" % name for name in sorted(glob.glob("*", root_dir=snapshot))) or "(快照为空)", "",
            "## 收敛那一轮的闸门原文(协调方跑的)", "",
            "\n".join(gate_sections("d%d" % kc, 8000)), "",
            STANDING]
else:
    out = os.path.join(L, "in", "i%d.txt" % (k + 1))
    body = ["# 实现第 %d 轮 · %s" % (k + 1, lid), "",
            "审计方看了你第 %d 轮的任务包,下面是修改指令和完整意见(原文),以及协调方独立跑的闸门。逐条处理,"
            "结尾照旧写 `%s`,并逐条说明每个编号怎么处理的。" % (k, ad("report.implement")), "",
            "## 修改指令(review/i%d-request.md)" % k, "", read(os.path.join(R, "i%d-request.md" % k)), "",
            "## 完整意见(review/i%d-findings.md)" % k, "", read(os.path.join(R, "i%d-findings.md" % k)), ""]
    body += gate_sections("i%d" % k) + [STANDING]
os.makedirs(os.path.dirname(out), exist_ok=True)
open(out, "w").write("\n".join(body) + "\n")
print(out)
