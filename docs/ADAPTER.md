# 适配器接口

一类任务 = 一个适配器目录。引擎从 `ADAPTER.toml` 读到它需要知道的全部，别的一概不知道。

这份接口就是论文 §3.5 的五部分，一一对应：

| §3.5 | 槽位 | 是什么 |
|---|---|---|
| 1 候选设计提示 | `prompts/candidate/{AUTHOR,REVIEWER}.md` | 期望的任务形态、难度从哪来、题面能公开什么、不能泄露什么 |
| 2 实现与审修提示 | `prompts/implement/{AUTHOR,AUDITOR}.md` | 前后状态怎么构造、参考解要达到什么、审修查什么 |
| 3 验证规格 | `[[gates.*]]` + `[existence]` + `grade/` | 判定语义、隐藏判据形态、存在性证明 |
| 4 环境要求 | `[env]` + `env/` | 在超集镜像内离线、确定地判定需要什么 |
| 5 交付视图与评测策略 | `[delivery]` + `[rollout]` | 交付目录里还要放什么、每题尝试几次、记哪些元数据 |

## ADAPTER.toml

### 身份

```toml
id = "04-program-rebuild"      # 目录名，也是事件日志里的名字
category = "程序重建"
anchor = "ProgramBench"        # 锚定的公开基准；没有就写 "无"
outcome = "可构建的源码"       # 解题者交回来的东西
judge = "continuous"           # binary | continuous，决定头条分怎么聚合
```

### `[material]` 一条线被交到手里的原料

```toml
kind = "superset_image"        # superset_image | checkout
image_tag = "{loom_org}-src/{repo_lower}:v1"
queue = "queue.txt"            # 一行一个仓，`#` 注释
```

### `[artifact]` 两个阶段各自的产物位置

引擎只负责拷贝、快照、把路径告诉 agent；它不打开这些文件。

```toml
candidate = "out/candidate.json"   # 相对线的 work/
candidate_dir = "out"              # 快照这个目录
package = "out/pkg"
```

### `[report]` 报告口令

作者最后一条消息里必须出现这些字。没有报告的轮次不算一轮——闸门全绿也会被标 `NO_REPORT`。

```toml
candidate = "CANDIDATE REPORT"
implement = "IMPLEMENT REPORT"
```

### `[prompts]` 六份提示词

`standing` 是常设规则，每一轮都会被追加到轮次输入末尾（它要点名这一类自己的闸门，所以归适配器）。
`superdoc` 是 agent 唯一权威输入，要求全文必读。

### `[[gates.candidate]]` / `[[gates.implement]]` 闸门

按声明顺序跑在作者轮之后。

```toml
[[gates.implement]]
name = "arms"
cmd = "bash {adapter}/arms/arms.sh {pkg} --out {gatedir}/{tag}-arms"
json = "{gatedir}/{tag}-arms/arms.json"   # 原样转给审计方
pass_re = "verdict=PASS"
required = false                          # 可选：FAIL 只标注不拦（例如依赖已退役镜像的扫描）
fix = "{py} {adapter}/gate/fix_prompt.py {gatedir}/{tag}-schema.json"   # 可选：自纠正
```

占位符：`{py} {adapter} {core} {line} {work} {cand} {pkg} {gatedir} {tag} {loom_org} {repo} {repo_lower}`。

**`fix` 的协议**：闸门 FAIL 时，`fix` 命令把一份纠正提示写到 stdout；引擎把它喂给**同一个作者会话**，
再重跑这个闸门，最多 `LOOM_FIX_MAX` 次（默认 0 = 不自纠）。RepoQA 的引用自纠正就是这个形状，
它当初是硬编码在轮次脚本里的——引擎支持它，于是轮次脚本不必再分叉。

### `[existence]` 存在性证明

```toml
arms = ["oracle", "dummy", "wrapper", "cheat"]
expect = { oracle = 1.0, dummy = 0.0, wrapper = 0.0, cheat = 0.0 }
determinism_runs = 3
```

至少两臂：参考解必过、某种不劳而获必挂。`oracle=1.0` 单独成立说明不了任何事——这是从一次
「oracle 满分、作弊臂也满分」里学来的（见 `pb-reference-outside-workspace-wrapper-hole`）。
每类自己决定还要挂哪些臂：重构类要「行为保持但结构没改」必挂，测试工程类要「变异体不被拒绝」必挂，
性能类要「计数器没降但功能对」必挂。

### `[grade]` / `[env]` / `[delivery]` / `[rollout]`

分别是：独立判分器（不复用官方 harness，因为要能在交付前自己量）、离线与身份约束、
交付目录形状与冻结清单、每题尝试次数。

## 验收标记（引擎的，不是适配器的）

每类任务的收敛方式相同，所以标记名固定：

- 候选复核：`review/d<K>-CONVERGED` / `-REVISE` / `-ABANDON` 三选一
- 实现审计：`review/i<N>-READY` / `-REVISE` 二选一

没有标记 = 这一轮没发生，调度器会重新派。

## 新开一类要做的六件事

1. `cp -r adapters/TEMPLATE adapters/NN-slug`，填 `ADAPTER.toml` 的身份与五个槽位。
2. 写 `prompts/` 四份 + `STANDING.md` + `docs/SUPERDOC.md`。（267 行量级，但这是最后一步才定稿的东西。）
3. 填 `quality.toml`：这一类的门槛表。**这是绝大部分差异的所在**——九类的闸门命令逐字相同，
   区别全在这张表的数字和 `[existence]` 的臂名单里。
4. 写 `arms/arms.sh`：按 `[existence]` 跑每一臂，输出 `arms.json` 和一行 `verdict=PASS|FAIL`。
   这是九类唯一还各写一份的脚本（85–340 行）。
5. 闸门**直接用 `core/tools/` 的那几支**：`check_candidate.py`、`run_arms.py`、`check_delivery.py`、
   `leakscan.sh`、`official_precheck.sh`、`official_rollout.sh`，都带 `--quality {adapter}/quality.toml`。
   十类里只有 `04-program-rebuild` 自带 `gate/`、`grade/`、`env/`、`delivery/`——它是从前身项目整段搬
   进来的，而且每一处偏离都有实测事故背书（见它 `ADAPTER.toml` 的注释）。**不要照它的样子开新类。**
   真遇到共用的那支判不了的情况，先问是不是门槛表没表达清楚；确实要自带，就在 `ADAPTER.toml` 里
   把「为什么」和那次实测写在字段旁边——这个仓的规矩是偏离要带证据，不是偏离不许有。
6. `python3 tools/check_adapter.py adapters/NN-slug` 要 OVERALL PASS，然后 `core/` 一行都不用动。

第 6 条是这套东西的全部意义。如果为了接新一类而改了 `core/`，那就是接口漏了一个槽位，补槽位，
不要改引擎——三条产线各自改引擎，就是现在要收敛的原因。

## 接新一类前先读这三条（04 用五次实测换来的）

这三条都不是设计洁癖，是 `04-program-rebuild` 在生产里真撞过、并且**都以「看起来跑过了」的形态出现**
的坑。它们对十类通用，所以从那一类的注释里提到这里。

**一、脚本 `source` 一个不存在的文件，会继续跑并且照样打 PASS。**
04 的 `load_superset.sh` 原先 `. ` 同目录的 `env.sh`，而那个文件在引擎里、不在适配器里。
`.` 失败之后脚本没有 `set -e`，于是它用**调用方继承来的环境**跑完，判决是 PASS；
唯一的线索是闸门输出第一行一句 `No such file or directory`，很容易被当成噪声
（2026-11-28，04/primes i4 审计才发现）。**自带脚本一律 `set -eu`，并且 `source` 的路径要能
在「不经 run_gates.sh 直接跑」时也成立。**

**二、环里的判据必须和交付时的判据是同一套。**
04 为同一件事付过两次代价。第一次是臂名单，第二次是：环内的臂走这一类自带的评测器，
那条路上候选文件没有读权限，于是脚本型的作弊臂一跑就是 `Permission denied`——
`read-hidden` 和 `cheat` 在环里拿 0 分**是因为根本没跑起来，不是因为偷不到**。
一道环内全绿、审计 READY 的题，到交付门才发现这两条臂都是 1.0。
**凡是环里和交付时跑在不同路径上的检查，都要问一句「它在环里真的跑起来了吗」。**

**三、自己那套闸门全绿，不等于统一格式也绿。**
04 前 21 个包是「原生闸门全绿 → 交付」，统一格式的检查靠人事后手跑；真跑的时候
8 个包一起 FAIL（任务镜像没记自己是从哪个超集派生的）。所以现在 `selftest_adapter.py`
要求：**一个类别无论有多少自己的原生闸门，至少要有一条闸门跑 `core/tools/check_delivery.py`。**
