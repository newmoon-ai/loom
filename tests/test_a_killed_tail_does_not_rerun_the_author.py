"""补尾巴（finish_impl.sh）跑到一半被停掉，不许把整轮作者重跑一遍。

2026-11-30：156 上七条线的闸门链被停掉重起，`round.log` 的最后一个 `==== ` 块是上一次补尾巴的启动行，
里面没有 agent 的 role= 行 ⇒ 判成「agent 没跑完」⇒ 各重派了一整轮作者。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(ROOT, "core", "tools", "loomd.py"), encoding="utf-8").read()

AUTHOR = "\n==== 2026-11-30 11:41:10 /e/core/tools/impl_round.sh ansible__ansible /p/in/i3.txt\n"
ROLE = "role=author round=4 rc=0 start=2026-11-30 11:41:10 end=2026-11-30 14:34:31 session=x resumed=x result=success loom=t prompt=p\n"
TAIL = "\n==== 2026-11-30 16:18:23 /e/core/tools/finish_impl.sh ansible__ansible 3 0 1\n"


def _fin(tmp_path, log):
    ns = {"os": os, "re": re, "_RLOG_ROLE": re.compile(re.search(r'_RLOG_ROLE = re\.compile\(r"([^"]+)"', SRC).group(1), re.M)}
    i = SRC.index("def agent_finished(")
    exec(compile(SRC[i:SRC.index("\ndef reap(")], "<af>", "exec"), ns)
    (tmp_path / "round.log").write_text(log)
    return ns["agent_finished"](str(tmp_path))


def test_a_killed_tail_still_counts_as_a_finished_author(tmp_path):
    assert _fin(tmp_path, AUTHOR + ROLE + TAIL) == ("author", "0")


def test_two_killed_tails_in_a_row(tmp_path):
    assert _fin(tmp_path, AUTHOR + ROLE + TAIL + TAIL) == ("author", "0")


def test_an_author_round_that_really_died_is_still_unfinished(tmp_path):
    """pause_line.sh / resume_line.sh 靠这一条：没跑完的轮次必须走重试。"""
    assert _fin(tmp_path, AUTHOR + ROLE + TAIL + AUTHOR) is None
    assert _fin(tmp_path, AUTHOR) is None


def test_a_normal_finished_round(tmp_path):
    assert _fin(tmp_path, AUTHOR + ROLE) == ("author", "0")


def test_no_log_at_all(tmp_path):
    assert _fin(tmp_path, "") is None
