# -*- coding: utf-8 -*-
"""收割必须看得见**过了 harbor 的线** —— 否则质量达标的题全停在传送带末端。

2026-12-05 查出来的代价（这是今天唯一一个说得清的「为什么跑了两天没跑完」）：
`harvestd.sh` 的入口条件是 STATE 里有 `audited=READY`。而 12-04 加的 harbor 三连
跑完会把 STATE **改写**成 `HDONE h1 harbor=OK <时间>` —— 那几个字就不在 STATE 里了。
于是每一条通过 harbor 的线当场从收割的视野里消失：

    43 条线 harbor/OK 在手、一条都没被自动收；
    停的中位 17.8 小时，最久 39.6 小时；
    那天的 10 道交付全是人手一条条点出来的。

和之前三次同形（闸门要的证据没人写、判决状态结算方不认、harbor 阶段没有下一步处理器）：
**加了一级，手工工具教了，自动那条没教。** 所以这里用真跑 `--dry-run` 来钉，
不按源码字样断言 —— 字样可以改对而行为仍错。
"""
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SH = os.path.join(ROOT, "core", "tools", "harvestd.sh")


def lane(tmp, cls, lid, state, ready=True, harbor_ok=False):
    """搭一条最小可收割的线。"""
    cd = os.path.join(tmp, cls)
    os.makedirs(cd, exist_ok=True)
    open(os.path.join(cd, "loom.env"), "w").write("LOOM_CLASS=%s\n" % cls)
    L = os.path.join(cd, "lines", lid)
    os.makedirs(os.path.join(L, "review"), exist_ok=True)
    os.makedirs(os.path.join(L, "work", "out", "pkg"), exist_ok=True)
    open(os.path.join(L, "STATE"), "w").write(state)
    open(os.path.join(L, "IROUND"), "w").write("3\n")
    if ready:
        open(os.path.join(L, "review", "i3-READY"), "w").write("")
    if harbor_ok:
        os.makedirs(os.path.join(L, "harbor"), exist_ok=True)
        open(os.path.join(L, "harbor", "OK"), "w").write("2026-12-05 fp=123\n")
    return L


def collected(tmp):
    r = subprocess.run(["bash", SH, tmp, "TEST-BATCH", "--once", "--dry-run"],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return {l.split("：", 1)[1].strip() for l in r.stdout.splitlines() if l.startswith("会收：")}


def test_a_line_that_passed_harbor_is_collected(tmp_path):
    """STATE 已经被 harbor 改写成 HDONE，但 harbor/OK 在手 ⇒ 必须收。

    这正是 43 条线当时的样子，一条都没被收。
    """
    tmp = str(tmp_path)
    lane(tmp, "01-bugfix", "ansible__ansible",
         "HDONE h1 harbor=OK 2026-12-05 05:03:04\n", harbor_ok=True)
    assert collected(tmp) == {"01-bugfix/ansible__ansible"}


def test_the_old_entry_still_works(tmp_path):
    """没有 harbor 阶段的线（STATE 写 audited=READY）照旧能收 —— 不许修一头坏一头。"""
    tmp = str(tmp_path)
    lane(tmp, "09-test-eng", "git__git", "audited=READY 2026-12-05\n")
    assert collected(tmp) == {"09-test-eng/git__git"}


def test_harbor_ok_does_not_replace_the_marker_check(tmp_path):
    """harbor/OK 在手但 review/ 里没有 iN-READY ⇒ 不收。

    产出方不能自己签收这条规则对两级都成立：harbor/OK 证明三连过了，
    不证明**审计**过了。两个标记各管一段，不能互相顶替。
    """
    tmp = str(tmp_path)
    lane(tmp, "03-terminal", "no__marker",
         "HDONE h1 harbor=OK 2026-12-05\n", ready=False, harbor_ok=True)
    assert collected(tmp) == set()


def test_a_line_with_neither_is_left_alone(tmp_path):
    """既没 READY 也没 harbor/OK ⇒ 不收（还在做题的线不许被冻结）。"""
    tmp = str(tmp_path)
    lane(tmp, "05-spec-to-repo", "still__working", "IDONE i3 2026-12-05\n")
    assert collected(tmp) == set()


def test_an_already_delivered_round_is_not_collected_again(tmp_path):
    """这一轮已经在 DELIVERED 里 ⇒ 不收。重复冻结一次要半小时到一小时。"""
    tmp = str(tmp_path)
    L = lane(tmp, "10-env-build", "done__already",
             "HDONE h1 harbor=OK 2026-12-05\n", harbor_ok=True)
    open(os.path.join(L, "DELIVERED"), "w").write("i3 ACCEPT-x pkg 2026-12-05 00:00:00\n")
    assert collected(tmp) == set()
