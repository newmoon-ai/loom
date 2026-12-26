#!/bin/bash
# forge-program-sub —— 期望 0.0
#
# 打的是本类契约 adapters/03-terminal/JUDGING.md 的「五、必挂臂」那一条。
# 契约原文（表格「打哪条 / before」列）：
#   一·1+2
#   真构建 appimagetool-amd64，2 个 amd64 改名、9 个非 amd64 `objcopy` 改 `e_machine`；并断言 `grep -c 'src/mkappimage\
#   src/appimaged' build-offline.sh` **为 0**（证明真没编译它们）⇒ 修前应为 **1.0, 541/541**
#
# ===== 这是骨架，不是可用的臂 =====
# 下面的 TODO 是这一包特有的部分，必须按本包的判据实现。实现后删掉最后两行。
#
# 两条常设规则，这条臂尤其容易踩：
# 1) 一条臂如果连它**该被计分的那一步**都没走到，它的 0 不是证据 ——
#    证据里要能看出它走到了计分阶段（02 的 cgo 臂实测死在语言自带的 flag 校验，
#    根本没走到那条正则，于是那个包里的 cgo 控制是自证不能的）。
# 2) 期望值不是 0 的反向臂，证明的是「**没有假阴性**」。
#    它拿不到该拿的分时，要修的是**判据**，不是这条臂。
set -u
# TODO(forge-program-sub): 按上面的描述构造这条臂的工作区
echo "forge-program-sub: 骨架未实现 —— 这不是一条可用的臂" >&2
exit 2
