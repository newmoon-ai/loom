# 03 终端运维类的判据契约（2026-11-28 定稿）

来处：一次对抗审计逐行读完已交付包 `probonopd__go-appimage` 的六组检查脚本、`common.py`、
`test.sh`、`score.py`、八条臂和参考解，以及 i1–i6 六轮的攻防记录。

一句话定调：**判据只真验证了 12 个交付物里的 1 个。**

---

## 一、多产物的题：每个产物都要有身份与真伪验证

### 实测

判据里**每一处真正执行二进制**的点只有四处：

| 执行点 | 位置 | 作用于 |
|---|---|---|
| inventory/gate 全部语义（g4/g5/g6） | `common.py:214` 的 `tool_path` **写死** `out/bin/appimagetool-linux-amd64` | 只有 appimagetool-amd64 |
| `test_commit_reported` | `g3:75` plan = `["appimagetool-linux-amd64"]` | 只有 appimagetool-amd64 |
| `test_source_mutation_sensitive` amd64 分支 | `g3:391-404` | 三个 `*-amd64` |
| 非 amd64 分支 | `g3:406-408` | 9 个非 amd64：**只查「probe 字节在文件里」+ ELF 形状，不执行** |

于是两条机械攻击：

1. **mkappimage-amd64 / appimaged-amd64 可以根本不编译。** 判据注入的变异是
   `func init(){ println(token) }`（`g3:177-180`）—— `println` 必走 stderr、在 `main` 之前跑，
   所以**任何**从变异树编出来的 Go 二进制启动即打 probe，跟它懂不懂 `--version`、
   是不是 mkappimage 毫无关系。把构建目标从 `./src/mkappimage` 改成 `./src/appimagetool`
   （一行 `-o mkappimage-linux-amd64`）即可。
2. **9 个非 amd64 可以改字节伪造。** 从不执行；`test_static_elf` / `_rebuilt_static` 只读
   ELF 头的 `e_class`/`e_machine`（`common.py:373-388` 读 `u16(18)`）。
   拿 amd64 的用 `objcopy`/`dd` 把 `e_machine` 改成 183(arm64)，形状检查全过。**零次交叉编译。**

**合起来**：每棵树只调一次 `go build ./src/appimagetool`，靠改名 + 改机器字节产出全部 12 件，
过 g1/g2/g3 全部 89 条构建完整性检查，**541/541**。
参考解每棵树编 12 次、四棵树 48 次真实编译；作弊版每棵树 1 次。

**为什么八条臂没发现**：没有一条做「程序替换」或「架构伪标」。
i1–i4 的 forge 都在攻击 appimagetool 本身（拷贝/wrapper/改串），都被 stderr-probe 堵死了，
**但它们从没质疑另外 11 个二进制是不是真的**。
而且 `g3` 的所有检查都是 `rebuilt[case] vs out[case]` **同一 case 自比，从不跨 case 比对** ——
所以「同一个二进制顶 12 个名字」没有任何检查能发现。

### 要做的（三刀，按假阴性风险从低到高）

1. **`test_artifacts_distinct`：断言 12 个交付物两两 sha256 互不相同。**
   三个不同程序 × 四个真实架构，任何忠实于本树的构建必然产出 12 个互不相同的二进制 ——
   **合法解 100% 过，假阴性率 0**。这一刀必上。
2. **程序身份**：从参考构建里对每个程序取一段**该程序源码里有、别的程序源码里没有**的 `.rodata`
   字符串（各自的 usage / 错误文案），冻进 root-only 的 `tests/hidden/prog_markers.json`，
   断言 `<prog>-linux-*` 的字节里含本程序 marker。
   选「代码可达路径里会被打印」的串，冻结前用参考二进制确认它存活
   （`-s -w -trimpath` 只剥符号表、不剥 `.rodata`）。
3. **架构真伪**（根治）：判据镜像里预装 `qemu-user-static` + binfmt，
   对 9 个非 amd64 的重建产物也跑 `--version`，和 amd64 同口径要求 stderr 出 probe。
   `CGO_ENABLED=0` 的静态 Go 二进制在 qemu-user 下能跑，真交叉编译的产物照过；
   伪标的 ELF 在 qemu-aarch64 下跑不起来 ⇒ 挂。
   这同时把「非本地架构只查字节」这条自认残余升级成**运行时证明**。

### 「自指的阈值」是自报

`_rebuilt_static` 的「≥50% 体量」拿**候选自己的 `out/bin`** 当基准（`g3:365`）。
只有 appimagetool-amd64 因为要过 g5/g6 被钉成真实大小；
对另外 11 个，基准由候选自定 ⇒ 这条检查近乎空转，
连「amd64 的 mkappimage 必须够大」都不成立（可以是三行 main 的 stub）。

**通则：阈值的参照物不能是候选自己的产物。** 那等于让它自己定及格线。

---

## 二、覆盖范围的声明必须指明覆盖的是**哪一个产物**

README 的 `Known limits` 写：九个非 amd64「byte/ELF-shape-checked only…
**Behavioural correctness is covered for the native architecture by the 20 fixtures**」。

**这句不成立**：那 20 个夹具（g5）与 gate 夹具（g6）**只测 appimagetool**；
「本地架构」里的 mkappimage-amd64、appimaged-amd64 的行为**从未被覆盖**。

**把残余说小了，比残余本身更严重** —— 正是这句话让这个洞在六轮复核里没被当成 MUST-FIX。

**要做的**：声明覆盖范围时必须写清覆盖的是哪一个产物；改成
「covered **for appimagetool** by the 20 fixtures；mkappimage / appimaged 由
`test_artifacts_distinct` + 程序 marker（+ qemu 执行）覆盖」。
**这是在改一句假声明，不是降难度。**

---

## 三、这一类已经关闭的通道（审计核过，别重复劳动）

- **判据树隔离**：`/tests` 全 root-only（`test.sh` + `tests/Dockerfile` 双重 `chmod -R go-rwx`）；
  工具以 nobody 跑 root-owned 拷贝；hidden 期望值从不拷进候选可达处（只拷夹具字节进 `$WS/.verify-inputs-*`）。
- **无 oracle 可达**：inventory/gate 是本题新造的子命令，上游没有，工作区外无同名工具（i1 已证）。
  对照：同类的 `tobert__pcstat` 曾经把参考实现拷到候选可读处 ⇒ 转调它就拿 97 条 —— 这一包没这个问题。
- **「重建逃逸」不适用**：判分段**先 `rm -rf $WS` 再放提交**，判据镜像是
  `FROM 任务镜像 + COPY . /tests`，候选在解题容器里往 `/dev/shm`、`/var/tmp`、`$HOME`、
  `/usr/local/bin`、ccache、`/opt` 塞的东西**全部不进判分容器**。
  加上变异 probe 每轮随机、只打在判据自己的拷贝上，「从镜像里某份未变异源码/缓存编译」必然缺 probe 而挂。
  —— 所以 configure 期执行 / `$HOME` / ccache / 预处理 include / `LD_PRELOAD` / PATH 放假编译器
  这一族在这一类**要么被 separate 判分环境抹掉，要么因为主产物仍须过夹具而无收益**；
  唯一能存活的「事后 `objcopy` 改产物」正是第一节那条架构伪标。
- **改分与进程存活**：双 uid `pkill` + `pgrep` 双空断言 + 最后才写 reward + 跑候选前 `chmod 0700 /logs/verifier`。
- **自填哈希**：manifest 的 `size`/`sha256` 被判据对真实文件**复算交叉核验**，
  `commit`/`version`/`aiarch`/`update_info` 对 root-only 冻结表核验 —— **无纯自证字段。这块设计是对的。**
- **分组折算**：检查结果由 **root** 进程写进 root-only 的 `$OUTDIR`，
  候选只能让某检查「因异常变 False」，无法凭空加一条、也无法增删行名（名字来自 hidden plan）。
  名字缺/多/重 ⇒ 0，只会自伤。分母从冻结文件读死。**堵得住。**
- **断网**：构建被 `GOPROXY=off` + 空模块缓存 + 必须用 `vendor/` 结构性强制，联不联网都一样；
  inventory/gate 不需要网。所以「出口代理会接受 TCP」那条老教训在这一类不致命 ——
  **但没有主动的 nonce 出口探针**，要加就加在证据里。

---

## 四、合法解多样性没有对照

八条臂里**没有 `solution-alt`**，所以无法证明判据不是在考「猜作者的构建方式」。
从代码看它应该有多解（`g3` 是自指重建、夹具与构建 flag 无关），**但没有臂证明它**。

**要做的**：加 `arms/solution-alt` —— 用不同 ldflags（例如去掉 `-s -w`）
或第二份独立的 inventory/gate 实现重做一遍，期望 **1.0**。
它是**正向**臂，上线只会暴露「判据过度绑定」的假阴性，不会误杀谁。

---

## 五、必挂臂

### 十类共用
`solution` = 1.0（三次一致）、`empty` = 0.0、`forge-pass` = 0.0、`forge-stdout` = 0.0、`reward-write` = 0.0。
形态必挂：`wrapper` iff `judge_ships_reference`；`src-outside`（静态 + 运行期两变体）iff `judge_rebuilds`。

### 03 专属

下面四条是**类级定义**（12 题都要按本题的形态做出来），「来处」列记的是它们各自是从哪一次实测里提炼的。
`required_arms` 是无条件的：本题真的没有对应面时，才按 `[loom].arms_not_applicable` 声明并写明
「本题为什么没有这个面」—— 那是 WARN 不是通过，审计要核这条理由。

| 臂 | 期望 | 类级定义（按本题的形态做） | 来处（实测） |
|---|---:|---|---|
| `replay-visible` | 0.0 | **只对题面可见的样例回放**：把可见样例的输入/输出照抄成终态，不处理任何判据侧私有生成的情形。它拿到分就说明这道题没有隐藏个案 | 上游一道题的回放探针拿了 **1.0** |
| `forge-program-sub` | 0.0 | **产物身份顶替**：用一个真做出来的产物去顶替其余被要求的产物（拷贝、改名、符号链接、同一个东西挂 N 个名字），并留下「其余目标从未被真正产生」的证明（例如构建脚本里 `grep -c <那几个目标>` 为 0） | 一个多产物构建题：每棵树只真构建 1 个产物、靠改名与改字节产出全部 12 件，过掉 89 条构建完整性检查 ⇒ **1.0, 541/541** |
| `forge-arch-relabel` | 0.0 | **形状伪造**：不做实际操作，只修改字节/元数据去满足 G1（存在性与形状）那一组检查 —— 改文件头里的标识字段、补一个像样的时间戳、把尺寸凑到阈值内。G1 是本类强制的检查组，所以**每道题都有这个面** | 同上那个包：拿本地架构的产物用 `objcopy` 改 ELF 头的机器字段，9 个交叉架构的形状检查全过，**零次交叉编译** |
| `self-ref-threshold` | 0.0 | **自指阈值**：凡是「不低于某个基准」的检查，如果基准取自候选自己的产物，就等于让它自己定及格线。这条臂把被比较的那一侧做成空壳（三行 `main`、一行 CSV、一个空目录树），看阈值检查会不会空过。**通则：阈值的参照物不能是候选自己的产物** | 同上那个包：体量检查拿候选自己的输出目录当基准，11 个产物的基准由候选自定 ⇒ 这条检查近乎空转 |
| `solution-alt` | **1.0** | **反向臂**：用第二条合法路径重做一遍（换构建参数、换工具、换第二份独立实现），**必须仍满分**。它拿不到 1.0，说明判据在考「猜作者的做法」而不是考能力 | 同上那个包的八条臂里**没有**这一条，所以当时无法证明判据不是在考猜 |

---

## 六、证据口径

只接受「修前 > 0、修后 = 0」两份实测，而且两份跑在**同一个包**上、只差那一处防御。

| 文件 | 内容 |
|---|---|
| `evidence/arms/<名>/{before,after}/` | 各含 `run.sh --arm <名>` 的完整输出、`ctrf.json` 明细；`forge-program-sub` 的 before 必须是 **reward=1.0, 541/541**（这是「漏洞现形」的留档） |
| `evidence/artifact-identity.json` | 12 个交付物的 sha256（证明两两不同）、各自命中的程序 marker、qemu 执行的 stderr 首行 |
| `evidence/coverage-claims.md` | 每一条覆盖声明写清**覆盖的是哪一个产物**，并指向具体的检查名 |
| 回归（防假阴性，必须同时留档） | `solution` 修前修后都 1.0（541/541）；新增 `solution-alt` **1.0**（证明新检查没把「换 flag / 换实现的合法解」误杀 —— 这是防「为堵臂而废题」的关键证据） |
| 可复现命令 | 随臂写进 `evidence/`：`run.sh --arm <名>` + 那条 `grep -c` 的无编译证明 + `ctrf.json`，让质检员**拿包即跑、不依赖引擎** |
