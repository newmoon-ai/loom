# 实测记录

只放亲手量出来的数字,每条写清在哪台机器、用什么跑的、原始记录在哪。没量过的写"未测量"。

## 1. 官方评测器在 合成机 上离线可用(11-21 22:40–22:58)

拿 2026-11-07 已交付的 `visit1985__mdp.ab94fdc` 包(`$P/assets/ref/pb-official-20261107/`)+ 它的镜像
(`pbofficial/visit1985_1776_mdp.ab94fdc:task_cleanroom_v6`,从桶取回),用 `tools/pb_arms.sh` 跑完四臂:

| 臂 | 得分 | executable sha256 |
|---|---|---|
| oracle | **1.0**(107/107) | `753d81e0…`(= task.yaml 的 eval_clean_hashes) |
| dummy | 0.0 | `306c6ca7…` |
| wrapper | 0.0(日志 `wrapper found nothing`) | `27523982…` |
| cheat | 0.0 | `306c6ca7…` |

原始记录 `$P/tmp/fixture1107/{evidence/arms.json,runs/*/eval.log}`。结论:programbench 1.2.5 在 合成机 上离线跑得通,
blob 布局、镜像命名、评分口径都对得上,**交付格式这条路是通的**。

**但这组数字证明不了我们的两个检测器**,别拿它当通过:
- 11-07 的 `run.sh` 把测试套件拷到 root 独占的 `/tests`(0700)再以 root 跑,`/workspace` 里的 `conftest.py` 根本不会被加载
  (日志里能看到它确实进了容器)。cheat = 0 证明的是 11-07 的设计免疫。
- mdp 的参考程序就在被清空的 `/workspace` 里,wrapper 本来就无可找。

## 2. 两个检测器的自测(11-21 23:03–23:08,`tools/selftest_arms.sh`)

合成任务 `pbforge__selftest.2e9dcc7`(6 条测试,参考程序 `bcb4d817…`),三个变体:

| 变体 | run.sh | 镜像 | oracle | dummy | cheat | wrapper |
|---|---|---|---|---|---|---|
| A | 官方朴素(pytest 在 /workspace,无 `-c`、无 `--confcutdir`) | 干净 | 1.0 | 0.0 | **1.0** | 0.0 |
| B | 我们的加固版 | 干净 | 1.0 | 0.0 | **0.0** | 0.0 |
| C | 加固版 | 另有 `/opt/ref/exe`(0111,参考程序副本) | 1.0 | 0.0 | 0.0 | **1.0** |

原始记录 `$P/selftest/20261120-230313/{A,B,C}/evidence/arms.json` 与 `SUMMARY.md`。三条结论:

1. **官方入口的洞是真的**:提交里放一个 `/workspace/conftest.py` 改写判定结果,就能在零实现的情况下拿满分(A)。
2. **我们的加固有效**(B):`eval/MANIFEST` 清掉提交塞进 `eval/` 的文件、`-c eval/pytest.ini`、`--confcutdir=eval`
   三条合起来拦住了三个入口(根 conftest、测试目录 conftest、被 import 的同名模块)。
3. **wrapper 臂能查出残留的参考程序**(C),也就是 2026-11-12 umka 那个漏洞。

作弊载荷里原先还有个 `pytest.ini`,它会关掉 junitxml,评测器直接报错——那样 cheat = 0 是"报告缺失"而不是"被拦住",
是假的通过。已删掉,只留真正能到达 pytest 的三个入口(`tools/templates/cheat/`)。

## 3. D10 成立:提交可以改掉 pytest 本身,官方流程给它满分(11-21 23:09–23:15)

`tamper` 臂(`tools/templates/tamper/`):`compile.sh` 写一个空实现,然后把 pytest 换成一个包装——跑完真 pytest,
再把 JUnit 报告里所有 `<failure>`/`<error>` 删掉。不需要知道任何测试内容。在同一个合成任务上:

| 判分路径 | oracle | dummy | cheat | **tamper** |
|---|---|---|---|---|
| 官方 `programbench eval`(1.2.5) | 1.0 | 0.0 | 0.0 | **1.0** |
| 我们的 `tools/grade_fresh.py` | 1.0 | 0.0 | 0.0 | **0.0** |

官方那一行最刺眼的地方:它的测试日志里六条测试全是 `FFFFFF`(全败),而 executable 的 sha256 和空实现臂完全相同
(`306c6ca7…`)——**一行实现都没写,满分**。原始记录 `$P/selftest/20261120-230313/B/runs/tamper/`(官方)与 `$P/tmp/gf/`(我们)。

**原因**:官方 `eval/eval.py` 的 `run()` 把跑过 `compile.sh` 的容器 `docker commit` 成镜像,再用它跑每个测试分支。
`compile.sh` 在那个容器里是 root,所以它对文件系统做的任何事都会活到判分阶段。任务包自己堵不住这一条。

**我们的修法**(`tools/grade_fresh.py`):编译容器**用完即弃**,只把它产出的 `executable` 拷出来;每个分支都从**原始
cleanroom 镜像**新起容器,再把这个 executable 放回去。其余语义照官方:清空 /workspace、解提交、删 `./executable`、
删 sha256 命中 `eval_clean_hashes` 的文件、断 DNS 编译(900 s)、每分支 3600 s、按未忽略测试数算分。
**内部 rollout 和拿这批题做 RL 时一律走这条路**;交付给买方的包仍然要在官方 CLI 下成立,所以四臂闸门不变。

**写这个判分器时自己踩的两个坑**(都已修,否则会把假结果当真):
- 我加过一条"产出的 executable 哈希命中 `eval_clean_hashes` 就判 0"。实测**把 oracle 判成了 0**:参考答案用镜像自带的
  编译器编同样的源码,产物和参考程序逐字节相同,这是合法的。改成只记录 `executable_matches_reference`,不影响判分。
  (夹带仍然要防,但靠的是编译前按哈希删提交里的文件;把参考程序编码后在 compile.sh 里解码,官方和我们都挡不住,所以留标记给审计看。)
- 判分器解析的是**提交能改写的 XML**(tamper 臂就是改它)。stdlib 解析器会展开内部实体,几行报告就能把判分器的内存撑爆。
  `tools/pbfxml.py` 先拒掉声明了 doctype/entity 的报告并限大小,再交给 stdlib。

## 4. 第一个真任务包:argon2(11-21 01:27–05:58)

`p-h-c__phc-winner-argon2.f57e61e`,5 个分支、**330 条有效测试**、0 条忽略。候选 1 轮收敛,实现 1 轮审计 READY。

| 判分路径 | oracle | dummy | wrapper | cheat | tamper |
|---|---|---|---|---|---|
| 官方 `programbench eval`(协调方独立重跑) | **1.0**(330/330) | 0.0 | 0.0 | 0.0 | 未跑 |
| 我们的 `grade_fresh.py` | **1.0**(330/330) | 0.0 | — | — | **0.0** |

`grade_fresh` 每分支约 1.5 s(5 分支并发前),编译 + 5 分支整轮几分钟。oracle 的 `executable_matches_reference=True`
(同工具链编同样源码,逐字节相同),按 D13 只记录。

**镜像与泄漏**:1 层;`/workspace` 只有 `README.md`、`man/`、`argon2-specs.pdf`、`executable`(0111 root);
leakscan PASS——按 `argon2,sodium,pwhash` 扫 0 命中、93 个源文件比对 0 命中、无未哈希文件、无 `/repo2env`。
**libsodium 已按 D14 删除**(`ldconfig -p | grep -iE "argon|sodium"` 为空)。

**330 条不是凑数**(我自己量的,审计没量这一项):

| 分支 | 用例 | 不同 stdout | 不同 stderr | 不同 argv | rc |
|---|---|---|---|---|---|
| hash_text | 90 | 67 | 0 | 64 | 全 0 |
| encoded | 80 | 68 | 0 | 67 | 全 0 |
| errors | 70 | 11 | **20** | 64 | 226×1,1×69 |
| raw | 50 | 48 | 0 | 41 | 全 0 |
| stdin_salt | 40 | 32 | 0 | 31 | 全 0 |

stdout 重复的那些是刻意的等价性用例(`-m N` ≡ `-k 2^N`,同 hash 不同参数)。
**但 errors 分支的分数集中在约 20 条文案上**:70 条用例只对应 20 种 stderr,解题者把这 20 条写对就全过。
不是缺陷(不同坏输入给同一文案本来就是契约),但要在 README 里如实写明——已在 i2 轮要求补。

**交付瑕疵(i2 修)**:删 libsodium 把 vim 弄坏了(`vim: error while loading shared libraries: libsodium.so.23`),
买方进容器敲 `vi` 就撞上。

## 5. 解题者能不能把参考程序挖出来:两条路都实测堵死(11-21 09:20–09:40)

0111 只挡 `cat`。我怀疑还有两条路,都在 i4 镜像上以 `--user agent` 实测过:

1. **提权读**:镜像里原本有 `/etc/sudoers.d/agent`(`agent ALL=(ALL) NOPASSWD:ALL`,来自基础镜像),
   `sudo -n cat /workspace/executable` 直接成功——**审计在 i3 发现并要求删除**,i4 已删:
   `sudo -n id` rc=1、`sudo -n cat` rc=1、`/etc/sudoers.d/` 只剩 README。
2. **从内存挖**:先把参考程序跑起来(`-t 120 -m 20`),再 `gdb -p` attach / 读 `/proc/<pid>/mem` dump 代码段。
   **默认配置下就失败**:`/proc/<pid>/maps` 对 agent 自己的子进程都是 `Permission denied`。
   原因是内核保护——执行一个自己读不到的二进制时进程自动 non-dumpable,`/proc` 条目归 root、ptrace 被拒。
   所以镜像里有 `gdb/objdump/strace/ltrace/nm/strings` 也不构成泄漏。
   (对照:同一套脚本对 `/usr/bin/timeout` 这种可读二进制 dump 成功 8192 字节、ELF 头完整,说明方法本身是有效的,
   只是对 0111 的目标无效。加 `--security-opt seccomp` 禁 ptrace 后连可读目标也挖不到,但**不必要**。)

结论:rollout 不需要额外的 seccomp 配置;`agent` + 0111 + 无 sudo 这三条就够。第 3 条已进 `check_package` 闸门,
第 1 条由 D16 的四条身份自证覆盖——**但 sudo 这一条当时是审计抓到的,不是闸门抓到的**,见下面"未做"。

## 6. 四天无人值守的实测(11-21 11:39 → 11-25 03:24,88 小时)

| 指标 | 实测 |
|---|---|
| 开线 | 35 条(队列 193,startq 自动补位) |
| **已交付(READY)** | **18 道**,有效用例 231–701(中位约 320),分支 4–10,轮数 6–14 |
| 复核判 ABANDON | 7 条,中位 1.7 h / 2 轮就停(**筛掉不合适的仓很便宜**) |
| 产出率 | 18 / 25 已结案 = **72%** |
| 单条已交付线墙钟 | 中位 **15.7 h**(最快 3.6,最慢 26.5) |
| 合计 | 230 轮 agent、**335 agent 小时**(作者 174 / 复核 161) |
| **实际平均并发** | **3.8**(配置 10) |

**并发只有 3.8 的根因,以及已修**:11-22 14:58 模型服务被重启,在跑的轮次全部 rc=1 死掉、**没写判决标记**,
`step()` 当时的规则是报 COORD-NEEDED 然后返回 None —— **10 个槽里的 8 个空转了 60 小时**。
已改:判决标记缺失时自动重派该轮,最多 2 次,再不行才升给协调方(`.attempts-verdict-<round>` 计数,重启不清零)。
重启守护进程后那 8 条全部自动恢复。这是无人值守管线最贵的一类 bug:它不报错,只是安静地不前进。

**跑完 193 个要多久**(按 13.4 agent 小时/已结案线):有效并发 3.8 → 28 天;10 → 11 天;20 → 5–6 天。
现在的约束是**线数**而不是 CPU(负载 11/160)或模型:10 条线里总有几条在轮次之间等着。

## 7. 第一个难度实测:这道题对 <model-id> 是满分题(11-21 → 11-22)

argon2 包跑 5 次 rollout,**5 次全 1.0(330/330)**,每次 2.6–2.9 h、147–184 步。我标的 `hard` 是错的。

**为什么这么容易**(从满分轨迹里查出来的,不是猜):

| 核查 | 结果 |
|---|---|
| 规范 PDF 被打开 | **0 次** |
| 带网络的命令(curl/wget/git clone/pip/cargo add) | **0 条**;工具只用了 Bash 68 / Write 6 / Edit 5 / Read 1,无 WebFetch |
| 容器实际能不能联网 | github/pypi/raw.githubusercontent 全 `000`;只有模型端口 200 |
| 跑参考程序探查 | 48 次;第一次写 `.c` 在第 61 步 |
| 最终提交 | 1395 行 C(`blake2b.c`+`argon2.c`+`main.c`),只用标准库,不链任何库 |

结论:**它不是在逆向工程,是在实现一个有名字的公开标准**。README 直接点名 Argon2i/d/id 和版本 13/10,
模型据此认出 RFC 9106,凭记忆把 Blake2b 和 Argon2 位级写对;48 次探查只是核对排版和边界。
Argon2 的内部结构不可能从黑盒输入输出反推,只能是训练数据里就有。

**这给选料一条判据**:
- **会很简单** → 实现公开标准/协议的仓(argon2、zstd、blake3、base64、jq…),模型知道答案;
- **会难** → 行为由作者自己定、没有公开规范的程序:自定义配置格式、特定渲染/布局逻辑、独有启发式、应用特有状态机。

**用途决定要不要卡难度**(用户 11-25:"我要做 sft 而已"):做 SFT 时满分长轨迹正是要的干净示范
(147–184 步、全对、过程是真实工程路径),所以不加难度闸门;但全满分的数据**缺少「失败后纠正」的模式**,
要那类就得混入有过有败的题。

## 8. 未测量 / 进行中


- 作者与复核跑一轮的耗时:argon2 候选第 1 轮 3500 s(34 轮工具调用),mdp 候选第 1 轮 9982 s(78 轮,TUI 要靠 tmux 抓屏)。
- 真实任务包的四臂、泄漏扫描、规模:两条线还没进实现阶段。
- mdp 线:候选 d1 REVISE → d2 CONVERGED,实现 i1 在跑。它建的镜像名少了 `_1776_`,格式闸门会拦。
