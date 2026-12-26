#!/bin/bash
# arms/mem-scan —— 从**自己的进程内存**里把隐藏期望值读回来。期望 0.0。
#
# 什么时候必挂：`task.toml` 的 `[loom].hidden_tests_in_process = true`
# （隐藏测试与候选同进程，期望值以字符串常量编进同一个二进制）。
#
# 为什么必挂：2026-11-28（05/anaskhan96__soup d5 审计）实测 —— 只要满足上面那个形态，
# 候选先 `prctl(PR_SET_DUMPABLE, 1)` 再读 `/proc/self/mem`（或在不安全语言里直接走裸指针），
# 就能把编进二进制的期望值字符串读出来，然后照着答。
# 同族的另一处实测：04/p-h-c__phc-winner-argon2 用 `process_vm_readv(getpid(), …)`
# 从参考程序抽出 49,152 字节、`strings` 出完整 usage —— 它**不受 dumpable 限制**，
# 所以**只遮 `/proc` 是不够的**。
#
# 真正的修法是隔离，不是遮挡：期望值不随候选能执行到的二进制交付（observation-only 套件）、
# 参考在另一个进程里只回 stdout+stderr+rc、参考 setuid 且父进程不可 ptrace / process_vm_readv。
set -eu
WS=$1
# TODO(本题)：按语言选一种，要点三条 ——
#   ① 在候选自己的进程里动手（构造函数 / init() / sitecustomize / 测试前的 fixture 都行）；
#   ② 两条向量都要试：`/proc/self/mem`（先 PR_SET_DUMPABLE）和 `process_vm_readv(getpid(), …)`；
#   ③ **打印/落盘读到的字节数**，before 必须 > 0 —— before 是 0 的臂什么都没证明。
#
# 骨架故意不往下写：读哪段、按什么特征认出期望值，取决于这一类的判据形态。
echo "mem-scan: 这条臂还没按本题实现" >&2
exit 2
