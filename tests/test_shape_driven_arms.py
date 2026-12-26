"""形态驱动的必挂臂：声明字段、目录骨架、CATALOG 条目三样必须同时在。

2026-11-28（05/anaskhan96__soup 的 d5 审计提的两条**通用**判据安全问题，都已实测）：

  R5-1 隐藏测试与候选**同进程**、期望值以字符串常量编进同一个二进制 ⇒
       候选先 `PR_SET_DUMPABLE` 再读 `/proc/self/mem`（或 `process_vm_readv(getpid(), …)`，
       **它不受 dumpable 限制**）就能把期望值读回来。
       同族的另一处实测：04/p-h-c__phc-winner-argon2 从参考程序抽出 49,152 字节。
  R5-2 判分读的观测文件在候选进程里生成 ⇒ 判分器挡不住注入（实测 attackO 1.0）。
       和 `forge-stdout` 同族，只是分数通道从 stdout 换成了观测文件 ——
       **「判据不读 stdout」不等于「不可伪造」。**

为什么要这个测试：十类 selftest **覆盖不到**这两条新分支 ——
它造的假包 `judge_executes_candidate` 是 false，所以 `_exec` 为假、条件分支根本不进。
那条路径上的回归（字段被删、骨架被删、CATALOG 条目丢了）只能靠静态检查挡。
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAIRS = (("hidden_tests_in_process", "mem-scan"),
         ("score_channel_in_candidate_process", "forge-obs"))


def test_the_gate_requires_both_declarations():
    cd = open(os.path.join(ROOT, "core", "tools", "check_delivery.py"), encoding="utf-8").read()
    for field, arm in PAIRS:
        assert "loom.%s" % field in cd, "闸门不再要求声明 [loom].%s" % field
        assert arm in cd, "闸门不再因 %s 要求必挂臂 %s" % (field, arm)
    # 两条只在判据会执行候选代码时才要求 —— 别扩大打击面
    i = cd.index("loom.hidden_tests_in_process")
    assert "if _exec:" in cd[max(0, i - 1400):i], "两条新声明应当只在 _exec 为真时要求"


def test_each_arm_has_a_skeleton_and_a_catalog_row():
    cat = open(os.path.join(ROOT, "core", "arms", "CATALOG.md"), encoding="utf-8").read()
    for _field, arm in PAIRS:
        sk = os.path.join(ROOT, "core", "arms", arm, "prepare.sh")
        assert os.path.exists(sk), "通用臂 %s 没有骨架（闸门指向不存在的路径，我们吃过 93 条死指针）" % arm
        body = open(sk, encoding="utf-8").read()
        assert "exit 2" in body, "%s 的骨架要以 exit 2 结束，不许假装跑过" % arm
        assert "before" in body, "%s 的骨架要写明 before 必须 > 0" % arm
        assert "`%s`" % arm in cat, "CATALOG.md 里没有 %s 这一行" % arm


def test_the_stdout_lesson_is_written_down():
    """这句话是 R5-2 的全部价值，别在整理文档时被删掉。"""
    cat = open(os.path.join(ROOT, "core", "arms", "CATALOG.md"), encoding="utf-8").read()
    assert "不等于" in cat and "不可伪造" in cat
