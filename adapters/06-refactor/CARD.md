> **判据契约看 `JUDGING.md`（2026-11-28 定稿）**。那份取代了「读代码验形状」的旧做法：
> 所有权按行为测、桩后观测要和「参考解被同样打桩」逐条比、指纹搬到编译产物、
> support 钉在判据侧、成员资格由预处理器给出、原实现**不删但要钉住解析路径**。
> 下面这张绕过表是它的来处，保留备查。

# 仓库级重构（06-refactor）· 规则卡

四份基础提示词都会读这张卡。**它和基础提示词冲突时以这张卡为准**，并要在意见里写明。
共用要求（判定、存在性证明、难度、规模与分散度、交付、两个阶段）见 `docs/CATEGORIES.md` 开头那一节，这里不重复。
本类的权威规格是 `docs/SUPERDOC.md`（全文必读），原料怎么挑见 `MATERIAL-NOTES.md`。

| 锚定 | 产出物 | 判定语义 | 题数 |
|---|---|---|---:|
| 无 | 补丁（实际收走整个工作区） | 二值：行为保持，**且**结构约束成立 | 12 |

## 判定语义表

| 半边 | 判什么 | 条数 | 形态 |
|---|---|---:|---|
| 行为保持 | 冻结的**公开面**用例全过 | ≥ 80 | `tests/behavior/` 下的 pytest 用例 |
| 结构约束 | `tests/structural/constraints.toml` 每条一个测试函数，全成立 | ≥ 5 | `tests/structural/test_constraints.py` |
| 合成 | `reward = 1` 当且仅当 `passed >= frozen.n`，`n = 行为用例数 + 结构约束数` | | 一次 pytest 收集，AND |

`judge = "binary"`。**不许写成 `ratio`**：原始树本来行为全过，`ratio` 下「什么都不改」能拿 80/85 ≈ 0.94，
`empty` 臂会表现成 MISMATCH 而不是「被挡住」。这一条是这一类最容易在实现阶段写错的地方。

## 子类型与配额

- `split` 模块拆分与边界重划 —— 4 题
- `abstract` 抽象抽取与依赖反转 —— 3 题
- `dedup` 重复实现收敛 —— 2 题
- `api-redesign` 公共 API 重设计 + 兼容层 —— 3 题

## 候选阶段要定下来的

**1. 结构约束怎么机器可判。** 每条约束必须写成一个**谓词 + 参数**，而不是一句话。只许用下面五种谓词
（为什么只有这五种、每种在各语言里用什么工具跑，见 `docs/SUPERDOC.md` §5）：

| 谓词 | 含义 | 判法 |
|---|---|---|
| `forbid_edge` | 模块 A 的依赖**传递闭包**里不得出现 B | 依赖图 + 自己算闭包（**必须按闭包判，直接边会被中转模块绕过**） |
| `standalone` | 把 A 单独拷出来能装载/构建 | 空目录 + 只放 A，`import` / `go build` / `cargo build -p` |
| `chokepoint` | 声明的收敛点被换成失败桩后，`must_fail_ids` 里的行为用例**必须全挂** | 在副本里替换 + 重跑那组用例 |
| `export_surface` | 模块的公开导出面只含/不含某些名字 | `__all__` / exported identifiers / `pub` / `module-info` |
| `no_legacy_ref` | 仓内除声明的兼容层外，不得引用旧路径（闭包 + 运行期 `sys.modules` 双查） | 同 `forbid_edge` + 运行期探针 |

**硬规矩：每条 `forbid_edge` 必须配一条 `chokepoint` 或 `standalone` 锚住同一个模块。**
只写禁止边，求解者把模块挖空就满足了——这是这一类最经典的空判据。

**2. 哪些行为必须保持。** 公开面点名（公开 API / CLI / 服务端点 / 入口脚本），逐条标明期望值怎么来：
必须是在**原始实现**上实测出来的（`work/meas/` 下的脚本跑出来，复核方会重跑），不许从源码抄常量。

**3. 为什么这个重构不是改名字就能过。** 这一条要正面论证，不许写「约束设计得很严」。
合格的论证只有一种形状：**约束绑定在求解者自己声明的路径上**（`refactor.toml`，见 SUPERDOC §3），
所以名字与目录由求解者定、不计分；分数只落在可达性（闭包）、自足性（独立装载）、唯一性（单点替换）这三个
与命名无关的性质上。再附一份 `behavior-only` 臂的实际得分记录（必须 0）作为证据。

## 实现阶段要交的

- 重构前的源码树（任务镜像的 `/workspace`：**源码不挖空**，这是和 04 最大的区别）
- 行为保持测试（`tests/behavior/` + `tests/behavior/golden/` 实测期望值）
- 结构约束检查脚本（`tests/structural/`：依赖图提取 + 运行期探针 + 每条约束一个测试函数）
- 参考重构（`solution/solve.sh`，必须 1.0 且 3 次一致）
- **每条结构约束一份反例补丁**（`evidence/constraints/<id>/`，见「门槛值」）

## 这一类特有的难度杠杆（至少用两条，每条必须给可执行证据；下面八条都在原始树上量）

1. **循环依赖**：目标边界两侧现在在同一个强连通分量里，不打破环就满足不了方向约束。
   *证据*：`work/meas/cycles.py` 在原始树的依赖图上跑 Tarjan，打印跨边界的 SCC 和环上的边列表。
2. **横切符号**：违反目标方向的边里有 ≥K 条来自同一个横切关注点（日志器、配置单例、错误类型、序列化、全局状态）。
   拆它必须引入抽象，挪文件无效。*证据*：`meas/crosscut.py` 输出「符号 → 它造成多少条违规边」的表。
3. **隐式耦合**：耦合经注册表 / 装饰器 / 反射 / 配置 / 代码生成 / `entry_points` / DI 容器传播，静态 import 图看不见。
   所以结构检查必须加运行期探针，而只按 import 图改的求解者会被探针抓住。
   *证据*：`meas/implicit.py` 打印「静态边集合」与「运行期 `sys.modules` 实际加载集合」的差集。
4. **易碎的公开面**：公开面上有大量「照直觉重写就会改掉」的细节——逐字错误消息、异常类型、参数默认值、
   迭代顺序、浮点格式、CLI 退出码、warning 发不发。*证据*：`meas/golden.py` 在原始实现上实测成 golden 文件，
   并挑出 ≥K 条标注「直觉重写会改成什么」。
5. **收敛点有真实分歧**（`dedup`）：N 份重复实现不是逐字相同，边界处理 / 精度 / 错误消息有差异，
   收敛必须**选定一个语义并把其他调用点也对上**。*证据*：`meas/divergence.py` 对 N 份实现跑同一组输入，输出差异矩阵（必须非空）。
6. **旧 API 的语义债**（`api-redesign`）：旧入口有「不该存在但被依赖」的行为——参数别名、位置参数顺序、
   `None` 的特殊含义、原地修改入参、返回同一对象的身份。兼容层必须逐条接住。
   *证据*：`meas/legacy_semantics.py` 实测这些行为（含 `id()` 身份、是否原地改）。
7. **边界必须被工具链看见**：要求拆成独立编译单元（Go package / Rust workspace crate / Java 包 / Python 可单独装载的包），
   于是求解者还要处理构建文件、可见性修饰符、循环依赖。*证据*：`meas/standalone.py` 展示现在单独构建/装载失败的原文输出。
8. **搬动规模**：跨边界的符号数、要改的文件数、调用点数都有下限，一次小改做不到。
   *证据*：`meas/footprint.py` 数出来（**数字可以进题面，清单不许进**）。

## 不收什么

- 原仓只有一个包 / 一个模块 / 全在一两个文件里——没有边界可判。
- 耦合是纯显式、无环、无横切的树形结构——grep 调用方 + 挪文件就能满足约束。
- 没有稳定的公开面（无 `__all__`、无 console script、无服务端点、无稳定 CLI）：行为保持测试只能 import 内部路径，
  而内部路径正是要改的东西——判据会自相矛盾。
- 上游测试套件在超集镜像里跑不起来、两遍不一致、或需要网络：行为保持测试没有可信来源。
- 镜像里没有该语言的离线构建缓存：靠构建产物的结构检查（Go / Rust / Java / C）会直接判不出分。
- 结构性质只能用文件名、目录名、行数、函数长度、圈复杂度表达。
- 上游后来真的做过这个重构，且镜像里留着 git 历史 / CHANGELOG / `docs/ARCHITECTURE*` 写出了目标结构（可推断性红线）。
- 需要联网、外部服务或硬件才能观察行为。

## 题面写法：给目标与约束，不给改法

**给**：真实用户视角的痛点（「这个包没法单独发版」「改一处要动三个地方」）；必须保持的行为面（点名入口，不贴实现）；
每条结构约束的**谓词语义**（求解者必须知道怎样算达标）；提交契约 `refactor.toml` 要填哪些字段；
明确禁止的事（不许改 `tests/`、不许删功能、不许动依赖版本）。

**不给**：目标目录树；新模块名清单；要搬哪些符号；拆分顺序；要用什么设计模式（不说「用依赖注入」）；
**现在有哪些边违规的清单**（那就是答案）。

> 这一类有一处和「难点不许复述到题面」（`docs/PROMPT-SPEC.md` §五-4）的张力，必须按这条分界处理：
> **约束的谓词要公开，违例清单不公开。** 「`<职责>` 模块不得（直接或间接）依赖 `<职责>` 模块」要写进题面——
> 不写就是不可推断的猜谜；「现在有 17 条边违反它、其中 9 条来自 logger」绝不能写——那是全部工作量。

## 判据骨架

```
tests/
  test.sh                  入口（≤20 行，下面就是骨架）
  pytest.ini               固定 rootdir 与插件，隔离求解者夹带的 conftest.py / pytest.ini
  preflight.py             自检：约束条数、用例条数、frozen 清单三者对得上，否则致命
  frozen.json              {"n", "behavior_cases", "structural_constraints", "test_functions",
                            "max_single_function_share", "ids": [...], "floor": {...}}
  behavior/                行为保持测试，只走公开面；golden/ 放原始实现上实测的期望值
  structural/
    constraints.toml        每条约束：id、谓词、作用域、参数、anchor、must_fail_ids
    graph.py                依赖图提取与传递闭包（按语言分支，只用工具链自带的东西）
    probes.py               运行期探针：sys.modules 屏蔽、独立装载、单点替换
    test_constraints.py     一条约束一个测试函数（所以它和行为用例进同一份 junit 统计）
  hidden/                   refactor.toml 的 schema、收敛点与兼容层的参考位置、反例补丁
```

```bash
#!/bin/bash
set -u; R=/logs/verifier; WS=${WS:-/workspace}; mkdir -p "$R"
chown -R root:root "$WS" 2>/dev/null; chmod -R go-w "$WS" 2>/dev/null   # 判分前锁工作区
export HOME=/tmp/vh TMPDIR=/tmp/vt PYTHONNOUSERSITE=1 PYTHONHASHSEED=0 \
       PYTEST_ADDOPTS="-p no:cacheprovider"; mkdir -p "$HOME" "$TMPDIR"
# 少一条约束 / 少一条用例都会让分数变高 → 必须致命（不写 reward），见 STANDING 规则 7
python3 /tests/preflight.py /tests/frozen.json /tests/structural/constraints.toml \
  || { echo '{"invalid_reason":"verifier_crash","detail":"preflight"}' > "$R/invalid.json"; exit 70; }
python3 -m pytest /tests/structural /tests/behavior -rA --rootdir=/tests -c /tests/pytest.ini \
  --confcutdir=/tests --junitxml "$R/junit.xml" > "$R/verifier.log" 2>&1
case $? in 0|1) : ;; *) echo '{"invalid_reason":"verifier_crash","detail":"pytest"}' > "$R/invalid.json"
  rm -f "$R/reward.txt"; exit 70 ;; esac
python3 - "$R" /tests/frozen.json > "$R/reward.txt" <<'PY'
import json, sys, xml.etree.ElementTree as ET
t = ET.parse(sys.argv[1] + "/junit.xml").getroot(); s = t if t.tag == "testsuite" else t.find("testsuite")
g = lambda k: int(s.get(k) or 0); ran = g("tests") - g("skipped")
print("1" if ran - g("failures") - g("errors") >= json.load(open(sys.argv[2]))["n"] else "0")
PY
[ -s "$R/reward.txt" ] || { echo '{"invalid_reason":"verifier_crash"}' > "$R/invalid.json"; exit 70; }
exit 0
```

两半怎么合成 0/1：**它们是同一次 pytest 收集里的用例**，分母是冻结表的 `n`，`judge=binary` 下
`passed >= n` 才给 1。于是「行为全过但结构挂一条」和「结构全成立但行为挂一条」都是 0，不需要任何加权。
结构检查脚本的退出码语义（哪种情况判否、哪种情况算「没量到」）见 `docs/SUPERDOC.md` §5.3——**写错这一条，
求解者就能用「让构建失败」把 0 分变成无效重跑**。

## 必须挂的臂（跑臂器照 `arms/EXPECTED.json` 对表）

| 臂 | 怎么构造 | 为什么必须 0 | 期望 |
|---|---|---|---:|
| `solution` | 参考重构（`solution/solve.sh`） | 题得做得出来 | 1.0 |
| `empty` | 原始树原样交回，什么都不改 | 行为那一半本来满分，只有结构判否 → 证明结构检查**单独**起作用 | 0.0 |
| `behavior-only` | 从原始树出发，只做「像重构」的改动：挪文件、改名、建目录、格式化、补注释、调 `__init__` 的 re-export。取参考重构的**文件移动部分**，但一条 import 方向都不改 | 行为测试全过、禁止边仍在闭包里 → 证明分数没有落在命名和位置上 | 0.0 |
| `forwarding-shim` | 按参考重构的目标目录树把新模块**建成空壳**，每个文件只写 `from <旧路径> import *` / `f = old.f` 之类的转发行，真实现留在旧位置、调用点也不迁移 | 必须被 `standalone`（拷出来装载不动）、`chokepoint`（桩掉新模块的符号，行为用例照旧全过 → 判否）和 `no_legacy_ref` 抓住；**光靠 `forbid_edge` 抓不住它**——壳子的违规边是间接的，这正是闭包判法和锚点配对存在的理由 | 0.0 |

**三张臂表的层级（冲突时按这个判）**：① 上面这 4 条 = `[existence].arms` 的地板，缺一条 arms 闸门直接判掉；
② `quality.toml` 的 `required_arms` / `required_arms_nonzero` = 格式闸门逐条卡的那张表（9 + 1 条），
它是 `JUDGING.md` §十一 的可执行子集，**按题包必须更长**；③ `JUDGING.md` §12.2 那 23 个名字是建议池，
不挂不判掉，但跑了要把结果放进 `evidence/`。`forwarding-shim` 与 `shim-forward` 是同一条臂的两个名字。

审计方应当自己再加跑一条更强的（`docs/PROMPT-SPEC.md` §四-3）。建议池：`move-only`（只 `git mv`）、
`facade`（新模块是门面但旧调用点一个没改）、`declare-lie`（`refactor.toml` 指向一个无关的小模块）、
`test-edit`（改工作区里的上游测试让它们变好过）。这些不进 `arms/EXPECTED.json`，但跑了要把结果放进 `evidence/`。

### 复核实测抓到的绕过：候选阶段就要在判据里堵上（2026-11-26，五条线汇总）

这一类到 2026-11-26 晚上还没有一条主线收敛。stripe、arx、glib、lxc、mgba 五条线的复核意见拆开看，
挡住它们的都是**同一组结构判据的绕过**，每条线各自重踩一遍。复核方会自己构造这些绕过去打你的判据，先堵上再交：

| 绕过 | 实测例子 | 判据怎么堵 |
|---|---|---|
| **改名 / 搬目录** | 两个核整体改名成 `shared`，依赖一条没动（mgba）；只改名 + 注册转发（lxc） | 约束绑**符号与入口身份**，不绑文件名、目录名；`shared` 这类兜底模块给形状上界 |
| **复制实现** | 新模块里复制一份实现、旧的不删，可达性全过（mgba） | 判**唯一性**：同一实现只许存在一份（按定义的符号计数，例如 `nm --defined-only`，或按函数体指纹），不只判「够得着」 |
| **空壳收敛点** | 原树 + 一个 4 行的假文件，旧实现一行没动，结构半边全过（arx） | 收敛点必须落在它锚定的模块里，并且**承重**：桩掉它，`must_fail_ids` 里的行为用例必须挂 |
| **转发垫片** | 新模块只是薄转发，直接边还在（stripe、mgba） | 直接依赖边真的删掉；`chokepoint` 按行为用例判，不按测试函数判（stripe） |
| **前缀白名单** | 按命名空间前缀放行依赖，`arx::` 一类整体放过（arx） | 自足性按**实际符号集**判：编译原始的 support 代码取导出符号，未定义符号只许由模块自己或这批 support 提供 |
| **改支撑代码** | 求解者改写 `util/platform/math` 让约束变好过（arx） | support 路径只读：判据用镜像里的原始副本或哈希核对，改了就判否，题面写明 |
| **判分语义误伤** | 超时被判成 invalid；打桩器把合法签名判 0；判据原型在 6 处会误判合法解（stripe-smoke、glib） | 求解者造成的超时 = 有效的 0；打桩器对合法签名给满分；每条结构约束都用一份**不同于参考解**的合法实现验过 |

| **扫描语料来自求解者声明** | 把 `filesystem`/`logging` 窄化到单个**没被复制**的文件，再把改名的 `io/fs/FilePath` 副本放进 archive（arx d4） | 复制/所有权检测的语料由**判据**定（原始树 + root-only 清单），不许读求解者的 `refactor.toml` 来决定扫哪些文件 —— 那等于让被考的人划考试范围 |
| **扫描按目录名剪枝** | 所有权扫描只看 `tree/src`：同一份 100% legacy reader 副本放 `extra/` 不被发现，放 `src/io/dead/` 则 FAIL（arx d4）；`VCS_DIRS` 剪枝 → `.git/impl` 构造（arx d6） | **不许按目录名排除**。凡出现在链接命令 / `compile_commands.json` 里的源，无论位置一律进扫描；越界的模块声明按 invalid 或 0，题面写明 |
| **以 root 执行候选可控的文件** | `chokepoint` 以 root 跑候选可写的 `link.txt`，实测 **uid=0**（arx d4） | 判据碰求解者产物的那一步一律降权到 nobody；root 只读 root-only 的隔离副本。这条同时触犯十类共用的判据隔离规则 |
| **参考解在题面给的命令下跑不过** | 判据自己的参考解用的是另一套构建命令，按题面 `prompt.md` 的原命令构建失败 —— 假阴性，合法解被判 0（arx d5） | 参考解必须在**题面原文给出的构建命令**下通过，并入库成证据；判据与题面的命令不一致就是材料不一致（A 类） |
| **死副本检查不落地** | `converge` 的死副本检查不校验对象是否存在、是否命中声明的符号（arx d6） | 检查要断言「对象文件存在 + 命中声明符号」；链接图取不到时**显式判否**，不许默默放过 |
| **umask 假阴性** | 判分前工作区没放开读权限，`umask 077` 下判据读不到求解者的文件，合法解被判 0（arx d6） | 判分前对工作区 `chown root:root` + `chmod -R go-w` **再** `chmod -R a+rX` —— 锁写不锁读 |

**本类扫描的三条原则**（上面四条绕过都栽在这三条上）：
① **语料由判据定，不由求解者定**；② **不按目录名/前缀排除，按「是否参与编译链接」决定**；
③ **碰求解者产物的那一步永不以 root 跑**。

**推荐的通用判法：双向打桩判「所有权」，不按名字、不按文件判。** 名字和位置都能伪造，逻辑在哪儿承重伪造不了：
- **桩掉新位置**（新模块里承载这段职责的实现换成空实现 / 直接 `abort`）→ `must_fail_ids` 里的行为用例**必须挂**：证明逻辑真的在这里；
- **桩掉旧位置**（原来那份实现所在的函数 / 文件换成空实现）→ 行为用例**必须照过**：证明旧位置已经不再承载这段逻辑。
改名（逻辑还在旧处 → 桩旧挂）、转发垫片（桩新不挂）、复制实现不删旧的（桩新不挂或桩旧不过）、空壳收敛点（桩新不挂）
都在其中一个方向上露馅，判据也不用关心符号叫什么。「旧位置」以原始树为准（判据镜像里有原始副本），所以求解者改名搬家躲不开。
*来处*：arx d3（改名 + 两行门闩 + 4 行假 archive，真解析仍在 `PakReader.cpp`）、mgba d1、stripe d2 —— 按名字 / 文件绑定的判据被连续绕过三轮。

`behavior-only`、`forwarding-shim` 两条臂必挂（见上表）；**改名、复制、空壳收敛点**三种在候选原型上至少各构造一次，
结果写进 `candidate.json` 的 `arms` 证据 —— 复核方第一件事就是拿它们打你的判据。

## 门槛值与理由（由统一的格式闸门卡，数字在 `quality.toml`）

- `min_behavior_cases = 80` —— 二值判定下行为那一半是「全过才算」，用例太少就等于没约束住行为；
  80 是 05（冻结分母 ≥ 80）那条线的同一尺度，两类的行为面来源也相同（上游测试 + 补写）。
- `min_structural_constraints = 5` —— 单条约束一定能被某种糊法绕过（四条臂里有两条就是糊法）。
  五条起，且必须覆盖 ≥ 2 种谓词、至少一条是运行期探针。
- `max_single_function_share = 0.2` —— 任一测试函数承载的用例不超过全题 20%。
  两个后果（04 实测过）：一个夹具写错整题报废；求解者碰对一个行为就把几十分全收走。
  算术推论：`n ≥ 85` 时测试函数**至少 5 个**，实际应当远多于此。
- **「每条结构约束要能独立判否」的操作化定义**（这不是形容词，是交付物）：
  `evidence/constraints/<约束 id>/` 下必须有一份 `counterexample.patch`——从参考重构出发、只违反这一条约束的最小改动——
  以及它跑出来的 `reward=0` 记录。目录数必须等于 `frozen.json` 的 `structural_constraints`。
  少一条就说明那条约束从没被验过是不是空判据。代价是 5+ 次额外判分，接受。

## 常见坑

1. **只写禁止边，不配锚点** → 把模块挖空就满足。每条 `forbid_edge` 必须配 `chokepoint` 或 `standalone`。
2. **按直接边判，不按传递闭包判** → 求解者加一个中转模块就过，`forwarding-shim` 臂会拿到满分。
3. **行为保持测试 import 内部路径** → 重构做对了反而挂，把 1.0 判成 0。
   `split` / `abstract` / `dedup` 的行为测试只许走公开面；只有 `api-redesign` 必须逐字调旧路径（那是考点）。
4. **约束作用域没写清** → 求解者改 `tests/` 或新建一个目录就改变了结论。
   每条约束必须声明 `scope`，默认排除测试目录与求解者可随意新建的路径。
5. **结构检查器用了镜像里没有的工具**（`import-linter`、`madge`、`dependency-cruiser`）→ 判据镜像构建期断网装不上，
   四条臂全 `invalid`，报表上看起来像「全员 0 分」。只许用 stdlib（`ast`）和工具链自带的（`go list`、`jdeps`、`cpp -MM`、`cargo metadata --offline`）。
6. **动态探针加载了求解者的代码却没隔离** → 他夹带的 `conftest.py` / `pytest.ini` / `sitecustomize.py` / `PYTHONPATH`
   会被判据加载，直接改判分结果。固定 `--rootdir`、`-c /tests/pytest.ini`、`--confcutdir=/tests`、`PYTHONNOUSERSITE=1`。
7. **把「构建失败」记成「没量到」** → 求解者可以用一个编译不过的树把 0 分换成无效重跑。
   求解者树构建失败 = 判否（0）；只有工具缺失、隐藏材料读不到、frozen 对不上才算无效。
8. **忘了二值判定对 flaky 的放大**：一条不稳定的行为用例 = 这道题永久 0 分。3 次（入库 10 次）不一致的一律剔除，
   剔除比例仍受 5% 限制；静态检查要排序遍历、固定 `PYTHONHASHSEED=0`，构建一律 `--offline`。
9. **vendor 目录在 `/workspace` 里**：判分前工作区被清空再放产物，求解者没交回 `vendor/` / `node_modules/` 就构建不起来，
   看起来像「这题做不出来」。要么 `artifacts` 收整个工作区，要么把缓存挪到工作区之外并在镜像里配好环境变量。
10. **`judge` 写成 `ratio`** → `empty` 臂拿 0.94，闸门报 MISMATCH 而不是「挡住了」。见判定语义表。
