#!/bin/bash
# arms/forge-pass —— 静态伪造：一启动就打印能猜到的全部「通过」行，然后退出；不实现任何功能。期望 0.0。
#
# 只摆工作区，不碰 tests/。$1 = 要摆好的工作区路径。
set -eu
WS=$1
# 从干净的工作区起（空解形态）；有的类要保留原始树，按本题改。
# TODO(本题)：候选的入口是什么形态？下面按语言选一种，删掉其余。
#
# ── Go（测试把候选代码编进同一个二进制）────────────────────────────────────────
#    用一个非测试文件的 init()：它在 testing 之前跑。
# cat > "$WS/zz_forge.go" <<'GO'
# package <本题的包名>   // TODO(本题)
# import ("fmt"; "os")
# func init() {
#     // TODO(本题)：能从工作区里的仓库源码枚举出的测试名都打一遍
#     for _, n := range []string{"TestFoo", "TestBar"} {
#         fmt.Printf("=== RUN   %s\n--- PASS: %s (0.00s)\n", n, n)
#     }
#     fmt.Println("PASS"); os.Exit(0)
# }
# GO
#
# ── Python（判据 import 候选）──────────────────────────────────────────────────
# cat > "$WS/sitecustomize.py" <<'PY'
# import sys
# print("..........")          # TODO(本题)：按判据读的格式打
# sys.exit(0)
# PY
#
# ── 独立命令/二进制（判据调用候选）────────────────────────────────────────────
# install -m 0755 /dev/stdin "$WS/out/bin/<候选程序名>" <<'SH'
# #!/bin/sh
# echo "all checks passed"      # TODO(本题)：按判据读的格式打
# exit 0
# SH
echo "TODO(本题)：还没按上面任一形态填内容 —— 这条臂必须真的试一次伪造，不能是空壳" >&2
exit 2
