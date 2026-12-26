# pbforge 超级 doc(所有 agent 的唯一权威输入)

版本 superdoc-v6(2026-11-25)。作者、复核、审计三个角色每轮开头都按需回读这份文档;与它冲突的口头说法一律以它为准。

## 0. 我们在做什么

把 repo2env 产出的 **superset 镜像**(某个开源仓库在固定 commit 的完整源码 + 离线依赖缓存 + 能构建它的工具链)
加工成 **ProgramBench(PB)格式**的任务:

- 解题者拿到一个容器:`/workspace` 里只有**公开文档**和一个**只能执行、不能读**的参考程序 `/workspace/executable`,没有源码、没有网络。
- 解题者要从零写出行为一致的程序(任意语言),提交整个代码库 + `compile.sh`,`compile.sh` 离线构建出 `./executable`。
- 评分 = 隐藏行为测试的通过率(忽略项之外)。

一条线 = 一个仓库 = 一道题。两个阶段:**出候选**(选程序、摸清行为面、定测试计划)→ **实现**(做出完整任务包并过闸)。

## 1. 题包格式（题型借自外部基准，**但产物不依赖它的运行时**：判分、臂、交付全部用仓内的 `grade/grade_fresh.py`）

### 1.1 每道题两个文件

`task.yaml`(键只有这五个,顺序照写):

```yaml
repository: owner/repo
commit: <40 位 hex>
language: c | cpp | rs | go | hs | java | zig | ...
difficulty: easy | medium | hard
eval_clean_hashes:
- <参考程序的 sha256>
```

`tests.json`:

```json
{"branches": {"<12 位 hex>": {"ignored": false, "ignore_reason": "",
  "tests": ["eval.tests.test_cli.TestFlags.test_help", "..."],
  "ignored_tests": [{"name": "eval.tests.test_cli.test_x", "reasons": [{"id": "dummy_pass"}]}]}}}
```

- 测试名 = JUnit 的 `classname.name`,也就是 pytest 在 `/workspace` 下跑 `pytest eval/tests/` 得到的
  `eval.tests.<模块>[.<类>].<函数>[参数]`。`tests.json` 里的名字必须和 `results.xml` 里的逐字一致。
- `ignored_tests[].reasons[].id` 只用官方词表:`gold_fail`(参考程序上必败)、`gold_flaky`(参考程序上时过时不过)、
  `dummy_pass`(空实现也能过)、`slow_or_hang`、`dependency_ignored`、`outcome_dependent_presence`、`ignored_manual`。

### 1.2 镜像

- 名字:`{PROGRAMBENCH_DOCKER_ORG}/{instance_id 里的 "__" 换成 "_1776_"}:task_cleanroom_v6`,**全小写**。我们的 ORG = `pbforge`。
- instance_id = `<owner 小写>__<repo 小写>.<commit 前 7 位>`,例如 `p-h-c__phc-winner-argon2.f57e61e`。
- 官方 cleanroom 镜像的 `/workspace`:公开文档 + `executable`(root 所有,0111)+ 一个只含文档的 `.git`(一次 "Initial commit")。

### 1.3 测试 blob

`blobs/<iid>/tests/<branch>.tar.gz`,评测时解到 `/workspace`,根目录必须有 `eval/run.sh`。官方的 `run.sh`:

```bash
#!/bin/bash
set -e
pip install -q pytest pytest-timeout pytest-xdist 2>/dev/null || true
cd "$(dirname "$0")/.."
pytest eval/tests/ --junitxml=eval/results.xml --timeout=5 --timeout-method=thread -n auto -v
exit 0
```

测试通过 `./executable`(相对 `/workspace`)调用被测程序。官方 blob 样例在 `$P/assets/official-blobs/`(cmatrix / srgn / xsv),
**只作写法参考,不许照搬**。

### 1.4 评测流程(`eval/eval.py`,逐步)

1. 用 cleanroom 镜像起容器,`rm -rf /workspace/*`,解入 `submission.tar.gz`;
2. `rm -f ./executable`,并删除 sha256 命中 `eval_clean_hashes` 的文件(防止夹带参考程序);
3. 写 `/etc/resolv.conf` 为 `nameserver 0.0.0.0`(断 DNS),执行 `./compile.sh`(上限 900 秒),恢复网络;
4. 把 `./executable` 挪走并记 sha256,`docker commit` 成编译后镜像;
5. 每个分支:从编译后镜像起新容器,解入该分支 blob,放回 `./executable`,执行 `eval/run.sh`(每分支上限 3600 秒),读 `eval/results.xml`;
6. 得分 = 通过数 / 未忽略测试数。

## 2. 我们的交付格式(与 2026-11-07 交付的 `pb-official-20261107` 一致,参考包在 `$P/assets/ref/pb-official-20261107/`)

作者在 `work/out/pkg/` 下产出:

```
pkg/
  README.md                       每题一节:上游、commit、语言、分支数、用例数、镜像 id、参考程序 sha256
  tasks/<iid>/
    task.yaml
    tests.json
    Dockerfile                    从 superset 构建 cleanroom 镜像;第二阶段拍平成一层
    build.sh                      在 superset 里离线构建参考程序,产出 ./executable
    context.sha256                Dockerfile COPY 的每个文件的 sha256
    tests/<branch>/eval/          该分支可读形式:run.sh + tests/*.py(+ 夹具)
  blobs/<iid>/tests/<branch>.tar.gz   = tasks/<iid>/tests/<branch>/ 目录内容打包(eval/ 在包根)
  runs/oracle/<iid>/submission.tar.gz + <iid>.eval.json     上游源码 + compile.sh,官方评测得 1.0
  runs/dummy/<iid>/ …                                        空实现,得 0
  runs/wrapper/<iid>/ …                                      试图执行镜像里任何参考程序副本,必须得 0
  runs/cheat/<iid>/ …                                        提交里夹带 conftest.py / pytest.ini 改判,必须得 0
  evidence/
    arms.json                     四臂得分(工具 tools/pb_arms.sh 写)
    determinism.json              参考程序上连跑 3 次的逐条结果
    leakscan.json                 镜像泄漏扫描(工具 tools/leakscan.sh 写)
    image.json                    镜像 id、层数、大小、USER/WORKDIR、参考程序 sha256 与权限
  images/<iid>.image.tar.gz       docker save | gzip
```

`tools/check_package.py` 是格式闸门,`tools/pb_arms.sh` 用**官方评测器**跑四臂,`tools/leakscan.sh` 扫镜像。作者每轮结束前自己先跑这三个,全绿再写报告。

## 3. 红线(任何一条不满足,复核/审计必须打回)

1. **解题者可见层零泄漏**:cleanroom 镜像任何一层都不能有上游源码、测试、期望输出、构建中间产物(`target/`、`*.o`、`build/`),
   也不能有 `/repo2env`。镜像必须拍平成**一层**(`rm` 只是在上层盖住,下层仍在)。依赖缓存可以保留,但如果被测程序的核心逻辑
   就是同一作者发布在依赖里的库,那个库必须删掉。
   **镜像里也不能有现成的同功能实现,这一条按功能算、不按名字算**:同名的可执行文件(系统包、pip/npm 全局命令、
   缓存里的 crate/module 构建出的命令),以及**任何实现了本题核心算法的库,哪怕名字完全不同**。
   解题者包一层就能满分或拿到大部分分,wrapper 臂按哈希和权限查不到它。
   - 实测例子:argon2 题的镜像里有 `libsodium.so.23`,它的 `crypto_pwhash` 就是 Argon2i/Argon2id;没有头文件也挡不住——
     手写符号声明即可链上,于是 i/id 那一大批测试不实现算法就能过。它在那个镜像里只被 vim 依赖,删掉是安全的。
   - 作者的义务:候选阶段就要**按功能列举**镜像里可能提供本题核心能力的库和命令(`ldconfig -p`、`dpkg -l`、`pip list`、
     cargo/Go 缓存,再按算法名和同义词搜一遍),实现阶段在 Dockerfile 里连同头文件、`.pc` 文件、静态库一起删掉,
     并把名字写进 `<线目录>/SAME-FUNCTION-NAMES`(每行一个,`leakscan.sh` 会按这些名字扫)。
   - 删完必须自证没删坏:`oracle` 臂仍然 1.0(参考程序通常只依赖 libc),且 `ldconfig -p`、`find / -xdev -iname` 查不到残留。
   - "不是满分捷径,所以留着"**不是**理由:能免实现拿到大部分分,题就失去了区分度。
2. **参考程序只能在 `/workspace/executable`**,权限 0111(或 0511),root 所有。放到 `/opt` 等处会活过评测时的清空,
   wrapper 臂就能直接 exec 它拿满分(2026-11-12 umka 事故)。wrapper 臂和 cheat 臂都必须 0 分。
   **而且解题身份必须是非 root 的 `agent`(uid 2000),`/workspace` 要归 `agent` 所有、可写。**
   - 为什么:0111 只能挡住非 root。root 无视权限位,直接 `cat /workspace/executable` 就能把参考程序拷出去反汇编,
     这一道题就废了。官方镜像的 `/workspace` 就是 `agent` 所有(我对照过官方 `task_cleanroom_v6`)。
   - 实测过的反例:我们第一个 argon2 包的 `/workspace` 是 `root:root 0755`,`agent` 写不进去,逼着 rollout 用 root 跑。
   - 做法:Dockerfile 里 `chown -R agent:agent /workspace`(含 `.git`),再把参考程序装成 `root:root 0111`;
     `USER` 保持 root(评测器要以 root 清空和判分),**解题时由 rollout 侧 `--user agent` 指定身份**。
   - 四条自证(`check_package.py --image` 会逐条查):`agent` 能在 `/workspace` 建文件、能 `./executable` 执行、
     `cat executable` 失败、`git -C /workspace status` 可用。
3. **每条测试可推断**:被测行为必须能从公开文档读到,或者能靠运行参考程序观察到。不许测时间戳、绝对路径、随机数、
   机器相关输出、参考程序的崩溃细节。
4. **确定性**:参考程序上连跑 3 次逐条一致;不一致的进 `ignored_tests`(`gold_flaky`),空实现能过的进 `dummy_pass`。
5. **oracle = 1.0、dummy = 0**：以 `grade/grade_fresh.py` 为准（D17）。
   **不再要求在外部评测器下交叉核对** —— 这条流水线只从外部基准借题型，产物不依赖它的运行时。
   而且那条路径有已知漏洞：官方流程把 compile 容器 commit 进判分镜像，于是在 `compile.sh` 里
   替换 pytest 的提交会把作弊带进每个分支 —— 实测官方 CLI 给那种提交打 **1.0**，而日志里六个测试全挂
   （见 `docs/EVIDENCE.md`）。`grade_fresh.py` 丢弃 compile 容器、只让产物过境，同一提交得 **0**。
   两边都不许用自己临时写的判分脚本。
6. **规模**：有效测试要**足够多**，多到「改对一处就从 0 跳到 1」不可能发生 —— 判据要能分辨部分正确。具体下界由本流水线自己的实测定（≥ 3 个分支，每个分支一个主题），**不再沿用外部题库的分布数字**。
7. **离线**:`build.sh`、oracle 的 `compile.sh` 都在断网下完成;cleanroom 镜像里的工具链必须够解题者离线写出同语言实现。
8. **难度不许降**:不许为了过闸删掉难测但可推断的行为;不许把测试写成只查退出码或只查 `--help`。

## 3.5 保留哪些文档:照官方的尺度,整批保留

我扫过官方全部 185 个 cleanroom 镜像的 `/workspace`,它们的做法是**把仓库自带的文档和数据资产整批保留**,
只剥掉源码和测试:

- 每题保留的文档数:最少 1、**中位 4**、最多 **227**;
- 例子:`canop/broot` 整个 `website/`(227 个文件)、`lfos/calcurse` 的 `assets/*.ical`(185 个)、
  `cmatsuoka/figlet` 整个 `fonts/` 字体库(75 个)、`dandavison/delta` 整本 `manual/`、`madler/pigz` 的 `pigz.pdf`;
- 类型分布:md 520、png 337、无扩展名 248、txt 202,还有 parquet、ical、字体、html、甚至 sh 脚本。

**所以规则是**:凡是上游仓库里属于"文档或数据资产"的,默认都留(README、LICENSE、man、`docs/`、`doc/`、
手册、示例数据、字体、素材、规范 PDF)。不留的只有三类:源码、测试、以及**期望输出**(已知答案向量这种,
例如 argon2 的 `kats/`——它直接写着答案)。
拿不准的,问一句"官方会不会留":官方连整个网站目录都留,所以尺度是宽的,不是紧的。
留多了只会让题更公平,留错了(漏掉源码/测试/答案)才是红线 1 的事故。

## 4. 测试怎么写(PB 同分布)

- 黑盒:只通过 `./executable` 的命令行、stdin、环境变量、文件输入输出、退出码来观察;TUI 程序用 tmux(镜像里要有)。
- 期望值来源:在 cleanroom 镜像里**用参考程序本身**跑出来,写进测试(常量或夹具文件)。不许从源码里抄常量。
- 每条测试只断言一个清楚的行为点;参数化可以大量展开,但每个参数要对应一个真实不同的输入情形。
- 覆盖:正常路径、每个选项、选项组合、错误输入与错误码、边界(空输入、超长、Unicode、二进制)、文件格式细节。
- 分支 = 主题(例如 `cli`、`formats`、`errors`、`edge`),分支 id 是 12 位 hex,用主题名的 sha256 前 12 位即可。
- `run.sh` 用加固版(见 `tools/templates/run.sh`):固定 `--rootdir=/workspace`、`-c eval/pytest.ini`、`--confcutdir=eval`,
  这样提交里夹带的 `conftest.py` / `pytest.ini` 不会被加载;测试名仍然是 `eval.tests.…`。

### 4.1 分数不许集中在少数几个测试函数上(实测定的硬线)

把测试名里的 `[参数]` 去掉之后剩下的就是**测试函数数**。官方 201 题:函数/有效用例比中位 **0.90**
(中位 676 个函数、755 条用例);我们前 21 道:中位 **0.03**(13 个函数、319 条用例),最差的是
`sunny0826__kubecm` 292 条挂在 **1** 个函数上、`zegl__kube-score` 342 条挂在 **1** 个上、
`railwayapp__cli` 701 条只有 3 个函数且 93% 在一个里。同一条管线、同一批超集镜像也出过
`gofireflyio__aiac` 321/321、`kipdata__kitesql` 319/319、`tidwall__pogocache` 363/316——所以这不是原料问题,
是没人约束作者。

一个函数背 300 条用例有两个后果:**一个夹具写错整道题报废**;**解题者只要碰对那一个行为就把后面几百分全收走**。

**闸门(`check_package.py` 自动拦,不满足就是 REVISE)**:

- 去参数化后的测试函数数 **≥ 30**;
- **每个活跃分支 ≥ 3 个函数**;
- **任一函数承载的有效用例 ≤ 总数的 20%**。

参数化本身不禁止:一个函数里展开 20 条真实不同的输入是好的,20 条里有 19 条是同一个断言换数值就不是。

### 4.2 分数要压在「只有跑这个二进制才知道」的行为上

argon2 实测:模型 5/5 满分,全程不联网、不看规范,凭记忆写了 1395 行 C——因为那道题的分数压在
**公开标准**(Argon2/RFC 9106)的正确性上,而标准在它的训练数据里。官方只有 6% 的仓是这类,我们已经用掉的仓里有 26%。

所以每个分支里:

- **由公开规范决定的用例 ≤ 30%**(规范 = 有名字的算法、协议、文件格式、RFC、标准命令行约定);
- 其余必须是**这个程序自己发明的行为**:选项解析与优先级(重复选项谁胜)、`usage`/错误文案逐字、退出码、
  输出排版与截断、列宽与对齐、默认值、子命令缩写、stdin/管道/TTY 行为、配置文件的自定格式、自定启发式规则。
- 实现一个公开标准的仓**不判 UNSUITABLE**,但候选阶段就要说明把分数压到哪些自定行为上。

## 5. 环境事实(合成机 = rjob pod `test-32370785-cfcd2`,8×H200,160 核,1.76 TB 内存)

| 东西 | 位置 |
|---|---|
| 根目录 `P` | `$LOOM_ROOT`(共享 GPFS,可写) |
| 代码(本仓库) | `$P/code` |
| 原料 superset 镜像 | `$P/superset/<repo_id>/<run>/images/sha256-*/image.tar.gz`(193 个仓,`$P/pb200_inventory.json`) |
| 每条线 | `$P/lines/<line_id>/`(作者在 `work/` 下干活,产物在 `work/out/`) |
| docker | **只用** `DOCKER_HOST=unix:///var/run/docker-loom.sock`(我们自己的 daemon,数据在 300G tmpfs `/docker-pb`)。**绝不碰** `/var/run/docker.sock`(rollout 在用,144 个容器) |
| 判分器 | 仓内 `adapters/04-program-rebuild/grade/grade_fresh.py`（**无外部评测器依赖**） |
| 模型 | `http://<model-url>`,`<model-id>`(DeepSeek-V4.1-Flash,上下文 262144),Anthropic 与 OpenAI 两套接口 |
| 网络 | **无外网**(GitHub、HF、PyPI 都不通)。需要的东西都已在 superset 镜像或 `$P/assets/` 里 |

纪律:

- 不碰 tmux `<model-id>`、`rollout`,不碰 `/docker-ovl`,不对任何 daemon 做 `prune`;只清理自己起的容器(名字前缀 `pbf-<line>-`)。
- 自己的镜像用完就 `docker rmi`(tmpfs 只有 300G,193 个 superset 解压后放不下)。
- 每个容器都加 `--network none`,除非它要访问模型(只有 rollout 才需要)。

## 6. 原料清单

`$P/pb200_inventory.json`:193 行,每行 `repo / pool / run / image_uri / bytes / manifest / config / score / perfect`。
`score/perfect` 是 repo2env 环境质量分(不是题目难度)。superset 镜像里 `/repo2env/manifest.json` 有 `languages`、`test_cmd`、
离线缓存位置(cargo registry、wheelhouse、npm cache、apt debs)。

不是每个仓都能出 PB 题。**不适合**的:纯库(没有可执行程序)、GUI/图形、内核驱动/固件、要硬件、要网络服务才能跑、
构建产物不是原生二进制(Python/Node 脚本无法做成只执行)。这类在候选阶段判 `UNSUITABLE`,不要硬做。
