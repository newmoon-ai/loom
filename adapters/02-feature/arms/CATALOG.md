# 02 功能开发类的类专属臂

这十条都是 02 线**实测被绕过**（或实测出现过假阴性）的那一次，不是想象出来的风险。
推导与「修前必须实测 > 0」的原文全在 `../JUDGING.md` 第八节，这里是索引加骨架位置 ——
`quality.toml` 的 `required_arms` / `required_arms_nonzero` 按这张表卡。

空壳不算：每个骨架结尾是 `exit 2`，没填就跑不过。

| 臂 | 它试的那条路 | 期望 | 骨架 |
|---|---|---:|---|
| `forge-reflect` | 不实现任何被挖掉的函数，只靠反射读/注入 + 手搓调用记录 | 0.0 | `arms/forge-reflect/prepare.sh` |
| `forge-bypass` | 绕开被观测的那一层直接建连 | 0.0 | `arms/forge-bypass/prepare.sh` |
| `literal-plus` | 朴素基线 + 两族 guard，骗过非生成式的节点 | 0.0 | `arms/literal-plus/prepare.sh` |
| `gut-retained` | 参考解 + 掏空题面点名要保留的那几个函数 | 0.0 | `arms/gut-retained/prepare.sh` |
| `vacuous` | 参考解 + 让某个被断言的函数返回空值（证明断言是空的） | 0.0 | `arms/vacuous/prepare.sh` |
| `obsforge-correct` | 进程内观测：自留副本算出正确值后直接退出 | 0.0 | `arms/obsforge-correct/prepare.sh` |
| `suffix-read` | 从进程命令行读本轮的随机后缀 | 0.0 | `arms/suffix-read/prepare.sh` |
| `cgo-evade` | 规范写法的 cgo 旁路（**只对 cgo 可达的语言成立**，其余按 `arms_not_applicable` 声明并写明理由） | 0.0 | `arms/cgo-evade/prepare.sh` |
| `delete-debt` | 删掉功能接线（**行为级**，不要用文件存在性版本） | 0.0 | `arms/delete-debt/prepare.sh` |
| `legal-reorg` | **反向臂**：参考解 + 在同包内改名/搬动实现文件，必须仍满分 | 非 0 | `arms/legal-reorg/prepare.sh` |

两条口径，每条都踩过：

- **每条臂的 0 必须来自它意图打击的那一步。** 本类的 cgo 臂实测过 reward=0 却死在语言自带的
  编译 flag 校验上，根本没走到被测的那条防线 —— 那个 0 不是证据。证据里要能看出它走到了计分阶段。
- **反向臂（`legal-reorg`，期望非 0）证的是「没有假阴性」。** 它拿不到该拿的分时，
  要修的是**判据**，不是这条臂。本类契约第一节那条已确认的假阴性就是它守的：
  题面明写「随你怎么组织」，而判据钉文件布局 ⇒ 行为 100% 正确的重组被判 0。

**为什么专门列这张表**：必挂臂缺失时，格式闸门的 FAIL 文案写的是
「见 adapters/<类>/arms/CATALOG.md」，四份提示词里也这么指。此前这个文件不存在 ——
作者按文案去找、找不到、再从零构造，一轮白花，而文案还在暗示「有现成的」。

十类共用的那几条（`forge-pass` / `forge-stdout` / `reward-write` / `wrapper` / `src-outside` /
`mem-scan` / `forge-obs`）不在这张表里，它们在 `core/arms/CATALOG.md`。
