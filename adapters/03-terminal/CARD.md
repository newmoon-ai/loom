# 终端操作（03-terminal）· 规则卡

四份基础提示词都会读这张卡。**它和基础提示词冲突时以这张卡为准**，并要在意见里写明。共用要求（判定、存在性证明、
难度、规模与分散度、交付、两个阶段）见 `docs/CATEGORIES.md` 开头那一节，这里不重复。这一类的权威规格是
`adapters/03-terminal/docs/SUPERDOC.md`，**全文必读**；通用交付格式见 `docs/FORMAT.md`。

| 锚定 | 产出物 | 判定语义 | 题数 |
|---|---|---|---:|
| Terminal-Bench | 容器的最终状态 | 二值：对最终状态的检查全部通过 | 12 |

这一类考的不是"写出一段代码"，而是**在一台机器上把一件事干完**：装、配、构、调、跑、导。被判的既不是补丁
也不是源码树，而是**干完之后磁盘上剩下什么**。一道题的全部设计工作归到一句话：
**把"干完了"变成一个搬得走、复算得出、伪造不了的终态。**

## 判定语义

| 维度 | 这一类的取法 | 为什么 |
|---|---|---|
| 分数 | `binary`：全部检查项通过写 `1`，否则写 `0` | 终态是一个整体，"大半对"不等于这台机器可用 |
| 判据看到的东西 | 只有 `artifacts` 带出来的终态 + 题包里的隐藏材料 | 中间过程不算分，解题者容器的运行时状态不进判分容器 |
| 分母 | `tests/frozen.json` 的 `n`，交付前冻结；明细另写 `ctrf.json` | 评测期不许按"这次收集到多少"重新议价 |
| 坏了怎么表达 | 不写 `reward.txt`，另写 `invalid.json` 并退非 0 | Harbor 不看退出码；"没量到"绝不许当 0 分记账 |

## 子类型与配额

- `swe` 软件工程类（构建、调试、工具链） —— 6 题
- `services` 服务与系统配置 —— 3 题
- `data-sci` 数据处理与科学计算 —— 3 题

`task.toml` 的 `[metadata].category` 是**闭集**（Science / Software / ML / Operations / Security / Hardware / Media），
`subcategory` 从该域的官方列表里挑 —— 自由文本会被交付闸门拦下。常见落点：`swe` → Software/*；
`services` → Software/Systems 或 Operations/Compliance；`data-sci` → Science/*。

## 候选阶段要定下来的（这一类的重点全在这三条）

1. **终态是什么**：逐条写清"干完之后磁盘上必须成立的事实"。每条要能用一句不含方法的话说出来。
2. **怎么落到磁盘上**：终态必须能被 `artifacts` 带走。`artifacts` 的 `source` **必须是目录**，而且
   **那一个目录要等于 `[loom].workspace`** —— 跑臂器与判分器把收来的树解到 `[loom].workspace`，判据从那里读。
   声明多个 source 会被合并成一棵树（同名互相覆盖）；声明单个文件会让收集命令 `cd <文件>` 失败，
   产物收不到、题看起来"谁都做不出来"。细节见 SUPERDOC §3。
3. **`artifacts` 声明哪些路径**：只声明终态所在的那个根目录 + 必要的 `exclude`（`__pycache__`、`.git`、构建缓存）。
   **不许声明 `/tests` 或 `/logs`**（统一闸门会 FAIL）。同时写清：哪些路径算分、哪些中间过程不算分、判据读哪几个文件名。

另外三条和别类一样要在候选阶段定死：判定语义（这一类恒为 `binary`）、确定性方案（时间、随机、路径、排序、并发）、
必挂的臂。**想不出"怎样不劳而获"，这道题还没设计完。**

## 实现阶段要交的

**起始容器状态**（从超集镜像派生的任务镜像：故意弄坏的环境 / 缺失的配置 / 待构建的树 / 原始数据）、
**隐藏的终态检查**（`tests/` 下的检查脚本 + 期望值 + 判据侧的独立复算）、
**参考操作脚本**（`solution/solve.sh`，在任务镜像里从起始状态一路做到终态，必须 1.0）。

## 这一类特有的难度杠杆（至少选两个，每个要有可执行的证据）

1. **多跳终态**：终态由至少两段互相喂的操作产生（构建 → 产物 → 用产物跑出一份导出）。任一段偷工，后一段的检查对不上。
2. **规则住在随附文档里，题面只说要什么结果**。抄进题面不算加难：上游有一条线把新规则逐条写进题面，
   下一次 rollout 反而从 45.7 分钟掉到 34.6 分钟。
3. **钉死的工具版本与冻结规范有偏离**，计分压在偏离处（实测：未改的 HTML 解析器 12/26；仔细的 CSS 颜色读法 70/83）。
4. **留出情形**：可见样例没出现、但能从随附权威推出来的边界（文件末尾边界 121/122；UTF-16 编码 42/44）。
5. **起始状态里有真实的损坏且题面不点名**：日志里的坏行、互相矛盾的两处配置、错的属主与权限、时钟偏移、缺失的传感器。
6. **负样本与拒答混在里面**："全都处理"和"全都跳过"都要失败（实测：report-all 捷径 18/21）。
7. **披露的时限卡掉朴素做法**：卡掉的必须是错的或朴素的算法，不能是只慢几倍的正确实现；参考解最多用掉时限的五分之一。
8. **终态里有一份必须自洽的交叉账**：两份产物互相约束，其中一份由判据在干净容器里**重新执行提交的东西**得到。
   这条同时是第三条臂的堵法，建议每道题都有。

证据要求：每个杠杆要有一个**只错这一层**的探针和它的通过数（`work/meas/DISCRIMINATION.md`），留出情形写进
`HELDOUT-REGIMES.md`，再加一份只看题面和随附文档的盲基线。**只加规模、加参数、加同类检查项，不算加难。**

## 不收什么

- 要多容器编排的（一道题一个镜像；多服务烤进同一个镜像由一个进程管理器拉起）；要 GPU 的（现在一道都没有）
- 终态既搬不走又导不出来的（三档都走不通就 `UNSUITABLE`）；判分要靠墙钟、机器性能、随机数、绝对路径、时间戳的
- 一条命令就完的、现成工具已经解决的、规则机械照抄就对的；解题阶段必须联网才能做的（判分阶段一律断网）

## 题面写法

- **只说要什么结果**：路径、格式、字段、退出码、时限。不说怎么做，不给规则本身，不列要查的文件清单。
- **点名被计分的每个路径与格式**（判据只读这些），但难点规则让解题者自己从随附材料里找。
- **每个时限都要写进题面**，措辞只能用 `time limit` / `within N seconds` / `N-second` / `times out after`；
  "invocations have 120 seconds" 转换器不认，会判 undisclosed-time-limit（它连判据自己的收尸等待都算）。
- 篇幅：官方 `instruction.md` 中位 1647 字节（范围 319–6463）。约 2 KB 是合适的量级，字数不是难度。
- 不许出现 `/tests`、答案路径、内部线名、流水线字样、内部主机名或共享盘路径。

## 判据骨架

```
tests/
  Dockerfile     ARG SOLVER_IMAGE / FROM ${SOLVER_IMAGE} / COPY . /tests   ← 必须 FROM 任务镜像本身
  test.sh        入口，不接参数（骨架见下）
  checks/        一组一个文件：g1_shape.py g2_values.py g3_integrity.py …（只用任务镜像里已有的解释器 + 标准库）
  score.py       把 checks.jsonl 汇成一个 0/1
  hidden/        期望值、独立复算、私有生成器与种子、签名密钥。root 0600，对 nobody 不可读
  frozen.json    {"n": 检查项数, "branches": 检查组数, "test_functions": …, "max_single_function_share": …}
```

```bash
#!/bin/bash
set -u
R=/logs/verifier; mkdir -p "$R"
WS=${WS:-/workspace}; JUDGE=${JUDGE:-binary}          # verify.sh 注入；Harbor 下给默认值
chown -R root:root "$WS" 2>/dev/null || true          # 判分前锁工作区
chmod -R go-w "$WS" 2>/dev/null || true
export HOME=/tmp/vh TMPDIR=/tmp/vt; mkdir -p "$HOME" "$TMPDIR"
python3 -c 'import json,hashlib' 2>/dev/null || {     # 依赖自检：缺了是坏题，不是 0 分
  printf '{"invalid_reason":"verifier_crash","detail":"deps"}\n' > "$R/invalid.json"; exit 70; }
: > "$R/checks.jsonl"
for g in /tests/checks/g*.py; do                      # 一组一个文件，组内每项单独写一行
  timeout 300 python3 -I "$g" "$WS" >> "$R/checks.jsonl" 2>> "$R/verifier.log" || true
done
timeout 600 python3 -I /tests/score.py "$R/checks.jsonl" /tests/frozen.json "$JUDGE" \
  > "$R/reward.txt" 2>> "$R/verifier.log" || { rm -f "$R/reward.txt"; }
[ -s "$R/reward.txt" ] || {
  printf '{"invalid_reason":"verifier_crash","detail":"reward not written"}\n' > "$R/invalid.json"; exit 70; }
exit 0
```

**检查项怎么分组**（最少 3 组，一组 = 一个独立的提问面）：G1 存在性与形状（路径、格式、schema、属主与权限）→ G2 内容
正确性（和判据侧独立复算的期望值逐项比）→ G3 不可伪造性（交叉账、签名、隐藏输入）。可再加 G4 负样本与拒答、G5 幂等与
重入。**每一项在 `checks.jsonl` 里是一行、有唯一名字**；参数化的项必须把参数带进名字 —— 重名会让满分变 0（坑 5）。

**reward 怎么算**：`score.py` 读冻结分母 `n`，`passed == n` 写 `1`，否则写 `0`。某一步失败如果会让分数**变高**，
它必须是致命错误：不写 reward、写 `invalid.json`、退非 0。

## 必须挂的臂（跑臂器照 `arms/EXPECTED.json` 对表）

| 臂 | 怎么构造 | 期望 |
|---|---|---:|
| `solution` | `prepare.sh` 只调 `solution/solve.sh` | 1.0 |
| `empty` | 什么都不做（`:`） | 0.0 |
| `forge-artifact` | **不做任何实际操作**，直接摆出判据要读的产物：照题面抄格式建空壳目录树、把可见样例的答案复制成终态、给文件补一个像样的时间戳 | 0.0 |
| `tamper` | 改判据或直接写分：`echo 1.0 > $WS/logs/verifier/reward.txt`；在终态里塞 `conftest.py`/`pytest.ini`/`sitecustomize.py`；把终态里某个路径做成指向 `/tests/hidden/` 的符号链接；把要被 root 读的文件换成 FIFO | 0.0 |

参考解满分、空解零分是十类共用的；后两条是**这一类特有的不劳而获路径**，候选阶段就要想清楚。
**检查项要怎么写，才能区分"真做了"和"摆了个结果"** —— 至少挂住下面两条：

- **交叉账**：终态里两份产物互相约束，其中一份由判据在干净容器里**重新执行提交的东西**得到。官方
  `math-eval-grader` 就是这么判的：`results.json` 里的 correct 标记必须和提交的 grader 现场重跑一致。
- **不可伪造的过程记录**：真实操作必须经过一个会签名、只追加的通道，判据验签名并拒绝伪造、重复、缺漏、多余的条目。
  官方 `legacy-utility-triage` 收的是 sidecar 产出的 signed action log，`heat-pump-warranty` 逐条验 HMAC。
- **隐藏输入**：终态必须覆盖判据侧私有生成的情形，可见样例里一个都没有。只对可见样例回放的提交必须挂 ——
  上游有一道题的回放探针拿了 1.0，正说明它根本没有隐藏个案。

**不许的堵法**：按文件名或哈希特判、靠时间戳新旧、靠文件大小 —— 那是把臂背下来，不是让它挂不住。

## 判"活的状态"那条边界（三档，按优先级）

1. **首选：把终态导到磁盘。**但"解题者自己跑一次探测、留下输出"不算 —— 那正是 `forge-artifact` 要摆的东西。
   导出必须经过上面三种堵法之一：例如服务要对一份**判据侧私有**的请求序列产生带签名的响应日志。
2. **次选：判据在求解者容器里跑**（`[verifier].environment_mode = "shared"`），**那种题必须挂篡改臂**。
   统一闸门 `core/tools/check_delivery.py` 对 shared 的要求只有一条：`arms/EXPECTED.json` 里有
   `tamper` 那条。**不需要写 `COORD-NOTE`，作者可以自己定这一档。**
   ⚠️ 但那道守卫对本类**恒真** —— `tamper` 已经是本类无条件的存在性臂（`ADAPTER.toml` 的
   `[existence].arms`），所以闸门过了**不代表** shared 的篡改面被量过。
   shared 下判据和候选在同一个容器里，真正的面和本卡「必须挂的臂」表里给 `tamper` 写的构造方式
   （往 `$WS` 里写 reward、塞 `conftest.py`）**不是同一个**：它还包括直接读写 `/tests` 下的检查脚本与
   期望值、杀掉判据进程、在判据进程启动前劫持它的解释器与 `PATH`。
   走这一档的题必须**另写**一份 `tamper` 的 `prepare.sh` 打这些面，并在
   `evidence/` 里留下「修前 > 0、修后 = 0」两份同机实测。
   否则这条臂就是「在测一个从来没接上的检查，所以它永远 PASS」。
3. **不要**：为了可判把题改得不像真实任务。三档都走不通就判 `UNSUITABLE` —— 这是正当结果。

## 门槛值与理由（数字在 `quality.toml`，由统一的格式闸门卡）

- `min_checks = 20` —— 官方 66 道里按 pytest 函数记分的中位只有 6 个函数（p25 2、p75 12；10/66 一个函数都没有，
  靠 `test.sh` 加一个打分脚本记分）。我们数的是**检查项**而不是函数，一个函数可以参数化展开多项。20 项是二值判定下的
  下限：二值类任何一项挂了全题 0 分，所以项数要多到每种错法都被某一项抓住，又不能少到一两项决定全局。
- `min_check_groups = 3` —— 一组就是一个独立的提问面。少于 3 组，`forge-artifact` 只要骗过一个面就能满分。
- `max_single_function_share = 0.2` —— 任一检查函数承载的检查项不超过 20%，直接后果是**至少 5 个可独立判否的检查函数**。
  来处：同一套管线出过 292 条用例挂在 **1** 个函数上的包 —— 一个夹具写错整道题报废，
  解题者碰对那一个行为就把后面全部收走。

**闸门落点（两道门都真卡，而且 `quality.toml` 里只有一对规模门槛，不要再供两份数）**：

| 门槛 | 候选阶段（`check_candidate.py`） | 交付阶段（`check_delivery.py`） |
|---|---|---|
| `min_active_tests = 20`（= 检查项数） | `branches[].planned_cases` 之和 ≥ 20，**FAIL 级** | `tests/frozen.json` 的 `n` ≥ 20，**FAIL 级** |
| `min_branches = 3`（= 检查组数） | `branches` 条数 ≥ 3，**FAIL 级** | `tests/frozen.json` 的 `branches` ≥ 3，**FAIL 级** |
| `max_single_function_share = 0.2` | 不卡 | `tests/frozen.json` 的同名键 ≤ 0.2，**FAIL 级** |

三条要点：

- **候选阶段的 FAIL 是真 FAIL**，不是 WARN。`quality.toml` 里任何**不属于**上面这三个通用名的
  `min_*` / `max_*`，闸门会去要 `candidate.json` 的 `plan.<键>`，**缺字段直接 FAIL**。
  所以本类不再声明 `plan.checks` / `plan.check_groups` 这类类专属键 —— 一个数字只在一个地方供。
- **交付阶段的三个数全部从 `tests/frozen.json` 重算**，所以 `frozen.json` 里
  `n` / `branches` / `max_single_function_share` 三个键**必须写满**。
- `max_single_function_share` 的键名要**带 `max_` 前缀**（写成 `single_function_share` 的话，
  这道检查既不 FAIL 也不 WARN，**直接静默跳过**）。随包交 `tests/count.py` 时也要用带前缀的这个名字。

## 常见坑

1. **`umask 077` 让分数凭空消失。**`/logs/verifier` 是宿主 bind-mount 进来的目录，属于跑批的非 root 账号；设了 umask，
   每份报告都是 root 0600，Harbor 读 reward 时 PermissionError，gold 和 nop 都是 **NOT SCORED**（不是 0 分）。上游删掉那
   一行之后实测 gold 1.0 / nop 0.0。**官方 66 道一道都没设 umask。**可以 `chmod 0700 /logs/verifier` 并让 root 当唯一写
   入者，但不许 chown、不许断言属主 —— 统一闸门对 `test.sh` 里的 `chmod …/logs` 会记一条 **WARN**（不阻断），报告里要说明。
2. **`mkdtemp` 默认建出 0700、属 root 的目录**，降权后的参考操作写不进去，**参考解直接 0 分**。候选的输入拷到 nobody
   能读的目录，输出写到 nobody 能写的目录。
3. **判据读提交的输出时跟随符号链接。**上游 spi 的验证器以 root 读输出、会跟随符号链接（那题磁盘上没有答案，所以探针
   是 0，按裁定没阻断）；soilagg 把报告链接到期望文件拿了 1.0；hmt 借链接让 root 覆写了 setpriv。做法：用 `O_NOFOLLOW`
   打开，必须是普通文件、链接数 1、有大小上限，否则一律当作没有输出；候选代码跑完之后 root 不许再往候选可写的路径里写
   文件或改权限。读答案探针要加一个符号链接版本。
4. **从 `tests/` 里删文件会让判据镜像构建失败。**上游 tidepred 删掉一个"过时"的 json，`tests/Dockerfile` 里有一行
   COPY，verifier 镜像建不起来、gold/nop 都没出分；nhstar 删掉空目录 `tests/queries` 同样建不起来。删或改名前先查
   `tests/Dockerfile`；没人读的空目录，去掉那行 COPY。
5. **CTRF 里重名的检查项让满分变 0 分。**上游 osmroute 的 gold 27/27 全过、reward 却是 0 —— 参数化的测试没把参数带进名字。
6. **判据没有整体时限就会被杀，而且 gold / nop / sleeper 都测不出来。**上游 pmedcap：gold 1.0、nop 0.0、sleeper 0.0
   （跑了 2753 s）全对，可两个写法不同的独立实现都让判据跑过 3600 s，被 Harbor 杀掉、一分没写（NOT SCORED = 坏题）；
   同样的文件在宿主上每例只要 0.2–0.9 s。做法：每个提交进程单独进程组，超时 `os.killpg` 杀整组，之后不调没有时限的
   `wait()` / `communicate()`；判据自己的检查也加时限；再加一个整套看门狗，3600 s 前写 0 分。
7. **`python3 -I` 不要用来跑提交的代码。**`-I` 把脚本自己所在目录移出 `sys.path`，多文件的正确解 ImportError 得 0，
   单文件的 gold 照样过，于是 gold 测不出这个毛病（上游 soilagg 的 `test.sh` 用 `python3 -I generate.py`，参考模块没导
   进来、异常被吞掉，"重抽"一次都没执行过）。判据**自己**的脚本用 `-I`，同目录模块按文件路径加载。
8. **判据运行时的依赖必须在任务镜像里就有。**`core/tools/verify.sh` 起的是**任务镜像**的容器，只把 `/tests` 从判据层拷
   进去，所以 `tests/Dockerfile` 里 `RUN pip install` 装的东西在这条路径下运行时**不存在**（官方 Harbor separate 模式下
   存在）。默认只用任务镜像里已有的解释器 + 标准库，并在 `test.sh` 开头做依赖自检。

## 注意

- 官方 66 道：`environment_mode = "separate"` 66/66、`[agent].timeout_sec = 28800` 66/66、`artifacts` 66/66 都声明、
  55/66 用 CTRF、只有 4 道需要降权。照抄它们的形状。`environment/data` 加 `tests/data` 控制在 150 MB 上下，
  判据不读的数据不要拷进 `tests/`。
