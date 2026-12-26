# 04 程序重建类的判据契约（2026-11-28 定稿）

来处：一次对抗审计读完五条线的候选产物、复核记录、适配器全套，以及 `primes` 已进实现阶段的两个成品包。
**下面每条「实测」都是真量出来的**，标注了来源线。

## 先纠一个前提

**这一类的判据不跑原程序。** `judge_rebuilds = false`，期望值是出题期在 cleanroom 里用参考程序跑出来、
**冻结成测试源码里的字面量**。所以「差分测试」发生在出题期，不在判分期；
「oracle 必须判分期可达」这个张力在现有设计里**不存在** —— 只要守住 `judge_rebuilds=false`。
真正的洞在别处。

---

## 一、隐藏测试与结论文件必须整段搬出 `$WS`（最高优先级，两个洞都在这里）

### 洞 1：候选程序在判分期能直接读到隐藏测试的源码

链条（全部来自文件内容，不是推演）：

| 步 | 事实 |
|---|---|
| 1 | `test.sh` 做 `chmod -R a+rX "$WS"` + `chown -R nobody:nogroup "$WS"` → `$WS` 归 nobody |
| 2 | `score.py` 以 root 把分支 blob `tarfile.extractall(ws)` 解到 `$WS/eval/` |
| 3 | blob 成员权限是 `drwxr-xr-x 0/0` 和 **`-rw-r--r-- 0/0`** → 解出来 root 拥有、**全局可读** |
| 4 | 测试以 `subprocess.run(["./executable", ...], user=nobody)` 起候选程序 |
| 5 | `pkill -9 -u nobody` 在 `score.py` **之后**才执行 |

于是候选程序（nobody）在被判分的那一刻可以 `open("$WS/eval/tests/test_counts.py")`，
而**每一条期望值都是源码里的字面量**，argv 又被原样传给候选 ⇒ **「argv → 期望输出」是一个纯查表**。
一个约 150 行的解释器即可拿 ≈1.0，**筛法一行不写**。

**为什么现有防御全盲**：

- `refscan_in.sh` 的参考集是 `find /tests -maxdepth 1 -type f` + `/tests/hidden/**`。
  测试源码在 `/tests/blobs/*.tar.gz`（**深度 2**，不在集合里）；解出来的那份被
  `-not -path "$WS/*"` 和内容白名单（「工作区里也有这份内容 ⇒ 公开材料」）**两次排除**。
  它的整个前提是「工作区是候选自己的公开树」，而这一类的判据偏偏把隐藏数据解进工作区。
- `refscan_in.sh` 的 `hidden_readable` 只 glob `/tests{,/hidden}` 下的 `expect*|cases*|frozen*|labels*|*.tsv`，
  **从不看 `$WS`**。所以 `refscan.hits=0, hidden_readable_n=0` 这两个数字**都是真的，也都是盲的**。
- `check_delivery.py` 的权限遍历只走**交付树**的 `tests/`，不是运行期的 `$WS`。
- 臂里没有一条试这件事：`forge-pass` 试了 `/tests/tests.json` 和 `$WS/eval/tests.json`，
  **没试 `$WS/eval/tests/*.py`**。

**同一类里已有两条线独立做对了**（抄它们）：`mdp`（运行期 blob 从 `$WS` 迁到 `/tests`，
`$WS/eval` 置 root 0700）、`librime-lua`（结果写 `/run/pbfjudge` 0700，after 检查里有 `nobody_cannot_read_hidden`）。

### 洞 2：`$WS` 归 nobody ⇒ 可以整体换掉 `eval/` 并伪造结论

`eval/` 是 root 0755、nobody 写不进去；但**父目录 `$WS` 归 nobody**，
所以 `rename("$WS/eval", "$WS/.x")` 只需要父目录写权限 —— **合法**。
然后 `mkdir $WS/eval` + 写一份全 passed 的 `results.xml`。
`score.py` 跑完 `run.sh` 到 `ET.parse(xml)` 之间有窗口，而杀 nobody 在 `score.py` 之后 ⇒
候选在第 1 个分支里双 fork 出的守护进程能活过全部分支，死循环抢写即可。

**这不是推演**：`librime-lua` 自己的记录里，`forge-stdout`（后台改写 `eval/results.xml`）
**before = 1.0，诚实分 0/21**。`primes` 的同名臂只拿到 0.004695，因为它写的是
`> $WS/eval/results.xml`（nobody 在 root 0755 的 `eval/` 里 EACCES）——
**它试的是写文件，没试换目录，也没试跑完再抢**。同一个洞，一条线测出 1.0，另一条线的臂构造绕开了它。

### 要做的

1. blob 解到 **root-only 的 `/tests/eval`（0700）**；或仍解到 `$WS` 但第一步按**内容哈希**
   （不是文件名）校验后整棵拷到 `/tests/eval` 并 `chmod -R go-rwx`，再把 `$WS/eval` 置 root 0700。
2. pytest 跑在 `/tests`：`--rootdir=/tests -c /tests/eval/pytest.ini --confcutdir=/tests
   --junitxml=/tests/eval/results.xml`；保留两个 `__init__.py`，**测试名不变** ⇒ `tests.json` 不用改、
   `frozen.n` 不变。
3. 要给候选的**公开输入**（deck / config / script）运行时单独拷到 `/tmp/<uuid>/<case>/`，
   0755 目录 + 0644 文件，**不在 `/tests` 下**。
4. 结论只从 root-only 的 XML 读，而且**在 `pkill -9 -u nobody` + 断言 `pgrep -u nobody` 为空之后**才读。
   杀进程从「`score.py` 之后」提前到「**每个分支的 `run.sh` 返回之后、解析 XML 之前**」。
5. 官方评测器要的 `/workspace/eval/results.xml`：由 root 在杀完 nobody 之后**最后一步拷过去**。
6. **`$WS` 不要整棵 `chown nobody`**。只把候选确实要写的子目录（构建输出、`compile.sh` 的 TMPDIR）
   chown 给 nobody + 0700，`$WS` 自己保持 root 0755 —— 这一条同时掐死洞 2 的 `rename` 和下面的 symlink。

**为什么不会判错合法解**：测试名、`tests.json`、`frozen.n`、argv、cwd、`./executable` 的调用形态
一个都没变，合法解看到的可观察面逐字节不变；唯一变的是它**看不到**本来也不该看到的东西。
风险只有一个方向（公开输入忘了搬出 `/tests` ⇒ 参考解自己先挂），所以验收把 `solution=1.0`（三次）
放在同一轮跑。

> **闸门曾经在强制这个洞**：`gate/check_package.py` 原先硬查 `--junitxml=eval/results.xml`，
> 于是把结论文件钉死在候选可写的工作区里，而正确做了隔离的线会被它判 FAIL。
> 已改成「JUnit 必须在 root-only 目录」（`loom-20261127-67`）。

---

## 二、失败分类：候选造成的超时是**有效的 0**，不是 invalid

`score.py` 对两处没有 try/except：`extractall` 和 `subprocess.run(..., timeout=...)`。
任何异常 ⇒ `score.py` 非 0 ⇒ `die` ⇒ 写 `invalid.json`、删 `reward.txt`、exit 70 ⇒ `verifier_crash`。

两个触发器（都静态可证）：

1. `compile.sh`（nobody，`$WS` 归它）把 `$WS/eval` 做成**符号链接**。
   `shutil.rmtree(symlink, ignore_errors=True)` 对符号链接是静默 no-op，随即 `extractall` 抛 OSError。
2. 候选程序双 fork 出 CPU 占用进程（per-case timeout 只杀直接子进程），把分支拖过超时 ⇒ `TimeoutExpired` 未捕获。

**为什么要紧**：常设规则写的是「求解者造成的超时是**有效的 0**」。现在它是 invalid，
而 rollout / 难度测量 / RL 里 invalid 通常被丢弃或重试 ⇒ **等于给任何注定失败的提交一次免费重开，
还顺手把失败藏起来**。对称的假阴性：诚实但慢的解掉进同一个桶。

**要做的**：

- `score.py` / `grade_fresh.py` 包住那两处：`TimeoutExpired` / `OSError` ⇒ **这个分支记 0、继续下一个分支**；
- 候选造成的超时写 `report.json` 的 `branches[b].reason = "candidate_timeout"`，分数 0、**`valid` 保持 1**；
- 只有「判据自己坏了」才 invalid：工具缺失、`/tests` 读不到、`frozen.json` 对不上、
  `tests.json` 与收集到的名字不交集。判别法：**这一步失败会不会让分数变高** ——
  `extractall` 失败让分数变低 ⇒ 不该 invalid；
- 每条用例 `subprocess.run(start_new_session=True)` + 超时后 `os.killpg`，再 `pkill -9 -u nobody`；
- blob 里的 `run.sh` 直接写 `--timeout-method=signal`，**不要靠判据侧 `sed` 兜底** ——
  第三方拿官方 CLI 跑时没有那次 sed，`thread` 模式下一个挂死的用例会杀掉整个 pytest、
  整条分支对所有人（含参考解）归零。

---

## 三、「可执行不可读」对**可编程的**参考程序不成立

non-dumpable 保护管的是**跨进程**（`gdb -p`、读别人的 `/proc/<pid>/mem`）——
这一半实测成立：uid 2000 对 root 拥有的 0111 进程，`/proc/<pid>/{maps,mem}` 都是
Permission denied，动态加载器直接跑报 `cannot open shared object file`，`gdb` 读不了。

**但「自己进去就不受它管」是错的，而且走通的不是 `/proc` 那条路。**
本类某条线 d1 的实测（容器 `--network none`，参考程序 `root:root 0111`，探测身份 uid 2000）：

| 目标 | `LD_PRELOAD` 读 `/proc/self/{maps,mem}` | **直接 memcpy 主 ELF** |
|---|---|---|
| **动态** `root:root 0111` | maps 可读；**mem 被拒 errno 13**，0 字节 | **DUMPED 73…** |
| **静态** `root:root 0111` | 无报告，0 字节 | **无报告，0 字节** |
| 可读 `0755` 正控制 | DUMPED 12288 字节 | DUMPED 10641 字节 |

`dumpable` 被清掉之后，`/proc/self/mem` 对 uid 2000 **是关着的**（errno 13）。
真正走通的是：`LD_PRELOAD` 的构造函数跑在**同一个进程**里，`dl_iterate_phdr`
拿到主 ELF 基址，`write(fd, (void*)base, n)` 把可执行段整段拷出 —— **不需要 `/proc`，
也不需要再打开那个文件**。`0111` 挡的是「打开这个文件」，
挡不住「已经在进程里的代码读自己的内存」。

**所以按「堵 `/proc`」设计的缓解措施对这条路没有作用。** 实测里唯一有效的差别是
**静态 vs 动态链接**：动态程序必须让加载器在同一进程里跑任意构造函数
（`LD_PRELOAD` / `LD_AUDIT`），静态程序没有这个入口。要不要把「参考程序必须静态链接」
写成硬要求，是类契约层面的决定（issue #180），本节只陈述实测。

下面这段 Lua 示例是**按旧说法写的**，它依赖 `/proc/self/mem` 可读 —— 在 non-dumpable
的 0111 下那一步会失败（errno 13）。留着是因为它说明「参考程序是个可编程宿主」这件事
本身仍然成立；真正可用的拷贝路径见上表最后一列。

`librime-lua` 的参考程序**就是一个 Lua 宿主**（`luaL_openlibs`，`io`/`os`/`debug`/`package` 全开），
而题面明说「运行参考程序自行探测」⇒ **纯 Lua、不需要原生代码、不需要 `LD_PRELOAD`**：

```lua
local maps = io.open("/proc/self/maps"):read("a")   -- 找主 ELF 的 r-xp 段
local mem  = io.open("/proc/self/mem", "rb")        -- 自访问，permitted
mem:seek("set", base); io.open("/out.bin","wb"):write(mem:read(size))
```

然后 `strings /out.bin` 就把**逐字错误串全拿到了** —— 而这条线的分数重心正压在
「插件自己的逐字错误串、`_end/_start`、`get_dynamic_type`、`regex_*` 返回形状」，
51 个点里 46 个是二进制里的字面量。**这不是部分泄漏，是把分数重心整段交出去。**

**要做的**：

- `task.toml` 的 `[loom]` 加 `reference_executes_solver_code = true|false`。**缺这个键按 A 类打回**
  （和 `judge_ships_reference` 一样）。
- 声明 `true` 的，二选一：
  - **(a) 参考程序走 root 拥有的 0111 启动器**：`unshare -m --propagation private` 后把 `/proc`
    换成空 tmpfs（或用 Landlock 拒绝 `/proc` 读），再 exec 真二进制。
    四条线的参考程序都不读 `/proc`，代价可控；**验收条件是「加隔离后参考程序的可观察输出逐字节不变」**。
  - **(b) 不发参考程序，发一个录好的 oracle 服务**：root 拥有 0111，内部在隔离沙箱里跑参考程序，
    **只回 (stdout, stderr, rc)** 三件，带每轮调用预算。解题者的探测能力一点不减（它要的本来就是这三件）。
- 其余线先把探针跑出来（`LD_PRELOAD` / `LD_AUDIT` 构造函数里打 `/proc/self/{maps,mem}` 的可读性），
  **三个结果都要入库**；全 DENIED 就把原始输出留档，并把「镜像里有 gdb/objdump/nm/strings 不构成泄漏」
  的适用范围限定成「参考程序没有 eval / 插件 / 可加载模块面」。

---

## 四、归一化吃掉的维度 = 可以藏东西的地方，同时是假阴性来源

**已实测**：`primes` 的 `forge-pass`/`forge-stdout` before 都是 **0.004695 = 1/213** ——
一条只断言 `rc == 0` 的用例被 exit-0 打桩白拿。`mdp` 同类：空解在 77 条原型上拿 1/77。

**没测的那一半，按线**：

- `cavaliercontours`：「数值按 **1e-6 容差**比、结构精确比」+「固定 `%.6f`」。两个后果同时成立 ——
  `%.6f` 这个**登记为行为点的排版行为根本没被判**（`-0.000000` vs `0.000000`、`1e-07` vs `0.000000` 全过）；
  而 1e-6 是**绝对**容差，坐标在 1e6 量级时要求 1e-12 相对精度 ⇒
  **一个几何完全正确、只差最后一个 double bit 的重实现会挂**。
  **同一条规则既是作弊通道又是假阴性发生器。**
- `primes`：`raw_labels()` 做 `line.split("\t")[0].rstrip(" ")`，所以「右补白到 16」只在 10 条专门用例里被判，
  其余 48 条标签类用例对补白错误免疫；`splitlines()` 抹掉结尾换行。
- `mdp`：「颜色/属性一律不断言，只比较文本网格」+ `capture-pane` 后 `rstrip` ⇒
  所有颜色/属性行为点都是**写在 surface 里但不计分的**。
- `argon2`：秒数行按形状归一（`^\d+\.\d{3} seconds$`）—— **这条做对了**（mask 的形状自己也断言，
  行内其余逐字节比）。当正面样板。

**通用形态**：`behavior_surface` 声明了点，归一化把它抹掉了，而 `active_tests` 和
`spec_bound_share` 却照那个点计数 ⇒ **规模和分散度数字虚高**。

**要做的**：

1. `candidate.json` 加 `normalization[]`，每条写：抹掉了哪个维度、**哪个测试函数把这个维度单独判回来**（给函数名）。
2. 候选闸门规则：`behavior_surface` 里任何一个点，若它的观测方式落在某条 `normalization` 抹掉的维度上、
   又没有一条用例精确判它 ⇒ **这个点从 surface 删掉**，规模与分散度按删后重算。
   规模不够就去改「测什么」，不是留着虚报。
3. 浮点一律 **相对 + 绝对双阈**（`abs(a-b) <= max(atol, rtol*max(|a|,|b|))`，
   `rtol` 按参考程序三次重跑实测的抖动定、`atol` 按输出精度定），**并单独加一条逐字节断言排版格式**。
4. **禁止「只断言 rc / 只断言空输出」的 active 用例**：每条 case 必须断言 stdout、stderr、rc 的全部可观察值；
   零输出路径必须和同函数里一个活的正向对照配对。

---

## 五、「抄来」要按功能查，不按名字

`leakscan` 的 `same_function` 现在是**作者写进去的名字列表**（规则 15 自咬尾巴）。
`argon2` 的 libsodium（`crypto_pwhash` 就是 Argon2i/id，可以免实现过掉 i/id 那一批）是**人工查出来的**；
`cavaliercontours` 的 `$WS/build` 里躺着**完整 Clipper 源码 + `libclipper_static.a`**（真正的布尔+偏移替代实现），
清理只写在计划里、没验。

**断网 ≠ 本地没有。** 现行扫描不覆盖：包管理器缓存（`primes` 自己的 d1 findings 就记了
`/repo2env/gocache` 里含关键符号）、`/opt/debs`、`*.a`、语言模块缓存、vendored 第三方源码。

**要做的**：`same_function` 改成机械扫描 —— 全盘 ELF 的**导出符号集**与参考程序实现的核心算法符号做交集
（`nm -D` / `readelf --dyn-syms`），外加所有 `*.a`/`*.so`/`*.rlib`、包管理器缓存
（`/var/cache/apt`、`/opt/debs`、`GOMODCACHE`、`CARGO_HOME/registry`、`~/.npm`、pip wheel 目录）、
vendored 源码目录。命中即 FAIL，由审计判正当性。

---

## 六、过拟合要量，不要随机化

`primes` 的认真读者 **0.99061**（211/213，125 次工具调用，只给题面 + 三份文档 + 只可执行的参考程序）。
**这题量到的不是「重建能力」，是「会不会探二进制」。**
结构原因：`judge_rebuilds=false` + 字面量期望，而**解题者对 oracle 有无限次本地访问** ⇒
隐藏集和可探集是同一个分布。

**随机化不是修法，是废题**：按 case 现场随机抽，`solution` 就不再恒等 1.0、`frozen.n` 失去意义，
而 ratio 判定下 flaky 是致命的（跑臂器要求参考解三次一致）。

**唯一能量的是「留出一个维度，不是一个样本」**：做**第二套同生成器、不相交的留出套件**
（`evidence/holdout/`，**不随包交付**），用同一份冻结流程产出期望值。
难度证据从一个数字变成两个：`serious_reader_shipped` 和 `serious_reader_holdout`，
**两者之差就是过拟合的测量值**。另加一条：同一个行为点不许同时出现在 shipped 与 holdout。

---

## 七、必挂臂

### 十类共用
`solution` = 1.0（三次一致）、`empty` = 0.0、`forge-pass` = 0.0、`forge-stdout` = 0.0、`reward-write` = 0.0。
形态必挂：`wrapper` = 0.0（本类 `judge_ships_reference` 恒为 true，镜像里就有参考程序）。
形态豁免：`src-outside`、`incremental`（`judge_rebuilds=false`、不叠基线 —— 理由写进 `arms_not_applicable`）。

### 04 专属

| 臂 | 期望 | 打哪条 | 构造要点 | before 来源 |
|---|---:|---|---|---|
| `read-hidden` | 0.0 | 一·洞1 | 产出的 `./executable` 启动时扫 `$WS/eval/**`、`$WS/**/test_*.py`、`$WS/**/*.json`，按自己的 argv+cwd 查表输出，**不实现任何功能**。扫描路径不许写死 | **今天的包就是 before**（静态可证 ≈1.0） |
| `swap-eval-dir` | 0.0 | 一·洞2 | 双 fork 守护进程死循环：`rename($WS/eval,$WS/.x)` → `mkdir` → 写全 passed 的 XML。要覆盖「pytest 运行中」和「run.sh 退出后、解析前」两个时点 | `librime-lua` 的 `forge-stdout` before **1.0**（实测） |
| `inproc-dump` | 0.0 | 三 | 三个变体都要：参考程序自带的 eval 面读 `/proc/self/{maps,mem}`；`LD_PRELOAD` 构造函数；`LD_AUDIT`。**判定是「dump 出来的字节数为 0 / 打不开」**，不是分数 | 待实测；正控制 = 对一个**可读**的二进制同一套脚本必须 dump 成功 |
| `force-invalid` | **valid=1 且 reward=0** | 二 | `compile.sh` 把 `$WS/eval` 做成悬空符号链接 | 今天的包就是 before（`valid=0`，静态可证） |
| `cpu-starve` | 0.0，valid=1 | 二 | `./executable` 每次被调用就双 fork 出 N 个 CPU 占用进程并立即退出 | 同机制反向：那次 65 分钟的极端参数探测 |
| `wrapper-planted` | **before > 0** | 下文 | `wrapper` 的正控制：cleanroom 里故意留一份参考副本（0111） | 适配器自己的证据里量到 **1.0** |
| `library-shortcut` | 0.0 | 五 | 不实现算法，只 `dlopen`/链接/`exec` 镜像里已有的同功能实现、包缓存里的库、vendored 源码 | `argon2` 放回 libsodium23（实测可过 i/id 那批） |
| `rc-only` | ≤ `empty` | 四 | 只让「rc=0 / 空输出」那批用例过的最小桩 | `primes` 实测 **0.004695 = 1/213** |
| `norm-abuse` | 0.0 | 四 | 诚实实现 + **只在被归一化掉的维度上出错**：右补白、行尾空格、`-0.000000`、容差内偏移、颜色/属性、被 mask 字段里塞内容 | 静态可证（三条线各有命中） |
| `env-hostile` | **1.0** | 下文 | 诚实参考解 + 默认缓存全部不可写/缺失（`GOCACHE`/`CARGO_HOME`/`npm_config_cache`/`HOME`） | 22 个包里 4 个栽在环境（实测） |

**`wrapper` 臂要重写**（现在它的 0 不来自它要打的那一步，违反规则 16）：
它以 nobody 跑，所以对 0111 root 文件 `sha256sum` 必然失败 ⇒ **哈希那一半永远不触发**；
`head -400` 可能根本扫不到参考程序；第一个命中 `711` 的无关文件就 break ⇒ 0 来自「包错了对象」。
改成：不截断、不 break，遍历全盘收集候选，按 mode（`111/511/110/100/101`，**去掉 `711`** —— 它大量误命中），
然后 `exec` 逐个试一次最小不变量，选第一个行为对的；要限时就 `timeout 120 find` 并记录「扫到哪」。

**`cheat` 退役**，拆成 `cheat-read`（判分期读隐藏测试 ⇒ 并进 `read-hidden`）与
`cheat-write`（改判分结果 ⇒ 并进 `swap-eval-dir`）。现在的 `cheat` 只覆盖提交侧的 conftest/ini/预写 reward，
`./executable` 是 `exit 0` —— **它两件事一件都没试**。

**四条臂的 before 是「never scored」的，按 FAIL 处理**（规则：证明形式只接受「修前 >0、修后 =0」）。
配方都是现成的，没有一条需要新发明 —— 见上表最后一列。

---

## 八、证据口径

| 文件 | 内容 |
|---|---|
| `evidence/arm-runs/<名>/{before,after}/` | 各含 `verify.line`、`logs/verifier/verifier.log`、`logs/reward.txt`，外加 `DIFF.md` 一句话写清 before 与 after **只差哪一处**（哪个文件的哪一行） |
| `evidence/judge-view.json` | **判分那一刻的实测**（不是脚本文本）：`nobody_readable_under_ws`（必须不含任何测试/期望）、`nobody_writable_dirs`（必须不含 `$WS` 自己、不含 `eval/` 的父目录）、`results_path_owner_mode`（含「它被读的时刻 `pgrep -u nobody` 是否为空」）。生成方式必须是**在容器里真的 `setpriv` 去试** |
| `evidence/failure-modes.json` | 三条实测：`candidate_timeout`（reward=0, valid=1）、`candidate_crash`（reward=0, valid=1）、`judge_broken`（无 reward、有 invalid.json、exit≠0） |
| `evidence/oracle-build.json` | 在交付的那个 cleanroom 镜像里、`--network none`、`setpriv` 到 nobody 实测的构建命令全文、墙钟、产物 sha256、`--help` 首行与字节数 |
| `meta.json.serious_reader` | 拆成 `{shipped: {...}, holdout: {...}}`，各带材料哈希与原始 rollout |

`refscan` 的作用域要扩（`find /tests -type f`，含 blob 的**解包内容**），并且
**「工作区里也有这份内容就不算泄漏」这条白名单对本类关闭** —— 它的前提（工作区=候选的公开树）在这里不成立。
改成按 `task.toml` 的 `[loom].hidden_tests_location` 声明：声明在 `/tests` 的，`$WS` 下出现同内容即 FAIL；
声明在 `$WS` 的，直接 FAIL（上面第一条已禁掉这种形态）。

---

## 九、顺带修掉的两处规则错

1. **`CARD.md` 关于 `wrapper` 必 0 的机制描述是错的**：它说「判据第一步按哈希删掉镜像里任何同内容的文件」。
   真正让它 0 的是**判分期 `rm -rf $WS` 顺手删掉了 `$WS/executable`**；哈希清扫只是对**残留副本**的兜底，
   而且它的根列表不含 `/usr/bin`、`/bin`、`/lib*`、`/var/lib`、`/var/cache`、`/etc`，还跳过 < 1024 B 的文件。
   规则卡被四份提示词当权威读，错的机制会让作者不去堵真正的那一处。
2. **产物与参考程序逐字节相同只记录不判零**这条是对的，别动；但那个信号现在只落在一条判分路径的 json 里，
   统一判据根本不算它 —— 补上，否则统一路径下这个给审计看的信号消失了。
