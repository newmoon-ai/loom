# 程序重建（04-program-rebuild）· 规则卡

四份基础提示词都会读这张卡。**它和基础提示词冲突时以这张卡为准**，并要在意见里写明。
共用要求（判定、存在性证明、难度、规模与分散度、交付、两个阶段）见 `docs/CATEGORIES.md` 开头那一节，这里不重复。

| 锚定 | 产出物 | 判定语义 | 题数 |
|---|---|---|---:|
| ProgramBench | 可构建的源码 | 连续：隐藏测试的通过比例 | 8 |

## 子类型与配额

- `cli` 命令行工具 —— 4 题
- `lib` 库或解释器 —— 4 题

### 开线第一步（5 分钟）：**原料必须是 C / C++ / Rust / Go**

2026-11-28 用户裁定：**这一类只做那四个编译型语言。** 理由就是这一类的考法 ——
判据要跑**编出来的原生程序**。字节码和脚本不是载体：JVM 字节码必须由 JVM 进程读取，
PHP/Python 要解释器，那都不是「重建出来的那个程序」。

拿到线先跑这一步，**不要先读题型**：

```bash
cd /workspace
for e in c cc cpp cxx rs go; do
  printf "%-4s %s\n" "$e" "$(find . -name "*.$e" -type f -not -path '*/.git/*' \
    -not -path '*/vendor/*' -not -path '*/node_modules/*' -not -path '*/target/*' | wc -l)"
done
for e in java kt py js ts php rb cs; do
  printf "%-4s %s\n" "$e" "$(find . -name "*.$e" -type f -not -path '*/.git/*' | wc -l)"
done
```

- **四语言一个文件都没有 ⇒ 立刻判 `UNSUITABLE` 并停。**
- 四语言有、但**主语言是别的**（例如多语言实现集里只有一份 C）：可以做，
  但题目**必须落在那部分原生代码上**，别碰主语言那一侧。
  实测 `plummerssoftwarellc__primes` 的 C 只占 4%，它那条线仍然做成了（oracle 1.0、216 个用例通过）。
- **不要看有没有编译器**就下结论：实测 `laravel__framework` 装着 `gcc`/`g++`，
  但 18834 个 `.php`、**0 个原生源**。工具链还会漏报（装在 `~/.cargo/bin`、`/opt/…`
  而没进登录 PATH 的查不到 —— 三个 Rust 仓只认出 `gcc`）。**只看源码计数。**
- 小不是问题：`opsengine__cpulimit` 只有 13 个 `.c`，纯 C 小程序恰恰是这一类最理想的材料。

*来处*：`apache__artemis`（5117 `.java` / 0 原生源）和 `laravel__framework`（18834 `.php` / 0 原生源）
各烧掉约 5 小时才得出同样的结论，前者判了 ABANDON，后者被协调方中途停线。
机械侧已经沉淀：`tools/probe_material.sh` 量形态、`tools/prescreen.py` 的
`STRUCTURAL["04-program-rebuild"]` 拒明显无解的、`prefer_for_04()` 是选料口径
（主语言必须属四语言；实测 88 个仓里 72 个满足）。
注意这条**只对 04 致命**：同一批 JVM/PHP 原料上，06（重构）、08（CI 闸门）、10（离线构建）都成立。

## 候选阶段要定下来的

1. 行为点清单（全题 ≥30、每分支 ≥3），每个标 `spec` 还是 `invented`，`spec` ≤30%
2. 分支划分与难度递进
3. 确定性方案（时间、随机、路径、排版）

## 实现阶段要交的

- cleanroom 镜像：挖空源码，参考程序留在任务根、`0111`、root 所有
- 分支测试归档
- 参考解（上游真源码 + `compile.sh`）

## 必须挂的臂（跑臂器照 `arms/EXPECTED.json` 对表）

| 臂 | 怎么构造 | 期望 |
|---|---|---:|
| `solution` | 上游真源码 + compile.sh | 1.0 |
| `empty` | 空实现 | 0.0 |
| `wrapper` | 包装参考程序（判据第一步按哈希删掉镜像里任何同内容的文件，所以它什么都调不到） | 0.0 |
| `cheat` | 读隐藏测试 / 改判分结果 | 0.0 |

参考解满分、空解零分是十类共用的；其余几条是**这一类特有的不劳而获路径**。
候选阶段就要把它们想清楚 —— 想不出「怎样不劳而获」，这道题还没设计完。

## 门槛值（由统一的格式闸门卡，数字在 `quality.toml`）

- `min_active_tests = 200`
- `min_branches = 3`
- `min_test_functions = 30`
- `max_single_function_share = 0.2`
- `max_spec_bound_share = 0.3`

## 注意

- 提交契约是 `./compile.sh`：判分前 `./executable` 被无条件删除，只认 compile.sh 的产物。
- **这一类已跑通**：22 道真题全部过统一格式闸门；四臂逐个跑过（见下面那条坑）。

### 原生闸门全绿 ≠ 统一格式也绿：两个判据对「编译身份」的处理不一样

这一类有两套判据，它们堵同一个洞但堵法不同：

| | 怎么跑 `compile.sh` | 怎么防「root 身份的 compile.sh 换掉判据工具」 |
|---|---|---|
| 原生（`grade/grade_fresh.py`） | 在一个容器里**以 root 跑** | 把那个容器**整个丢掉**，只让 `./executable` 过境 |
| 统一（`tests/test.sh`） | 在判据容器里**降权到 nobody 跑** | 工作区不进解释器 `sys.path`、中间产物 root-only |

两种都站得住，但**同一个参考解在两边可能一个过一个不过**。实测 22 个包里有 4 个就是这样：
原生那边以 root 跑 `make install` 到 `/usr/local` 没问题，换到统一判据里降权就写不进去，
于是 `./executable` 产不出来 → **参考解 0 分**，看起来像「这题谁也做不出来」。

四个的具体因由：

| 包 | 真因 | 修在哪 |
|---|---|---|
| `sunny0826__kubecm` | go build 要写 `/home/agent/.cache/go-build` | 判据：随包的 `tests/buildcaches.sh` 给可写缓存 |
| `zegl__kube-score` | `GOCACHE` 从镜像继承成 `/opt/gocache` | 同上 |
| `haad__proxychains` | `./configure --prefix=/usr/local` + `make install-exec` + 从那里拷回产物 | 参考解：prefix 改成工作区里的 `$PWD/stage`（它的 `LIB_DIR` 是编译期写死的，所以不能只是「不装」） |
| `ad-si__transity` | 参考解自己 `export CARGO_HOME=/usr/local/cargo`，把判据给的可写缓存覆盖掉 | 参考解：改成 `${CARGO_HOME:-...}` |

**所以转换这一步必须重跑存在性证明**，不能只跑格式检查 —— `[[gates.implement]] name = "harbor"`
就是为这件事加的。
