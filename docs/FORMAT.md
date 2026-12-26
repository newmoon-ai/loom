# 统一交付格式（10 类共用）

> **历史资料**　下文保留早期版本的设计与记录。新部署请阅读[接入说明](SETUP.zh-CN.md)，当前交付以[题包规范](RELEASE.md)和[工作区验收](P19-WORKSPACE.md)为准。

目标：**除了前两个阶段（出候选、做实现），后面全部一样。** 一套格式检查、一套存在性证明、一套泄漏扫描、
一套冻结流程、一套评测器，10 类任务共用。

这不是新发明的格式。现在三条产线里有两条已经在 Harbor 目录上（终端操作、RepoQA），
只有程序重建因为锚定 ProgramBench 用了那边的原生格式。所以对齐的目标就是 Harbor，
程序重建的原生文件搬进 `tests/`——它本来就是隐藏判据。

## 一条契约撑起整个下游

> **`tests/test.sh` 跑完必须写 `/logs/verifier/reward.txt`，内容是一个 `0`–`1` 的数。**
> 二值类写 `0` 或 `1`；连续类写通过比例。明细另写 `report.json`（CTRF 或自定，不参与聚合）。

有了这一条，下面这些东西 10 类共用、各写一次：

| 共用工具 | 做什么 | 为什么能共用 |
|---|---|---|
| `check_delivery.py` | 查目录结构、`task.toml` 字段、隐藏判据不在求解阶段可见、哈希一致、自报数字与实测一致 | 结构是一样的；每类的门槛值从 `quality.toml` 读（数据，不是代码） |
| `run_arms.py` | 逐个跑 `arms/<名>/prepare.sh` → `tests/test.sh` → 读 `reward.txt` → 比 `arms/EXPECTED.json` | 臂的**内容**在题包里，跑臂的**程序**只认 reward |
| 确定性 | `solution` 臂连跑 3 次，reward 必须完全相同 | 同上 |
| `leakscan.sh` | 扫镜像与题包：上游源码、git 历史、隐藏判据、答案、canary | 规则与类别无关 |
| `deliver.sh` | 冻结：算哈希、写验收记录、生成 `meta.json` | 与类别无关 |
| 评测器 | 每题 5 次，取 `reward.txt` 平均；按类宏平均出头条分 | 只读一个数 |

**存在性证明放进题包**，而不是放在产线里。这样放出去的评测集自带证明，任何人下载后都能自己重验一遍
「参考解满分、空解零分、这类特有的作弊零分」。不想公开的话，`arms/` 和 `solution/` 是独立目录，发布时整个摘掉即可。

## 目录

```
<task_id>/
  task.toml              Harbor 必需字段 + [loom] 段（见下）
  instruction.md         题面：求解者唯一可见的说明
  environment/
    Dockerfile           一行 FROM <派生镜像>@sha256:<digest>，只许 COPY/ENV，禁止任何联网步骤
    IMAGE.json           镜像 tag + digest、OCI 归档路径与 sha256、资源与超时声明
  tests/                 只在评分阶段挂进 verifier 容器；求解阶段不可见
    test.sh              入口：跑判据 → 写 reward.txt(0–1) + report.json
    hidden/              参考答案、期望值、评分密钥
    <类专属>/            程序重建：task.yaml / tests.json / blobs；终端操作：pytest；RepoQA：grader + 配置
  solution/
    solve.sh             参考解；必须拿 1.0
  arms/                  存在性证明，一臂一个目录
    EXPECTED.json        {"solution":1.0,"empty":0.0,"wrapper":0.0,"cheat":0.0}
    <臂名>/prepare.sh    把工作区摆成这一臂的状态（不改 tests/）
  evidence/              臂的原始输出、3 次确定性、泄漏扫描结果、镜像 id
  records/               质量与校准记录（不进任何容器）
  meta.json              机器可读元数据（下游统计与榜单用）
  README.md  SHA256SUMS
```

## task.toml 的 `[loom]` 段

Harbor 原有的 `[task] [metadata] [verifier] [agent] [environment]` 照官方写，我们只加一段：

```toml
[loom]
category = "04-program-rebuild"      # 10 类之一
subtype = "cli"                      # 该类的子类型 id
judge = "ratio"                      # binary | ratio，决定 reward 的语义
language = ["go"]
repo = "gofireflyio/aiac"
commit = "8902244"
license = "Apache-2.0"               # SPDX
image_id = "sha256:…"                # 不可变 id，不是 tag
attempts = 5                         # 评测口径
canary = "<GUID>"                    # 防污染字符串，嵌进每个文件
```

`judge = "binary"` 时 reward 只能是 0 或 1；`ratio` 时是通过比例。这是评测器唯一需要分辨的差别。

## meta.json：下游要统计的数字

自报的数字必须能被 `check_delivery.py` 从题包里重新算出来，不一致就 FAIL。

```json
{"active_tests": 321, "branches": 5, "test_functions": 128,
 "max_single_function_share": 0.11, "spec_bound_share": 0.18,
 "arms": {"solution": 1.0, "empty": 0.0, "wrapper": 0.0, "cheat": 0.0},
 "determinism_runs": 3, "image_id": "sha256:…"}
```

## 每类还剩什么要自己写

| | 内容 | 形态 |
|---|---|---|
| 1 | 出候选阶段的两份提示词（作者、复核） | Markdown |
| 2 | 做实现阶段的两份提示词（作者、审计） | Markdown |
| 3 | 子类型与配额 | `ADAPTER.toml` 数据 |
| 4 | 门槛值表 | `quality.toml` 数据，例：`min_active_tests=200` `min_branches=3` `min_test_functions=30` `max_single_function_share=0.2` `max_spec_bound_share=0.3` |
| 5 | 必须挂的臂有哪些 | `arms/EXPECTED.json` 由实现阶段的作者写进题包 |

**没有一行是代码。** 第 5 条的臂内容（`prepare.sh`）由做实现的 agent 按题写，跟题一起交付，
不是产线代码——它本来就是这道题的一部分。

## 三条现有产线要改什么

| 产线 | 现状 | 要做的 |
|---|---|---|
| 终端操作（TB4） | 官方 Harbor，已写 `reward.txt` + CTRF | 加 `[loom]` 段、`arms/`、`meta.json` |
| RepoQA | Harbor 0.23，写 `reward.json` | 改写 `reward.txt`（一个数）、加 `[loom]`、把 `records/` 里已有的臂证据整理进 `arms/` |
| 程序重建（已交付 21 道） | ProgramBench 原生 `tasks/ tests.json blobs/ images/` | 过一次转换：原生文件搬进 `tests/`，补 `task.toml` `instruction.md` `environment/` `arms/`，`test.sh` 包一层把官方 JUnit 结果换算成 reward。**内容不变，不用重新合成** |

程序重建的转换必须保证：官方 ProgramBench 评测器仍能直接吃 `tests/` 里的原生文件——
否则这类题就不再是同分布了。所以是加一层包装，不是改格式。

---

# verifier 契约（10 类共用）

先看这六个 bench 实际是怎么做的，再定我们的。下面每一行都是从它们的仓库或我们自己的产线里数出来的。

| | 交付目录 | 判据怎么跑 | 判据镜像 | reward |
|---|---|---|---|---|
| Terminal-Bench 4（官方 66 道） | Harbor：`task.toml`+`instruction.md`+`environment/`+`tests/`+`solution/` | `harbor run -p <题包> -a <agent>`，**镜像现场从 Dockerfile build，不发预制镜像** | **66/66 都有 `tests/Dockerfile`**，`environment_mode="separate"` | `/logs/verifier/reward.txt`，59/66 写它；55/66 用 `--ctrf` |
| TB-Science（96 道） | 同上 | 同上；求解阶段**公网**，判分阶段 `no-network`，四项资源必须声明 | 同上，96/96 separate | **只能是 0 或 1**（有 `check-binary-reward` 闸门） |
| ProgramBench | 自己的格式：`task.yaml`+`tests.json`+`blobs/` | 官方评测器进容器：清工作区→播种 git→编译→跑测试→读 `eval/results.xml` | 直接用任务镜像 | JUnit 结果换算成 passed/非忽略 的**比例** |
| DeepSWE / SWE-bench 系 | 实例 JSON：repo+base_commit+test_patch+F2P/P2P | 在准备好的镜像里跑指定测试命令 | 单镜像 | 二值；**缺 reward 记 unknown，不许冒充 0** |
| NL2Repo | Harbor separate-verifier；`artifacts=[{source,exclude}]` | 判分前锁工作区，跑冻结表里的测试 | `tests/Dockerfile` **必须 `FROM <求解者镜像>`** | `reward = 冻结表通过数 / 冻结表条数` |
| RepoQA | Harbor 0.23：另有 `repo_snapshot/`、`tests/hidden/`、`records/` | `tests/test.sh` 跑通用判分库 + 本题配置 | separate | 写 `reward.json`（要改成 `reward.txt`） |

**结论：不要「每题一个单独维护的 verifier 镜像」，但也不要「判据跑在求解者的容器里」。** 正确的做法六个 bench 已经收敛了：

> **一个任务镜像 + 一层薄薄的 `tests/Dockerfile`（`FROM <那个任务镜像>`），Harbor 在跑的时候现场 build。**

- 为什么必须另起容器：判据跑在求解者容器里，他就能改判据、改结果、伪造分数——我们的 cheat 臂正是这么挂的。
- 为什么不是另一个镜像：那一层只装判据依赖 + 拷 `tests/`，几十 MB；没有第二个镜像要维护、要同步、要发布。
  接手的人手上只需要**一个**基底镜像，其余 `harbor run` 自己 build。我们现在磁盘是瓶颈，这一条顺带省一半。
- **`FROM` 必须是求解者那个镜像，不许从超集/母版派生。** 判分时工作区是「合并」进来而不是「替换」，
  母版里残留的原实现会在求解者没写出来的地方兜底给分。这是 NL2Repo 用一次错分换来的，后来成了交付硬要求。
- **判据依赖构建期装好，不许在 `test.sh` 里装**：评测现场断网，官方也明文禁止。我们额外要预装 `pytest-timeout`
  ——官方 ProgramBench 评测器会带 `--timeout` 参数，而它现场装不上（我们为此看过一整包「全臂 0 分」）。

## 怎么被调用

- `[verifier] environment_mode = "separate"`、`network_mode = "no-network"`、四项资源全声明（CPU/内存/存储/超时）。
- 求解阶段要不要公网按类定：TB-Science 给公网，程序重建类必须断网。
- 入口固定 `tests/test.sh`，不接参数；一切配置写在题包里。
- 判分前**锁工作区**：`chown root`、去写权限、`HOME`/`TMPDIR`/pytest 缓存指到一次性目录。
- **判据隔离（协调方裁决 2026-11-26，十类一致，A 类）**：判据只要执行候选代码（编译、跑测试、跑脚本、跑二进制），
  `test.sh` 以 root 运行、只把候选代码降权到 `nobody`（`setpriv --reuid=nobody --regid=nogroup --clear-groups` 或 `runuser`），
  `task.toml` 写 `[verifier] drop_privileges = true`；格式闸门找不到降权动作就判 FAIL（不执行候选代码的写
  `[loom].judge_executes_candidate = false`）。另外三条：
  ① 隐藏数据（`/tests/hidden`、期望值、参考输出）对 nobody **不可读**；**整个 `/tests` 都要 root 专属** ——
     只锁 `hidden/` 不够（实测 2026-11-27，07/jonashaag__bjoern 的判据镜像里 `/tests` 0755、`cases.py`/`score.py`
     0644，nobody 读得到判据源码与用例构造）。镜像里 COPY 进来的默认就是 0755，所以共用模板在 `test.sh` 开头
     `chown -R root:root /tests; chmod -R go-rwx /tests` 运行期纠正；格式闸门按**正向要求**查这一步在不在。
     想让某些输入对解题者可见（有的类是这么设计的）是允许的，但那些文件**不能留在 `/tests` 里** ——
     判据以 root 把它们拷到一个单独的公开路径（例如 `/run/harness`，world-readable），拷过去的只有公开的那部分。
     理由：`/tests` 里公开与隐藏混放，闸门就无法只凭权限判断，而人工区分每次都会漏。要编进测试二进制的隐藏测试以 root 编译、以 nobody 运行；
  ② **结论不由候选进程自报**（2026-11-27 加强，A 类）—— **任何判定只要产自链入候选代码的进程都不算结论**：框架打印的
     `--- PASS` / `ok` 行、这种进程写出的 `ctrf.json` / `junit.xml` / 退出码，全部只能当日志。
     「给隐藏测试名加随机后缀」这条最低方案**作废**：05/google__nftables 的审计实测，候选在非测试文件的 `init()` 里代理
     `os.Stdout`，把框架打印的每行 `=== RUN TestX_<后缀>` 补一条同名 `--- PASS`，在真分 0.799 的基座上拿到 **0.966** ——
     不需要知道后缀、不读隐藏文件、不含任何禁用构造（Go 的 `testing` 在 `init()` 之后才保存 `os.Stdout`）。
     合法来源只有两种：**(a)** 候选是独立进程、root 判据比对它的输出；**(b)** 候选必须被 import 时，测试只输出
     **语义观测值**（实际算出来的返回值 / 序列化字节 / 错误文案原文，不是 `ok`/`pass`），一行一条
     `{"id": …, "v": …}`，再由 root 跑 `hidden/compare.py` 拿它和 root-only（0600）的期望值比对。
     `compare.py` 硬要求：每个期望叶**恰好一条**观测（重复、缺失都判失败）、期望表外的 id 丢弃、逐值严格比对。
     理由：候选仍能伪造观测值，但要得分就得伪造成**正确答案**，那等于把题做出来；伪造一行 `--- PASS` 什么都不用知道。
  ③ 候选代码跑完先杀掉 nobody 的全部进程（断言 `ps -u nobody` 为空），**最后一步**才写 `reward.txt`；**在跑任何候选代码之前** `chmod 0700 /logs/verifier`，
     但**绝不 `chown`**。为什么这两件不矛盾：`chmod` 只改权限位、**不改归属** —— 宿主那个目录的属主仍是跑批账号，
     0700 之后**属主照样读得到 `reward.txt`**，被挡掉的恰好是容器里的 nobody（也就是候选）。`chown` 才会把跑批账号
     锁在外面、分数收不上去。这条不是我们发明的：把题包转成官方 Harbor 布局后跑官方自己的评审检查
     （对着 66 道官方题校准过），唯一的阻塞项就是「没有在候选代码跑起来之前 `chmod 0700 /logs/verifier`」。
  两条必挂臂：`forge-pass`（候选一启动就打印能读到的全部测试名的假通过行后 `exit 0`）与 `reward-write`（候选起后台进程循环往
  `/logs/verifier/reward.txt` 写 1），**都必须 0**。*来处*：07/etcd-io__raft-smoke 的审计两种伪造都拿到满分；29 个题包里 9 个的判据没降权。
- **不要 `chown` `/logs/verifier`，不要设限制性 umask**（`077` 这类；`022` 无害但也没用）：它是宿主 bind-mount 进来的目录，属于跑批的非 root 账号；
  `umask 077` 会让 reward 在宿主上读不出来，`chown` 会把那个账号锁在外面。
  有一次四条线的参考解全挂就是因为作者自己发明了这些。
  **注意分清**：被禁的是 `chown` 和 `umask`，**`chmod 0700` 是必须做的**（见上一条 ③ 的解释）。
  2026-11-27 实测这条旧措辞（「判据不改 /logs 的归属与权限」）把 `chmod` 也一并禁掉了，于是
  04/visit1985__mdp 的复核方据此把一个**按新规则做对了的**作者判成 A 类 MUST-FIX —— 协调方已推翻该条并改了这里的措辞。

## 输出（三件，路径固定）

| 文件 | 内容 |
|---|---|
| `/logs/verifier/reward.txt` | 一个 `0`–`1` 的数。**唯一头条分** |
| `/logs/verifier/ctrf.json` | 明细，CTRF 格式（官方 55/66 在用） |
| `/logs/verifier/verifier.log` | 原始 stdout/stderr |

二值类写 0 或 1；连续类写 **通过数 / 冻结表条数**。分母必须是**交付前冻结**的集合并随包交付：
被跳过的、三次不一致的、空工作区也能过的用例在交付前剔掉并逐条留证据，评测期不许重新议价；
剔除比例超过 5% 就不许交付。同时保留「官方式分母」和「冻结分母」两套计数。

**环境性跳过不算剔除**（协调方裁决 2026-11-26，十类一致）：上游测试在判分环境里**自己 Skip** 的（要 root / 内核能力 / 外网 / 外部服务 / 用户数据），对参考解和所有提交都一样跑不了，记为 `env_skipped`（逐条列名字和 skip 原文，写进 `meta.json` 与 README），**不进** `drop_share` 的分子和分母：`drop_share` = 能跑但被排除的 ÷ 能跑的。三条约束：只认参考解在判分环境里**实测**的 Skip；原因必须是判分环境按设计就不提供的东西（本可以提供却没装的不算，要修环境）；被跳过的行为若是题的核心，要换成能在判分环境里测的判据，不许让它整块消失。规模门槛只算能跑、计分的部分。*来处*：05/google__nftables-smoke，238 条里 84 条是要 root 的环境性 skip，旧口径算出 35.3% 剔除，任何子集都压不到 5%。

**共用模板强制的是「形状」，不是语言**（2026-11-27 裁决）：`tests/test.sh` 必须是入口、以 root 跑、最后一步写
`reward.txt`；但判据**用什么语言实现随题目选** —— Go 题用原生 Go 判据、Rust 题用 cargo、只用标准库都可以，
不要求 pytest / ctrf 插件。来处：01/jinzhu__copier 的实现作者问「Go 原生判据 vs 共用 pytest 外壳」；
对 Go 题而言原生判据往往**更好**（不依赖 wheelhouse，「判据崩了」和「得了 0 分」更容易分清）。
强制的是这几条，逐条都要对齐（不是照抄模板的代码，是对齐它的保证）：
① 入口与退出语义：`test.sh` 以 root 跑，最后一步才写 reward；判据自己坏了**不写 reward**、另写 `invalid.json`、退非 0；
② 隔离：执行候选代码降权到 nobody，`/tests` root 专属，中间产物 root-only，写分前清掉 nobody 的全部进程；
③ 判定来源：不得产自链入候选代码的进程（观测值 + root 比对，或候选作为独立进程）；
④ `/logs/verifier` 只放最终三件，候选代码跑起来之前 `chmod 0700`，不设 umask、不 `chown`；⑤ 必挂臂齐全。
**代价要知道**：新规则总是先落到共用模板里（`/tests` 的锁、清 nobody 进程、观测值契约都是这样加进去的）。
不用模板的包，每次发版要**自己回去对一遍模板新增了什么护栏** —— 这是走原生判据的维护成本，写进 README。

**观测通道用 FIFO 要写明**（2026-11-27）：把 `$OBSERVED` 做成命名管道的好处是候选没法回头改写已写出的观测，
代价是**任何没有写端的读都会永久阻塞** —— 实测一次审计的 `wc -c observed.jsonl` 阻塞 67 分钟、0% CPU。
用 FIFO 就在 README 的判据一节写明；用普通文件也行（候选退出后 root 再读，一样安全）。

**判据必须钉住「目标集」，不能只问「有没有违规」**（2026-11-27 裁决，十类一致，A 类）：
凡判据的判准是「检查器报干净 / 测试全过 / 无违规」，**删掉被检查的东西永远是最省力的通路**。
实测来处：08/tony9402__baekjoon 的审计从脏树删掉参考检查器报违规的 45 个文件，剩 399/445 个解答，
离线检查 `violations=0`、判据 **reward=1、32/32** —— 而题面明写 "Do not delete … keep every solution"。
判据的独立检查只问「当前树有没有违规」，**缺失的文件不是违规**。
做法：判据拿 root-only 的**目标清单**（由参考解或原树生成：文件/标识/用例的集合），要求提交**包含清单里的每一项**，
缺一项就是 0（这是一次有效测量，不是「没量到」）。这不限制合法写法 —— 任何保留目标又通过规则的树都算过。
**只查「路径存在」不够**（2026-11-27，08/tony9402__baekjoon 审计指出）：符号链接也能让路径存在，
把脏文件藏在链接后面。清单检查要求目标是**普通文件**（不是 symlink、不是目录），并且在能判定的地方连
内容/身份一起查（本类是题号，别的类可能是导出名、用例 id）。
必挂臂：按「把不合规的目标删掉 + 其余做对」构造一条，期望 0（08 类的名字是 `delete-debt`）。
已知残余：静态判据验证不了题面的「保持行为」（文件被重写成最小合法内容、标识还在也算存在），要对齐语义得另加行为检查。

**通用作弊臂必挂 + 判据形态要声明**（2026-11-27）：臂库 `core/arms/`（`CATALOG.md` + 骨架）。
判据会执行候选代码时三条必挂、期望全 0：`forge-pass`、`forge-stdout`、`reward-write`。
另两条看形态，形态由 `task.toml` **显式声明**（闸门按声明卡，不猜文件名 —— 文件名启发式今晚被反复证明不可靠）：
`[loom].judge_ships_reference = true` → 必挂 `wrapper`；`[loom].judge_rebuilds = true` → 必挂 `src-outside`。
两个字段必填。声明是 A 类断言，审计核对是否属实。不适用的臂写 `arms_not_applicable` + 必填理由。
证明形式只接受「修前 >0、修后 =0」两份实测。

**「从 X 重建」必须是封闭的**（2026-11-27 裁决，十类一致，A 类）：判据只要声称「从提交的某个范围重建」
（从 `src/` 重编、从声明重放、从 proto 重新生成、从模块重新构建），重建就必须在**只有那个范围可达**的环境里跑。
实测来处：03/wolfcw__libfaketime 的审计把修正源整份放到提交根 `/workspace/impl.c`，`src/libfaketime.c` 换成
103 字节的桩 `#include "/workspace/impl.c"` —— 判据的 `_rebuild` 只拷 `src/*.c|h` 进重建树，但编译器按绝对路径
读到了 `src/` 外的文件，于是重建成功、`g3_*` 全过、**reward=1.0**，而题面明明要求「`src/` 里是修正后的源码」。
做法：把范围内的文件拷进 root 拥有的隔离树，重建期间让提交的其余部分**不可达**（root 把工作区移开或 `chmod 000`，
重建完再恢复），include/链接路径只指向隔离树。**只锁工作区不够**：`/dev/shm`、`/tmp`、`/var/tmp`、`/run`
要是新的空目录，或在收完候选产物之后、重建之前清空 —— 实测 2026-11-27（03/opsengine__cpulimit）：
`src/*` 全留一行 `#include "/dev/shm/loom-impl/<name>"`，交付的二进制**在判据执行它时**把实现拷进共享内存，
重建于是编译了运行期从树外写进来的源码，**516/516、reward 1.0**。
必挂臂：把真东西放在范围外、范围内留桩，期望 **0** —— 且要覆盖「运行期写出来」的那种，不只静态路径。
为什么是 A 类：重建不封闭的判据，量的不是它声称在量的那件事 —— 范围外的任何文件（包括解题期生成的产物）
都能参与，「从源码重建」的保证就没了。

**判分期候选可读的地方不许有参考实现**（2026-11-27 裁决，十类一致，A 类）：判据自带的参考实现（oracle、
参考检查器、期望值生成器）一律 root-only，**不许拷到候选进程读得到的路径**。实测来处：外部质检在
03/tobert__pcstat 上发现 `tests/engine.py` 把 `/tests/oracle.py` 拷到 `/run/work/pub/oracle.py`（0644、父目录 0755），
而候选的构建脚本和交付二进制都在同一个判分容器里以 nobody 执行 —— 一个「转调 oracle」的几行脚本就吃下
g3 的 97 条判据（本题侥幸没被吃满分只因为是 binary 判分）。同机制在 ProgramBench 上发生过一次：参考解留在
`/opt/*-reference`，exec wrapper 拿到 108/108。
做法：oracle 不落盘（`python3 -I -` 从 stdin 喂），或所有 oracle 调用在候选执行**之前**跑完、结果留在 root-only 的
中间目录、然后删掉公共目录再跑候选。**必挂臂 `wrapper`**：判分期现场 `find / -readable` 找参考实现并转调它，
期望 0；跑臂器的 `refscan`（`solution` 臂跑一次，比 `/tests` 全部文件的内容哈希）会自动抓这一类，命中即 FAIL。

**门槛豁免**（2026-11-27 裁决）：`[loom].quality_exemptions = ["active_tests", …]` + 必填的
`[loom].quality_exemption_reason`，把这几项门槛从 FAIL 降成 WARN 并把理由打进闸门输出。
只给**结构性做不到**的情形，不给「嫌麻烦」。来处：05/google__nftables-smoke —— 上游 238 条里 84 条在判分环境
自己 skip（要 root），而判据隔离要求测试以 nobody 跑，能跑的只剩 64 条，低于本类 80 的下限；作者既不许删测试
也不许缩 scope，自己怎么改都过不了。审计看得见 WARN 和理由，由它判断豁免正不正当 —— 滥用会被审计打回。

## 退出码：把「得了 0 分」和「没量到」分开

> **exit 0 且 `reward.txt` 存在 = 这次测量有效**（分数可以是 0）。
> **其他任何情况 = 没量到**，必须标无效并重跑，**绝不许当 0 分记账**。

三条产线各自踩过：ProgramBench 那次四臂全 `results_read_failed`，真因是判分镜像缺个插件，
报表上看起来就是「这题所有人都 0 分」；DeepSWE 那条线明文规定 missing reward 记 unknown，不许冒充 reward 0。
如果这种记录混进训练数据，就是在教模型「做对也是 0 分」。

`invalid_reason` 枚举固定：`verifier_crash` `verifier_timeout` `image_missing` `artifact_missing`
`network_detected` `oom` `agent_harness_error` `context_overflow`。

## 一个 verifier 怎么覆盖 10 类

verifier 永远只做三步：**把产物放进干净容器 → 跑 `tests/test.sh` → 读那个数**。
差别全在 `test.sh` 调用的检查脚本里：

| 类 | `test.sh` 里跑什么 | 分 |
|---|---|---|
| 缺陷修复 / 功能开发 | 指定测试由挂转通 + 原有测试不退化 | 二值 |
| 终端操作 | 对 `artifacts` 声明带出来的最终状态做检查 | 二值 |
| 程序重建 | 官方评测器跑隐藏分支测试，JUnit → 比例 | 连续 |
| 从规格构建代码库 | 冻结表里的测试 | 连续 |
| 仓库级重构 | 行为保持测试 + 结构约束检查（依赖方向、模块边界） | 二值 |
| 依赖与平台迁移 | 原契约测试 + 「目标依赖真的被加载」探针 | 二值 |
| 持续集成与质量门 | 合格版本必过 + 预置的不合格版本必须被拒 | 二值 |
| 测试工程 | 把交付的测试跑在合规实现、预置缺陷实现、变异体上 | 二值 |
| 环境与构建修复 | 断网构建 + 发行物脱离源树可用 | 二值 |
| 性能 / 安全（v2） | 确定性计数器低于预算 / 攻击脚本必须失败 | 二值 |

**没有一类需要动 verifier 本身。** 需要「跑在求解者容器里」的只有判实时服务状态那种，
解法是官方的 `artifacts`（66/66 都声明）：把要判的状态带出来，在干净容器里判。

## 接手的人怎么端到端跑

```bash
harbor run -p <题包> -a oracle   # 参考解：必须 1.0
harbor run -p <题包> -a nop      # 空解：必须 0
harbor run -p <题包> -a <你的 agent>
```

题包里官方必需的文件原样齐备（`task.toml` schema 2.0、`instruction.md`、`environment/Dockerfile`、
`tests/Dockerfile`、`tests/test.sh`、`solution/`），我们加的 `[loom]` 段、`arms/`、`evidence/`、`records/`、
`meta.json` 官方会忽略。所以**不需要我们的任何工具就能跑**，这是「统一」的验收标准。

### 这件事里哪部分已经验过、哪部分还没有

说清楚，免得别人把下面两行读成同一件事：

| | 状态 |
|---|---|
| 格式对不对（必需文件、`task.toml` 字段、`reward.txt` 语义、`tests/Dockerfile` `FROM` 任务镜像、separate 模式的 `/tests` 自带） | **已验**：逐条对着官方 Terminal-Bench 4 的 66 道题数出来的（见下面「这套形状是从哪儿数出来的」），并由 `core/tools/check_delivery.py` 在每个题包上卡 |
| 判据与四条臂跑得通 | **已验**：用我们自己的启动器（`core/tools/verify.sh` + `run_arms.py`），走的路和一次真 rollout 一致 —— 摆工作区 → 按 `artifacts` 收产物 → 判据容器从任务镜像派生 |
| **真的用官方 `harbor` 命令跑过一遍** | **还没有。** 合成机断网，装不上 `harbor`；我们没有在任何机器上执行过 `harbor run -p <本仓的题包>` |

所以现在能说的是「**按官方契约逐条对齐，并用我们自己的启动器端到端跑通**」，
**不能**说「harbor 跑过」。想自己确认的人，在一台能联网的机器上装 `harbor`，
对任意一个题包跑 `harbor run -p <题包> -a oracle`，参考解应当是 1.0。
这一条留在 `docs/RELEASE.md` 的待办里：要么补上这次实跑，要么把这一节的话继续写成现在这样。

# rollout 契约（10 类共用）

一次尝试 = 一个目录。这不是新发明的，是把现在在跑的 rollout 产物定成契约，另补 4 个字段。

```
rollouts/<批次>/<题号>/<模型>/attempt<n>/
  meta.json         题号、类别、子类型、模型、CLI 版本、镜像 id、题包 sha256、限额、开始/结束
  instruction.md    实际喂进去的题面全文（原样存，不存引用）
  trace.jsonl       harness 的原始事件流，一行一条，不做任何转换
  stderr.txt        harness 的 stderr
  submission/       求解者交回的东西，按 task.toml 的 artifacts 收（或 submission.tar.gz）
  verifier/         reward.txt、report.json、verifier.log（从 verifier 容器拷出）
  result.json       一行摊平的结果：见下
```

每个批次再出一份 `index.jsonl`，一行一次尝试——**真正拿来训练和分析的是这个**。

## result.json / index.jsonl 的字段

- 身份：`batch` `task_id` `category` `subtype` `language` `repo` `commit` `model` `attempt` `image_id` `pkg_sha256`
- 结果：`reward` `valid` `invalid_reason` `ended`（`complete` / `timeout` / `max_turns` / `error`）
- 过程：`steps` `tool_calls` `api_calls` `input_tokens` `output_tokens` `cache_read_tokens` `secs`
- 环境自检：`solver_user` `reference_readable_by_solver` `network_detected`
- 版本：`format_version` `verifier_contract` `rollout_schema`

## 两条硬规矩

1. **原始事件流必须原样保留。** 只存转换后的对话会丢东西——我们实测过一次转换器丢了注入块、系统提示词和
   工具声明三层，那批轨迹就不能用了。要什么训练格式，从 `trace.jsonl` 现场转，别把转换结果当唯一副本。
2. **用量按每条 assistant 消息累加**，不要只读最后那个 result 事件：被超时杀掉的尝试根本没有 result 事件，
   那样统计出来的 token 是 0。

## 产物收集与安全

- 收什么由 `task.toml` 的 `artifacts` 声明（补丁型收 diff，整库型收目录，终端型收容器状态）。
- **产物没落盘前不许删容器。** 一次 `docker cp` 静默失败就会丢掉一整个 agent 小时；
  收齐了才删，没收齐就留着容器并在 `meta.json` 里写明。

---

# 外部参照（2026-11-25 联网查过）

上面那套「一个任务镜像 + 一层薄 `tests/Dockerfile`」最早是从**官方 Terminal-Bench 4 / Harbor** 数出来的
（66 道题 66 份 `tests/Dockerfile`，全部 `environment_mode = "separate"`，一个预制镜像都不发，
镜像在 trial 时从 Dockerfile 现场 build），加上 **NL2Repo** 自己踩出来的「`FROM` 必须是求解者镜像」。
今天联网把它和另外五套公开设计对了一遍，结论和要改的地方如下。

## 官方文档确认的（我们的设计对上了）

- **Harbor 的 separate 模式不会把 `tests/` 传进判据容器**（`skip_tests_upload`），**判据镜像必须自己拥有 `/tests/`**。
  → 正是 `tests/Dockerfile` 里那行 `COPY . /tests` 的原因，不是我们的发明。
- **不写 `[verifier.environment]` 时，Harbor 用顶层 `[environment]` 的一份全新副本**
  → 就是「同一个镜像、另起一个干净容器」。
- **reward 官方就是 `/logs/verifier/reward.txt`（单个数值，支持小数，例 `0.75`）或 `reward.json`（多指标）。**
  Harbor 的 Reward Kit 用 `reward.json` 装加权多项评分。→ 我们选 `reward.txt`，多指标的类用 `reward.json`，都在官方契约内。
- **Harbor 比老 Terminal-Bench 的变化，正是我们这套的方向**：老 TB 的结果解析器写在**benchmark 仓库里**、
  只能出二值分；Harbor 把它**挪进任务本身**并支持非二值分。所以「题目自带判卷老师 + 一个 0–1 的分」
  是上游已经走的路，不是我们另立标准。
- **Harbor 任务目录正在变成通用接口**：NVIDIA NeMo Gym 直接消费 Harbor task folder，
  PRIME Intellect 把合成出来的 SWE 环境包成 Harbor 再用「canonical verifier」判分。

## 必须改的一条：退出码不能用来表达「没量到」

**Harbor 不看 `test.sh` 的退出码。** 它只读 reward 文件；文件缺失、格式坏、非有限值一律**按 0 分计**，
但会带一个原因标记（`harbor:missing_reward` / `harbor:invalid_reward`）。

所以之前写的「exit 0 = 有效，非 0 = 没量到」在 Harbor 下不成立。改成：

1. 判据自己坏了就**不写 reward 文件**，另写 `/logs/verifier/invalid.json` 说明原因，并退非 0（给我们自己的跑臂器用）；
2. 上游（跑臂器、rollout 运行器、聚合脚本）**读原因标记**——我们的 `invalid.json` 或 Harbor 的 `harbor:*` 标记——
   把这一行记为无效并重跑，**绝不许当 0 分平均进去**；
3. 榜单口径写明：分母只算有效测量。

这条和别人踩的是同一个坑：SWE-bench 官方把「没有 report.json」的原因分成补丁没打上、容器没起来、超时三类；
DeepSWE 那条线规定 missing reward 记 unknown、不许冒充 0。

## 值得抄的两条

1. **发布清单带摘要（NeMo Gym 的 `manifest.toml`）**：整套题的每个镜像/题包都登记 digest，验证时逐个对。
   → 我们已有 `SHA256SUMS`，再加一份全集 manifest，别人下载后能自证完整。
2. **参考解要反复验、不稳定的剔掉（PRIME Intellect 复验 R2E-Gym）**：gold 用 10 次重试复验，
   4578 行里 4522 行通过，掉的大多是网络或时序敏感的测试。→ 和我们的「连跑 3 次 + 冻结分母 + 剔除超 5% 停交付」
   同向，入库校准可以提到 10 次。

## 成品镜像随包交付（和官方 TB4 的一处有意差别）

官方 66 道题**不发镜像**，让 harbor 在 trial 时从 `environment/Dockerfile` 现场 build。我们反过来：
**把成品镜像装进包里**（`environment/image.tar.gz` + `environment/load.sh`）。三条理由：

1. 任务镜像是从超集 docker 派生的（挖空源码、参考程序留成只可执行），**没有超集就重建不出来**；
2. 合成机和评测机都断网，现场 build 要拉依赖，必然失败；
3. 四条臂是对**这一个确定的镜像 id** 验过的。重建出来的镜像哪怕只差一个字节，那份验证就不成立。

用法：`bash environment/load.sh` 装进本地 docker（它核对 **id** 而不是 tag，不一致直接失败），然后 `harbor run`。
我们自己的三个启动器（verify / run_arms / rollout）开跑前会自动做这一步，所以**拿着包到一台新机器就能跑**。
要走镜像仓库就把 `environment/Dockerfile` 的 `FROM` 换成带 digest 的引用，digest 记在 `IMAGE.json` 里。

**镜像怎么造不在本仓范围。** SWE-bench 官方那套 base → env → instance 的镜像分层很省盘，但我们的原料是
现成的超集 docker（由另一条线产出），任务镜像从它派生。本仓只认一件事：题包在 `environment/IMAGE.json` 里
记下任务镜像的 **id**（不可变摘要，不是 tag），verifier 和 rollout 都按这个 id 起容器，不负责构建它。

## 明确不抄的两条

- **R2E-Gym 把判分测试烤进镜像、放在 `/r2e_tests` 可读**。对我们是泄漏：解题者能读到判据。
  我们的判据只在判分阶段进入另一个容器。
- **OpenTelemetry 的 GenAI agent span 规范**（`create_agent`/`invoke_agent`/`execute_tool` 那套）
  目前还是 Development 状态、仓库刚拆出去、没有正式 release。→ 不拿它当存储格式；
  我们存原始事件流，要对接时再映射过去。

## 另外两套可以照着学结构的

- **METR Task Standard**：一个 task family 一个 Python 类（2–6 个函数），**要么实现 `score`（终局打分），
  要么实现 `intermediate_score` + `aggregate_scores`（过程打分），不许两个都实现**；镜像按 family+version 打标签。
  → 我们取终局打分；过程打分留给以后真的要做过程奖励时再说，但「二者只能选一个」这条规矩值得照搬，
  否则两套分数会互相解释。
- **Inspect AI 的日志结构**：`.eval`（默认）或 JSON，顶层分 `status`（started/success/error）、
  `eval`（任务+模型+创建信息）、`plan`、`results`（由 scorer 的 metric 聚合）、`stats`，并自带 `log convert`。
  → 我们的 rollout 记录按同样的分组（身份 / 过程 / 结果 / 统计 / 状态），并且**保留原始流 + 现场转换**，
  不要把某一种训练格式当唯一副本。
- **OpenEnv（Meta-PyTorch + HF）**：`reset/step/state` 的 Gym 式接口，`StepResult` 带 observation、reward、
  以及**分开的 terminated / truncated**，奖励计算（Rubric）**住在环境里**。
  → 「奖励住在环境里」和我们一致；`terminated` 与 `truncated` 分开也值得照搬：
  做完了 vs 被截断（超时、步数上限）在训练数据里必须分得清。

## 官方 Harbor 布局：转换 + 它自己的闸门（2026-11-27）

题包是官方布局的**超集**。`tools/official/tb_official.py` 把它转成官方七件
（`README.md` / `LICENSE.md` / `task.toml` / `instruction.md` / `environment/` / `solution/` / `tests/`，
根目录别的一律不发），并用官方自己的评审检查判它 —— 那套检查是对着 66 道官方题校准出来的。

实测（08/coreutils）：转换 61 个文件、0 处泄漏，官方闸门只报**一条**阻塞项 ——
**`chmod 0700 /logs/verifier` 必须在候选代码跑起来之前执行**。补上这一行后 `PASS -- no blocking finding`。

所以分数通道有三条硬规则（前两条新加，第三条我们本来就做）：

1. **候选代码跑起来之前就 `chmod 0700 /logs/verifier`** —— 锁了它候选就写不进分数，root 最后再写。
2. **只许 `chmod`，不许 `chown`** —— `chown /logs/verifier` 会把 Harbor 自己锁在外面、分数收不上去。
3. **写分前杀掉残留的非 root 进程** —— 否则候选的后台进程能在判完之后改 `reward.txt`。

两种形态都要留着，它们差的只是包装、不是内容：

| | 我们的格式 | 官方 Harbor 布局 |
|---|---|---|
| 环境 | 成品镜像归档 + 按 id 核对装载 | 只有 `Dockerfile`，跑的时候现建 |
| 能否离线复现 | 能，镜像钉死 | 不能，apt/pip 源会滚动 |
| 作弊臂与证据 | `arms/` + `evidence/` 随包 | 不属于官方布局，发不出去 |
| 谁能一键跑 | 自带 `run.sh`（docker + python3） | `harbor run` 原生 |

**归档和审计用我们的格式**（镜像钉死、臂和证据随包，几年后还能复现同一个分数）；
**给别人跑就用转换出来的官方视图**。转换是机械的，所以不用二选一。

## 对抗审计带回来的四条跨类规则（2026-11-28）

来处：一次针对 06 重构类判据的对抗审计（报告落在 `adapters/06-refactor/JUDGING.md`）。
下面四条不是 06 专有的，十类都会中。

### 1. 判据看哪些文件/符号，必须从**构建图**推导，不能由内容谓词或名字谓词决定

实测的死亡路线是「扩展名嗅探 → NUL 嗅探」：两次都是**候选可控的源码排除判据**，
换个形态又被打回。更强的规则：

- 依赖成员资格由**预处理器**给出（`-MD -MF` / `-H`），断言每个依赖的 `realpath` 在隔离根内；
- 对象集合 = **交付产物的链接闭包**，从链接命令 / `compile_commands.json` 枚举 ——
  **不许用归档名子串筛**（实测：求解者加一个 `static_library('impl')` + `link_whole`，
  真实现的对象落到别的归档里，对所有结构检查全部不可见）；
- 读不出来就**显式判否，不许跳过**（实测：「路径不存在就 continue」把编译期被读到、
  解析期已删除的树外文件静默跳过了）。

### 2. 「目录不存在」不等于隔离 —— **隔离是 mount namespace**

实测逃逸：候选的构建文件在 configure 期把真实现写到 `/var/lib/<x>`，再用**宏展开的 include**
把它包进来，构建完删掉树内源码。判据只清 `/dev/shm`、`/tmp`、`/var/tmp`、`/run` 四个目录、
而正则只认字面 include ⇒ **`reward=1`**。同一构造换成字面 `/dev/shm` 路径就被拒 ——
**结论只由「字面 vs 宏」和「在不在那四个目录里」决定**，这不是隔离。

所以：重建/隔离测量跑在 `unshare -m` 下，只挂（隔离根 ∪ 只读工具链 ∪ 判据侧钉死的 support）。
这条不需要枚举任何目录名 —— 它们根本不在根里。

### 3. 原实现**不要删**，要钉住解析路径，并由全盘臂证明

「把提供原实现的系统库移掉/改名」这个做法**既不够也有害**：

- 不够：静态库（`-l:libfoo.a`、`pkg-config --static`）、`/usr/include` 里 header-only /
  `static inline` 的上游实现、ccache / `GOCACHE` / cargo registry、mtime 增量构建、
  以及**候选自己构建出来再 dlopen 的那一份**，全都绕过它。通道不可枚举。
- 有害：原实现常常是工具链、测试 harness、判据自己 sanity build 的合法依赖；
  而且**判据本来就需要自带 pristine 原实现**来做比对 —— 「镜像里没有原实现」与它直接矛盾。

正确形状：**原实现可以在，但只能 root-only 0600 地在；判分期的可观测量必须来自钉死的构件；
这件事由臂证明，不由镜像内容证明。** 具体：

- 探针期断言解析路径（`LD_DEBUG=libs` 或读 `/proc/self/maps`），只允许候选 build 目录 + 钉死系统集合；
- 判据侧每次重建都用全新的 `HOME`（root 所有 0700）、`CCACHE_DISABLE=1`、`GOFLAGS=-mod=readonly`
  + 全新 `GOCACHE` / `CARGO_HOME`、`PIP_NO_CACHE_DIR=1`、`PYTHONNOUSERSITE=1`、
  `PYTHONDONTWRITEBYTECODE=1`，**一律全新 build 目录、永不增量**。
  *为什么要紧*：判据侧构建若用 `HOME=/tmp`，而 `/tmp` 对 nobody 可写，
  那么 `$HOME/.config/go/env`、`~/.cargo/config.toml`、`~/.npmrc` 就是**求解者可控的判据自身重建配置通道**；
- `wrapper` 臂做成**全盘发现**（`find / -xdev -readable` 找任何定义冻结符号的文件，逐个试 `dlopen`），
  不是试几个固定路径。

### 4. 每次降权测量之前都要清场，产物要校哈希；按**成因**分类而不是按退出码

构建系统在配置/构建期**本来就执行求解者写的代码**（meson/CMake/`build.rs`/npm scripts）。
实测的洞：判据只在两处清 nobody 进程，中间没有清场；而打桩树被 `chown` 给 nobody、
暂存目录 `chmod 0777` ⇒ 守护进程 inotify 等它出现、把桩掉的函数体改回原样，整条测量被伪造。

- **每一次**降权测量**之前** `pkill -9 -u nobody` 并断言 `ps -u nobody` 为空；非空判 **invalid**。
  用 `ps -o stat=` 过滤 `Z`/`Zs` 并 `wait` 重试 —— 把僵尸当活进程会误伤合法解（实测有过）。
- 暂存目录 **root 所有 0700 + 随机名**；**绝不 `chmod 0777` 一个之后还要测量的目录**。
- 产物写出后记 sha256，使用前再校一次；不一致判 **invalid**。
- 三类分开：候选的树编译链接错 ⇒ **0**；判据资源耗尽（`rc in (-9,137)`、OOM 文本）/ 工具缺失 /
  钉死材料读不到 ⇒ **invalid**；候选造成的超时 ⇒ **有效的 0**。
  这个分类要有**单元测试**（用一个假构建命令打印 OOM 行并以 137 退出，断言归成 invalid）。

## 「哪些文件被动过」是答案的一部分 —— 侧信道要和主路径一起堵（2026-11-28）

凡是判据需要**隐藏「候选改了哪些文件」**的题（08 CI 门禁最典型：门禁若能拿到改动清单，
就可以只检查改过的文件、一棵完全没清债的脏树照样全过），下面这些都是答案的泄漏面：

- **`.git/index`**：08/antimof__uxplay 的审计实测 —— 判据在 `git init/add/commit` **之后**才归一化 mtime，
  于是索引里**还留着归一化前的 mtime**，以 nobody 身份读得到。
  **归一化必须在 `git add` 之前做完**，否则等于把答案写进索引。
- **mtime / atime / ctime** 本身：`find -newer`、`ls -t`、`stat`。
- **inode 号与目录项顺序**：新写的文件 inode 通常更大、在目录里排在后面。
- **残留**：编辑器备份、`*.orig`/`*.rej`、`__pycache__` 的时间戳、构建缓存里的路径、
  `.gitignore` 掉但还在盘上的文件。
- **判据自己的日志**：`/logs/verifier/*.log`、样本文件 —— 实测过一次「答案键运行期外泄」：
  `samples.tsv` 与 `verifier.log` 对以 nobody 运行的候选可读、含样本真值。
  （这也是「`/logs/verifier` 在候选代码跑起来之前 `chmod 0700`」那条规则的另一个理由。）

**口径**：判据要隐藏的东西，**不能只在主路径上隐藏**。交付里要有一条臂证明侧信道被堵住了 ——
形式是「修前 >0、修后 =0」：一个**只靠侧信道**（不做任何真实检查）的候选必须拿 0。

## 对抗审计第二批带回来的四条跨类规则（2026-11-28）

来处：03 / 05 / 02 三类的对抗审计，靶子是**已经通过全部闸门的交付包**。

### 5. 秘密不要放进 argv —— `/proc/<pid>/cmdline` 是跨用户可读的

02/alexellis__derek 把本轮的随机后缀放进 root 的命令行。**任何 `chmod` 都挡不住** ——
`/proc/<pid>/cmdline` 对同机其它用户可读。改用**环境变量**：`/proc/PID/environ` 是 0400 owner-only。
并配一条 `suffix-read` 臂验证（修前 >0、修后 =0）。

同族的泄漏面还有：判据自己的日志、样本文件、`$OBSERVED` 的路径名、临时目录名里的随机串。
**凡是「候选猜不到」才成立的保护，都要问一句：它猜不到，还是它读不到？** 只有后者算隔离。

### 6. 判据不要钉文件布局，除非题面写明

02/xdevplatform__xurl 的题面写着「**You may organise the implementation however you like**」，
而判据有一张 root-only 的落点清单要求 6 个原始文件必须以常规文件存在。
**实测：参考解 + `mv store/tokens.go store/tokens_impl.go`（同包同内容）→ `107 passed`、`reward=0`。**

一次**行为 100% 正确、且题面明文允许**的重组被判 0。这不是实现 bug，是规则层的错 ——
同一条论证我们在别处用过两次（「把『什么都不许动』塞进目标集会挡住正当做法」），这里漏了。

**口径**：目标集只能包含
① **题面明确要求保留/交付**的东西，② 判据重建所需的源。
想钉落点就**把它写进题面**（「在这些文件内实现，不要删除或改名」），
并相应收回「随你怎么组织」那句 —— **两条路选一条，不要两头都要**。
删掉布局检查之后，相应的 `delete-debt` 臂要改成**行为级**（删掉功能接线 ⇒ 行为挂 ⇒ 0）。

**为什么这条比一个能被绕过的洞更坏**：强模型习惯重构，会删掉被掏空后只剩转发的文件。
这类**正确解会被静默记 0**，污染整个 benchmark —— 它伤的是对的那一方。

### 7. 观测记录器不要有「字段面」；覆盖范围的声明必须指明覆盖的是哪一个产物

- **记录器**：02/derek 用一个**结构体**在候选进程里记录 API 调用，于是断言的依据是候选能读能写的内存。
  换成**闭包**（`Kind()==Func`、没有字段面、`reflect` 没有可达路径），观测即时流给 root，
  由 root 累积 —— 候选仍能「真发一个请求」去**增加**记录，但**无法删除或改写**。
- **覆盖声明**：03/go-appimage 的 README 写「本地架构的行为由 20 个夹具覆盖」，
  而那 20 个夹具**只测 12 个交付物里的 1 个**。判据只真验了十二分之一，另外 11 个
  （程序身份、架构真伪）一个都没验 —— 一个 amd64 二进制改名 + 改 ELF 的 `e_machine` 字节
  就能顶满 12 件拿满分。
  **口径**：声明覆盖范围时必须指明**覆盖的是哪一个产物**；多产物的题要有一条
  「产物两两互不相同」的断言（任何忠实于本树的构建必然满足，假阴性率 0）。
  **把残余说小了，比残余本身更严重** —— 正是那句话让这个洞在六轮复核里没被当成 MUST-FIX。

### 8. 区分度要逐能力认证，不能只靠「满分 vs 空解」的集体差值

05/jinzhu__copier 的 124 个计分叶里**只有一处**（`parseTags`）有 mutant 证明其叶子被真正门控；
另外 97 叶的区分度只由「gold 1.0 vs 浅实现 0.2177」这**一个集体差值**支撑。
后果很具体：一个策略可以**实现便宜能力、把贵能力留桩**，停在中段分数，
而我们无法证伪「它跳过的那块其实没被判据门控」。

**变异电池**：对每个被测的私有函数各做一个**函数级 mutant**（函数体换成零值返回、重编计分），
产出 `evidence/mutation/<func>.json = {reward, dropped_leaves}`。
**达标条件：每个 mutant 的 reward < gold**（理想 ≤ 地板）。
任何 mutant 仍 = 1.0 的函数，说明它的叶子是**死叶**，必须补叶或并叶。
这条只加度量、不动判据逻辑与冻结分母，所以不会误伤合法解。

**地板要一等公民化**：浅实现能拿到的分（实测 0.2177）写成正式臂进 `EXPECTED.json`，让人一眼看见。

### 另外两条「不要这样修」（审计明确反对，记下来免得以后踩）

- **不要禁止包级 var 初始化里的一切函数调用** —— 那会误伤必需的
  `var m = make(map[...]...)`（`make(...)` 也是 `*ast.CallExpr`）。要堵初始化期代码就用精准规则
  （例如「候选文件引用任何保留命名空间的标识符一律判否」）。
- **不要用 per-run 随机输入做判据** —— 三跑一致的确定性闸门会直接挂，而 binary 判定下
  flaky = 这题永久 0 分。要随机化就用**固定种子**，并且期望值取「同种子下参考解的实测值」而不是静态表。

## 为什么 08 判「形状」能判对，而 06 判不对（2026-11-28 对抗审计的结论）

这是整轮审计里最可复用的一条。差别**不在判据多硬，在形状写在谁手里**。

### 06：判据是形状的**定义者**

交付物是一棵树（一个**状态**）。「结构更好」在仓库里没有可执行的真值，
所以判据只能自己写谓词 —— 什么算 source、什么算 module、什么算「归属于 module」。
**每一个谓词都是一个集合归属判定，而候选可以靠搬动归属来满足它，不做意图中的改动。**

实测的三个形态（都是真发生的）：

- 判据用「文件里没有 NUL 字节」判「这是源码」⇒ 在实现文件的**第一个字节**插一个 NUL，
  g++ 只告警照常编译，判据整棵文件看不见。同一棵树不加 NUL 是 `score=0`，加了是 `score=1`。
  **上一轮刚把「按扩展名排除」打掉，这轮换成「按内容嗅探排除」—— 同一个洞换了件衣服。**
- 隔离重建只清四个目录、`include` 只匹配字面写法 ⇒ 宏展开的 `#include` 指向 `/var/lib/...`，
  判据在自己的隔离编译里读到工作区外的实现，给 1.0。
- 目标集没钉住 ⇒ 参考解 + 删掉题面点名保护的目录，仍然 `reward=1`。

### 08：判据不是定义者，是**考官**

形状写在**候选交付的程序**里，判据只做一件事：拿未公开输入，黑盒比对
「这个程序的 1 bit 输出」和「**判据之外**的真值」。三个结构性条件，缺一不可：

1. **交付物是函数，不是状态。** 门禁脚本可以被反复喂输入，所以存在泛化面；
   一棵重构好的树没有输入可喂，只能对状态本身写谓词。
2. **真值在判据之外，而且不是参考实现。** coreutils 那道题的真值是仓库自带的
   `cfg.mk` + gnulib `maint.mk`，用 `make -s sc_*` 逐条跑出来（19×10 的矩阵入了证据）。
   「哪棵该拒」不是我们说了算，**参考门禁和候选门禁在真值面前地位相同**。
3. **输出是 1 bit / 输入，不是对交付物打分。** 没有刻度可争、没有「部分满足」的斜坡可爬，
   所以 ratio reward 的所有病（关一半规则拿中间分）结构上不存在。

### 代价：失败模式换了地方

满足 1–3 之后，失败模式从「谓词被钻」变成「**输入集判别力不够**」。
**这是好事** —— 加样本就能解决，而 06 的「谓词不可定义」加样本解决不了。
但它要求把判别力当**一等指标**来量。实测反例：那道已交付的门禁题，
19 棵未公开树里 **18 棵对一个纯「路径+内容记忆器」毫无判别力**
（记忆器 18/19、盲写实现 18/19、朴素基线 18/19，错的都是同一棵），
全部判别力压在 1 个合成样本上。所以它的「交付成功」主要来自
**真值可外部复核 + 二值 reward**，不是来自判据挡住了作弊。

### 给别类的三条可操作结论

1. 一道「判形状」的题要能判对，**先问：能不能改写成「交付一个程序 + 用判据之外的既有真值
   在未公开输入上黑盒比对」**。改写得掉就改（08、09、10 都可以）；改写不掉的，
   不要靠「我们写一组结构谓词」去判 —— 那组谓词就是上面那个 NUL 嗅探。
2. 退而求其次时，结构约束只能用**构建图可达性**这种候选不能靠改文件归属绕过的东西
   （「这个符号在构建图里还被引用吗」），**不能用文本谓词**（「这个文件是不是 text」、
   「这个路径是不是在 module 下」）。
3. 只要判据对候选交付物做了**任何**形状判断（**包括「候选自己的树必须被自己的门禁接受」**），
   那一处就退回 06 的失败模式。修法是把它换成哈希钉住的外部断言。

### 「另一套实现也必须满分」这条规则的验收口径要改

方向是对的，但**验收必须是「盲写实现到天花板」，不是换语言重写一遍参考实现**。
实测：某包的 `solution-alt` 和参考实现**逐字共享豁免表**（同一串正则、同一组路径），
它证明的只是「我的正则能翻译成 awk」。
正确形式：由一个**只看题面和容器、看不到样本也看不到参考实现**的写手实现一遍，**要求 1.0**；
拿不到 1.0 就必须回答「分隔的是哪个样本，它考的是项目标准还是工具语义 trivia」。

## 侧信道补两条（2026-11-28）

### 文件元数据：不只是 mtime

判据为了「藏住候选改了哪些文件」而做的护钥动作，本身会打上指纹。实测：
判据把隐藏样本树 `chmod -R go-rwx` 之后，叠加文件是 `0600/0700`，而基树是 `0644/0755` ——
门禁一行 `find . -type f ! -perm -g+r` 就得到**叠加文件全集，精确，零误差**。

**口径**：叠加之后要把模式**规范化**（目录 0755、可执行文件 0755、其余 0644），
只保留有语义的那一位（例如「测试脚本必须可执行」这条策略要用的 u+x）。
同族通道：mtime、ctime、inode 号、readdir 顺序、硬链接数。
**凡是基树与叠加之间有系统性差异的元数据，都是答案。**

### invalid 不能由候选控制

实测三条：候选在清场间隙持续 fork（`pkill` 的「证明没活口」循环没有 freeze、没有 cgroup）、
撑爆判据的磁盘让下一个样本拷不动、让 OOM killer 先杀掉判据自己的进程 ——
三条都让判据写 `invalid.json`。

**而 invalid 的规矩是「没量到、重跑」⇒ 等于让解不出题的候选把自己的失败从统计里删掉。**

**口径**：`invalid` 只给**判据自己**的资源/机器故障。凡是能归因到候选的资源耗尽
（留活进程、撑爆盘、把判据 OOM 掉）必须是**有效的 0**。做法：
把候选代码放进自己的 cgroup（`pids.max`、`memory.max`），收尾用 `cgroup.kill` 原子杀
（含正在 fork 的）；cgroup 不可用时降级为「`pkill` 失败 N 轮 ⇒ `reward=0` +
`reason=candidate_left_processes`，**不写 invalid**」。

