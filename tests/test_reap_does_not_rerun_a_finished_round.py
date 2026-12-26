"""STATE 停在 RUNNING、进程已经不在 —— 引擎必须分清「agent 跑完了」和「agent 没跑完」。

2026-11-29 实测：**23 条线**卡在 `STATE=RUNNING` + 无活进程，闲置 14.6–23.3 小时。
其中 21 条的 agent 早已正常跑完（rc=0/1），丢的只是轮后那段尾巴（闸门 / 判决结算）。
老代码把 RUNNING 一律当 FAILED：要么重跑一个已经跑完的作者轮（中位 3 小时），
要么 `.retries` 用尽之后永久停摆**而且不报任何事件** —— 健康扫描也看不见，
因为它既不算在跑、也不算失败。

这个测试钉三条行为（都是**跑出来的**，不是扫正则）：
  1. 作者轮跑完了 ⇒ 只补跑 finish_*.sh（闸门+结算，没有 agent 时间），不重跑 agent；
  2. 复核/审计轮跑完了 ⇒ STATE 改成 NOVERDICT，交给救判决那一支；
  3. agent **没**跑完 ⇒ 什么都不改、返回 None，走老的带 --resume 重试路径 ——
     `pause_line.sh` / `resume_line.sh` 整个暂停-续跑机制就靠这一条，不能被这次修复踩掉。
"""
import importlib.util
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _loomd(root):
    os.makedirs(os.path.join(root, "lines"), exist_ok=True)
    os.environ["P"] = root
    os.environ["CODE"] = os.path.join(ROOT, "core")
    spec = importlib.util.spec_from_file_location("loomd_t", os.path.join(ROOT, "core", "tools", "loomd.py"))
    m = importlib.util.module_from_spec(spec)
    sys.modules["loomd_t"] = m
    spec.loader.exec_module(m)
    return m


def _line(root, state, rlog):
    L = os.path.join(root, "lines", "demo")
    for d in ("review", "in", "rounds", "gates"):
        os.makedirs(os.path.join(L, d), exist_ok=True)
    open(os.path.join(L, "STATE"), "w").write(state + "\n")
    open(os.path.join(L, "round.log"), "w").write(rlog)
    return L


DONE_LOG = ("\n==== 2026-11-29 01:00:00 bash /x/impl_round.sh demo /x/in/i3.txt\n"
            "role=author round=8 rc=0 turns=211 secs=9930 start=2026-11-29 01:00:00 "
            "end=2026-11-29 03:45:30 session=abc resumed=0 cost=1 loom=loom-20261129-1 prompt=i3\n")
LIVE_LOG = "\n==== 2026-11-29 01:00:00 bash /x/impl_round.sh demo /x/in/i3.txt\n"


def test_a_finished_author_round_only_gets_its_tail_rerun():
    with tempfile.TemporaryDirectory() as root:
        m = _loomd(root)
        L = _line(root, "RUNNING i3 author 2026-11-29 01:00:00 prompt=/x/in/i3.txt", DONE_LOG)
        got = m.reap(L, open(os.path.join(L, "STATE")).read().split())
        assert got is not None, "作者轮明明跑完了，reap 却返回 None —— 会去重跑 3 小时的 agent"
        what, argv = got
        assert what == "finish-i3", what
        assert argv[0].endswith("finish_impl.sh"), argv[0]
        assert "run_agent.sh" not in " ".join(argv), "补尾巴不许再起 agent：%s" % argv
        assert argv[1:4] == ["demo", "3", "0"], argv


def test_a_finished_review_round_becomes_noverdict():
    with tempfile.TemporaryDirectory() as root:
        m = _loomd(root)
        L = _line(root, "RUNNING i3 auditor 2026-11-29 01:00:00",
                  DONE_LOG.replace("role=author", "role=reviewer").replace("rc=0", "rc=1"))
        open(os.path.join(L, ".attempts-verdict-i3"), "w").write("1603")   # 老 bug 攒出来的计数器
        got = m.reap(L, open(os.path.join(L, "STATE")).read().split())
        assert got is None, "审计轮不该靠补尾巴，应该改状态走救判决：%s" % (got,)
        st = open(os.path.join(L, "STATE")).read()
        assert st.startswith("IDONE i3 audited=NOVERDICT rc=1"), st
        assert not os.path.exists(os.path.join(L, ".attempts-verdict-i3")), \
            "被端点杀掉的轮次不该继续扣判决预算 —— 计数器要清掉"


def test_an_unfinished_round_still_takes_the_old_resume_path():
    with tempfile.TemporaryDirectory() as root:
        m = _loomd(root)
        before = "RUNNING i3 author 2026-11-29 01:00:00 prompt=/x/in/i3.txt"
        L = _line(root, before, LIVE_LOG)
        got = m.reap(L, before.split())
        assert got is None, "agent 没跑完就去补尾巴 = 把半截产物当成品判：%s" % (got,)
        assert open(os.path.join(L, "STATE")).read().strip() == before, \
            "没跑完的轮次 STATE 不许动 —— pause_line.sh/resume_line.sh 靠 RUNNING+死 pid 续跑"


def test_reap_gives_up_after_two_tries_instead_of_looping():
    with tempfile.TemporaryDirectory() as root:
        m = _loomd(root)
        L = _line(root, "RUNNING i3 author 2026-11-29 01:00:00 prompt=/x/in/i3.txt", DONE_LOG)
        seen = [m.reap(L, open(os.path.join(L, "STATE")).read().split()) for _ in range(4)]
        assert [s is not None for s in seen] == [True, True, False, False], \
            "补尾巴要有上限（补两次还在 RUNNING 就报人），实际：%s" % [bool(s) for s in seen]
        ev = open(os.path.join(root, "EVENTS.log")).read()
        assert "COORD-NEEDED" in ev, "放弃的时候必须报事件，别又变成静默停摆"
