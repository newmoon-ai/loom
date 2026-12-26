# 已修的框架问题（不要再报，也不要再绕）

这份清单随提示词下发，内容变了就重发一次。**它只记框架侧已经修掉的东西。**

为什么要有它：实测 04/plummerssoftwarellc__primes 把同一条框架缺陷报了 **28 次**、空转 35 小时；
而 574 份打回文书里有大量条目是在重报已经修掉的东西。看见下面任何一条又复发了，
**带版本号和复现命令报一次**就够了 —— 不要连轮重报，也不要为了绕开它改判据或降难度。

判断依据：每轮的 `loom=<tag>` 记在轮次 meta 里。下表的「修于」之后启动的轮次，该问题不该再出现。

| 修于 | 症状 | 现在的正确行为 |
|---|---|---|
| `loom-20261129-2` | 04 的 `leak` 闸门永远 FAIL（38/38），而 leakscan 自己打 `-> PASS` | `env/leakscan.sh` 打规范末行 `LEAKSCAN PASS|FAIL`；闸门的 `pass_re` 能命中 |
| `loom-20261129-1` | 闸门看不见线里的文件（`SAME-FUNCTION-NAMES` 明明在，`leak` 还是 FAIL） | `run_gates.sh` 导出 `LINE_DIR` / `LINE_ID` / `REPO_ID` |
| `loom-20261129-2` | 判决标记丢了之后线永久停摆、不报事件（端点一断就批量中招） | 引擎从 `findings` 里救回判决（写 `<轮>-SALVAGED.md` 留痕）；救不了就换新会话重判；端点恢复时清掉判决重试计数器 |
| `loom-20261129-2` | `STATE=RUNNING` + 进程已死的线被当成「要重跑整轮」，或永久停摆 | 引擎按 `round.log` 判断 agent 跑完没有：跑完了只补「闸门+结算」这段尾巴，不重跑 agent |
| `loom-20261129-2` | 四步全 PASS 的包被判 `DELIVER-BLOCKED`，退回的输入却贴着四个 PASS | `deliver.sh` 按**行**取 `^check=`（原先拿整串做前缀匹配，版本注记一加前缀就永不匹配） |
| `loom-20261129-3` | 04 的 `harbor` 闸门 37/38 FAIL，而作者包里全是对的 | `to_harbor.py` 不再写死空 `description`、不再用变量形式 chmod、`[loom]` 改成**排除模板已有键**的整段透传、拷贝带上 `tests/cases_*.json` |
| `loom-20261129-3` | 判了 READY 的包没人收（实测最久 39 小时） | 收割守护 `harvestd.sh` 自动过交付门并冻结；交付成功在线里留 `DELIVERED`（带轮号） |
| `loom-20261129-5` | 同一批臂被作者、复核方、引擎各跑一遍（约占 32% 工时） | 全量臂一轮只跑一次（作者收尾时）；**复核/审计方一条都不跑**，读 `gates/` 原文；`official_rollout` 只由交付门跑 |
| `loom-20261129-5` | 每轮重写 `evidence/` 树 + 重新封印（546 次调用、20% 工时，且每轮重做） | **证据收尾写一次**（`run_arms.py` 不带 `--out`、`leakscan.sh` 带 `--write-evidence`），不每轮重建整棵树；`SHA256SUMS` 只在**交付前**生成一次，实现期封印四条全是 WARN |
| `loom-20261129-8` | 我自己造的三条：`deliver.sh` 第二次按 task 名推线目录（溯源块与 `DELIVERED` 静默丢失）、审计提示词 grep 一个不存在的报告文件名（把一条伪造的流程指控钉成每轮必修第一条）、封印的 `missing`/`drift` 还是硬 FAIL（不再封印 ⇒ drift 必然 ⇒ 每轮一条假 FAIL） | 全部修掉；另：闸门输出统一打版本首行（审计要的 `cmp=0` 原先不可满足，03/cpulimit 因此六轮逐字相同）、快照带上本轮闸门原文、`max_single_function_share` 容差改成相对 1e-3 |
| `loom-20261129-5` | 每轮一次「认真读者」盲测（一次就是一个完整解题过程） | 取消。难度不设门槛、不实测，只要求尽量难；保留的是「题面不许把答案送出去」这条有效性检查 |
| `loom-20261129-6` | 判决方只拿到几行路径，作者的回应原文从没进过它的上下文 | 闸门 `FAIL/WARN` 原文与作者的逐条回应都**内联**进判决方的提示词 |

## 一条机器查不出来的坑：同一条臂两个名字

`ADAPTER.toml [existence].arms` 和 `quality.toml` 的必挂臂表是两张独立的表，名字不一致时
**包得同时挂两条字面同名的臂才过得去**。实测代价：09/wolfcw__libfaketime 05:44
`OFFICIAL FAIL EXPECTED.json 里没有存在性臂 fingerprint` → 06:44 PASS，一小时只为补一条空臂；
09 那一处的三个名字是 `fingerprint`（ADAPTER.toml）/ `fingerprint-gated`（quality.toml + 骨架）/
`fingerprint-env`（JUDGING.md），已于 `loom-20261129-9` 对齐。

**这条没有机器闸门**，而且我试过两种都不成立：按「名字加后缀 = 同一概念」去卡会误伤
`solution` vs `solution-alt`、`wrapper` vs `wrapper-planted`、`still-old` vs `still-old-renamed`、
`solution` vs `solution-blind` 四对**故意的**不同臂；按「存在性臂必须在 JUDGING.md 出现」去卡，
今天十个类里有一半不成立。所以新增存在性臂时**人工核对三处名字**：`ADAPTER.toml`、
`quality.toml`、`arms/` 骨架目录；JUDGING.md 的臂表也要用同一个名字（作者读的是它）。

## 两条收敛规则（2026-11-29 起生效）

1. **打回按性质写，不按实例写。** 实测 06/arx 同一个洞被堵四遍（目录名 → 扩展名 → 候选可控输入）、
   同一条臂被要求三遍，12 个候选轮 0 个题包。每条必修要给出「性质 + 我命中的实例 + 怎么验证性质 + 同族变体不再单独打回」。
2. **一轮最多 3 条必修，`request` ≤ 4 KB（硬上限）。** 第 4 条起进建议；协调方的活写进 `COORD-NOTE.md`，不进必修。
   **装不下时砍 SHOULD-FIX，绝不把阻断缺陷降级**（issue #151：一条「与实测相反的自述」被降进 SHOULD-FIX，而那一档不判 REVISE）。另：不要逐字节逼近 4096 —— 实测三轮整轮花在 `wc -c` 上。

## 作者侧的硬要求

**逐条回应每个必修编号各占一行**，行首是 `RESOLVED` / `DISPUTED` / `PARTIAL` / `COULD_NOT_SETTLE` 之一。
实测 arx 的 8 轮报告里这四个词一条都没出现 —— 判决方只能从产物里猜「上一条修没修」，猜不出来就再打回一次。

## 臂的证据改由引擎写（`loom-20261129-13`）

**症状**：一轮跑**两遍**全量臂。闸门带 `--out` 跑一遍（结果进 `gates/`），作者不带 `--out`
再跑一遍才能把 `evidence/arms.json` 写进包，还要手工 `cp evidence/arms/arms.json evidence/arms.json`。

**实测代价**：10/tamasfe__aide-smoke 的 i8 轮，1.9 小时墙钟里工具占 50%，其中
2006.6s + 982.6s + 248.5s = **54 分钟是三次跑臂**；10/steinbergmedia__vstgui 整条线
58.7 小时 / 30 轮，工具 17.5 小时，单笔最慢 5517 秒（92 分钟）也是跑臂。

**根因不是 agent 不听话**：闸门顺序是 `pkg → arms`，而有些类的 `pkg` 闸门以 FAIL 级要求
`evidence/arms.json`。作者那一遍删不掉。

**现在的分工**：臂闸门加 `--evidence` 并**提到 `pkg` 门之前**，同一次的结果同时写进
`pkg/evidence/arms/` 和 `evidence/arms.json`。**臂 → 引擎写，泄漏扫描 → 作者写。**

- 复核/审计方：**不要**再把「作者没写 `evidence/arms.json`」当必修 —— 那是引擎的活了。
  臂的原文照旧读 `gates/iN-arms.txt`。
- 留下的那一遍是引擎的**独立进程**，所以没有违反「判定不许自报」。
- `--runs 3` 保留：这是唯一一遍了，确定性必须真跑。
