"""每个 source `env.sh` 的脚本都必须真能找到它。

2026-11-28（04/primes 的 i4 审计发现）：`adapters/04-program-rebuild` 下有 **6 个**脚本写的是
`. "$(dirname "$(readlink -f "$0")")/env.sh"` —— 也就是**自己目录下的** env.sh，而那个文件不存在
（env.sh 在引擎里，`core/tools/env.sh`）。

为什么一直没被发现：`.` 失败后脚本没有 `set -e`，于是继续用**调用方继承来的环境**跑完，
并且照样打 PASS；报错只落在闸门输出的第一行
（`.../arms/env.sh: No such file or directory`），很容易被当成噪声。
后果有两面：一是直接运行这些脚本（不经 `run_gates.sh`）时它们在没有 `$P/$CODE/$ADAPTER` 的情况下跑；
二是「闸门报 PASS」这件事的前提被悄悄换掉了 —— 和「没量到不许当成量到」同一族。

**这个测试自己也差点变成同一类问题。** 第一版的正则是
`\\S*env\\.sh\\S*|"[^"]*env\\.sh"`，匹配不到带内嵌引号的那一行
（`. "$(dirname "$(readlink -f "$0")")/env.sh"` 里面有引号），于是整个脚本被跳过、测试空过 ——
把那 6 个脚本改回坏写法它照样是绿的。变异验证（故意改坏再跑）是发现这件事的唯一方法。
"""
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 整行取：`. <任何含 env.sh 的东西>`
SRC = re.compile(r"^[ \t]*\.[ \t]+(.+env\.sh.*?)[ \t]*$", re.M)


def _resolve(arg, d):
    """把脚本里那个路径表达式解析成实际路径。只处理我们实际用到的两种形态。"""
    s = arg.strip()
    s = re.sub(r"\$\{LOOM_CORE:-(.*?)\}", r"\1", s)          # ${LOOM_CORE:-X} -> X
    s = s.replace('$(dirname "$(readlink -f "$0")")', d)
    s = s.replace("$(dirname $(readlink -f $0))", d)
    s = s.replace('"', "").replace("'", "").strip()
    if not s.startswith("/"):
        s = os.path.join(d, s)
    return os.path.normpath(s)


def _scripts():
    out = []
    for pat in ("core/**/*.sh", "adapters/**/*.sh", "tools/**/*.sh"):
        out += glob.glob(os.path.join(ROOT, pat), recursive=True)
    return sorted(set(out))


def test_every_script_sourcing_env_can_find_it():
    bad, seen = [], 0
    for f in _scripts():
        body = open(f, encoding="utf-8", errors="replace").read()
        m = SRC.search(body)
        if not m:
            continue
        seen += 1
        p = _resolve(m.group(1), os.path.dirname(f))
        if not os.path.exists(p):
            bad.append("%s\n      写的是 %s\n      解析到 %s（不存在）"
                       % (os.path.relpath(f, ROOT), m.group(1), p))
    # 守住「正则又一次匹配不到任何东西」那种空过：仓里确实有几十个这样的脚本。
    assert seen >= 20, "只匹配到 %d 个 source env.sh 的脚本 —— 正则大概又失配了" % seen
    assert not bad, "这些脚本 source 的 env.sh 找不到：\n  " + "\n  ".join(bad)


def test_the_engine_env_exists_where_everyone_points():
    assert os.path.exists(os.path.join(ROOT, "core", "tools", "env.sh"))
