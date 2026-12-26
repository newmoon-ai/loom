# -*- coding: utf-8 -*-
"""`max_single_function_share` 这条门槛不许无声失效。

2026-12-11 查出来的形状（三个面）：

  * `check_delivery.py` 的通用门槛循环把 `single_function_share` `continue` 掉了
    （通用分支对缺键会出 WARN），而单独处理那一支查的是**带前缀**的
    `max_single_function_share`；而 `prompts/base/implement-author.md` 教作者的规则是
    「门槛名去掉 `min_`/`max_` 前缀」。于是一个**照文档写对了**的 `count.py` 让这条门槛
    两条路都不走 —— 既不 FAIL 也不 WARN，题包全绿。
  * 同一段里另外三个键（`active_tests` / `branches` / `test_functions`）都用去前缀的名字，
    只有这一个带前缀 —— 笔误级的不一致。
  * 它还嵌在 `if act is not None:` 里面，于是 `active_tests` 缺了或被豁免时它也不查。

十类现有的卡碰巧都写了带前缀的全名，所以到 2026-12-11 都没撞上。这几条守的是「别漂回去」。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = open(os.path.join(ROOT, "core", "tools", "check_delivery.py"), encoding="utf-8").read()
PROMPT = open(os.path.join(ROOT, "prompts", "base", "implement-author.md"), encoding="utf-8").read()


def _block():
    i = BODY.index('if "max_single_function_share" in Q')
    return BODY[i:i + 1400]


def test_the_documented_key_name_is_the_one_looked_up():
    """文档教去前缀，闸门就必须认去前缀的那个名字。"""
    assert "去掉 `min_`/`max_` 前缀" in PROMPT, "提示词里教键名的那句话变了，这条测试要跟着改"
    b = _block()
    assert 'nums.get("single_function_share")' in b,         "闸门没有按文档教的（去前缀）键名去取 —— 照文档写对的 count.py 会让这条门槛静默失效"


def test_a_missing_number_is_not_silence():
    """两种键名都没有时必须出声（和通用分支「缺键 ⇒ note」一个口径），不许无声通过。"""
    b = _block()
    assert "note(" in b, "缺键时既不 FAIL 也不 WARN —— 这条门槛等于不存在"
    assert "卡不到" in b, "缺键的提示没说清这条门槛没卡住"


def test_it_does_not_depend_on_active_tests():
    """两条门槛互不相关：active_tests 缺了或被豁免，不该让单函数占比也不查。"""
    i_act = BODY.index('if act is not None:')
    i_sfs = BODY.index('if "max_single_function_share" in Q')
    seg = BODY[i_act:i_sfs]
    # 中间必须已经退出那个 if 的缩进块：单函数占比那一行是顶格 4 空格的 `if`
    # 用 chr(10) 拼换行，避免在这份文件里写转义（它本身是被生成出来的）
    nl = chr(10)
    m = (nl + chr(32)*4 + chr(34).join(["if ", "max_single_function_share", " in Q"])) in BODY
    assert m, "单函数占比那一支还嵌在 active_tests 的 if 里面（缩进 > 4）"
    assert i_sfs > i_act and "min_active_tests" in seg


def test_spec_bound_share_is_deliberately_not_program_checked():
    """对照组：`spec_bound_share` 同样在 continue 名单里、哪里都没有检查 —— 那是刻意的。

    `adapters/04-program-rebuild/quality.toml` 写着「由审计判，不是程序判」。
    这条测试把这个区别钉下来，免得下一个人把它当成同一个 bug「顺手修掉」。
    """
    q = open(os.path.join(ROOT, "adapters", "04-program-rebuild", "quality.toml"),
             encoding="utf-8").read()
    i = q.index("max_spec_bound_share")
    assert "由审计判" in q[i:i + 200], "04 的 quality.toml 不再写明它由审计判了，那这条区别要重新裁定"
