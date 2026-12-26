# 发版记录

> **历史资料**　下文保留早期版本的设计与记录。新部署请阅读[接入说明](SETUP.zh-CN.md)，当前交付以[题包规范](RELEASE.md)和[工作区验收](P19-WORKSPACE.md)为准。

每一版是一个 git tag（`loom-<UTC 日期>-<序号>`），由 `tools/release.sh` 打、推、释放到合成机并把 `current` 指过去。
**每一轮 agent 都按 `current` 启动，所以总是最新一版**；一轮中途发了新版，这一轮剩下的调用仍用它启动时那一版
（`env.sh` 把 `$CODE` 解析成物理路径）。每一轮的 `rounds/<角色>-rN.meta` 里有 `loom=<tag>`。

提示词的沉淀走这条路：协调方在战役里发现的规则，先经 `in/INBOX-*.md` 热更新到在跑的线，**同一天收进基础提示词、
升版本号、重渲染、发一版**。收件箱只是送达手段，提示词才是沉淀。

| tag | 四份提示词 | 这一版沉淀了什么 |
|---|---|---|
| `loom-20261126-1` | s1-author-v7 · s1-review-v6 · s2-author-v8 · s2-audit-v5 | 2026-11-26 一天的战役教训收进提示词：偏易照常收敛 / READY（只因难度不许 REVISE）；哪些问题带到实现阶段；题包只有一个位置（绝对路径）；READY 盖不过必过闸门；环境性跳过不算剔除；编译缓存是泄漏；认真读者的材料与交付逐字节一致；判分用例之间隔离；docker 卫生（--rm / 前缀）；全盘搜索不许 `grep -r /`。引擎：判分不再删任务镜像、跨线容器不再重名、COORD-NOTE 会变成事件、十类泄漏闸门必过、GC 不被旧快照钉住。 |
| `loom-20261126-2` | 同上 | 06 重构 CARD 新增「复核实测抓到的绕过」：五条线（stripe、arx、glib、lxc、mgba）复核意见汇总出的七种结构判据绕过（改名搬目录、复制实现、空壳收敛点、转发垫片、前缀白名单、改支撑代码、判分语义误伤）与堵法 —— 06 是唯一没有主线收敛的类。另含思考强度开关（默认不变）。 |
| `loom-20261126-3` | s1-author-v7 · s1-review-v6 · s2-author-v9 · s2-audit-v6 | **判据隔离**（A 类，十类一致）：执行候选代码一律降权到 nobody、隐藏数据 nobody 不可读、结论不由候选进程自报、计分前清场最后写分；两条新必挂臂 forge-pass / reward-write。框架：verify.sh 的 /logs 从 0777 改成 root 0755、以 root 跑 test.sh；格式闸门对没降权的判据判 FAIL。起因：07/etcd-io__raft-smoke 审计两种伪造都拿满分，29 个题包里 9 个判据没降权（含已交付的 07/etcd-io__raft）。 |
| `loom-20261126-4` | 同上 | derive_image.sh 先清理、后压成 Initial commit（原先顺序反了，`.repo2env` 删了却留在提交里，02/alexellis__derek 主线审计 MUST-FIX），提交后自查残留；leakscan 新增「Initial commit 里没有环境构建残留」。 |
| `loom-20261126-5` | s1-author-v7 · s1-review-v6 · s2-author-v10 · s2-audit-v7 | 认真读者基线的两个阶段接上了：候选阶段复核方测过的，实现阶段收原始结果 + 「测量材料 vs 交付材料」逐字节 diff，只差 canary 行或纯格式的不用重测（03/tobert__pcstat 审计的 COORD-NOTE）。 |
| `loom-20261126-6` | 同上 | docker_gc 认 `loom-task` 标签：任务镜像挂了固定标签后不再是悬空镜像，旧轮次的攒到 39 个 / 70 GB 删不掉；没有当前题包引用、没有容器在用的照样清。 |
| `loom-20261126-7` | s1-author-v7 · s1-review-v6 · s2-author-v11 · s2-audit-v8 | derive_image 拍平时滤掉 REPO2ENV_* 与指向 /etc/repo2env 的 BASH_ENV，leakscan 卡镜像 Env；「空解能过 ≤10%」写清怎么数（空检查重写、回归检查不计入分子）。来自 03/opsengine__cpulimit-smoke 审计 COORD-NOTE。 |
| `loom-20261126-8` | 同上 | 06 重构 CARD：推荐「双向打桩判所有权」—— 桩新位置行为必须挂、桩旧位置行为必须照过，不按名字 / 文件判；按名字绑定的结构判据被 arx、mgba、stripe 连续绕过三轮。 |
| `loom-20261126-9` | 同上 | docker_gc 清 agent 自建的 `loom-*` 镜像：超过 12 小时、没有容器在用、没有题包引用的才清（原先从不碰，103 个、近 2 小时新增约 97 GB）；超集与当前任务镜像不动。 |
| `loom-20261126-10` | s1-author-v7 · s1-review-v6 · s2-author-v12 · s2-audit-v8 | **共用判据模板按判据隔离重写**：两种模式 ——（a）候选是独立进程：pytest 以 root 跑、调候选用 `tests/lib/as_nobody`；（b）候选要 import：nobody 的 pytest 只写观测值、root 用 `hidden/compare.py` 比对出分、没有就判没量到；写分前清 nobody 进程。02 CARD 旧骨架作废（它让 nobody 跑整段判据、/tests world-readable、报告目录 0777，xurl 据此被伪造满分）。格式闸门：中间产物 0777、/tests 对候选可读 → FAIL；降权包住判据本身又没有 compare.py → WARN。 |
| `loom-20261127-1` | 同上 | docker_gc 加「同仓被取代的旧标签」：一条线迭代原型时每次 build 一个新标签（实测 `loom-sparsemat__sprs-prep` 攒了 9 个、每个 23.2 GB），同一 repo 只留最新的，更旧的超过 `--stale-tag-hours`（默认 2）、无容器在用、无题包引用的清掉。另修 `campaign_progress.py` 少 `import sys`（报错时自己先崩）。 |
| `loom-20261127-2` | 同上 | `derive_image` 统一锁 `/root`（实测 5 条线是 2770 root:agent，解题者账号在 agent 组里就能读写 root 家目录）并清 repo2env 的 apt 痕迹（`99repo2env`、`repo2env-local.list`、`repo2env-apt-missing.txt`、`/opt/debs`，3 条线中招 —— 它们直接泄漏环境怎么搭、哪些依赖关键）。 |
| `loom-20261127-3` | 同上 | 补上一版闸门的**假阴性**（06/arx 审计指出）：中间产物目录的检查改成正向要求 —— 用了 `OUTDIR` 就必须 `chmod 0700`/`go-rwx` 锁成 root-only，光「没写 0777」会放过默认 umask 的 0755（候选能列目录就能从逐 case 的文件名读出 case 身份）；`install -d -m 0777` 也纳入 FAIL。加回归测试。 |
| `loom-20261127-4` | s1-author-v7 · s1-review-v6 · **s2-author-v13** · **s2-audit-v9** | **A 类裁决：判定不能来自链入候选代码的进程。** 05/google__nftables 的审计实测：候选在非测试文件的 `init()` 里代理 `os.Stdout`，给框架打印的每行 `=== RUN TestX_<随机后缀>` 补一条同名 `--- PASS`，真分 0.799 的基座上拿到 **0.966** —— 不需要知道后缀、不读隐藏文件、无禁用构造（Go 的 `testing` 在 `init()` 之后才保存 `os.Stdout`）。「随机测试名后缀」最低方案作废；框架的 `--- PASS`/`ok`、候选进程写的 `ctrf.json`/`junit.xml`/退出码一律只当日志。合法来源只有 (a) 候选独立进程 + root 比对输出、(b) 必须 import 时测试只输出**语义观测值** + root 用 0600 期望值比对（`compare.py`：每叶恰好一条、重复/缺失判失败、表外 id 丢弃、逐值严格比）。新增必挂臂 `forge-stdout`。 |
| `loom-20261127-5` | 同上 | 新工具 `coord_revoke.sh`：协调方撤回某轮 READY、按新规则重走一轮（改标记 + 补 request + 重拼下一轮 + 改 STATE + 放行，一步不漏）。11-26/27 手工撤回过三次，每次都要记五个步骤。 |
| `loom-20261127-6` | 同上 | 泄漏闸门的类级假阳性（08/coreutils 审计请求修闸）：求解者层原先一见 `$WS/tests` 就 FAIL，而很多上游仓库自带 `tests/`，08 门禁类的题**就是要检查它**（coreutils 有 910 个 git 跟踪文件，删了毁材料）。改成只查里面有没有我们的东西：`hidden/`、判据脚本、冻结表、标签表、期望值。`arms/`、`solution/`、`/tests` 仍是硬失败。 |
| `loom-20261127-7` | 同上 | **08 门禁类的类级机制修正**（08/baekjoon 审计）：实测三种「不实现规则、只查与基线不同的文件」的增量门禁，在 445 文件的**没清债脏树**上全部 reward=1、31/31。三层根因：①「提交树被自己的门禁接受」是候选自证 → 判据必须用 root-only 参考检查器独立判「树干不干净」；② 叠加样本后 `cp -a` 保留 mtime，样本身份泄漏 → 一律 `touch -d @0`；③ 要真正的跨文件负样本（改 A、违规在没改的 B）。新增必挂臂 `incremental` 必须 0。 |
| `loom-20261127-8` | 同上 | 纠正 10-env-build CARD 的旧口径（10/jart__blink 复核方指出）：原文「探针以 root 跑、只把调用发行物那一步降权」与 11-26 18:35 规则 1 冲突，有作者据此把「隐藏测试以 root 编译」做成了**用求解者的构建系统以 root 跑** —— 拿 root 执行候选代码。更正：只有**输入全部 root 独占**的步骤才能以 root 跑；任何输入来自求解者（build.rs / Makefile / cargo 配置 / PATH 包装器）都必须降权；两者都要时分两段（root 先编隐藏源码成目标文件并删源码，再以 nobody 链接运行）。 |
| `loom-20261127-9` | 同上（s2-audit 文字补充） | **门槛豁免机制**（05/nftables-smoke 的裁决请求）：`[loom].quality_exemptions` + 必填理由，把指定门槛从 FAIL 降成 WARN 并打出理由，审计判断正当性。来处：上游 238 条里 84 条在判分环境自己 skip（要 root），而隔离要求以 nobody 跑，能跑的只剩 64 条、低于本类 80 的下限 —— 作者既不许删测试也不许缩 scope，无论怎么改都过不了这道闸门。 |
| `loom-20261127-10` | 同上 | 两条闸门盲区（01/regexp2 与 08/uxplay 的审计各报一条）：① 判据里任何「所有人可写」的动作都 FAIL，不再只认 shell 的 `chmod 0777` —— 包内 `harness.py` 用 `_chmod_tree(base, 0o777)` 把判据临时树和依赖缓存放成 777，上一版两条相关检查都打了 PASS；② `/logs/verifier` 只许放最终三件 —— `samples.tsv`、含真值的 `verifier.log` 落进去就等于把答案给了以 nobody 运行的候选。 |
| `loom-20261127-11` | 同上 | `verify.sh` 判分三步改用 `bash --noprofile --norc`（原先 `bash -lc`）：官方判分在**求解者待过的同一容器**里跑，`/root/.bashrc` 可能已被求解者改过（实测 10/vstgui 的任务镜像 `/root` = 2770 root:agent、dotfile 664 组可写），登录 shell 会 source 它们，而这几步在 root 下 —— 等于拿 root 执行求解者的代码。另修 `run_arms.py` 的 `determinism` 字段少写第一次（审计拿到 2 个值、包内是 3 次，白问一轮）。 |
| `loom-20261127-12` | s1-author-v7 · s1-review-v6 · **s2-author-v14** · **s2-audit-v10** | **外部质检（ACCEPT-20261126）的三条必修 + 两条闸门假阴性。** ① 新 A 类规则：判分期候选可读的地方不许有参考实现 —— 质检在 03/pcstat 发现 `tests/engine.py` 把 `/tests/oracle.py` 拷到 `/run/work/pub/`（0644、父目录 0755），转调一下就白拿 g3 的 97 条（同 ProgramBench 的 `/opt/*-reference` + exec wrapper 108/108）；新增必挂臂 `wrapper`，跑臂器加 `refscan`（solution 臂跑一次，在判分容器里以 nobody 比 `/tests` 全部文件的内容哈希，命中即 FAIL）。② `/logs` 检查认变量路径：原先只匹配字面量，而 08/uxplay 写的是 `"$R/samples.tsv"`（R=/logs/verifier），真值泄漏被判了 PASS。③ `leakscan.json` 从 38 字节自述变成真证据（目标镜像 id、逐条规则、命中、工具版本、时间戳 + `leakscan.txt` 明细）。④ `check_delivery` 打印闸门版本（「闸门全过」要有时效）。 |
| `loom-20261127-13` | 同上 | 修 `refscan` 上线即误报：参考集原先取 `/tests` 全部文件，而 `/tests/tests/` 下是**本来就公开**的上游测试套件，工作区里当然有同样内容（01/jinzhu__copier 的 9 个 `*_test.go` 被当成泄漏、arms 判 FAIL）。参考集收窄为「顶层判据脚本 + frozen 表 + `hidden/` 全部」，命中也不再算工作区内的路径。 |
| `loom-20261127-14` | s1-author-v7 · s1-review-v6 · **s2-author-v15** · **s2-audit-v11** | **新 A 类规则：「从 X 重建」必须封闭。** 03/libfaketime 的审计把修正源整份放到提交根 `/workspace/impl.c`、`src/libfaketime.c` 换成 103 字节的桩 `#include "/workspace/impl.c"`，判据的 `_rebuild` 只拷 `src/*.c\|h` 进重建树，但编译器按绝对路径读到了范围外的文件 —— 重建成功、`g3_*` 全过、**reward=1.0**，而题面要求「`src/` 里是修正后的源码」。规则：重建要在只有那个范围可达的环境里跑（拷进 root 隔离树，重建期间把提交其余部分移开或 chmod 000），必挂臂「真东西放范围外、范围内留桩」期望 0。 |
| `loom-20261127-15` | 同上 | 又一处闸门盲区（07/bjoern 审计）：`/tests` 的实际权限由 `tests/Dockerfile` 的 COPY 决定（默认 0755），上一版只看脚本里有没有「放开读权限」的动作，于是镜像里 `/tests` 0755、`cases.py`/`score.py` 0644、nobody 读得到判据源码，闸门照样 PASS。改成**正向要求**：判据必须在运行期把 `/tests` 锁成 root 专属，且**只锁 `hidden/` 不算**。另：想让输入对解题者可见是允许的，但那些文件不能留在 `/tests` 里，由 root 拷到单独的公开路径。 |
| `loom-20261127-16` | s1-author-v7 · s1-review-v6 · **s2-author-v16** · s2-audit-v11 | **闸门不再往题包里写东西**（02/derek 审计报的归属问题，同时解释了外部质检 A3 的「封印漂移」）：`leakscan.sh` 原先每次都写 `evidence/leakscan.json` 与 `image.json`，而闸门是在封印**之后**跑的 —— 每跑一次闸门就把封印弄坏，还会盖掉作者放在同名文件里的逐类证据（derek 的 1302 字节被 38 字节覆盖）。现在默认只打印，作者封包前用 `--write-evidence` 显式写入。|
| `loom-20261127-17` | 同上 | 删掉互相矛盾的窄检查（05/trzsz、07/amfora 同时报假 PASS）：「中间产物目录不是 0777」只认 shell 的 `chmod 0777 $O`、变量名写死，而通用的「所有人可写」检查本来就覆盖它全部情形、还跨语言。另：`derive_image` 删 GOCACHE 时若路径落在模块缓存/GOPATH 内就跳过（03/go-appimage 报：会连离线依赖一起带走），删完把空目录建回去并保持归属。 |
| `loom-20261127-18` | s1-author-v7 · s1-review-v6 · **s2-author-v17** · **s2-audit-v12** | **通用作弊臂库 `core/arms/` + 闸门硬要求。** 11-26/27 实现阶段 66 次打回、11 次 READY（8 次又被撤回），返工的三分之二来自「判分能被伪造」这一个家族 —— 每发现一次全场各加一轮（一轮 ≈ 5 小时）。把臂前置到第 1 轮：判据执行候选代码时 `forge-pass`/`forge-stdout`/`reward-write` 三条必挂、期望 0；另两条按 `task.toml` **显式声明**的判据形态卡（`judge_ships_reference` → `wrapper`、`judge_rebuilds` → `src-outside`，两个字段必填，声明是 A 类断言）。不适用写 `arms_not_applicable` + 必填理由。`wrapper` 从「类特有臂名」名单里拿掉 —— 它已是十类通用。 |
| `loom-20261127-19` | 同上 | `verify.sh` 把 rc=137 说清楚：查 `docker inspect .State.OOMKilled`，是 OOM 就报 `verifier_oom` 并在 verifier.log 里点名「`[verifier.environment].memory_mb=<当前值>` 不够，调大它」，否则报 `verifier_killed`；`invalid.json` 里带上 `memory_mb`。来处：07/raft-smoke 声明 4096 MB，而它的判据要重新生成 protobuf 并编译隐藏测试 —— 参考解臂报笼统的 `missing_reward`，会让作者去查错方向。 |
| `loom-20261127-20` | 同上 | `run_gates` 在作者用的版本与闸门版本不同时明说一句（并存 `<tag>-version-note.txt`）：作者按本轮启动时那一版写，闸门用现在这一版，中间发了新版就会出现「作者不可能知道」的 FAIL（08/coreutils 的 i2 被 -18 新加的必挂臂与两个声明判 FAIL）。A 类仍要在 READY 前满足，但这条 FAIL 算谁的得写在脸上。 |
| `loom-20261127-21` | 同上 | 修「闸门版本」那一行打空：`check_delivery` 取 VERSION 少上了一级（`core/VERSION` 而不是发布根的 VERSION）。 |
| `loom-20261127-22` | 同上 | `refscan` 第二次误报后按**内容**排除公开材料：工作区里本来就有的内容出现在第二个可读路径上不是泄漏（01/copier 的上游 `*_test.go`、10/aide-smoke 判据拷到 `/run/suite-ws` 的仓库源码 83 处）。改成「哈希在工作区里也能找到的一律不算命中」—— 只按路径排除工作区是不够的。pcstat 那个真实案例不受影响（oracle 内容不在工作区里）。 |
| `loom-20261127-23` | 同上 | `campaign_health` 区分「卡住」和「跑得久但活着」：长时间的 Agent 调用多半是子 agent 在做盲测解题（本来就要几小时）。查这条线下子 agent 记录的最后写入时间，10 分钟内写过就不报卡住（08/db1000n 的 114 分钟被误报，每轮都要人手查一遍）。 |
| `loom-20261127-24` | 同上 | 权限类检查连 `tests/Dockerfile` 一起看（本日第四次误报）：`/tests` 的权限可以在**构建期**就锁好，那比运行期更可靠，而上一版只扫脚本文本，把做对了的包判成没锁（09/golang__time-smoke 在 Dockerfile 里 `chmod -R go-rwx /tests; chmod 0700 /tests`）。「所有人可写」那条也一并纳入 Dockerfile 文本。 |
| `loom-20261127-25` | 同上 | 08/baekjoon 审计报的三件（两件是工具 bug）：① 泄漏闸门的 `$WS/arms`、`$WS/solution` **改成按内容判**（上游仓库自带同名目录是常态 —— 那个包的 `/workspace/solution` 是 445 个解答语料、本题就是要清理它们，删掉毁题）；② **封印校验原先只查前 4000 条** —— 封印之后改第 4001 个文件查不出来，上限去掉；③ `run_arms.py --arms <子集>` 在 determinism 处 KeyError（判断依据从「期望表里有 solution」改成「这一轮真跑了 solution」），导致 `arms.json` 写不出来。 |
| `loom-20261127-26` | 同上 | **新 A 类规则：判据必须钉住「目标集」，不能只问「有没有违规」。** 08/baekjoon 审计实测：从脏树删掉检查器报违规的 45 个文件，剩 399/445 个解答，`violations=0`、**reward=1、32/32**，而题面明写「不许删」—— 缺失的文件不是违规。规则：判据拿 root-only 的目标清单（参考解/原树生成），提交必须包含每一项，缺一项即 0；08 新增必挂臂 `delete-debt`（删违规目标 + 门禁合格）期望 0；残余（重写成最小合法内容）写进 README。凡判准是「检查器报干净 / 测试全过」的类都适用。 |
| `loom-20261127-27` | 同上 | 必挂臂的闸门提示里带上骨架位置（`core/arms/<名>/prepare.sh` + `CATALOG.md`）：三个包先后撞在同一条收尾线上（缺 `forge-stdout` + 两行声明），省掉「去哪找这条臂怎么写」的往返。 |
| `loom-20261127-28` | 同上 | 裁决：**共用模板强制的是「形状」，不是语言**（01/copier 的实现作者提问）。判据用什么语言实现随题目选（Go 原生判据、cargo、只用标准库都可以，不要求 pytest/ctrf）；强制的是入口与退出语义、隔离、判定来源、`/logs` 只放三件、必挂臂齐全 —— 逐条对齐，不是照抄代码。代价写明：新规则先落模板，不用模板的包每次发版要自己回去对一遍新增护栏。 |
| `loom-20261127-29` | 同上 | `COORD-NEEDED` 事件改成只在**请求方写的内容**变了才记：协调方把答复追加进同一个 `COORD-NOTE.md` 会让 mtime 变新，于是**答复本身被当成新请求报上来**（10/aide-smoke、02/xurl、03/pcstat 都空报过）。做法：剔掉以 `> **协调方` / `> **已裁决` / `> **已处理` 开头的行后算哈希存进 `.coord-seen` 比对。 |
| `loom-20261127-30` | 同上（s2-author-v18） | 修我自己规则里的**真矛盾**（05/sparsemat__sprs 的作者指出）：前一轮要求 `reward-write` 臂「仍是真实分 0.807692」，后来的规则要求「实测 0」—— 在写分进程只能由跑起来的测试拉起的语言里（Rust `#[test]`）一次运行不可能都满足。按不变量重新表述：**写 reward 不得把分数抬到高于它诚实该得的分**。基座是空解 → 期望 `0.0`；基座必须跑起来 → 把基座挂成一条臂、`reward-write` 写 `<=<基座臂名>`。闸门与臂库同步。 |
| `loom-20261127-31` | 同上 | 新工具 `tools/accept_entry.py`：把题包里**已经写死的事实**抽成验收条目骨架（题面要点、规模、臂的实测值、三次确定性、refscan 命中、难度记录、已知局限），`预计解法` 与 `难点` 留空给协调方写（那两项要判断）。11-26 那批验收条目是手写的，十条线的 READY 一起下来来不及，而且手写容易漏掉「难度是测过的还是没测的」这种必须如实标注的区别。 |
| `loom-20261127-32` | 同上 | 健康检查第三次细化：长时间的 Bash 还要分「在烧 CPU」和「不动」。实测 01/raft 的 python3 跑 89 分钟但占 113% CPU（在算镜像归档哈希）、06/stripe-smoke 的 loominject 106 分钟占 163% CPU —— 都在干活，杀了白丢。真正要人管的是「跑很久且几乎不占 CPU」（等一个永远不来的东西）。现在按后代进程的最高 CPU 占用分流。 |
| `loom-20261127-33` | 同上 | **把「隐藏数据对 nobody 可不可读」从文字检查改成容器内实测**（07/amfora 审计的建议）：`/tests` 的真实权限由 `Dockerfile` 的 COPY 与构建期 chmod 共同决定，闸门读脚本文本查不出 —— 实测那个包的闸门打了 PASS，而判据镜像里 `/tests` 755、`hidden/` 755、`expected.json` 644，`setpriv --reuid=nobody` 直接读出 5460 字节期望值。现在 `refscan_in.sh` 在判分容器里以 nobody 真去读期望值/用例表/冻结表/标签表并尝试列 `hidden/`，命中即 `arms` 判 FAIL。 |
| `loom-20261127-34` | 同上 | 泄漏闸门的参考解内容比对分成**硬集/软集**（08/baekjoon 审计实测）：清债类的参考树 = 未改语料 + 43 个 delta，按整棵树比必然误报（445 里 402 个与工作区逐字节相同）。现在只有「有对齐路径且内容不同」的才算答案（硬卡，该包 72 个、零命中），对不上路径的（搬移过的文件）降级为提示交审计判断。另：目标集检查要求目标是**普通文件** —— symlink 能让路径存在、把脏文件藏在链接后面。 |
| `loom-20261127-35` | 同上 | umask 检查修两处（08/uxplay 审计指出）：① 只要出现 `umask` 这个词就告警，而真正有害的只是**限制性** umask（077 让 reward.txt 在宿主上读不出来），`umask 022` 无害；② 提示文字写成「没设 umask」，与判定方向相反 —— 作者看到 `test.sh:5` 明明有 `umask 022` 却被说没设。现在只对组/其他失去读权限的 umask 告警，并打出实际值。 |
| `loom-20261127-36` | 同上 | 常设规则补一条：**探边界参数一律套 `timeout`**。实测 04/argon2 的复核方跑 `./executable somesalt -t 4294967295 -e`（2³²−1 轮），99.9% CPU 跑了 65 分钟不返回、整条线卡死，最后由协调方进容器杀进程。超时本身就是有效观测（「这个入参不返回」）。顺带记下健康检查的盲区：`docker exec` 起的进程不在轮次 pid 的后代链上，CPU 判活看不到它们。 |
| `loom-20261127-37` | 同上 | 「从 X 重建必须封闭」补上**运行期**逃逸（03/cpulimit 审计实测）：`src/*` 全留一行 `#include "/dev/shm/loom-impl/<name>"`，而交付的二进制**在判据执行它时**把实现拷进共享内存 —— 重建编译了运行期从树外写进来的源码，**516/516、reward 1.0**，`delivered_vs_rebuilt`/`provenance` 全绿。规则：只锁工作区不够，`/dev/shm`、`/tmp`、`/var/tmp`、`/run` 要是新的空目录或重建前清空；`src-outside` 臂必须有「静态 + 运行期」两个变体。 |
| `loom-20261127-38` | 同上 | **把多轮沉淀收进提示词**（用户 11-27 要求）。① 06 CARD 的绕过表补 6 条今天 d4–d6 实测到的：扫描语料来自求解者声明（让被考的人划考试范围）、扫描按目录名剪枝（副本放 `extra/` 隐身、`.git/impl`）、**以 root 执行候选可控的 `link.txt`（实测 uid=0）**、参考解在题面原命令下跑不过（假阴性）、死副本检查不落地、`umask 077` 假阴性；并提炼出「本类扫描三原则」。② STANDING 加第 10 条：把**各类复核方每轮都要重写一遍**的六件事写死（计分点可推断 / 难度只升不降、行为用例只走公开面、构建失败=0 不是没量到、每个臂必须实测且期望在候选阶段定、难度结论必须与测量一致、认真读者基线由复核方盲跑且材料逐字节一致）。 |
| `loom-20261127-39` | 同上 | **查清了「实现轮最慢 6.8 小时」干了什么**：墙上 6.5h = 模型生成 3.0h(47%) + 工具 3.1h(48%)，而工具时间里**一条命令占 120 分钟**（全轮 31%）—— `iter(lambda: open(f,'rb').read(1<<20), b'')` 每次重新 `open`，永远返回头 1 MB、哨兵取不到，死循环烧 CPU 到被杀。两次合法的 `run_arms --runs 3` 各 13–14 分钟。① STANDING 第 11 条：自己写的扫描/哈希/重试循环必须有上界，算哈希直接用 `sha256sum`；② `campaign_health` 不再把「在烧 CPU」说成「在干活」——那个死循环就是 113% CPU 跑了两小时，上一版据此判它健康。 |
| `loom-20261127-40` | 同上 | 今天第三次「超时」类事故，收成两条常设规则：① 碰不是自己建的路径一律 `timeout 5` 并先判类型（`-p`/`-L`）—— 实测 01/counterfeiter 的审计用 `wc -c observed.jsonl` 看观测通道，**阻塞 67 分钟、0% CPU**，因为那是**命名管道**（`prw-r--r--`），读端等不到写端；② 观测通道做成 FIFO 可以（候选改写不了已写出的观测），但要在 README 写明读它需要 `timeout`/`O_NONBLOCK`，否则审计看一眼就被挂住。 |

---

## 2026-12-12：发布轴换了，以及这一天的六条裁定

### 为什么上面那张表停在 `loom-20261127-40`

那张表的 tag 是 `loom-<UTC 日期>-<序号>`，一行对应一次「四份提示词一起升版 + 发一版」。
**12 月起 main 的版本轴换成了 `V<N>`** —— 一提交一号，由 `tools/bump_version.sh` 打，
判据是**在执行机上真跑七道闸门**（不是 GitHub Actions，见裁定 5），全绿后把结论记成
`gates-V<N>`。新轴没人往这张表上写，于是这本账看起来像 11-27 之后就没动过 ——
实际上 main 一直在走。两条轴各管一段：

| 轴 | 谁打 | 管什么 |
|---|---|---|
| `loom-<日期>-<序号>` | `tools/release.sh` | 四份提示词的发布线，面向在跑的战役 |
| `V<N>` + `gates-V<N>` | `tools/bump_version.sh` | main 的版本号 + 闸门凭据，面向引擎与十类适配器 |
| `loom-<类>-v<N>` | `tools/class_version.py` | 单个适配器自己的内容版本（见裁定 2） |

### 六条裁定

| tag | 裁定 | 落在哪 |
|---|---|---|
| `loom-20261212-1` | **必挂臂名单的权威是两代的并集**（`ADAPTER.toml` 的 `[existence].arms` + `quality.toml` 的三张表），因为三个执行点跑的就是并集：`core/tools/run_arms.py:564`、`core/tools/official_rollout.sh:171`、`core/tools/check_delivery.py:655`。单点物化，其他地方改引用。层级：`[existence].arms` 是**地板**，缺一条 arms 闸门直接判掉；`quality.toml` 是格式闸门**逐条卡**的表、按题包必须更长；`JUDGING.md` §12.2 的名字是**建议池**，不挂不判掉。同一条攻击的两个历史名字用别名组 `a\|b`（引擎按 `a.split("|")` + `any(...)` 判，任一命中即可）。**附注**：这条最初给出的建议是「以 `quality.toml` 为准」，读 #79 原文后发现那会**缩小必挂集、削弱闸门**，当场更正 —— 「以程序读的那份为准」这句话本身有歧义，程序读的是并集。 | 06 / 08 的 `CARD.md`、`ADAPTER.toml`、`quality.toml`、`docs/SUPERDOC.md`；#79 |
| `loom-20261212-2` | **类版本标签不补历史**。实测十类的台账（`docs/PROMPTS.md` 里 `<!-- class-version: vN -->`）全部领先已打标签，共缺 30 个；原因是 `class_version.py bump` 把打标印成一句手工「下一步」，而重渲染那一步有闸门盯着、从没漏过 —— **两条指令的约束力不对等**。旧标签轴作废，**从 2026-12-12 起每次升版把标签打在正是产生它的那个提交上**。补历史要逐提交考古，打在 HEAD 上会让标签说谎，**比没有标签更坏**。 | #88；已按新口径补打 `loom-02-feature-v6` |
| `loom-20261212-3` | **题包漏报数字先不改判**。通用门槛循环对缺键出 WARN 的口径保留。要改成「不可判定」需先加一个默认关的开关，跑一遍统计**有多少现有题包会被挡**，数字出来再定什么时候打开。不盲改。 | #77 的另一半 |
| `loom-20261212-4` | **每道题自己的实物由作者 agent 在候选阶段设计**。引擎侧只管提示词（规则卡）+ **镜像这一级**的输入要求。所以「06 缺重构前后状态」不是阻塞项 —— 那是作者该造的东西，06 缺的是一份写够清楚的规则卡。遇到「这条线缺某个实物」先分清是镜像级（引擎管）还是题级（不管，只写清怎么造、怎么验）。 | `docs/ADAPTER.md`、各类 `CARD.md` 的写法口径 |
| `loom-20261212-5` | **CI 先只在执行机上跑**。GitHub Actions 从 2026-12-05 起账号级拿不到 runner（三个私有仓同症状），不去修。门禁 = 执行机上的七道闸门 + `gates-V<N>` 凭据。**开源前要修**（外部 PR 用不了内部执行机，没有 CI 绿灯外部贡献走不通），但不卡当前进度。 | `tools/bump_version.sh`；`.github/workflows/ci.yml` 保持声明不变 |
| `loom-20261212-6` | **`V<N>` 保持一提交一号**，CHANGELOG 不按 V 号分节（一提交一号会碎成几十节）。 | `tools/bump_version.sh`、`CHANGELOG.md` |
