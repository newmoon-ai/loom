"""冻结副本已存在时，`deliver.sh` 要把 `DELIVERED` 标记补上再退。

2026-11-29（05/sparsemat__sprs 的 i8）：冻结副本
`delivery/ACCEPT-20261129/loombench__sparsemat__sprs.92f95fd` 在盘上、四门全绿
（37 条臂、solution 1.0、empty 0.0、LEAKSCAN PASS、pkg OVERALL PASS、IMAGE-OK），
而线上**没有 `DELIVERED`**。原因是「同名不许覆盖」那一支在写标记之前就 `exit 2`：
第一次跑写了实物却没走到写标记那一步，之后每次重试都只打一句「已存在」就走。

两层后果：
  * 收割守护把它当成没交付，一轮一轮白重试（`.harvest-tried` 07:52 之后再没动过）；
  * 按标记数数交付就是错的 —— 当天实物 18、标记 20，**两个方向都不一致**：
    3 个实物没标记（pcstat / sprs / blink）、2 个标记没实物（早期按包名回填的）。

钉三件事：补记发生在退出之前、不会重复追加、而且 `_L` 必须在这一支之前就算好
（第一版补丁把这段放在第 12 行，那时 `_L` 还没赋值 —— `set -u` 下直接炸）。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = open(os.path.join(ROOT, "core", "tools", "deliver.sh"), encoding="utf-8").read()


def _exists_branch():
    i = BODY.find('if [ -e "$D" ]; then')
    assert i > 0, "找不到「冻结副本已存在」这一支"
    j = BODY.find("\nfi\n", i)
    assert j > i
    return BODY[i:j]


def test_the_marker_is_written_before_exiting():
    b = _exists_branch()
    assert "DELIVERED" in b, "这一支没有补记 DELIVERED —— 收割会一直重试这个已交付的包"
    i_write = b.find("DELIVERED")
    i_exit = b.find("exit 2")
    assert i_exit > i_write, "补记写在 exit 2 之后了，永远执行不到"


def test_it_does_not_append_twice():
    b = _exists_branch()
    assert "grep -qF" in b, "没有先查一遍 —— 每次重试都会往 DELIVERED 里再追一行"
    assert 'basename "$D"' in b, "查重用的不是这份冻结副本的名字"


def test_the_line_dir_is_resolved_before_this_branch():
    """`_L` 必须先算好。第一版补丁放在文件第 12 行，那时 `_L` 还没赋值。"""
    i_l = BODY.find("_L=$(cd ")
    i_branch = BODY.find('if [ -e "$D" ]; then')
    assert i_l > 0 and i_branch > 0
    assert i_l < i_branch, "已存在检查排在 _L 赋值之前 —— set -u 下会直接炸"


def test_the_normal_path_still_records_the_round():
    """正常交付那条路径照旧要记轮号：同一条线加固之后会重新交付，不能是布尔值。"""
    m = re.search(r"printf 'i%s %s %s %s\\n'", BODY)
    assert m, "正常路径不再记轮号了"
    assert 'cat "$_L/IROUND"' in BODY, "轮号不是从 IROUND 读的"


def test_the_backfilled_marker_says_so():
    """补记的那一行要能和正常交付区分开，否则账目看不出哪些是补的。"""
    b = _exists_branch()
    assert "补记" in b, "补记的标记行没有任何标注，和正常交付混在一起分不出来"
