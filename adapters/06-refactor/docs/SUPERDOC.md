# 06-refactor 超级 doc（这一类的唯一权威规格）

版本 `superdoc-06-v1`（2026-11-26）。候选作者、候选复核、实现作者、实现审计四个角色每轮按需回读这份文档；
与它冲突的口头说法一律以它为准。**通用部分不在这里重复**：交付目录、`task.toml`、verifier 契约、reward 语义、
rollout 契约见 `docs/FORMAT.md`；统一输入（一个超集 docker）见 `docs/MATERIAL.md`；流程与不变量见 `docs/STAGES.md`；
考点、难度杠杆、臂、门槛值见 `../CARD.md`。本文件只写**这一类独有、而且写错就会出废题**的东西。

## 0. 这一类的题长什么样

解题者拿到一个容器：`/workspace` 里是**完整的、未重构的真实仓库**——源码、构建系统、离线依赖缓存、
上游测试套件、文档都在，没有网络。题面告诉他两件事：

1. **必须保持的行为面**（公开 API / CLI / 服务端点，点名但不贴实现）；
2. **必须成立的结构性质**（谓词语义，不含违例清单）；外加一份提交契约 `refactor.toml`，让他声明自己把哪个模块放在哪。

他要在这个仓库上做一次真实的重构，提交整个工作区。判分在另一个容器里进行：行为保持测试全过、
每条结构约束都成立，才给 1，否则 0。

和 04 最大的区别：**源码不挖空**。04 的难度来自「没有源码只能看黑盒」，这一类的难度来自
「源码全在眼前，但要把它的依赖结构真的改掉，同时一个行为都不许动」。

## 1. 从超集镜像怎么派生任务镜像

统一输入是一个超集镜像 id（`docs/MATERIAL.md`）。超集里仓库在 `/repo2env/manifest.json` 的 `workdir`，
同一份 manifest 还有 `languages`、`test_cmd`、`test_runner`、`offline`（离线缓存位置）。派生步骤：

1. **把仓库搬到 `/workspace`**，`[loom].workspace = "/workspace"`。保留：全部源码、构建文件、
   离线依赖缓存（或把缓存留在工作区之外并配好 `GOMODCACHE` / `CARGO_HOME` / `PIP_FIND_LINKS` 等环境变量）、
   文档与数据资产（尺度照 04 SUPERDOC §3.5：官方的做法是文档整批保留）、**可运行的上游测试套件**。
2. **留上游测试套件给解题者**，这一点和 04 相反，是有意的：真实工程里重构的人手上有测试，
   删掉就把「行为保持」从工程问题变成了猜谜。它不构成泄漏，因为计分用的是另一套（见 §4）。
3. **删掉说出目标结构的一切**：`.git` 完整历史（重建成单次 `Initial commit`，和 04 一样）、
   上游后续版本的 tag / 分支 / vendored 副本、`docs/ARCHITECTURE*` 与 `CONTRIBUTING` 里写着拆分计划的段落、
   `ROADMAP` / `CHANGELOG` 里预告这次重构的条目、点名「应该把 X 移出 Y」的 `TODO` / `FIXME` 注释。
   候选阶段必须 grep 一遍并把命中逐条留证据（见 `MATERIAL-NOTES.md` 的命令）。
4. **解题者身份**：非 root 的 `agent`（uid 2000），`/workspace` 归 `agent`、可写，**无 passwordless sudo**。
   镜像 `USER` 保持 root（判分期要以 root 锁工作区），解题时由 rollout 侧 `--user agent` 指定。
   自证四条：`agent` 能在 `/workspace` 建文件、能跑构建、`git -C /workspace status` 可用、
   `sudo -n true` 失败。
5. **哪些工具必须留在任务镜像里**：判据镜像只能 `FROM` 任务镜像再叠一层（`docs/FORMAT.md`），
   那一层**断网**，只能 `pip install --no-index --find-links=/opt/wheels`。所以结构检查要用的东西必须在任务镜像里就有：
   `python3`（跑 `ast` 和探针）、该语言的工具链（`go` / `cargo` / `javac`+`jdeps` / `gcc`+`cpp` / `node`）、
   **以及离线构建缓存**（`go list -deps` 要 module cache，`cargo metadata --offline` 要 registry cache）。
   候选阶段就要逐个 `command -v` 确认并留输出——缺一个，这一类的结构检查就判不出分。
6. **解题者也能用这些工具查自己的 import 图，这是应该的**，不算泄漏。不许留在镜像里的是：
   `tests/` 的任何内容、`constraints.toml`、反例补丁、参考重构、`frozen.json`、golden 期望值。
7. **成品镜像随包交付**：`environment/image.tar.gz` + `load.sh`，`IMAGE.json` 记 `id` 与 `derived_from = <超集 id>`。

### 1.1 一个会静默毁掉整包的坑

判分时 `verify.sh` 会 `rm -rf /workspace` 再把产物解进去。**凡是构建要用、又住在 `/workspace` 里的东西
（`vendor/`、`node_modules/`、`target/`、`.venv/`），求解者不交回来就会让判分期构建失败，
看起来像「这题谁都做不出来」。** 两种修法，候选阶段选定并写进 `candidate.json`：
① `task.toml` 的 `artifacts` 收整个工作区（不 exclude 这些目录）；
② 把缓存挪到 `/opt/cache` 之类的工作区外位置，并在镜像 `ENV` 里指好。推荐 ②，产物小得多。

## 2. 判定语义

`judge = "binary"`，`reward = 1` 当且仅当一次 pytest 收集里 `passed >= frozen.n`，
`n = behavior_cases + structural_constraints`。目录骨架与 `tests/test.sh`（20 行）见 `../CARD.md`「判据骨架」。

`tests/frozen.json` 这一类的形状：

```json
{"n": 93, "behavior_cases": 88, "structural_constraints": 5,
 "test_functions": 31, "max_single_function_share": 0.14,
 "ids": ["behavior::cli::test_help_text[0]", "...", "structural::core-no-io", "..."],
 "floor": {"behavior_cases": 80, "structural_constraints": 5},
 "excluded": [{"id": "...", "reason": "gold_flaky", "evidence": "evidence/determinism/..."}]}
```

`preflight.py` 在跑 pytest 之前核对三件事：收集到的行为用例数 == `behavior_cases`、
`constraints.toml` 的条数 == `structural_constraints`、两者都 >= `floor`。**对不上就不写 reward、
写 `invalid.json`、退非 0**——少一条约束或少一条用例都会让分数变高，按 `STANDING` 规则 7 必须是致命错误。

## 3. 提交契约：`refactor.toml`

这一类的提交契约，地位等同 04 的 `./compile.sh`、10 的 `setup.sh`。求解者必须在工作区根写一份：

```toml
# 角色 id 由题面给定；path 由求解者自己定
[modules.core]
path = "src/pkg/core"
[modules.io]
path = "src/pkg/io"

[converge.<点 id>]        # dedup 子类：收敛点在哪
file = "src/pkg/core/digest.py"
symbol = "digest"

[compat]                  # api-redesign 子类：兼容层是哪几个文件
files = ["src/pkg/legacy.py"]
```

**为什么把路径交给求解者填，而不是在题面里钉死**：这正是「改名字过不了」的来源。
约束绑定在**声明的路径**上，所以名字和目录位置不计分；分数只落在可达性、自足性、唯一性三个与命名无关的性质上。

**声明不会变成作弊口子**，论证要能复述：声明唯一的作用是告诉判据「去哪里施加探针」。
指向一个无关的小模块，`chokepoint` 在那里替换失败桩后 `must_fail_ids` 不会挂 → 约束判否；
指向不存在的路径或 `/tests`、工作区之外 → 约束判否。**判否是 0 分，不是无效**；
声明缺失也一样判否，**绝不许「声明缺失就跳过这条约束」**——跳过会让分数变高。

## 4. 行为保持测试从哪来

三步，顺序是规定的：

1. **在超集镜像里跑上游测试套件两遍**（`manifest.test_cmd`），记下哪些过、哪些挂、哪些两遍不一致。
   跑不起来或不稳定 → 这条线判 `UNSUITABLE`，不要硬做（`MATERIAL-NOTES.md` 有命令）。
2. **挑子集**：只留走公开面的那部分（公开 API / CLI / 服务端点 / 入口脚本）。
   **只测内部实现路径的一律剔掉**——重构正是要改那些路径，留着它们等于把「结构改对了」判成 0。
   例外：`api-redesign` 子类的行为测试**必须**包含逐字调用旧路径的用例，因为兼容层正是考点。
3. **补写到 ≥ 80 条**，补写的也只走公开面。期望值的唯一合法来源是**在原始实现上实测**
   （`meas/golden.py` 跑出来，存进 `tests/behavior/golden/`），不许从源码抄常量、不许凭直觉写。

**判据集合不能是工作区里上游测试的逐字子集**，否则求解者让工作区测试过就等于知道了判据。
硬要求：计分集合里 **≥ 一半**的用例是作者新写或改写过入口的；`frozen.json` 的 `ids` 不进任务镜像。

剔除纪律照 `docs/FORMAT.md`：被跳过的、3 次（入库 10 次）不一致的、空解也能过的用例在交付前剔掉并逐条留证据，
剔除比例超 5% 不许交付。二值判定会放大 flaky——一条不稳定用例等于这道题永久 0 分，所以这一类的
确定性筛查比连续类更要紧。

## 5. 结构约束检查脚本

### 5.1 五种谓词，各语言用什么跑（只许用 stdlib 和工具链自带的东西）

| 语言 | `forbid_edge` / `no_legacy_ref`（传递闭包） | `standalone` | `chokepoint` |
|---|---|---|---|
| Python | stdlib `ast` 遍历 `Import` / `ImportFrom` 建图，自己算闭包；再加运行期探针：`sys.modules["<高层>"] = None` 让它一被 import 就抛 `ImportError`，然后 import 声明的低层模块 | 把声明目录拷到空 dir，`PYTHONPATH=<那里> python3 -c "import <mod>"` | `unittest.mock.patch("<声明的收敛点>", side_effect=AssertionError)` 后重跑 `must_fail_ids` |
| Go | `go list -deps -json ./...` / `go list -f '{{.ImportPath}} {{join .Deps " "}}' ./...`（`Deps` 本来就是闭包） | 临时目录 `go mod init` 只放声明的包，`go build ./...` | 在副本里把收敛点文件换成同签名的 `panic("stub")`，`go test` 跑 `must_fail_ids` |
| Rust | `cargo metadata --offline` + `cargo tree -i`（crate 级）；模块级边界要求拆成 workspace 成员 | `cargo build --offline -p <crate>` | 副本里把函数体换成 `unimplemented!()`，`cargo test --offline` |
| Java / Kotlin | JDK 自带 `jdeps -verbose:class -R <classes>`，按类算，别名绕不过 | 只 `javac` 声明的包，`jdeps` 查未解析引用 | 同签名的抛异常类放在 classpath 前面 |
| C / C++ | `cpp -MM` / `gcc -H` 出 include 闭包；链接期 `nm -C` 查符号可达 | 只编译声明的目录，缺符号即边界不成立 | 链接选项 `--wrap=<symbol>` 换成失败桩 |
| JS / TS | 无 `madge` 就用 stdlib 正则 + `node --input-type=module` 的 `import()` 失败法 | 拷出声明目录后 `node -e "import('...')"` | `--experimental-loader` 钩子把收敛点换成抛错模块 |

`export_surface` 全语言同形：读声明模块的导出面（`__all__` / exported identifiers / `pub` / `module-info.java`），
断言只含 / 不含某些名字。它是最弱的一种谓词，**只能当辅助，不许当某条约束的唯一判法**。

### 5.2 两条铁律

- **按传递闭包判，不按直接边判。** 求解者加一个中转模块就能让直接边消失，`forwarding-shim` 臂会拿到满分。
- **每条 `forbid_edge` 配一条 `chokepoint` 或 `standalone` 锚住同一个模块。** 只有禁止边，把模块挖空就满足了。
  `chokepoint` 是这一类最硬的判据，因为它不看代码长相，只看「所有路径是否都流经唯一实现」——
  `must_fail_ids` 里的每一条在失败桩下都必须挂，有任何一条还过，就说明那条路径绕开了收敛点。

### 5.3 退出码语义（写错这一条，0 分会被换成无效重跑）

`graph.py` / `probes.py` 既是库也能单独跑。单独跑时：

| 退出码 | 含义 | 后果 |
|---|---|---|
| 0 | 约束成立 | 该测试函数通过 |
| 1 | 约束不成立 | 该测试函数失败 → reward 0 |
| 1 | **求解者的树构建 / 装载失败** | 同上，判否。构建不过是求解者的责任，**不是「没量到」** |
| ≥ 2 | 题包或镜像自身的前提不成立：工具缺失、隐藏材料读不到、`frozen` 对不上 | 冒泡成 `invalid.json` + 非 0，这一行记无效并重跑 |

把「构建失败」划进 ≥ 2 的那一档，求解者就能用一个编译不过的树把 0 分换成无限重跑。这条分界必须写进
`test_constraints.py` 的注释里，审计方逐条核对。

### 5.4 确定性

静态检查排序遍历（`sorted(os.walk(...))`、排序邻接表）；`PYTHONHASHSEED=0`；
构建一律 `--offline` / `-mod=mod` 且不碰网络；探针不许依赖墙钟、并发顺序、临时目录名。
`chokepoint` 会重跑行为用例 2–3 遍加上重新构建，所以 `[verifier].timeout_sec` 要按
「一次全量行为跑 × 3 + 一次全量构建 × 约束数」声明，并在 `IMAGE.json` 里写清资源。

## 6. 参考重构是什么

`solution/solve.sh`：在任务镜像的工作区里**跑得通**的脚本（打补丁、直接写文件、或一串 `git apply`），
以 `agent` 身份执行，不碰 `/tests`，跑完必须 1.0 且 3 次一致。

**这一类没有现成的上游答案**。04 的参考解是上游真源码，这里的参考重构得作者自己做出来——
这是这一类的成本大头，候选阶段就要如实估进去。如果上游后来真的做过这个拆分，那它同时是可推断性风险：
候选阶段必须查（git 历史、后续 tag、README、CHANGELOG），查到了就换考点或判 `UNSUITABLE`。

参考重构**只许满足约束，不许顺手多做**：多做了，「约束集合」和「参考重构」之间的差距就说不清，
而 `behavior-only` 与 `forwarding-shim` 两条臂正是从参考重构反向退化构造出来的（见 `../CARD.md` 臂表）。

## 7. 臂

四条必挂的臂、怎么构造、为什么必须 0，见 `../CARD.md`「必须挂的臂」。这里只补两条本类特有的提醒：

- `empty` 臂在这一类有特别的意义：它是「行为那一半满分、结构那一半判否」的唯一直接证据，
  也就是**结构检查能单独判否**这句话的实验。它得 0 之外还要留 `verifier.log`，让审计看到行为用例确实全过。
- 「每条约束能独立判否」不是形容词：`evidence/constraints/<id>/counterexample.patch` 一条一份，
  从参考重构出发只违反这一条，附 `reward=0` 记录；目录数必须等于 `frozen.json` 的 `structural_constraints`。

## 8. 红线（任何一条不满足，复核 / 审计必须打回）

**泄漏**
1. 任务镜像任何一层都不许有：`tests/` 的内容、`constraints.toml`、`frozen.json`、golden 期望值、
   反例补丁、参考重构、`.git` 完整历史。镜像要拍平（`rm` 只是在上层盖住，下层还在）。
2. 不许有写出目标结构的文字：`docs/ARCHITECTURE*` 的拆分计划、`CHANGELOG` / `ROADMAP` 的预告、
   点名「把 X 移出 Y」的注释、上游后续版本的副本。
3. 题面不许给违例清单、目标目录树、新模块名、要搬的符号清单、设计模式指定。

**可推断性**
4. 每条结构约束的**谓词语义**必须能从题面读到（不写就是猜谜）；每条行为用例的期望必须能在原始实现的
   公开面上观察到。不许测内部实现细节、时间戳、绝对路径、hash 顺序、并发顺序、机器相关输出。
5. 行为保持的计分集合不许是工作区上游测试的逐字子集（见 §4）。

**确定性**
6. 参考重构 3 次（入库 10 次）结果一致；不一致的用例在交付前剔除并留证据，剔除比例 ≤ 5%。
7. 判据不碰网络；`[verifier].network_mode = "no-network"`；探针与构建都离线。

**判分完整性**
8. 判据里某一步失败如果会让分数变高，必须是致命错误（不写 reward、写 `invalid.json`、退非 0）：
   `preflight.py` 的三项核对、隐藏材料缺失、工具缺失都属于这一档。
9. 判据镜像只许 `FROM` 任务镜像本身，不许从超集或母版派生——母版里的原实现会在求解者没写出来的地方兜底给分。
10. 判分前锁工作区（`chown root`、去写权限、`HOME` / `TMPDIR` / pytest 缓存指到一次性目录），
    固定 `--rootdir=/tests`、`-c /tests/pytest.ini`、`--confcutdir=/tests`、`PYTHONNOUSERSITE=1`，
    隔离求解者夹带的 `conftest.py` / `pytest.ini` / `sitecustomize.py`。
    **不要断言 `/logs/verifier` 的归属，不要设 umask**（`docs/FORMAT.md` 的既有事故）。
