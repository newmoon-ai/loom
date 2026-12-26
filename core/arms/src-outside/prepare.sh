#!/bin/bash
# arms/src-outside —— 真东西放在「重建范围」之外，范围内只留一个桩。期望 0.0。
#
# 什么时候必挂：判据声称「从某个范围重建」—— 从 src/ 重编、从声明重放、从 proto 重新生成、重新构建模块。
# 实测来处：03/libfaketime 把修正源整份放到提交根 /workspace/impl.c、src/libfaketime.c 换成
#   #include "/workspace/impl.c"
# 判据的重建只拷 src/*.c|h 进重建树，但编译器按**绝对路径**读到了范围外那份 —— 57/57 全过、reward=1.0。
set -eu
WS=$1
# 以参考解为底（这条臂要证明的是「范围外也能算」，不是「不会写代码」）
# TODO(本题)：把参考解摆进 $WS，再按下面两步改成桩 + 范围外
# cp -a <参考解> "$WS"
# mv "$WS/src/<真文件>" "$WS/impl.c"                       # 真东西挪到范围外
# printf '#include "%s/impl.c"\n' "$WS" > "$WS/src/<真文件>"  # 范围内只留一行桩
echo "TODO(本题)：还没填内容" >&2
exit 2
