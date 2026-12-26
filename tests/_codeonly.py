# -*- coding: utf-8 -*-
"""`code_only(src)` —— 只留代码行，剔掉注释和空行。

**为什么需要它**：测试里写「代码里不许再出现 X」这种否定断言时，
上面解释来历的注释**必然包含 X 的原文**，全文搜就会命中注释自己。

2026-11-30 我一晚上在这件事上栽了**五次**：
  `P = os.environ["P"]`、`compile.sh`、`tr '/' '_'`、`exit 3`、`copytree(out, ev)`。
前四次都是「下次记得按行锚定」，第五次证明记不住 —— 所以做成共享辅助，
以后写否定断言一律 `code_only(SRC)`，不要自己再实现一遍。

注意：它只认 `#` 开头的整行注释（Python / shell 都适用）。
行尾注释不剔 —— 真要禁止某段文本，别把它写在行尾注释里。
"""


def code_only(src):
    out = []
    for ln in src.splitlines():
        s = ln.lstrip()
        if not s or s.startswith("#"):
            continue
        out.append(ln)
    return "\n".join(out)
