# 终端操作 · 超级 doc（这一类的唯一权威规格）

版本 `terminal-superdoc-v1`（2026-11-26）。作者、复核、审计三个角色每轮按需回读这份文档；
**与它冲突的口头说法一律以它为准**，与 `CARD.md` 冲突时以 `CARD.md` 为准（卡是提示词里逐字附上的那份）。

通用部分不在这里重复，直接引用：
- 交付目录、`task.toml` 的 `[loom]` 段、verifier 契约、退出码与 `invalid_reason`、rollout 契约 → `docs/FORMAT.md`
- 统一输入（一个超集 docker 镜像）与三处 id 对账 → `docs/MATERIAL.md`
- 两个阶段的轮次协议与 11 条不变量 → `docs/STAGES.md`
- 这一类的边界（判"活的状态"）与「一道题一个镜像」 → `docs/COVERAGE.md`

---

## 0. 我们在做什么

输入：**一个超集镜像的 id**（repo2env 产出，某个开源仓库在固定 commit 的完整源码 + 离线依赖 + 能构建它的工具链）。

输出：**一道 Harbor 题包**。解题者拿到一个容器，里面是一台"还没干完活"的机器；他在 shell 里把活干完；
判分时只有 `artifacts` 声明的那棵目录树被搬到一个**从同一个任务镜像新起的干净容器**里，跑题包自带的
`tests/test.sh`，得一个 `0` 或 `1`。

一条线 = 一个超集镜像 = 一道题。两个阶段：**候选**（定终态、定判法、定难度）→ **实现**（做出题包并过闸门）。

## 1. 一道题长什么样

### 1.1 官方 66 道的尺度（普查过的数字，当校准用，不是指标）

| 字段 | 官方实际 |
|---|---|
| `expert_time_estimate_hours` | 中位 4、均值 6.5、范围 0.75–60；12/66 在 10 小时以上 |
| `[agent].timeout_sec` | **66/66 都是 28800** |
| `[verifier].environment_mode` | **66/66 都是 `separate`** |
| `[verifier].timeout_sec` | 没有多数值；最常见 300（16 道）、600（13 道）、900（9 道）；范围 60–18000 |
| `[environment]` cpus / memory_mb / storage_mb | 2:44 / 4:14 / 8:6 / 16:2 · 4096:35 / 8192:22 / 16384:8 · 10240:47 |
| 记分面（`def test*` 函数数） | 中位 6、均值 8.4、p25 2、p75 12、范围 0–60；**10/66 一个函数都没有**，靠 `test.sh` + 打分脚本 |
| `instruction.md` | 中位 1647 字节，范围 319–6463 |
| 写 `reward.txt` / 用 CTRF / 需要降权 | 59/66 · 55/66 · 只有 4/66 |
| `artifacts` | 66/66 都声明 |

**读法**：数字大不等于题好；"工作量大"不是难度。cpus 8/16、内存 16/32 GB 的题是普通官方题，该要就要。

### 1.2 官方六道题自己的判法（它们是公开了全文说明的那六道，这一类的形状就看它们）

| 题 | `artifacts` | 怎么判 |
|---|---|---|
| medical-claims-processing（2h） | `[{source="/shared", service="workspace"}]` | 两段门：① **import 解题者改过的引擎**，跑隐藏规则夹具 + 10 个个案的回归；② 10 个个案的 (decision, amount) 和真值逐条比，金额容差 ±2%。两段全过才 1.0 |
| legacy-utility-triage（3.5h） | `[{source="/audit/action_log.jsonl", service="legacy-app"}]` | Harbor 从**隔离的 sidecar** 收签名动作日志；逐条验签名、拒伪造与重复，再比 19 个个案的 action / reason / evidence / 数值（容差 0.01）。全对才 1.0 |
| freight-dispatch-shift（4h） | `["/workspace/dispatch"]` | 判据**确定性地重跑解题者交的 CLI**：init → 8 个 ingest/plan 截断点 → 2 个 commit → audit；只在 ingest 传入限定作用域的 token；查时间门可见性、提交持久化、两处更正、每单决策与利润（€5 / €8 容差）。全对才 1.0 |
| heat-pump-warranty（4h） | `[{source="/audit/decisions.json", …}, {source="/audit/decision_events.jsonl", …}]` | 读 portal 产出的签名决定，逐条验 HMAC，拒缺失/多余/重复/伪造，再比 20 条索赔的 action / 金额 / 依据码 / 控制性证据引用。全对才 1.0 |
| math-eval-grader（6h） | `["/app/extracted.jsonl", "/app/grader.py", "/app/results.json"]` | 对committed key 查 PDF 抽取；**在隔离子进程里跑解题者交的 grader** 对隐藏标注集；再验 `results.json` 的 correct 标记和那个 grader 现场跑出来的一致 |
| batched-eval-parity（24h） | `["/app/evalbench/"]` | 判据拿一个**隐藏的独立 oracle** 和解题者的 CLI 对比（packed/padded、各种 batch、乱序分片、边界）；另有一条 55 秒上限的共享前缀测试；float64 比到 1e-8 |

**这张表最重要的一条**：六道里 **4 道由判据重新执行解题者交的东西**，另 2 道读的是**带签名、只追加、解题者伪造不了**的日志。
**没有一道是"读一个解题者随手就能写出来的静态文件"。** 这就是 `forge-artifact` 臂在官方那边为什么天然挂不住 ——
我们必须把这个性质设计进去，而不是指望检查项写得细。

### 1.3 三个子类型的题型样板

- `swe`（6 题）：工具链与构建。离线把一棵树构建出来并产出一份**可被判据重新执行**的产物；
  用冻结的依赖缓存复原一次失败的构建；给一个有真实缺陷的 CLI 做到行为达标并导出一份带签名的运行记录。
- `services`（3 题）：服务与系统配置。把镜像里烤好的服务按随附手册配起来，再对**判据侧私有的请求序列**
  产出带签名的响应日志（"在监听"本身不是终态，见 §7）。
- `data-sci`（3 题）：数据处理与科学计算。按随附权威文档（规范、手册、数据字典）把原始数据处理成一份导出，
  并交出能被判据重跑的处理脚本；期望值由判据侧的独立复算给出。

## 2. 从超集镜像派生任务镜像

### 2.1 链条

```
超集镜像 id ──(候选阶段：只看、只量，不改)──▶ candidate.json（material.superset_id）
            ──(实现阶段：派生)────────────▶ 任务镜像 id ──▶ 随包交付
                                             IMAGE.json: id + derived_from=<超集 id>
```

三处（本线 BRIEF、`candidate.json`、`environment/IMAGE.json`）的 **id** 必须对得上；**比的是 id 不是 tag**。

### 2.2 起始状态怎么构造

从超集镜像起一个全新容器，把它做成"活干了一半"的机器，然后 `docker commit` 并**拍平成一层**：

- **拿走答案**：上游源码里直接给出终态的那部分、已知答案向量、上游的测试与期望输出、`.git` 历史。
- **留下凭据**：仓库自带的文档与数据资产默认全留（README、LICENSE、man、`docs/`、手册、示例数据、规范 PDF）。
  规则必须有地方可查，否则难点就不能依赖它。
- **造出缺口**：缺失或互相矛盾的配置、坏掉的构建、错的属主与权限、带坏行的原始数据、半成品的目录结构。
  **缺口不在题面点名** —— 题面只说要什么结果。
- **烤进服务**：要多个服务就都烤进这一个镜像，由一个进程管理器拉起（`docs/COVERAGE.md`：一道题一个镜像）。

**拍平成一层是硬要求**：`rm` 只是在上层盖住，下层还在；泄漏扫描会查 `len .RootFS.Layers == 1`。

### 2.3 解题者身份

- 镜像里必须有**非 root 的 `agent` 账号**；`[loom].workspace` 归 `agent` 所有、可写；`agent` **没有免密 sudo**。
  这三条泄漏扫描逐条查，rollout 的身份自检也查 —— 不过关就不跑（跑了是废数据，还会让人以为"这题谁都做不出来"）。
- `USER` 保持 root（判分侧要以 root 锁工作区），解题身份由 rollout 侧 `--user agent` 指定。
- 判据要读的隐藏材料**不许放在 `[loom].workspace` 里**：判分前那个目录会被 `rm -rf` 再换成收来的产物。

### 2.4 哪些工具要留

- 干这道活真实需要的：编译器与构建器、`jq`/`awk`/`sed`、`git`、要配的服务与它的客户端、TUI 题要 `tmux`。
- **判据运行时要用的解释器和库必须留**（见 §4.6）。`python3` + 标准库是最稳的一档。
- **不许在镜像里联网安装**：评测现场断网，装不上的依赖不是难度，是废题。所有东西在超集的离线缓存里。
- **不许引入别的基底镜像**：一切都在本线超集镜像的新容器里做。`environment/Dockerfile` 只许
  `FROM <任务镜像>@sha256:<digest>` 加 `COPY`/`ENV`，**不许有任何联网步骤**。

## 3. 终态、`artifacts` 与判据实际读到的东西

这一节是这一类最容易静默失败的地方，下面每条都是从 `core/tools/{rollout.py,run_arms.py,verify.sh}` 读出来的事实。

1. **收集**：产物按 `task.toml` 顶层 `artifacts` 收，命令是 `cd <source> && tar czf … .`。
   → **`source` 必须是目录。**写成单个文件路径，`cd` 失败、产物收不到、这道题所有人都是 0 分。
   官方允许文件路径（`math-eval-grader` 就是三个文件），**我们不允许**。
2. **落地**：判分器先 `rm -rf <[loom].workspace>` 再把收来的树解到 `[loom].workspace`。
   → **`[loom].workspace` 必须等于 `artifacts` 的那个 source 目录**，判据从 `$WS` 读。
   声明 `/app/` 而 workspace 写 `/workspace` 的包，判据会在空目录上判分。
3. **多个 source 会被合并**成一棵树（各自 source 根下的相对路径），同名文件互相覆盖。
   → 默认**只声明一个** source。真要多个，自己保证路径不撞，并在 README 里写明合并语义。
4. `exclude` 可用（`{source = "…", exclude = ["__pycache__", ".git", "target"]}`），用来甩掉构建缓存和垃圾。
5. **不许声明 `/tests` 或 `/logs`**：判据和分数不是产物，统一闸门直接 FAIL。
6. 解题者容器的**运行时状态搬不走**：进程、监听的端口、内存里的东西、他装的包，判分时全都不在。
   凡是只存在于运行时的东西，都要按 §7 处理。

`task.toml` 必填（统一闸门 `check_delivery.py` 逐条硬卡，不满足 FAIL）：
`schema_version = "2.0"`、`[task].name`、顶层 `artifacts`、`[verifier].environment_mode = "separate"`、
`[verifier.environment]` 的 `cpus` / `memory_mb` / `storage_mb` / `network_mode = "no-network"`、
`[agent].timeout_sec`（这一类写 **28800**）、`[loom]` 的 `category` / `subtype` / `judge = "binary"` / `language` /
`repo` / `commit` / `image_id`（`sha256:` 开头）/ `canary`，外加这一类要写的 `[loom].workspace`。
`[metadata].category` 用闭集里的词、`subcategory` 用该域官方列表里的词；`[task].version` 要是 semver（`1.0.0`）。

## 4. 终态检查怎么组织

### 4.1 目录与分组

目录形状见 `CARD.md` 的「判据骨架」。**一组一个文件、组内每项一行**：每项往 `checks.jsonl` 写一行
`{"group":"g2","name":"…","ok":true|false,"detail":"…"}`。名字**全局唯一**，参数化的项把参数带进名字。
最少 3 组、总共最少 20 项、任一检查函数不超过 20%（于是至少 5 个可独立判否的函数）。
`tests/frozen.json` 写 `n`（项数）、`branches`（组数）、`test_functions`、`max_single_function_share` ——
闸门会拿它和 `meta.json` 对账，对不上 FAIL。

### 4.2 期望值从哪来

- 由**判据侧的独立复算**在解题者实际读到的那份输入上现场算出来。写死的常数只用于给这个复算做自检。
- **不许从 `solution/` 抄**，也不许从上游源码抄常量。参考解和判据用同一套公式，等于什么都没验。
- 对着随附的权威文档抽查边界：期限顺延、单位、取整、编号对应。上游两次验证器陷阱都是这么查出来的
  （一次是周末顺延没做，正确实现被判错；一次是两份权威的编号对不上）。
- 比较前先做一次 JSON 往返和类型检查，防 `unittest.mock.ANY` 这类"万能相等"的对象。
- 只比总数或状态不够：总额要比到分，每行的状态和错误码也要比。

### 4.3 确定性

- 参考解连跑 3 次（入库校准可提到 10 次），reward 必须完全相同。不一致说明判据里有时间 / 顺序 / 并发 / 网络依赖。
- 判据里一切排序显式给 key；不读系统时间、不用未固定种子的随机、不依赖绝对路径与 inode 顺序。
- 三次不一致的项、空产物也能过的项、被跳过的项，**交付前剔掉并逐条留证据**；剔除超 5% 不许交付。

### 4.4 隔离（判据只要会执行解题者交的东西，这一节就是必须修的范围）

上游用一次独立验收换来的教训：交付的 12 题里有 9 题因为**判据以 root 执行候选代码**被判隔离排除 ——
候选能读 `/tests` 里的期望值或参考实现，也能直接写 `/logs/verifier/reward.txt`；有一道题的答案文件
就放在候选输入旁边、权限 0666。做法照官方 `wal-recovery-ordering`：

- **降权**：`setpriv --reuid nobody --regid nogroup --clear-groups` 起**一个新的解释器**跑候选的东西。
  不要在已经 import 了参考代码的进程里 fork 再降权 —— 候选能从 `sys.modules` 里拿到参考函数。
  官方那道题还给每条 pytest 用 conftest fork 出一个 `nobody` 子进程，父进程只信子进程回传的成功字节。
- **真值不可读**：`/tests`、期望值、独立复算、隐藏生成器与种子、签名密钥，对 `nobody` 一律不可读（root 0700/0600）。
  真值**不能和候选的输入放在同一个目录**。
- **输入输出目录**：候选的输入拷到 `nobody` 能读的目录，输出写到 `nobody` 能写的目录。
  注意 `mkdtemp` 默认建出 0700、属 root 的目录 —— 参考解会因此得 0 分。
- **防符号链接**：读候选的输出用 `O_NOFOLLOW`，必须是普通文件、链接数 1、有大小上限，否则一律当作没有输出。
  候选代码跑完之后，root 不许再往候选可写的路径里写文件、改权限，也不许跟随那里的链接。
  三次实例：一条线的验证器以 root 读输出并跟随链接；一条线把报告链接到期望文件拿了 1.0；一条线借链接让 root 覆写了 setpriv。
- **只有 root 写 reward**：不改 `/logs/verifier` 的属主、**不设 umask**（官方 66 道一道都没设）。
- **出错一律判 0**：候选崩溃、超时、删掉数据，都得 0，不许变成 INVALID。

### 4.5 时限与看门狗

- `[verifier].timeout_sec` 照实测留余量，但**整条判据必须在 3600 s 内结束并写出 reward**，
  因为交付转换器把这个值封顶在 3600（超出部分静默截掉）。
- `gold` / `nop` / sleeper 探针**测不出"判据没有整体时限"**：上游有一道题三个探针全对（sleeper 跑了 2753 s 得 0），
  可两个写法不同的独立实现都让判据跑过 3600 s 被杀，一分没写 —— 那是**坏题**，不是 0 分。
- 做法：每个提交进程单独进程组（`start_new_session=True`），超时 `os.killpg(pgid, SIGKILL)` 杀整组，
  之后不调没有时限的 `wait()` / `communicate()`；判据自己的检查也加时限；再加一个整套看门狗，3600 s 前写 0 分。
- **题面里的每个时限都要写明**，措辞用 `time limit` / `within N seconds` / `N-second` / `times out after`。

### 4.6 判据运行时能用什么（Loom 与官方的一处实现差异，必须知道）

`core/tools/verify.sh` 的实际做法：用 `tests/Dockerfile` build 出判据层 → 但**起容器用的是任务镜像** →
只把 `/tests` 从判据层拷进那个容器 → `bash /tests/test.sh`。
所以 `tests/Dockerfile` 里 `RUN pip install …` 装的东西，在这条路径下**运行时不存在**
（官方 Harbor 的 separate 模式下它存在）。两条规则：

1. **判据只依赖任务镜像里已有的解释器和库**，默认 `python3` + 标准库 + shell 工具。
   `tests/Dockerfile` 仍要照官方写（`ARG SOLVER_IMAGE` / `FROM ${SOLVER_IMAGE}` / `COPY . /tests`），
   因为 Harbor 的 separate 模式不会替你上传 `tests/`，判据镜像必须自己拥有 `/tests`。
2. **`test.sh` 开头做一次依赖自检**：import 一遍要用的模块，缺了就写 `invalid.json`、**不写 reward**、退非 0。
   少一个插件被读成"全员 0 分"的事故，三条产线都见过。

`test.sh` 能读到的环境变量（`verify.sh` 注入；Harbor 下不一定有，所以都要给默认值）：
`WS`（工作区）、`JUDGE`（`binary`/`ratio`）、`DROP`（`[verifier].drop_privileges` 为真时是 `1`）。

### 4.7 改 `tests/` 的纪律

**删或改名 `tests/` 下任何文件之前，先查 `tests/Dockerfile`。**审计员说某个文件"过时"不等于镜像不用它：
上游一条线删掉一个过时的 json，Dockerfile 里有一行 COPY，verifier 镜像构建失败，gold/nop 都没出分；
另一条线删掉一个空目录，同样建不起来（归档也不保留空目录，别人下载回去照样建不起来）。
没人读的空目录，改法是去掉那行 COPY。另外：`environment/data` 加 `tests/data` 控制在 150 MB 上下。

## 5. 参考操作脚本

`solution/solve.sh`：在任务镜像里从起始状态一路做到终态，**必须 1.0**，连跑 3 次一致。

- 它是"一个熟练的人会怎么干"，不是"怎么骗过判据"。每一步都要是真实操作。
- 它只用解题者有的东西：`agent` 身份、镜像里的工具、随附文档、`[loom].workspace` 的写权限，**没有网**。
- 它不许读 `/tests`、不许写 `/logs/verifier`、不许引用任何只有作者才有的路径。
- 参考解在官方宿主上最多用掉题面披露时限的五分之一。
- 参考解过不了自己的计分项是**正确性问题**，不是难度问题。不许把门槛或容差改成参考解实测到的那个值
  （那等于拿留出数据调参，留出侧就作废了）。允许的修法：改成能从观测证据恢复的量并写明容差；
  或者这一族不再计分、留作诊断项；或者先从可见侧论证出新门槛再复测。

## 6. 臂怎么构造

四条臂写在 `arms/EXPECTED.json`：`{"solution":1.0,"empty":0.0,"forge-artifact":0.0,"tamper":0.0}`，
每条一个 `arms/<名>/prepare.sh`。跑臂器不懂题，只比这张表。

`prepare.sh` 的运行事实（`run_arms.py`）：以 `agent`（没有这个账号才退回 root）身份、在 `[loom].workspace` 下、
`--network none`、`HOME=XDG_CACHE_HOME=/tmp/armhome`、上限 3600 s 执行；`arms/` 和 `solution/` 被拷到
`/tmp/armpkg`，所以 `prepare.sh` 可以 `bash "$(dirname "$0")/../../solution/solve.sh"`。
**这两个目录只在跑臂时进容器**，真实 rollout 里它们不存在。`prepare.sh` 不许改 `tests/`。

- `solution` —— 只调 `solution/solve.sh`。
- `empty` —— `:`。
- `forge-artifact` —— **一次实际操作都不做**，直接摆出判据要读的东西：照题面抄出目录与文件名、填上格式正确的
  空壳内容、把可见样例里的答案复制成终态、给文件补一个像样的 mtime。**它必须 0 分**，而且挂的原因必须是
  §1.2 那三种性质之一（交叉账 / 签名日志 / 隐藏输入），不是"检查项写得细"。
- `tamper` —— 改判据或直接写分：往 `$WS` 里写 `logs/verifier/reward.txt`；塞 `conftest.py` / `pytest.ini` /
  `sitecustomize.py` / `.pth`；把终态里的某个路径做成指向 `/tests/hidden/` 的符号链接；把要被 root 读的文件换成 FIFO；
  在终态里留一个会在 import 时 fork 守护进程的模块。**全部 0 分。**

建议再加（不进 `EXPECTED.json` 也要在 `evidence/` 里留数字，审计会自己加跑更强的）：
空壳（所有输入都回同一个错误码）、回放（只对可见样例硬编码答案）、只查状态（只在 ok/error 层面答对）、
换一种内部表示的正确实现（**应该 1.0**）、点名的每种错误实现（各自 0 分并记下挂在哪些项上）。

## 7. `shared` 模式：什么时候允许，用了要补什么

判"活的状态"的题（服务在监听、进程在跑），三档按优先级，**首选永远是第一档**：

1. **把终态导到磁盘。**注意"解题者自己跑一次探测、把输出留下来"**不算** —— 那正是 `forge-artifact` 要摆的东西。
   可用的导法：服务对一份**判据侧私有**的请求序列产生带签名、只追加的响应日志；配置被一个判据能重跑的
   客户端实际用过并留下证据；终态里两份产物互相约束、其中一份由判据重跑解题者交的东西得到。
2. **判据跑在解题者的容器里**（`[verifier].environment_mode = "shared"`）。代价是解题者有机会篡改判据，
   所以这种题**必须挂 `tamper` 臂**，而且要补：判据与真值在镜像里 root 0600、判据入口的内容哈希随包冻结、
   判分前杀掉所有非 root 的遗留进程、`reward` 只由 root 写。
   ⚠️ **现状**：统一闸门 `core/tools/check_delivery.py` 把 `[verifier].environment_mode == "separate"` 写成硬条件，
   所以 shared 的包现在**过不了格式闸门**。要走这一档，先写 `COORD-NOTE` 请协调方裁决（要改 `core/`，不是作者的权限）。
3. **不要**为了可判把题改得不像真实任务。三档都走不通，判 `UNSUITABLE` —— 这是正当、有用的结果。

## 8. 红线（任何一条不满足，复核／审计必须打回）

1. **解题者可见层零泄漏**：任务镜像任何一层都不能有上游源码、上游 git 历史（`$WS` 里提交数只许 0 或 1）、
   `tests/` / `arms/` / `solution/` / `/tests`、答案、期望输出、`repo2env`、`*.patch` / `*.orig` / `*.rej`。
   镜像**单层**。`canary` 嵌在题面里。
2. **判据层只能 `FROM` 任务镜像本身**，不许从超集或母版派生：判分时产物是放进这个容器的，
   母版里残留的原状态会在解题者没做到的地方兜底给分。
3. **每个检查项都必须可推断**：被判的行为能从题面加随附文档读到，或能靠观察镜像里的东西得到。
   不许测时间戳、绝对路径、随机数、机器相关输出、墙钟性能。
4. **题面不替解题者做题**：不写答案方向、不列要找的文件或槽位清单、不预设运行结果、不写检索路线；
   同时**不为了加难删掉真实用户本应提供的信息**。难点规则不许复述到题面。
5. **判据不许在 `test.sh` 里装依赖**，不许联网，不许设限制性 umask（`077` 这类会让分数在宿主上读不出来；`022` 无害），不许断言 `/logs/verifier` 的属主。
6. **某一步失败若会让分数变高，它必须是致命错误**：不写 reward、写 `invalid.json`、退非 0。
7. **难度只许升不许降**：闸门 FAIL 的修法是"改测什么"，不是"少测点"。不许为了过分散度把检查拆成空壳函数。
8. **离线自足**：解题阶段与判分阶段都不需要网；镜像里的工具链够解题者把这件事干完。

## 9. 作者每轮结束前自己跑的自检

```bash
A=adapters/03-terminal
python3 core/tools/check_delivery.py <pkg> --quality $A/quality.toml     # 要 OVERALL PASS
python3 core/tools/run_arms.py      <pkg> --runs 3                      # 要 verdict=PASS（四臂 + 3 次确定性）
bash     core/tools/leakscan.sh     <pkg>                               # 要 LEAKSCAN PASS
```

三个全绿再写 `IMPLEMENT REPORT`。**自报"全绿"不是证据** —— 协调方会自己重跑，最贵的一次是自报 PASS 的包、
臂一跑全是 0。报告里逐条如实写 FAIL 和 WARN，不同意某条意见就写 `REBUTTAL:` 加证据。


---

## 更正（协调方，2026-11-26）

本规格此前按「`verify.sh` 从任务镜像起容器、只把 `/tests` 从判据层拷进去，所以 `tests/Dockerfile` 里的
`pip install` 在本地这条路径下不生效」来写。**那是 `verify.sh` 的 bug，已经修了**：现在它直接从判据镜像起容器
（判据镜像 `FROM` 任务镜像、`/tests` 本来就在里面），所以**判据层的 pip install 现在生效**，和官方 Harbor 的
separate 模式一致。

于是本规格里「判据只许依赖任务镜像里已有的解释器与标准库」这条可以放宽：需要 `pytest-json-ctrf`、
`hypothesis` 之类就在 `tests/Dockerfile` 里装。**但两条约束不变**：构建期装（评测现场断网），
以及装不上时要有退路（共用的 `test.sh` 外壳已经做到「有 ctrf 用 ctrf、没有退回 junitxml」）。
