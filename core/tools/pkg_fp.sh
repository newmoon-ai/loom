#!/bin/bash
# pkg_fp.sh <题包>   打印题包的指纹：文件的 mtime + 大小 + 路径，排序后取 cksum。
#
# 为什么单独一个文件：harbor.sh 写指纹、deliver.sh 核指纹，**两边必须是同一个配方**。
# 只要有一处漏了 `sort`（find 的输出顺序不保证），同一个包就会算出两个值，
# 于是「三连过了」的包在交付时被判成「改过了」。一处定义、两处引用，漂移不可能发生。
#
# 它只回答「这还是刚才那个包吗」，所以不读文件内容（1.6 GB 的包要读几分钟）。
# 改内容必然改 mtime 和大小，这对我们够用。
#
# **算不出来必须吼**（常设规则 29）：第一版直接 `find -printf … | cksum`，
# 而 BSD find 没有 `-printf` —— 输出是空的，cksum 照样给出 4294967295 这个
# 看着像答案的常数。那样一来所有包的指纹都相等，指纹保护静默失效，
# 「改过的包」会被当成「还是那个包」放过去。宁可退出码非零，不要给假答案。
set -u
P=${1:?用法: pkg_fp.sh <题包>}
[ -d "$P" ] || { echo "不是目录：$P" >&2; exit 2; }

# 把路径先解析成绝对路径（issue #149）。`find -printf %p` 打的是**按给进来的样子**
# 的路径，所以同一个包用相对路径和绝对路径会算出两个不同的指纹。
#
# 实测三条线各自制造过一次「包被改过」的假警报：
#   01-4 author-r7 line=3814  「用相对路径调 pkg_fp.sh，自己制造了一次假警报 ——
#                               那个配方把路径字符串也哈希进去。换绝对路径立刻一致。」
#   02-3 author-r5 line=5696  「相对路径 pkg_fp.sh out/pkg → 3790394535，看着像
#                               『三连后包被改过』…… 用绝对路径重算两次都是 3513660306」
#   01   author-r3 line=5896  把它记进了 review/COORD-NOTE.md 第 5 节
# 本机再复现一次：同一个包，相对 3790454707 / 绝对 269327207。
#
# 三次独立复现说明这不是个别作者的手误，是接口形状诱导的。
#
# **这个改动不会动到任何现存指纹**：两个引擎调用方传的本来就是绝对路径
# （`harbor.sh:24` 和 `deliver.sh:13` 都是 `readlink -f`），所以 harbor/OK 里存的旧值
# 照旧对得上。修的只是作者手敲相对路径那一种。
P=$(cd "$P" 2>/dev/null && pwd) || { echo "进不去这个目录：$1" >&2; exit 2; }

rows=$(find "$P" -printf '%T@ %s %p\n' 2>/dev/null)
if [ -z "$rows" ]; then
  # 没有 GNU find 的 -printf 时退回 stat（一次 exec，不是每个文件一个进程）
  rows=$(find "$P" \( -type f -o -type d \) -exec stat -c '%Y %s %n' {} + 2>/dev/null)
fi
[ -n "$rows" ] || { echo "算不出指纹（find -printf 和 stat 都没输出）—— 不要把它当成 0" >&2; exit 3; }
printf '%s\n' "$rows" | LC_ALL=C sort | cksum | cut -d' ' -f1
