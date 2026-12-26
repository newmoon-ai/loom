#!/usr/bin/env python3
"""render_prompts.py [--only <类>] [--force]

把「基础提示词 + 这一类的 CARD.md」渲染成每类自己的四份提示词文件，于是**十条管线各自独立**：
一条线要加自己的规则就改自己那份，不会影响别人；而只要没人手改，它们又不会因为手抄而漂。

渲染出来的文件开头有一行版本（基础版本 + 卡的 sha256 前 8 位）和一句「改了基础提示词要重渲染」。
手改过的文件（版本行被动过，或者出现了 `## 本线自定`）默认不覆盖，要 `--force` 才覆盖。
"""
import argparse
import hashlib
import io
import os
import re
import sys

B = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROLES = [
    ("candidate-author.md", "prompts/candidate/AUTHOR.md"),
    ("candidate-reviewer.md", "prompts/candidate/REVIEWER.md"),
    ("implement-author.md", "prompts/implement/AUTHOR.md"),
    ("implement-auditor.md", "prompts/implement/AUDITOR.md"),
]
# 头部不盖日期：CI 会在「今天」重渲染再和提交的比，日期一跨天就假失败一次（2026-11-27 实际发生）。
# 身份由基础提示词版本号 + CARD 内容哈希唯一确定，什么时候渲染的 git 记着。
HEAD = """<!-- 渲染产物：基础提示词 {base_ver} + {cat}/CARD.md({card_sha})
     改了基础提示词 / CARD.md / JUDGING.md / STANDING.md 都要重跑 tools/render_prompts.py。
     只给这一条管线加规则：在文件末尾加一节 `## 本线自定`，渲染器就不会再覆盖它。 -->

"""


def hand_edited(text):
    """只有「行首的 `## 本线自定` 标题下面真有内容」才算手改。

    原先的判断是「全文出现 `## 本线自定` 这几个字，或者版本行对不上」就不覆盖。实测（2026-11-26）：
    基础提示词正文里提到了这个标题名，于是 40 份渲染产物全被当成手改过；而基础提示词升版本
    （v4→v5）本来就会让版本行对不上 —— 这正是需要重渲染的时候。结果改了基础提示词，一份都没更新。
    """
    body, on = [], False
    for ln in text.splitlines():
        if ln.startswith("## 本线自定"):
            on = True
            continue
        if on and (ln.startswith("## ") or ln.startswith("# ")):
            on = False
        if on and ln.strip():
            body.append(ln)
    return bool(body)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    cats = sorted(d for d in os.listdir(os.path.join(B, "adapters"))
                  if d != "TEMPLATE" and os.path.isdir(os.path.join(B, "adapters", d)))
    if a.only:
        cats = [c for c in cats if a.only in c]
    n_w = n_s = 0
    for cat in cats:
        card_p = os.path.join(B, "adapters", cat, "CARD.md")
        if not os.path.exists(card_p):
            print("skip  %s（没有 CARD.md）" % cat)
            continue
        card = io.open(card_p, encoding="utf-8").read()
        # STANDING（十类共用的常设规则）和本类的 JUDGING（判据契约）**必须内联进提示词**。
        # 2026-11-28 实测：它们原先只以路径被提到，渲染产物里一个字都没有 ——
        # 于是一轮轮沉淀下来的结论全靠 agent 自己去读文件，而**没人保证它读**。
        # 对抗审计的产物本来就是「写判据时的设计提醒」，提醒不在提示词里等于没有。
        # 两份都进身份哈希，所以改了它们 CI 会要求重渲染（和改 CARD 一样）。
        standing_p = os.path.join(B, "prompts", "base", "STANDING.md")
        standing = io.open(standing_p, encoding="utf-8").read() if os.path.exists(standing_p) else ""
        judging_p = os.path.join(B, "adapters", cat, "JUDGING.md")
        judging = io.open(judging_p, encoding="utf-8").read() if os.path.exists(judging_p) else ""
        card_sha = hashlib.sha256((card + standing + judging).encode()).hexdigest()[:8]
        for base_name, rel in ROLES:
            base = io.open(os.path.join(B, "prompts", "base", base_name), encoding="utf-8").read()
            m = re.search(r"（(loom-[a-z0-9-]+)）", base.splitlines()[0])
            ver = m.group(1) if m else "loom-?"
            out = os.path.join(B, "adapters", cat, rel)
            if os.path.exists(out) and not a.force and hand_edited(io.open(out, encoding="utf-8").read()):
                print("keep  %s/%s（有手写的「## 本线自定」内容，--force 才覆盖）" % (cat, rel))
                n_s += 1
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            body = HEAD.format(base_ver=ver, cat=cat, card_sha=card_sha) + base
            body += "\n\n---\n\n# 这一类考什么（%s/CARD.md，原样附上）\n\n" % cat + card
            if judging:
                body += ("\n\n---\n\n# 这一类的判据契约（%s/JUDGING.md，原样附上）\n\n"
                         "> 下面每条「实测」都是对抗审计真量出来的。**写判据前先过一遍**。\n\n" % cat) + judging
            if standing:
                body += ("\n\n---\n\n# 常设规则（prompts/base/STANDING.md，十类共用，原样附上）\n\n"
                         "> 这些是一轮轮踩出来的。**每一条都有实测来处**，不是风格偏好。\n\n") + standing
            io.open(out, "w", encoding="utf-8").write(body)
            n_w += 1
        print("ok    %s（4 份，卡+规则 %s%s%s）"
              % (cat, card_sha, "，含 JUDGING" if judging else "", "，含 STANDING" if standing else ""))
    print("\n写了 %d 份，保留 %d 份" % (n_w, n_s))


if __name__ == "__main__":
    sys.exit(main())
