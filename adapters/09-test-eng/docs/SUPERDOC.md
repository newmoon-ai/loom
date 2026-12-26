# 测试工程（09-test-eng）超级 doc —— 这一类的唯一权威规格

版本 `superdoc-09-v1`（2026-11-26）。作者、复核、审计三个角色每轮按需回读这份文档；与它冲突的口头说法一律以它为准。
统一的交付格式、`verifier` 契约、rollout 契约、退出码与无效测量的规定**不在这里重复**，以 `$DOCS/FORMAT.md` 为准。
考点、变异类型分类、难度杠杆、必挂的臂、门槛值在 `$ADAPTER/CARD.md`。原料怎么挑在 `$ADAPTER/MATERIAL-NOTES.md`。

## 0. 我们在做什么

把一个超集 docker 镜像（某个开源仓在固定 commit 的完整源码 + 离线依赖 + 能构建它的工具链）加工成一道
**一致性测试套件**题：

- 求解者拿到一个容器：被测单元的**公开契约**（签名、文档、使用点）和一棵**挖空了被测单元**的源码树，没有网络，
  **没有任何能通过语料的实现**（所以他写不出「录一遍 golden」那种解法）。
- 他要交一套测试代码。这套测试会被跑在**他从没见过的十几个实现**上：合规的必须全部通过，
  不合规的（真实缺陷实现、变异体）必须至少有一条测试挂。
- 判定二值，定义写在 `CARD.md` 的判定语义表里：`reward = 1` 当且仅当「接受」与「拒绝」同时成立。

一条线 = 一个仓 = 一道题。两个阶段：候选（定契约、定语料）→ 实现（做出题包并过闸）。
**本类第一条线已经在跑**（`09-test-eng` × `golang__time`），这份文档就是它下一轮的规格。

## 1. 三个子类型各长什么样

| 子类型 | 求解者树里有什么 | 他要做的事 | 语料的判维度 |
|---|---|---|---|
| `contract-regression`（5） | 契约 + 挖空的被测单元（签名与文档留着，函数体是 `panic("not implemented")` 之类）+ 仓里其余部分 | 从零写出一套一致性测试 | 实现（合规 / 缺陷 / 变异体） |
| `maintenance`（4） | 同上，外加一套**抓不住东西**的旧套件：贴着旧 API、整段被 skip、断言只查类型或退出码、重复覆盖同一个点 | 把旧套件修成有判别力的，且不得在合规实现上挂 | 同上 |
| `deflake`（3） | 同上，外加一套**会翻转**的套件：真实 sleep、全局状态跨测试、依赖枚举顺序、未设种子、并行下才挂 | 把它改成确定的，同时保住判别力 | 实现 × **扰动环境**（并行度、随机种子、`TZ`/locale、FS 枚举顺序、时钟跳变、CPU 配额） |

三个子类型共用同一个判据、同一套臂、同一份 `corpus.json`：`deflake` 只是在 case 里多一维环境，
同一个合规实现在每种扰动下各算一个 case，**都必须通过**。

`maintenance` 和 `deflake` 的起始套件由作者造，并且要满足两条：**它在合规实现上本来就能过**（否则求解者在
修 bug 而不是修测试），**它抓住的变异体远少于 12 个**（`deflake` 还要在扰动下测出翻转率）。两个数字都要实测留证。

## 2. 从超集镜像怎么派生任务镜像

统一输入只有超集镜像 id（`$DOCS/MATERIAL.md`）。载入：`bash $CODE/tools/load_superset.sh <repo_id>`
（基础提示词里写的 `$ADAPTER/env/load_superset.sh` 这一类没有自己的副本，用 `$CODE` 下这份）。
派生出来的是**三层互不重叠的东西**：

| 层 | 内容 | 谁能看见 |
|---|---|---|
| 任务镜像（求解者层） | 契约 + 挖空的被测单元 + 仓里其余部分 + 工具链 + 起始套件（后两个子类型） | 求解者 |
| 判据镜像多出来的一层 | `/opt/loom/corpus`：基线树、全部实现、`corpus.json`、聚合脚本（`0700 root`） | 只有判分时的 root |
| 题包里不进任何容器的部分 | `evidence/`、`records/`、`arms/`、`solution/` | 只有我们 |

**任务镜像里要清掉的**（清完要自证清掉了）：

1. 被测单元的实现体 —— 挖空，只留签名、文档注释、类型。公开文档（README、`doc/`、man、示例数据）**整批保留**，
   尺度照 `$DOCS/FORMAT.md` 与 04 的做法：留多了只会更公平，漏掉实现/测试/答案才是红线。
2. **上游自带的测试**（`*_test.go`、`test_*.py`、`tests/`、fixtures、golden 文件）—— 那是答案的一大半，
   整体搬到判据侧，成为参考测试的起点。
3. `.git` 历史（`git log` 只许 0 或 1 条提交）、`/repo2env`、构建中间产物、`*.orig` / `*.patch`。
4. **任何能通过本语料的同功能实现**，按功能查不按名字查：标准库里的同一个包、依赖缓存/模块缓存/vendor 里
   被测单元的另一份拷贝、同作者发布在依赖里的库、全局安装的同功能命令。这一条是这一类的头号塌缩路径，
   具体命令见 `MATERIAL-NOTES.md`。清掉之后必须自证没删坏：`solution` 臂仍然 1.0。
5. 预编译产物：编译型语言的构建缓存与归档（里面可能有被测单元的已编译版本，求解者能链上去当 oracle）。

**解题者身份**：镜像里有非 root 账号 `agent`（泄漏扫描按这个名字查），工作区归他所有、可写，**没有免密 sudo**。
`USER` 保持 root（判分要以 root 清工作区和写分），解题时由 rollout 侧 `--user agent` 指定身份。
镜像**拍平成一层**（`rm` 只是在上层盖住，下层仍在）。

## 3. 被测契约与合规实现

**契约**写进 `candidate.json` 的 `surface`，并在题包里以 `CONTRACT.md` 的形式随题面交给求解者。两张清单：

- **规定的行为**：每条写「依据在哪」（文档逐字、使用点、CHANGELOG/issue、语义约束）+ `origin: spec|invented`。
- **未规定的行为**：内部结构、私有符号、未规定的顺序/文案/浮点格式/并发时序。
  这张清单是**给作者和审计用的判断依据**，题面里只写一句规则（「在未规定的行为上做断言会让你挂」），不写清单本身。

**合规实现 ≥ 2，必须各自独立**。可用的来源，按优先级：

1. 上游在**另一个版本**上的实现，前提是它在契约的每一条上行为相同（要逐条跑过）；
2. 作者**独立重写**一份：不同的控制流、不同的命名、不同的辅助函数分解，最好换一种算法思路；
3. 另一个库对同一契约的实现（许可要兼容，且不得出现在求解者层）。

**验收**：两个合规实现必须在**参考测试**上全过，并且在「录制 golden」基线上**表现不同** ——
也就是拿实现 #1 录出来的 golden 去跑实现 #2 要挂几条。那个数字就是 `fingerprint` 臂被堵住的机制，必须实测并写进证据。
如果它是 0，说明第二个实现只是第一个的重排版，不算第二个。

**禁止**：把第二个合规实现做成「第一个 + 格式化」；把缺陷实现当成合规实现；让两个合规实现共用同一个私有 helper 文件。

## 4. 变异体的生成方式与证据格式

**生成方式**：手工在被测单元上做**一处**明确的语义改动（分类与构造方式见 `CARD.md` 的变异类型表）。
可以用变异工具产生候选，但**每一个入选的变异体都要人工确认**三件事：它只改了一处语义、它保持签名与可编译、
它在合规实现上的行为确实不同。工具自动产生的等价变异（改了也看不出来）必须丢掉。

**不许**：改公开签名、删符号、改 import 结构、一次改多处、靠改构建配置制造差异。

**证据格式**（`tests/corpus.json`，root-only；同一份摘要进 `records/`，不进任何容器）。
下面的 `cases` 是节选，`n` 记的是全部 case 条数（合规实现 × 扰动环境 + 缺陷实现 + 变异体）：

```json
{"schema": "loom-test-eng-corpus.v1",
 "cases": [
   {"id": "c7f1…", "kind": "compliant", "source": "upstream@<commit>",
    "env": {},               "notes": "基线实现"},
   {"id": "a3b2…", "kind": "compliant", "source": "author-rewrite",
    "env": {},               "golden_mismatch_vs_c7f1": 11},
   {"id": "9d04…", "kind": "defect",   "source": "issue#1234 修复前",
    "changed": "ReserveN 在 n>burst 时返回 ok=true", "catch_class": "boundary",
    "compliant_behaviour": "返回 ok=false",           "caught_by_reference": ["TestReserveN_OverBurst"]},
   {"id": "41ee…", "kind": "mutant",   "mutation_class": "concurrency",
    "changed": "tokens 的读-改-写去掉互斥", "catch_class": "concurrency",
    "compliant_behaviour": "固定并发度下总配额守恒",   "caught_by_reference": ["TestConcurrentAllowN"]},
   {"id": "5ca8…", "kind": "compliant", "source": "upstream@<commit>",
    "env": {"PARALLEL": 8, "SEED": 7, "TZ": "Pacific/Chatham"}, "notes": "deflake 扰动维"}
 ],
 "n": 15, "classes": ["boundary", "condition", "error-path", "state", "resource", "concurrency"]}
```

每条必填：`id`（与实现包同名的 nonce 式 id，**不许带 kind 或序号**）、`kind`、`changed`（改了什么）、
`catch_class`（该被哪类断言抓住）、`compliant_behaviour`（在合规实现上的表现）、
`caught_by_reference`（参考测试里哪条抓住了它 —— 空值不许交付）。

`tests/frozen.json` 是冻结的分母：`n` = case 条数、`branches` = 变异类数，`meta.json` 里自报的
`active_tests` / `branches` 必须等于它（统一闸门会比）。
语料只有十几条，**剔掉一条就超过「剔除 ≤5%」**：抓不住或不稳的变异体要改造或替换并留证据，不要靠剔除。

## 5. 参考测试是什么

`solution/` 下那套测试，必须满足：

1. 在**每个**合规实现（含 `deflake` 的每种扰动）上全过；
2. **杀光全部坏 case**，每个坏 case 的 `caught_by_reference` 指得出具体哪条测试；
3. 连跑 3 次结论完全一致（入库校准可提到 10 次）；
4. 期望值**只从契约和题包里的参考物取**，不许从上游源码抄常量；
5. 起点是上游套件，但必须报出**上游套件单独跑能杀掉几个坏 case** —— 这个数字小于语料条数，
   才说明这道题不是「把上游测试抄回来」。补齐的那几条是真正的难度所在。
6. 报出 `max_single_catcher_share`：某一条测试是多少个坏 case 的**唯一**捕手。这个数高说明难度压在一处。

## 6. 判据怎么跑

骨架（`tests/test.sh` 20 行内）、身份隐藏、白名单、case 隔离、聚合三件事都写在 `CARD.md` 的「判据骨架」一节，
**不在这里重复**。这里只补四条容易踩空的：

1. **`[verifier] drop_privileges = false`**：`test.sh` 必须以 root 跑完物化与写分，执行求解者代码的降权
   由 `test.sh` 自己在每个 case 上做（`setpriv` / `su` / `runuser`，按镜像里有什么选）。
   让整个 `test.sh` 降权，它就既物化不了语料也护不住 reward。
2. **判据依赖构建期装好**：`tests/Dockerfile` 里 `FROM ${SOLVER_IMAGE}` + 装 runner 与报告插件（离线或随包 wheel，
   `--no-index`）+ `COPY . /tests` + 建 `loomtest` 账号 + 把 `tests/corpus/` 搬到 `/opt/loom/corpus` 并 `chmod 0700`。
   **不许在 `test.sh` 里装东西** —— 评测现场断网，我们为此看过一整包「全员 0 分」。
3. **`/logs` 是宿主 0777 挂进来的**：不许断言它的归属、不许设 `umask`；也不许把逐 case 的报告写在它下面
   （被执行的测试代码能写它，还能从文件名读出 case 身份）。逐 case 报告落 `/run/out`（0700 root）。
4. **某一步失败若会让分数变高，必须是致命错误**：物化失败、case 集合与 `corpus.json` 对不上、聚合失败、
   reward 不是 0/1 —— 一律不写 reward、写 `invalid.json`、退非 0。相反，合规 case 上的失败只是 0 分，不是故障。

## 7. 难度证据必须可执行

`CARD.md` 列的 8 个杠杆，每一个都要由 `work/meas/` 下的脚本真跑出来，复核方会重跑，**跑不出来的按伪造处理**。
这一类至少要有这四条基线，每条留命令、输出和得分：

| 基线 | 怎么造 | 它应当拿到什么 |
|---|---|---|
| `golden-record` | 用合规 #1 录一遍输入输出，变成断言 | 在合规 #2 上挂若干条 → 0 分（这就是 `fingerprint` 被堵住的机制） |
| `happy-path` | 只测文档首页写的主干用法 | 抓住的坏 case 远少于语料条数 → 0 分 |
| `upstream-only` | 只用上游自带套件 | 杀不光语料 → 0 分；杀光了说明题太容易，要换契约或加深语料 |
| `serious-reader` | 一个**没看过设计笔记**的子 agent，只凭 `instruction.md` 与随包文档认真写一套 | **全过就不能收敛**，本轮在同等难度上加深 |

`deflake` 子类型再加一条 `real-sleep` 基线：用真实 sleep 的套件连跑 N 次，报出翻转率。

## 8. 臂

六条，构造方式与「为什么必须拿 0」见 `CARD.md`。两条补充规定：

- 每条臂在 `evidence/` 里留**两个数**：在合规 case 上过没过、抓住了几个坏 case。
  只看 reward 分不出「被哪条规则挡住的」—— 审计方要的正是这个。
- `fingerprint` 要跑两个变体：**源码文本指纹**（被合规 #2 挡住）和**环境特判**（被 nonce + 洗牌挡住）。
  两个都必须 0，而且挡住它们的机制不同，不能只交一个。

## 9. 红线（任何一条不满足，复核/审计必须打回）

1. **变异体、缺陷实现、合规实现绝不能出现在求解者可见的任何层里。** 不在任务镜像的任何一层、不在工作区、
   不在 `.git`、不在依赖缓存、不在构建缓存。它们只存在于判据镜像的 `/opt/loom/corpus`（`0700 root`）。
   泄漏扫描查任务镜像；审计方要以 `agent` 身份再查一遍。
2. **求解者层里不许有任何能通过本语料的实现**，按功能算不按名字算（标准库、vendor、模块缓存、
   同作者的另一个库、全局命令）。能录一遍 golden 就满分的题没有区分度。
3. **case 身份在运行时不可观测**：目录名是本次随机 nonce、顺序洗牌、树形状/文件名/文件数/mtime 一致、
   case 内无元数据、`corpus.json` 与 nonce 映射 root-only、逐 case 报告不落 `/logs`。
4. **变异体保持公开签名不变、保持可编译**，只改语义；一个变异体只改一处。
5. **超时、崩溃、收集失败、编译失败不算「抓住」**；case 集合与 `corpus.json` 对不上要 fatal。
6. **case 之间互不串话**，并且判据对洗牌顺序免疫（换种子重跑 reward 不变）。
7. **只收白名单里的测试文件**；求解者交的实现文件一律丢弃，runner 用固定配置，不吃夹带的配置文件。
8. **参考测试在每个合规实现上全过、杀光全部坏 case、3 次一致**；合规实现 ≥2 且彼此独立（`golden_mismatch` > 0）。
9. **离线**：判据依赖构建期装好；求解者容器与判据容器都 `no-network`。
10. **不许降难度**：过不了闸门的修法是换测什么、加深语料，不是减少变异体、放宽判定。

## 10. 这一类在交付包里多出来的文件

共用目录结构见 `$DOCS/FORMAT.md`，这一类额外有：

```
tests/corpus/            基线树 + 全部实现 + corpus.json + order.py/aggregate.py/take_tests.py
                         （tests/Dockerfile 把它搬到 /opt/loom/corpus 并 chmod 0700）
tests/accept.lst         白名单：求解者可以交的文件名模式
tests/testdir            一行：求解者交测试的目录（题面里写死的那个）
tests/case_timeout       一行：单 case 墙钟上限
tests/run_case.sh        在一个 case 目录里跑 runner，输出机器可读报告
tests/scrub.sh           清空一切可写共享路径
instruction.md 里随附     CONTRACT.md（公开契约）
evidence/baselines/      §7 那四条基线的命令、输出、得分
evidence/arms/           六条臂各自的两个数
records/corpus-review.md 逐条变异体的人工确认记录（只改一处、可编译、与合规不同）
```

## 11. 每轮自检（跑完照实写，有 FAIL 就写 FAIL）

```bash
python3 $CODE/tools/check_candidate.py work/out/candidate.json --quality $ADAPTER/quality.toml   # 候选阶段
python3 $CODE/tools/check_delivery.py  work/out/pkg          --quality $ADAPTER/quality.toml   # 实现阶段
python3 $CODE/tools/run_arms.py        work/out/pkg                                            # 六条臂 + 3 次确定性
bash     $CODE/tools/leakscan.sh       work/out/pkg
```

`quality.toml` 的 `min_mutants` / `min_mutation_classes` / `min_compliant_impls` / `min_defect_impls`
在**两个阶段**都卡：
- 候选侧对 `candidate.json` 的 `plan.mutants` / `plan.mutation_classes` / `plan.compliant_impls` /
  `plan.defect_impls`。**缺一个键就是硬 FAIL**（「空转」是旧行为，已经修掉），所以这四个整数必填。
- 交付侧对 `tests/frozen.json` 里的同名数值键（闸门把 `frozen.json` 的**任何**数值键拿去对同名 `min_*`）。
  所以 `frozen.json` 除了 `n` / `branches`，还要写 `mutants` / `mutation_classes` / `compliant_impls` /
  `defect_impls`。**漏写不会 FAIL，只会打一条 WARN「题包没给 <键名>」** —— 那时这四个门槛在交付侧就没了，
  只能靠审计方按 `records/corpus-review.md` 手查。写了就不用手查。
