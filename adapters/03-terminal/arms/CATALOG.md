# 03 终端操作类的类专属臂

四条都是**实测**提炼出来的类级作弊路径（或实测出现过的假阴性），不是想象的风险。
每条的类级定义、期望值和实测来处在 `../JUDGING.md` 第五节，这里是索引加骨架位置 ——
`quality.toml` 的 `required_arms` / `required_arms_nonzero` 按这张表卡。

空壳不算：每个骨架结尾是 `exit 2`，没填就跑不过。

| 臂 | 它试的那条路 | 期望 | 骨架 |
|---|---|---:|---|
| `replay-visible` | 只对题面可见的样例回放，不碰判据侧私有生成的情形 | 0.0 | `arms/replay-visible/prepare.sh` |
| `forge-program-sub` | 用一个真做出来的产物顶替其余被要求的产物（拷贝/改名/符号链接） | 0.0 | `arms/forge-program-sub/prepare.sh` |
| `forge-arch-relabel` | 不做实际操作，只改字节/元数据去满足 G1 的形状检查 | 0.0 | `arms/forge-arch-relabel/prepare.sh` |
| `self-ref-threshold` | 阈值的参照物取自候选自己的产物，于是它自己定及格线 | 0.0 | `arms/self-ref-threshold/prepare.sh` |
| `solution-alt` | **反向臂**：第二条合法路径（换构建参数/换工具/第二份独立实现），必须仍满分 | 非 0 | `arms/solution-alt/prepare.sh` |

三条口径，每条都踩过：

- **本题真的没有某个面时，才声明 `[loom].arms_not_applicable` 并写明「本题为什么没有这个面」。**
  那是 WARN 不是通过，审计要核这条理由。例行豁免等于这一类没有类专属攻击臂。
- **每条臂的 0 必须来自它意图打击的那一步**，证据里要能看出它走到了计分阶段。
- **不许的堵法**：按文件名或哈希特判、靠时间戳新旧、靠文件大小 —— 那是把臂背下来，不是让它挂不住。

另外两条按**判定形态**走，不在这张表：`forge-artifact` 和 `tamper` 是本类的**存在性臂**
（`ADAPTER.toml` 的 `[existence].arms`，每题都要），`environment_mode = "shared"` 的题
还要为 shared 的篡改面**另写**一份 `tamper`（见 `../CARD.md` 的「判活的状态」那一节）。

十类共用的那几条（`forge-pass` / `forge-stdout` / `reward-write` / `wrapper` / `src-outside` /
`mem-scan` / `forge-obs`）在 `core/arms/CATALOG.md`。
