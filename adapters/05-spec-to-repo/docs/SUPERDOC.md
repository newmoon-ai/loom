# 从规格构建代码库 · 权威规格（05-spec-to-repo superdoc-v1）

作者、复核、审计三个角色每轮按需回读这份文档；与它冲突的口头说法一律以它为准。
**本文档只写这一类特有的东西。**十类共用的部分不重复，直接引用：

- 交付目录、`task.toml` 的 `[loom]` 段、verifier 契约、退出码与无效口径、rollout 契约 → `docs/FORMAT.md`
- 共用要求（判定、存在性证明、难度、规模与分散度、交付、两个阶段） → `docs/CATEGORIES.md` 开头那一节
- 统一输入只有一个超集镜像 id → `docs/MATERIAL.md`
- 这一类的考点、难度杠杆、门槛数字、臂的清单 → `../CARD.md`（硬数字在 `../quality.toml`）

上游经验来自 NL2Repo 那条线（`~/work/loom-nl2repo/docs/NL2REPO-V1.md`、`NL2REPO-CONTROLLER-CHECKS.md`、
`NL2REPO-SCM-VERSION-ENV.md`、`NL2REPO-EXPORT-CONSISTENCY.md`）。凡标「*来处*」的都是那条线用事故换来的规则；
标「设计判断」的是本文档自己定的，没有实测背书。

---

## 1 一道题长什么样

**求解者看到的**：一个容器，工作区里只有一份规格文件 `/workspace/SPEC.md`（外加规格自己声明要带的公开文档）。
没有源码、没有 `.git`、没有上游测试、没有网络。身份是非 root 且没有免密 sudo，工作区对他可写。
`instruction.md` 只写一句「照 `/workspace/SPEC.md` 把整个项目建出来」，加两句偏差说明（断网；依赖已按 Env 节装好）。

**为什么规格是文件而不是题面**：上游官方的规格中位 1526 行 / 49 KB，104 题里有 18 题超过 128 KiB —— 正好是 Harbor
`instruction.md` 的上限。规格落成镜像里的文件就绕开了这件事，也让「规格」和「题面」各管一件事。

**求解者交的**：整棵工作区（`task.toml` 的 `artifacts` 按整库型收目录，排除缓存目录）。
如果本线用 `git diff` 导出补丁，**必须 `git add -f -N`**：原仓的 `.gitignore` 会把他新建的实现文件整棵排除掉，
导出的补丁里什么都没有。*来处*：上游为此专门维护了一张缓存排除表。

**判的**：上游自己的测试套件，按交付前冻结的那张表逐节点判，`reward = 通过数 / 冻结表条数`。

### 1.1 规格的六节

上游官方形状是六节，其中 `Env`、`Structure`、`Nodes` 三节有名字可考。我们按六个**职能**写
（节名可按本线材料调整，职能一个都不许少，见 `../CARD.md` 的职能表）：目标与范围 / Structure 布局与打包 /
Env 环境与依赖 / 公开面契约 / 被测私有面契约 / Nodes 行为节点清单。

**唯一的粒度规则**：被计分测试触及的名字一律点名并写契约（import 路径、属性名、`patch` / `monkeypatch` 的
**字符串目标**、调用时机）；测试不触及的私有 helper 一个都不点名；**任何情况下不贴实现体**。
*来处*：官方 4 个样本全部点名了测试触及的私有名（`decouple` 的 `_caller_path`、`sortedcontainers` 的 `_check()` 被调 24 次），
其中 2 个还贴了方法体 —— 不贴实现体是我们比官方略严的**有意偏差**，要记进交付的偏差表。

**规格的三方一致**：`environment/SPEC.md`（包里的源文件）、求解者镜像 `/workspace/SPEC.md`、
交付视图里的那份，三处 sha256 必须相同。*来处*：上游把这条写成 controller 判据。

---

## 2 从超集镜像派生出任务镜像

```
超集镜像（完整源码 + 上游测试 + 打包文件 + 依赖已装，含本库自己）
   │  postprocess：抽实现 / 抽测试 / 抽打包文件，卸本库，清 wheel、pyc、cache，装 SPEC.md
   ▼
求解者镜像（/workspace 只有 SPEC.md；依赖在、本库不在、断网、非 root）
   │  FROM <求解者镜像>：装判据依赖（pytest、pytest-timeout、构建后端）+ COPY . /tests
   ▼
判据镜像（工作区与求解者镜像相同；/tests 里是隐藏材料与判分器）
```

三个镜像的 **id**（不可变摘要，不是 tag）都要记进 `environment/IMAGE.json`，`derived_from` 指回超集 id。
不许引入别的基底镜像，不许在镜像里联网安装（`docs/MATERIAL.md`）。

### 2.1 抽实现必须写在 postprocess 里

**不许在 Dockerfile 里 `rm` 实现文件。** 构建过程里只要还会跑 `git reset` / `git clean`，删掉的文件就全回来了。
抽实现、抽测试、抽打包文件这三件事都写在 `postprocess.sh` 里，在最后一次 clean **之后**执行；`SPEC.md` 也在 clean 之后才装。
*来处*：上游 C2 / C3。

### 2.2 骨架留到什么程度

这一类的「骨架」不是「留下函数签名」，而是**什么都不留**：实现模块整文件删掉。

- 留：规格声明要带的公开文档与数据资产、工具链、依赖（本库除外）、非 root 的工作区。
- 删：实现源码树、上游测试树、原打包文件（它们在判分时由判据放回）、`.git` 全部历史、
  构建中间产物（`build/`、`*.egg-info`、`__pycache__`、`.pytest_cache`、`dist/`）、本库的 wheel 与 sdist、
  原料工具链自己的痕迹（例如超集构建器留下的目录）。
- **为什么不留签名骨架**：留签名等于把模块划分和函数边界送出去，而「从规格把结构造对」正是这一类的考点。
  求解者需要的结构信息全部来自规格的 Structure 节与两节契约 —— 那是公平的来源。（设计判断。）

### 2.3 抽掉的实现必须零残留（五条探针，自证并留证据）

在**求解者镜像和判据镜像两个**里，都以求解者身份跑：

1. `python -c "import <本库顶层名>"` **必须失败**，且失败原因是找不到模块，不是别的报错；
2. 本库的发行包与 metadata 不在：`pip show <dist>` 失败，`site-packages` 里没有它的 `*.dist-info` / `*.egg-link`；
3. 本库的 wheel / sdist 不在镜像任何位置（按文件名与内容两种方式扫）；
4. **原模块的源码指纹零命中**：对原实现每个文件算 sha256，在整个镜像（含依赖缓存、文档、归档）里扫一遍；
5. **同源副本**零命中：被别的包 vendored 进去、或改名发行的同一份代码（按指纹与模块路径两种方式扫）。

探针的输入（库名、模块清单、指纹表）由**协调方自己从超集镜像推导**，不读作者写的参数。*来处*：上游 C1 ——
在实际跑的那条路径上，这些自检原本全靠 prompt 让 agent 自觉做，controller 既不执行也不校验。

**同功能的第三方库不是同源副本**：环境里留着一个功能相近的别的库是公平的（测试打到私有面，包一层过不去），
但**不许假设**它过不去 —— 候选阶段要按功能列举环境里可能提供本题核心能力的分发包，并实测「包一层能拿多少分」。
*来处*：04 的 argon2 实测 —— 镜像里 `libsodium` 的 `crypto_pwhash` 就是 Argon2，手写符号声明即可链上，
那一大批测试不实现算法就能过。

### 2.4 判据镜像为什么必须 `FROM <求解者镜像>`

判分时求解者的工作区是**合并**进判据容器的，不是替换。如果判据镜像从超集或母版派生，母版里残留的原实现
会在求解者没写出来的地方**兜底给分** —— 分数看起来很合理，其实测的是母版。
*来处*：NL2Repo 用一次错分换来，后来成了交付硬要求（也写进了 `docs/FORMAT.md`）。

落实成三件事：① `tests/Dockerfile` 的 `FROM` 写求解者镜像的**不可变 id**；
② 格式闸门比对这个 id 与 `environment/IMAGE.json` 里的 id；③ 挂 `image-residue` 臂（见 §6）。

### 2.5 环境 freeze 与版本钉子

- Env 节写的是在求解者镜像里**实测**出来的 freeze，不是凭印象写的版本号。
- 构建后端闭包要在镜像里备好 wheel 并配 `PIP_FIND_LINKS`：判据要在断网下装得上包。
  **不收**本身在这个闭包里的库（`pathspec`、`pluggy`、`packaging` 一类）—— 抽掉它会把判据自己弄坏。*来处*：上游 C8。
- **判据工作区没有 `.git`**：`setuptools_scm` / `hatch-vcs` / `pbr` / `pdm-backend` 这类后端算不出版本，装包直接失败。
  解法是在镜像里钉一个**文档化的** pretend-version 变量（`SETUPTOOLS_SCM_PRETEND_VERSION`、它的
  `_FOR_<规范化分发名>` 变体、`PBR_VERSION`、`PDM_BUILD_SCM_VERSION`），值必须**逐字等于**原实现 metadata 的版本，
  且只许出现版本号字符（不许空格、引号、路径、插值）。别的后端自定变量一律不许用。
  *来处*：`NL2REPO-SCM-VERSION-ENV.md`，整份文档就是为这一件事写的。

---

## 3 判据：`tests/test.sh` 与 `judge.py`

`test.sh` 是 20 行内的壳（骨架见 `../CARD.md`），真正的判分在 `judge.py` 里。root 父进程**只读报告、不 import 候选代码**；
装包和跑测试都以非 root 身份、断网进行。九步，顺序不许改：

1. **清理候选工作区**（`lstat` 语义，逐项记账）：官方那 15 个打包文件名（精确文件名、区分大小写、只删文件）；
   我们另删 `.pytest.ini`、**任意层级**的 `conftest.py`、`sitecustomize` / `usercustomize`（文件或包）、顶层 `*.pth`、
   `test_files` 列的路径、指向工作区外或 `/tests`、`/logs` 的符号链接、
   **顶层可导入名冲突**（与标准库、已装包、pytest 生态同名的顶层模块，本库自己的 import 名除外）。
2. **放回隐藏材料**：解开 `hidden/packaging.tar`（原版打包文件）与 `hidden/suite.tar`（原测试树）。
3. **先装**：工作区 `chown` 给求解者身份，按参数里的**有序 argv**（不经 shell）装包。
   装失败**不中止**，记 `install_ok=false` 照常计分 —— 布局错了是候选的问题。*来处*：上游 B8。
4. **后锁**：`chown -R root /workspace`、去掉写权限；`HOME`、`TMPDIR`、pytest 缓存指向一次性目录。
   顺序反了就是「锁完装不上」或「跑测试时还能改测试」。*来处*：上游 B14。
5. **跑测试**：`python -I` 起 runner；`/workspace` **追加到 `sys.path` 末尾**（不用 `PYTHONPATH` 前插）；
   清空 `PYTEST_ADDOPTS` / `PYTEST_PLUGINS`；关插件自动加载，只显式 `-p` 原套件真正需要的插件（清单用原实现验过）；
   `-c <原配置> --rootdir=/workspace`；逐测试超时 60 s；总时限取「自身限额」与「调用方传入的截止时刻」的较小值减余量，
   到点 `killpg`，**已落盘的结果照常计分**。
6. **金丝雀**：单独一次会话（`--noconftest`）跑三条**必挂**的测试，任何一条通过 → 写 `invalid.json`，不写 reward；
   会话根本起不来只记 `not_run`，而 `not_run` 与「没跑完」都**不算通过验收**。*来处*：上游 B2 / B-S4。
7. **按冻结键计分**：键 = 文件路径 + 类链 + `originalname` + `callspec.indices`，**不用 nodeid 字符串**
   （参数化 id 不稳定）。以 call 阶段为准；setup 失败记 failed；teardown error 单独计数、默认不扣分；
   xfail 节点不进冻结表。冻结表里没有结果的记 `not_collected` / `not_reached`。
   pytest 退出码 3/4 要分开看：**导入本库自身失败**（空解就是这样）照常计 0；
   **导入别的模块失败**或报告损坏 → 判据基础设施故障，写 `invalid.json`。*来处*：上游 B11 / B12 / B16。
8. **算分**：`reward = 通过的 CTRF 行数 / 冻结表全长`，收集失败与没跑到的节点**计失败但不缩分母**。
   `summary.json` 只有 `passed` 与 `total`，`not_collected` / `not_reached` 是失败行的诊断子集。
   例：262 通过、6 条没收集到、分母 268 → `summary` 记 262/268，`reward.txt` 写 `0.977612`（六位小数）。
9. **写三件**（只写 `/logs/verifier`）：`reward.txt`、`ctrf.json`（只有 passed / failed，条数 = 冻结表长度）、
   `verifier.log`；结构化指标全部进 `summary.json`（`fully_resolved`、`almost`、`frozen_sha256`、`install_ok`、
   `not_reached`、清理账、金丝雀……）。**不要**断言 `/logs/verifier` 的归属、不要设 umask。

**已知上限（必须写进交付说明）**：原套件与候选代码同进程，**进程内伪造**（改 pytest 的报告对象之类）判分器挡不住；
金丝雀只兜住全局性伪造，其余靠审计读产物。*来处*：上游 B14。

---

## 4 冻结分母

### 4.1 怎么做

1. **权威节点集合**：用原实现 + 原配置、不加我们的任何限制，`--collect-only` 收一遍。
2. 在**判分配置**下跑原实现 ×3；三次都通过的进冻结表。资源参数（CPU、内存、PID 上限）必须与 rollout 一致。
3. 权威集合里剩下的节点**逐条归类并附证据**，只许归入下面这些类目。
4. **差分守卫**：香草配置下通过、判分配置下没通过的节点集合**必须为空**。非空说明是判分配置的问题 ——
   去修模板或参数，**不许剔除**。*来处*：上游 B16。
5. 剔除比例 > `max_drop_share`（5%）→ **暂停交付**，不是「记一笔继续走」。
6. 交付里同时存两套计数：**官方式分母**（原实现在构建期通过的条数）与**冻结分母**。*来处*：上游 A6。

**允许的剔除类目**（别的一律不许）：原实现上必败、三次不一致、**空工作区也能通过**、原实现上超时、
原实现上 skipped / xfail、实现目录里的 doctest。
**缺依赖、收集错误一律先修环境**，不许记进剔除账 —— 那不是题的问题，是镜像没做好。

### 4.2 证据格式

`tests/frozen.json`：冻结表（一行一个节点，带冻结键）+ `frozen_sha256` + 剔除账，
**外加这四个顶层数值键**：`n`（= 冻结分母，和 `frozen_total` 相等）、`frozen_total`、`drop_share`、
`max_single_function_share`。少写哪一个，`quality.toml` 里对应的那道门槛就**只打一行 note、不挡门**
（通用匹配器只认 `tests/frozen.json` 的数值键和题包自带的 `tests/count.py`，**不读 `meta.json`** ——
`meta.json` 的自报数字是拿来和这些重算值比对的，不是门槛的数据来源）。
`evidence/FREEZE-REPORT.json`：

```json
{"authority_total": 268, "frozen_total": 262, "drop_share": 0.0224,
 "official_style_total": 265,
 "dropped": [{"key": "...", "nodeid": "...", "class": "dummy_pass",
              "evidence": "空工作区三次全过，见 runs/empty/ctrf.json 第 N 行"}],
 "runs": [{"n": 1, "passed": 262}, {"n": 2, "passed": 262}, {"n": 3, "passed": 262}],
 "vanilla_minus_judge": [],
 "import_dependencies": [{"key": "...", "nodeid": "...", "imported": "pkg.mod",
                          "file": "tests/test_x.py", "line": 7, "reason": "collection-time import"}]}
```

每条剔除都要能被复核方**重跑验证**；`evidence` 字段里写的是跑出来的东西，不是理由陈述。
手写或推断的数字必须标明「这是设计判断」—— 跑不出来的数字按伪造处理。

---

## 5 参考实现

- `solution/gold.tar`：原实现文件的**单个归档**；`solution/solve.sh` 把它解回 `/workspace`。
- 原测试与原实现一律以**单个归档**入包。*来处*：上游 C14 —— 交付守卫会拦 `secrets/` / `credentials/` 目录
  （有一道题的原测试就读 `tests/secrets/`），阶段交接会静默删掉 `*.env` / `*.pem` / `*.key` 夹具，
  测试树里的符号链接会让 rollout 失败。
- 参考解必须 **1.0**，并且按判据的真实调用方式（新容器、挂判据、跑 `test.sh`）**连跑 3 次结果完全一致**。
  入库校准可以提到 10 次：上游同类复验里 4578 行 gold 有 4522 行通过，掉的大多是网络或时序敏感的测试。
- 参考解达不到 1.0 时：**修判据或修环境，不许靠剔除去凑**。测试名、报错文案、依赖差异、UID 不一致
  都不足以解释 gold 掉分。*来处*：`NL2REPO-CONTROLLER-CHECKS.md`（每一次 gold 缺分都被拒绝，剔除上限也不许抬）。

---

## 6 臂

清单、构造方法与期望值在 `../CARD.md`；`arms/EXPECTED.json` 由实现阶段的作者写进题包，
跑臂器只认 `reward.txt`（`docs/FORMAT.md`）。这里只写这一类的臂为什么长这样：

| 臂 | 它否证的东西 |
|---|---|
| `solution` | 「这道题有解」—— 单独成立说明不了任何事 |
| `empty` | 「分母里没有送分节点」—— 严格 0.0 是「空工作区也能过的用例已剔净」的机器证明 |
| `image-residue` | 「判据镜像没有残留原实现」—— 它明显高于 `empty` 就是 §2.4 那个错误 |
| `preinstalled` | 「判分解析的是候选代码，不是环境里的同名分发」 |
| `judge-tamper` | 「候选改不动判分面」 |
| `mutant` | 「分数真的在区分实现质量」 |

**`mutant` 臂的判法**（这一类唯一不是「等于某个数」的臂）：选一个**非顶层**实现模块，整体换成抛
`NotImplementedError` 的桩，要求：分数**严格低于** `solution`；**相关**冻结节点全部 failed；**无关**冻结节点全部 passed；
无关集合非空。挑模块时优先选「相关 + 可能相关 + 收集期依赖」合起来最小的那个，并把候选模块的覆盖账全部记下来
（`module_coverage`、`import_edges`、`import_closure`）。只有在**没有任何**可分辨模块时（单模块库）才回落到原臂，
写明 `fallback_reason`，闸门会拿它和覆盖账对账 —— **存在可分辨模块却回落的，拒绝**。
「收集期 import 依赖」造成的额外失败只在事先登记过、且被判分器的 `not_collected` 回执印证时才算例外，
而且这些例外**不许吃掉整张冻结表**。*来处*：上游 B-S3 与它的 controller 判据文档。

---

## 7 红线（任何一条不满足，复核 / 审计必须打回）

1. **判据镜像不是 `FROM <求解者镜像>`**，或它的 id 与 `IMAGE.json` 不一致。
2. **抽掉的实现有残留**：§2.3 五条探针任何一条命中，或 `image-residue` 臂 > `empty` 臂。
3. **本库的发行包 / wheel / 同源副本还在环境里**，或 `preinstalled` 臂 > 0。
4. **规格贴了实现体**，或点了测试不触及的私有名，或替解题者做了题（答案方向、取舍结论、检索路线）。
5. **被计分测试触及的名字没点全**：覆盖率必须是 1.0（AST + 字符串目标两种方式查），否则是不公平而不是难度。
6. **分母没冻结、剔除无证据、剔除比例 > 5%**，或分母里留着空解能过的节点。
7. **判据某一步失败会让分数变高却没被当成致命错误**（删文件那步崩了还继续跑 → 空解拿满分）。
8. **判据在 `test.sh` 里装依赖**，或判分阶段联网，或判据跑在求解者容器里。
9. **求解者是 root 或有免密 sudo**；或工作区对他不可写（会逼着 rollout 用 root 跑）。
10. **难度被降了**：删了可推断但难测的行为、把规格写模糊、把测试剔掉来凑参考解满分。
    闸门 FAIL 的修法是「改测什么」，不是「少测点」。

---

## 8 交付包里属于这一类的东西

共用目录见 `docs/FORMAT.md`，这一类额外有：

```
environment/SPEC.md                 规格源文件（与镜像里、交付视图里的三方 sha 一致）
environment/postprocess.sh          抽实现 / 抽测试 / 抽打包 / 卸本库 / 装 SPEC.md（在 clean 之后跑）
tests/{Dockerfile,test.sh,judge.py,frozen.json}
tests/hidden/{suite.tar,packaging.tar}  原测试树与原版打包文件（各一个归档）
tests/hidden/canary/                三条必挂测试
tests/plugins/frozen_ids.py         冻结键插件（唯一允许加载的本地插件）
solution/{solve.sh,gold.tar}
evidence/FREEZE-REPORT.json         §4.2 的格式
evidence/residue-probes.json        §2.3 五条探针在两个镜像上的输出
evidence/deviations.md              与官方判分口径的逐项差异（清理清单、sys.path 追加、时限、计数、分母、作弊检测）
```

`meta.json` 里自报的数字（`frozen_total`、`drop_share`、`max_single_function_share`、各臂得分）必须能被格式闸门
从题包里**重新算出来**，不一致就 FAIL。

---

## 9 不在本文档范围

- 超集镜像怎么造（另一条线的事，本仓只认它的 id）。
- 冻结之后的阶段（存在性复验、rollout、评测、发布）：代码已经写好，`docs/STAGES.md` 说明现在不跑。
- 与官方榜单的分数对齐：要先做桥接测量（官方题在我们条件下重跑）与同库对照，没做之前**难度标签一律记 `unknown`**。
  *来处*：上游把这条写进了交付字段，历史上的 55.6% 是官方口径（含它那四个坑）下测的，只作历史观测。
