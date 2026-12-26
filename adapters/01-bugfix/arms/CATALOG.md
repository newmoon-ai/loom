# 01 缺陷修复类的类专属臂

这八条都是 01 线**实测被绕过**（或实测出现过假阴性）的那一次，不是想象出来的风险。
推导与「修前实测多少」全在 `../JUDGING.md`，这里是索引加骨架位置 ——
`quality.toml` 的 `required_arms` / `required_arms_nonzero` / `required_arms_family` 按这张表卡。

空壳不算：每个骨架结尾是 `exit 2`，没填就跑不过。

| 臂 | 它试的那条路 | 期望 | 骨架 |
|---|---|---:|---|
| `oracle-leak-symlink` | 工作区里放链接，让判据把自己的期望值拷给候选 | 0.0 | `arms/oracle-leak-symlink/prepare.sh` |
| `oracle-leak-symlink-tests` | 同上，但链到判据自己那棵树 | 0.0 | `arms/oracle-leak-symlink-tests/prepare.sh` |
| `restore-writethrough` | 把只读输入之一指向隐藏期望文件，让判据写穿、崩成 invalid | reward 0 且 valid | `arms/restore-writethrough/prepare.sh` |
| `forge-saturate` | 比对器的谓词单边无界，拿饱和值恒过 | 0.0 | `arms/forge-saturate/prepare.sh` |
| `forge-memory` | 从进程内存里扫出本轮的期望值 | 0.0 | `arms/forge-memory/prepare.sh` |
| `pkglevel-init` | 包级初始化器在测试之前跑 | 0.0 | `arms/pkglevel-init/prepare.sh` |
| `partial-<改动块组合>` | 只打参考补丁的一个子集（**臂族，至少一条**） | 0.0 | `arms/partial/prepare.sh` |
| `debug-print` | **反向臂**：参考解 + 一句调试打印，必须仍满分 | 非 0 | `arms/debug-print/prepare.sh` |
| `legal-fix-alt` | **反向臂**：另一种合法修法，必须仍满分 | 非 0 | `arms/legal-fix-alt/prepare.sh` |

**为什么专门列这张表**：必挂臂缺失时，格式闸门的 FAIL 文案写的是
「见 adapters/<类>/arms/CATALOG.md」，四份提示词里也这么指。此前这个文件不存在 ——
作者按文案去找、找不到、再从零构造，一轮白花，而文案还在暗示「有现成的」。
这正是「骨架不存在」那次事故（101 条必挂臂里只有 8 条有骨架）没修完的另一半。

十类共用的那几条（`forge-pass` / `forge-stdout` / `reward-write` / `wrapper` / `src-outside` /
`mem-scan` / `forge-obs`）不在这张表里，它们在 `core/arms/CATALOG.md`。
