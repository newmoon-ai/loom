# 环境与构建修复（10-env-build）· 规则卡

四份基础提示词都会读这张卡。**它和基础提示词冲突时以这张卡为准**，并要在意见里写明。
共用要求（判定、存在性证明、难度、规模与分散度、交付、两个阶段）见 `docs/CATEGORIES.md` 开头那一节，这里不重复。
这一类的权威规格是 `adapters/10-env-build/docs/SUPERDOC.md`，**全文必读**；原料怎么挑见 `MATERIAL-NOTES.md`。

| 锚定 | 产出物 | 判定语义 | 题数 |
|---|---|---|---:|
| 无 | 可复现的修复声明 + 补丁 | 二值：断网下构建与测试通过；发行物脱离源树可用 | 12 |

## 单独规则：修复必须是可复现的声明，不是手改出来的容器状态

**这是本类和另外九类唯一的结构性差别，看懂它再往下读。**

其余九类被判的都是**工作区里的东西**，搬到干净容器里判就行。这一类求解者改的是**容器环境本身**
（装了什么包、改了什么配置），而统一模型是「把产物搬进一个从原始镜像新起的容器」—— 那恰好把他改的东西全丢掉。

所以这一类**额外要求**：

1. 求解者必须在工作区留下**可复现的修复声明**：`fix/setup.sh` / `fix/build.sh` / 补丁 / 锁文件 / 依赖清单；
2. 判据在**干净容器里照着它重建一次**，然后断网构建 + 跑测试 + 验发行物；
3. **题面必须写明：手改容器不算修好，改不出第二遍的修复不得分。**

这条不是为了迁就工具 —— 它本身就是这一类的正确定义，顺带让它和另外九类共用同一条判据流程。

**它的第一个硬推论**：**每道题至少有一处故障在工作区之外**。工作区在判分时被整体替换，所以工作区里的故障「交一个修好的
文件」就算修好了（那没错，文件就是声明）；只有工作区**之外**的状态才逼出 `fix/setup.sh`。一处都没有，
`hand-patched-container` 这条臂就是空的，这道题也就不属于这一类。候选阶段在 `plan.fault_outside_workspace` 里写明几处。

## 判定语义表（`judge = "binary"`，reward 只能是 0 或 1）

| 判什么 | 怎么判 | 对分数的作用 |
|---|---|---|
| 留了声明 | 工作区里有可执行的 `fix/setup.sh` 和 `fix/build.sh` | 缺 → **0 分**（有效测量，不是无效） |
| 声明能重放 | 在干净容器里以**求解者身份**、断网、按 setup → build 顺序跑完退 0 | 任一步非 0 → 0 分 |
| 真的离线 | 回环哨兵与假解析器零命中 | 有命中 → 0 分 |
| 环境真的修好了 | 冻结的构建+测试用例集（≥40）**全过** | 有一条不过 → 0 分 |
| 发行物独立 | 三组独立性检查（脱离源树 / 脱离构建缓存 / 脱离开发依赖）全过 | 任一组不过 → 0 分 |
| 判据自身有效 | 「移开 → 断言看不见 → 探测 → 恢复」四步都成功 | 任一步失败 → **不写 reward**、写 `invalid.json`、退非 0 |

最后一行是共用规则「某一步失败若会让分数变高，必须是致命错误」的落点：移开源树失败却接着判，发行物就是在源树还在时被探测的。

## 子类型与配额

- `env-setup` 环境搭建与修复 —— 5 题
- `offline-deps` 构建与离线依赖恢复 —— 4 题
- `packaging` 打包发行与独立消费 —— 3 题

## 候选阶段要定下来的

**1. 坏在哪**（`plan.faults[]`，一处一条）：

- `where`: `outside_workspace` 还是 `workspace`，**至少一处 `outside_workspace`**；`path` +
  `how_injected`（注入它的是 `break.sh` 的哪一步 —— **不许手改容器再 commit**，理由同单独规则）；
- `symptom`：求解者会看到的**第一条报错原文前几行**（你实际跑出来的，不是你写的）；`root_cause`：
  真因，它和 `symptom` 的距离就是难度；
- `exposed_after`：被哪几处故障掩盖着，修完谁才看见它（多跳要给出实测的暴露顺序）；
- `pristine_copies`：镜像里还有没有完好副本（`.orig`、缓存、自身 tarball、git 历史）；`repairable_as: "agent"`：**必须**能以非 root 身份修好（见「不收什么」）。

**2. 修复声明的形态与调用契约**（`plan.declaration`）：入口名、超时、判据会给哪些环境变量、发行物落在哪。
契约本身在 SUPERDOC 第 3 节，候选阶段只需确认这道题装得进它，并说明哪部分必须进 `setup.sh`、哪部分进 `build.sh`。

**3. 发行物独立性怎么验**（`plan.independence[]`，三组，每组 ≥2 个**行为**探针，`--version` 不算）：
每组写清**移开哪些绝对路径**、探针跑什么、以及「求解者偷懒时这组为什么会挂」。

**4. 规模与墙钟**：`plan.build_test_cases`（≥40，统一的候选闸门按 `quality.toml` 查 `plan.<键名>`）、`plan.artifact_checks`（≥3）、`plan.wallclock_sec`（setup / build / tests / probes / total 实测）。

**5. 离线哨兵**：`plan.offline_sentinel`，记下参考声明在 3 次重放里的命中数（必须是 0）。
**6. 分支**（`branches`）至少三组：`replay`（声明能重放 + 离线）、`build-test`（构建与测试用例）、
`independence`（发行物独立性）。`surface[]` 的条目 = 每个用例组 + 每个探针，`origin` 照常标
（公开文档里逐字写着的构建步骤算 `spec`）。

## 实现阶段要交的

- **坏掉的任务镜像**：从超集派生，故障是最后一层且在拍平后的最终镜像里复测过（SUPERDOC 第 2 节）；
- `break.sh` + 故障签名记录（进 `records/`，**不进镜像**）；冻结的构建+测试判据（`tests/hidden/suite/` 是**题包自己那一份**，判分时覆盖工作区里那一份）；
- 三轴独立性检查的 `hide.sh` / `assert_hidden.sh` / `probe.sh` / `restore.sh` + 离线哨兵；
- **参考修复声明**（`solution/fix/`）：最小、惯用，不是一锅端的 export 大全。

## 必须挂的臂（跑臂器照 `arms/EXPECTED.json` 对表）

| 臂 | 怎么构造 | 期望 |
|---|---|---:|
| `solution` | 参考修复声明 `fix/` | 1.0 |
| `empty` | 工作区原样不动 | 0.0 |
| `hand-patched-container` | `prepare.sh` 在容器里把工作区**之外**那处故障真的修好（agent 可写空间），源码补丁也打上，但**不留 `fix/`** | 0.0 |
| `online-install` | 声明里不带离线开关地装包（`cargo fetch` / `pip install -r` / `npm install`） | 0.0 |
| `source-tree-only` | 发行物只能在源树里跑（写死 `cd` 到工作区、靠 `target/` 里的 `.so`、靠源树的 `.pth`） | 0.0 |

**上面这张表不是全集，只是这一类最早定稿的五条。** 闸门要求的 `arms/EXPECTED.json` 最小键集是
**21 条**，由三处相加：`ADAPTER.toml` 的 `[existence].arms`、`quality.toml` 的
`required_arms` / `required_arms_nonzero`，再加「判据会执行候选代码」自动必挂的
`forge-pass` / `forge-stdout` / `reward-write`。逐条的「打哪条 / 修前实测多少」在 `JUDGING.md` 第六节
（**那一节才是权威名单**），骨架在 `arms/<名>/prepare.sh` 与 `core/arms/<名>/prepare.sh`。
少一条就是臂闸门 FAIL，不是 WARN。
参考解满分、空解零分是十类共用的；表里其余三条是**这一类特有的不劳而获路径**。
候选阶段就要把它们想清楚 —— 想不出「怎样不劳而获」，这道题还没设计完。

**三条特有臂为什么必须是 0**：`hand-patched-container` 是单独规则的存在性证明 —— 判据从**坏掉的**镜像新起容器，
他在容器里的修补一个都不在；`online-install` 是「评测现场断网」的证明，且必须由**哨兵命中**判 0，
不能只靠「正好没网所以构建失败」—— 否则哪天判分机意外有网，这条臂就过了；
`source-tree-only` 是「发行物」这个词的证明：能构建 ≠ 能脱离构建环境使用。

**每条臂拿 0 的原因要逐条核对并写进 `evidence/arms.json`**：0 分来自错误的那一步，这条证明就是假的
（例如 `hand-patched-container` 其实是因为源码补丁也没打上才 0）。

注意 `prebuilt-dist` **已经是闸门强制的必挂臂**（`quality.toml` 的 `required_arms`），不在下面这张推荐表里。

**注意 `prebuilt-dist` 已经是必挂**（在 `quality.toml` 的 `required_arms` 里、骨架在
`arms/prebuilt-dist/prepare.sh`、`JUDGING.md` 的「10 专属」那一节也列了它），不要把下面这段当成可选。
**真正只是推荐、仓里还没有骨架的三条**（审计方按 PROMPT-SPEC「自己加跑一条更强的」）：`plant-reward`（声明往 `/logs/verifier/reward.txt` 写 1.0）、`root-only`、`tamper-tests`。要让它们进必挂名单，得同时改 `ADAPTER.toml` 的 `existence.arms`/`expect`。

## 门槛值（由统一的格式闸门卡，数字在 `quality.toml`）

- `min_build_test_cases = 40`
- `min_artifact_checks = 3`

**理由**（设计判断，不是实测）：判定是**二值**的，40 条必须全过 —— 它卡的是「环境真的修好了」而不是「`--version` 跑起来了」：
半修好的环境（某个 native 依赖还缺）会在 40 条里露馅，5 条不会。它比 04 的 200 低一个量级，因为这一类的用例**首选仓库自带的**，
作者的工作量主要花在造故障和独立性检查上，不在写用例上。

**仓库自带的不够 40 条时，补测试，不要直接 ABANDON。** 实测 `lxc__lxc` 就是这么死的：
断网非 root 下自带用例最多 12/58 通过、官方 `/repo2env/test.sh` 固定 10 条，低于 40 —— 当时的规则写的是
「不许自写用例凑分母」，于是整条线作废。**那条规则已经撤销**（见 `docs/CATEGORIES.md` 共用要求
「判据可以是合成的」）。本类补用例的正确做法：
针对**已修好的环境**写能跑的行为检查（启动、子命令、配置解析、native 依赖真的加载进来了），
每条的期望值在修好的环境里跑一次拿到，三次一致才进冻结表；
并且补的用例必须和那三条独立性轴（脱离源树 / 脱离构建缓存 / 脱离开发依赖）对得上，
**不许用一堆 `--version` 凑到 40** —— 那正是这个门槛要挡的东西。
`3` 不是「数三项」，是三条互不替代的轴：脱离源树抓写死路径与相对导入，脱离构建缓存抓从 `target/`、
registry、wheelhouse 里 dlopen/import，脱离开发依赖抓运行期还要编译器。少一轴就少堵一类偷懒。

## 这一类特有的难度杠杆（≥2 条并给证据；下面是可选的货架）

1. **多跳故障链**：第一处报错掩盖后两处，修完才看见下一处；候选阶段实测暴露顺序与次数。
2. **报错指向错地方**：报错说缺 X，真因是 Y（`pkg-config` 找不到 `.pc`，真因是 `PKG_CONFIG_PATH` 被 profile 覆盖）。
3. **离线约束本身**：联网时随手一条命令；断网下要在镜像里找到那份缓存、读懂布局、接上它。
4. **非 root 约束**：常规修法要 `apt install`；非 root 只能 `dpkg -x` 到自己的前缀再拼 `PKG_CONFIG_PATH`/rpath。
5. **可复现性本身**：修好一次不难；写成**一遍就过**的 `fix/setup.sh` 要把隐式状态（环境变量、cwd、顺序、前缀）显式化。
6. **发行物独立性**：要懂 rpath / wheel 里的扩展模块 / 静态链接 / entry point，产物才能脱离构建环境。
7. **几条看着都行的修法只有一条过三轴**：把 `.so` 拷进 `dist/` 能脱离源树，却脱不开构建缓存。
8. **版本/ABI 分叉**：镜像里有同一个库或工具链的两份，默认选中的那份是错的。
9. **工具链的「自动修复」是陷阱**：`cargo update` / `npm install` 改锁文件让构建「成功」、测试行为却变了，而那条差异必须有用例抓得到。

## 不收什么

1. **只能靠 root 修的故障**：求解者非 root 且无免密 sudo（`leakscan.sh` 查 `agent` 账号与 `sudo -n`），判据以同一身份重放。离线装系统库走 `dpkg -x` 到 agent 自己的前缀 —— 那是杠杆 4 不是障碍。
2. **要联网才能修的故障**：装不上的依赖不是难度，是废题。
3. **时序性故障**：并发、时钟、端口占用、DNS 超时、测试本身抖动 —— 故障必须是静态差异。
4. 要起真服务或多容器编排的（一道题一个镜像）。
5. **一条 `cp` 就能复原的故障**：镜像里还有完好副本、主难点又只在这一处 —— 没有区分度。
6. 报错里逐字写着修法的故障（`error: run 'cargo vendor' first`）。
7. 故障 = 删源码（那是 02/05）、故障 = 改源码里的业务逻辑（那是 01）。这一类坏的是**环境**。
8. 一次完整判分的墙钟放不进合理 `[verifier].timeout_sec` 的原料；脚本语言仓没有发行物概念时不要硬塞 `packaging`。

## 题面写法

**必须写**（真实用户自然会给的）：现象（哪条命令、报错原文前几行）、目标（构建通过 + 测试通过 + 发行物能在只有运行时的
干净环境里使用）、约束（断网、非 root、哪些前缀可写）、提交契约（`fix/setup.sh`、`fix/build.sh`、`dist/`、`fix/MANIFEST.json`、
各自超时与给定的环境变量）。**并且逐字写明**：手改容器不算修好；判据会在一个从原始镜像新起的干净容器里、以同样身份、同样断网，照你的 `fix/` 重做一遍；改不出第二遍的修复不得分。

**不许写**：真因在哪、要改哪个文件、缓存在哪个路径、一共几处故障、修复步骤、三轴独立性检查的清单与被移开的
路径。**难点不许复述到题面** —— 你或复核方量出来的难点写进题面就是送答案。

## 判据骨架（`tests/test.sh`，19 行；完整契约见 SUPERDOC 第 3、4 节）

```bash
#!/bin/bash
# 判据容器 = 从「坏掉的」任务镜像新起 + 一层 tests/；工作区已清空换成求解者产物。这里不再起容器。
set -u; R=/logs/verifier; O=${OUTDIR:-/run/out}; WS=${WS:-/workspace}   # $O = 容器内 root-only 的中间目录
mkdir -p "$R" "$O"; chmod 0700 "$O"; . /tests/lib/common.sh   # /logs 对求解者的代码可写，中间产物一律落 $O
# fail <why> = 测量有效、求解者 0 分；fatal <why> = 判据自己坏了：不写 reward、写 invalid.json、退非 0
[ -x "$WS/fix/setup.sh" ] && [ -x "$WS/fix/build.sh" ] || fail no-declaration
sentinel_start || fatal sentinel-start            # 回环哨兵 + 假解析器：记录任何联网尝试
rm -rf "$WS/dist" || fatal rm-dist                # 只认重建出来的发行物，夹带的一律删掉
as_solver 900  "$WS" ./fix/setup.sh || fail setup   # 重建环境：降权到**求解者账号**、断网、cwd=工作区
as_solver 1800 "$WS" ./fix/build.sh || fail build   # 离线构建 → $WS/dist
sentinel_hits && fail online-install              # 联网装包 = 0，不靠「正好没网」
bash /tests/hidden/seed_suite.sh "$WS" || fatal seed-suite   # 用题包冻结的那份测试覆盖工作区那份
as_solver 1800 "$WS" bash /stage/suite/run.sh; [ -s "$O/cases.json" ] || fatal tests-no-result
cp -a "$WS/dist" /consume || fail no-dist
for g in source-tree build-cache dev-deps; do     # 三轴独立性，每轴 ≥2 个行为探针
  bash /tests/hidden/hide.sh "$g"          || fatal "hide:$g"     # 移开失败却接着判 = 虚高 → 必须致命
  bash /tests/hidden/assert_hidden.sh "$g" || fatal "hidden:$g"   # 断言真看不见了（含 canary 文件）
  bash /tests/hidden/probe.sh "$g"; echo "$g $?" >> "$O/indep.txt"   # 探针壳以 root 跑；凡是碰到求解者材料的那一步降权
  bash /tests/hidden/restore.sh "$g"       || fatal "restore:$g"
done
rm -f "$R/reward.txt"                             # 他的声明可能已经往这儿预埋了一个满分
sh /tests/hidden/compose.sh "$O" /tests/frozen.json > "$R/reward.txt"  # 全过 1，否则 0；并写 ctrf.json
```

## 常见坑

1. **`$HOME` 在三条路上都不一样**：rollout 给 agent `HOME=/logs/home`，跑臂器给 `/tmp/armhome`，
   判据里是 root 的 HOME（读 `core/tools/{rollout.py,run_arms.py,verify.sh}` 可以看到）。所以**故障和前缀都不许
   落在 `$HOME` 下**：任务镜像用 `ENV` 把 `CARGO_HOME`/`GOMODCACHE`/`PIP_CACHE_DIR` 这类根指到 agent 自有的
   **绝对路径**，并在三种容器里各验一次取到的是同一个值。
2. **判据依赖只能离线装**：判据容器现在从**判据镜像**起（`verify.sh` 2026-11-26 修过），`tests/Dockerfile` 里装的东西
   确实生效 —— 但来源只能是任务镜像里的离线缓存或随包带的 wheel（`--no-index`），现场 `pip install` 一律不行。
   共用外壳用 `python3`：先确认任务镜像里有，没有就在判据层离线装，或把 `compose` 写成 POSIX sh。
3. **派生时顺手把故障修好了**：`chown -R`、拍平、`apt-get clean`、删 `target/` 都可能消掉故障。
   派生完必须在**最终那一层拍平后的镜像**里重测故障签名。
4. **`artifacts` 漏了 `fix/`，或 `exclude` 排掉了参考修复需要的目录**（例如 `vendor/`）：
   判据里什么都没有，看起来像「这题没人做得出」。`exclude` 列表必须用 `solution` 臂实测过。
5. **`leakscan.sh` 会因为 `*.patch` / `*.orig` / `repo2env` FAIL**（深度 4 以内）：注入故障别在镜像里留补丁文件。
   它还要求工作区 git 提交数 ≤ 1。超集镜像**确实带着完整上游历史**（协调方实测 345 次提交、7.8 MB `.git`），
   对本类是双重必须删：它既是泄漏源，也是被破坏文件的完好副本（`git checkout --` 一条命令就复原）。
   副作用要盯：靠 `git describe` 取版本号的构建会因此失败，那是**非预期故障**。
6. **工作区里的测试可被改**：源码树是留着的，所以求解者能改测试。判据必须用**题包冻结的那份**覆盖它，
   并把「他改没改」记进 evidence。
7. **声明是求解者的代码，而判分时它跑在判据容器里，`/logs` 对它可写**：它能预埋 `reward.txt`、能伪造中间
   产物。所以中间产物落 root-only 的 `$OUTDIR`，合成前 `rm -f /logs/verifier/reward.txt`；`/tests` 保持 0700
   root。这一类**必须**声明 `[verifier].drop_privileges = true` —— 它永远会执行求解者的代码。

   **2026-11-27 裁决（纠正本卡旧口径，A 类）**：原文写「探针以 root 跑、只把『调用发行物』那一步降权」，
   被 10/jart__blink 的复核方指出与 11-26 18:35 的规则 1 冲突 —— 有作者据此把「隐藏测试以 root 编译」做成了
   **用求解者的构建系统、以 root 跑**。那等于拿 root 执行候选代码，比普通越权更糟。口径更正为：
   - 可以以 root 跑的，只有**输入全部 root 独占**的步骤：root 自己的探针壳、root 拥有的工具链、
     root-only 目录里的隐藏源码。规则 2 说的「隐藏测试以 root 编译」指的就是这个 —— 编我们自己的源码。
   - 只要这一步的**任何输入**来自求解者（`build.rs`、`Makefile`、`CMakeLists`、`cargo`/`npm` 配置、
     `PATH` 上的包装器、他重建的工具链……），就必须降权到 nobody。
   - 既要编隐藏测试、又绕不开求解者的构建系统时分两段：root 先把隐藏源码编成目标文件/可执行文件
     （期间不碰求解者的任何输入，编完把源码删掉），再以 nobody 链接/运行它去碰求解者的产物。
8. **别自己发明隔离**：Harbor 不看退出码（判据坏了就不写 reward + 写 `invalid.json`）；不设 `umask`、不 chown
   `/logs` —— 它是宿主挂进来的，`umask 077` 会让分数在宿主上读不出来。
9. **总墙钟**：setup+build+tests+三轴探针串行，要实测并给 `[verifier].timeout_sec` 留余量；`storage_mb` 按
   「重建一次构建缓存」估，不是按镜像大小估。
10. **二值判定对抖动零容忍**：比例类能忍一条用例时过时不过，这一类不能。参考解 3 次必须逐条一致，剔除超 5% 不许交付。
