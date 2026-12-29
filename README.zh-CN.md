<p align="center">
  <a href="#试跑一道题">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/media/hero-zh-dark.svg">
      <img alt="LOOM · 编程任务合成与评估" src="docs/media/hero-zh.svg" width="520">
    </picture>
  </a>
</p>

<p align="center">
  <a href="README.md" lang="en">English</a> · <strong>中文</strong> &nbsp;|&nbsp; <a href="#从仓库到题目">工作流</a> · <a href="#十类任务">十类任务</a> · <a href="#一道题里有什么">交付结构</a>
</p>

**LOOM 让十类编程任务共用一套出题、验证与评估流程。** 给定可运行的仓库和任务类型，作者 Agent 设计题目，评审 Agent 用反例检验方案和测试。求解器在隔离环境中交卷，评测方可以在新环境中复判同一份答卷。

[代码 v0.1.0](CHANGELOG.md) · [542 个仓库](docs/STATUS.md) · [1,620 道题](#十类任务) · [7,001 次作答](#作答与训练数据)

- **[试跑示例](#试跑一道题)**　在 Linux 或 macOS 上用 Python 3.11+ 离线打包一道题，给三份现成答卷判分。无需 Docker、网络或密钥。
- **[用自己的仓库](#接入自己的环境)**　用 Linux、Git、Python 3.11+ 和 PyYAML [准备引擎](#准备引擎)。[生成新题](#生成新题)还需已验证的仓库环境、Docker、Harbor、模型和执行站配置。
- **[获取数据](#获取数据)**　从 [Hugging Face](https://huggingface.co/datasets/newmoon-ai/loom) 取一道题复跑，或只读训练轨迹。读取示例需要 Python 3.10+ 和 `huggingface_hub`。

<details id="目录">
<summary><strong>目录</strong></summary>

- [更新](#更新)
- [试跑一道题](#试跑一道题) · [接入自己的环境](#接入自己的环境) · [获取数据](#获取数据)
- [从仓库到题目](#从仓库到题目)
  - [双 Agent 对抗](#双-agent-对抗)
  - [实测与独立复判](#实测与独立复判)
- [统一基建与题型适配](#统一基建与题型适配)
- [十类任务](#十类任务) · [作答与训练数据](#作答与训练数据)
- [一道题里有什么](#一道题里有什么) · [完整影片](#完整影片)
- [引用](#引用) · [许可](#许可)

</details>

<details id="更新">
<summary><strong>更新</strong></summary>

- **2026/12/29**　[代码 v0.1.0](CHANGELOG.md) 加入中英文试跑指南和手机端流程图，说明[候选何时收敛](#双-agent-对抗)、如何复判，以及怎样[核对公开数据](docs/STATUS.md#public-indexes)。
- **2026/12/27**　画出[共用流程与题型适配](#统一基建与题型适配)、[作者与评审的返修路径](#从仓库到题目)和[交付文件的内部结构](#一道题里有什么)。
- **2026/12/26**　加入[离线示例](#试跑一道题)、[影片与宣传图](docs/media/README.md)、[十类任务统计](docs/data/pipelines.csv)和[语言分布](docs/data/languages.csv)。

</details>

## 试跑一道题

已有源码可跳过克隆。第一次使用可以先取这个版本。

~~~sh
git clone --branch v0.1.0 --depth 1 https://github.com/newmoon-ai/loom.git
cd loom
~~~

在仓库根目录用 Python 3.11+ 运行，输出目录必须尚不存在。只用标准库即可将压缩协商题**打包、解包并给三份现成答卷判分**。示例在本机执行仓库自带代码，请勿把陌生答卷交给它。出题和真实求解另见[生成新题](#生成新题)。

~~~sh
python3 -IB examples/quickstart/demo.py runs/encoding
~~~

**一次试跑有多大？** 在 Linux amd64、Python 3.12.3 上跑了三次，每次约 0.55 秒。题包和结果文件合计约 42 KB，不含源码和解释器。

它调用 LOOM 的[封包器](tools/workspace/package.py)生成 `runs/encoding/task.tar`，重新解包并核对内容，再运行包里的[八项行为检查](examples/quickstart/checks.py)。

| 答卷 | 通过 | 得分 |
| --- | ---: | ---: |
| [原代码](examples/quickstart/starter/choose.py) | 4/8 | 0 |
| [只处理一种请求](examples/quickstart/partial.py) | 5/8 | 0 |
| [参考解](examples/quickstart/reference.py) | 8/8 | 1 |

最小修复能识别 `gzip;q=0`，遇到 `gzip;q=0, deflate` 又选了 gzip。参考解跳过客户端拒绝的编码，继续寻找可用选项。

打开 `runs/encoding/results.json` 看每项结果。此前在断网容器中复跑得到相同的三组结果。这个教学例子单独计数，不在 1,620 道题里。

**想在隔离环境中复跑？** [容器复跑](examples/quickstart/README.zh-CN.md#在容器里复跑)用 Linux amd64 Docker、BuildKit 和指定的 Python 基础镜像。用 [Harbor 做两项对照](examples/quickstart/README.zh-CN.md#用-harbor-复核)还需 Compose v2 和 Harbor 0.23.0。第一次可能需要联网拉取基座，两种复跑都无需模型账号。

## 接入自己的环境

### 准备引擎

在 Linux 上用 Git 克隆一份干净的 LOOM 源码。需要 Python 3.11+、`venv` 和 `pip`，请在仓库根目录运行。离线演示可以用源码 ZIP，准备引擎还要读取克隆仓库的 Git 索引。可从软件源或本地 wheel 缓存安装 [PyYAML](requirements.txt)。

~~~sh
campaign="$(mktemp -d)" || exit 1
python3 -m venv "$campaign/venv"
. "$campaign/venv/bin/activate"
python -m pip install -r requirements.txt
python -IB tools/p19_stage.py "$campaign/engine"
~~~

查看 `$campaign/engine/p19-station.json` 中的源码提交和文件摘要。此时引擎里已有十个题型适配器，还没有派单或调用模型。一次试跑中，准备引擎用时约 1.1 秒，目录占用约 8.7 MiB，不含虚拟环境和依赖安装。[核对引擎文件](docs/SETUP.zh-CN.md#准备引擎)。

### 生成新题

正式出题前，先完成 [`P19-checkpoint` 执行站配置](docs/SETUP.zh-CN.md#运行真实合成)。

1. **导入可验证环境。** 从 [Repo2Env](https://huggingface.co/datasets/newmoon-ai/repo2env) 起步，由执行站的导入程序记录源码版本、对应镜像、Dockerfile、手册、启动和接收证据。仅有 Git 地址或镜像还缺这些记录。
2. **准备执行环境与角色。** 使用隔离的 Linux amd64 主机、Docker BuildKit、Compose v2、Harbor 0.23.0 和[指定工具链](tools/workspace/toolchains.py)。作者与评审分会话，另配受信任的 CLI 和独立的 [DeepSeek V4.1 Flash 求解器](tools/workspace/runner.py)，将求解器推理强度设为 `max`。运行方配置模型访问、角色隔离、私有存储，每个队列只用一个调度器。
3. **先选一个[题型](#十类任务)。** [部署参数](docs/P19-WORKSPACE.md#部署)和接收记录就绪后，[`new_line.sh`](core/tools/new_line.sh) 核对原料并生成第一轮提示，[`loomd.py`](core/tools/loomd.py) 调度各轮。沿[实际流程](#从仓库到题目)跟进到[接收复验](docs/RELEASE.md)。

从 [Repo2Env 的 gorilla/handlers 环境](https://huggingface.co/datasets/newmoon-ai/repo2env#try-gorilla-handlers)到 [LOOM 题卡](https://huggingface.co/datasets/newmoon-ai/loom/blob/main/01-缺陷修复/p19-01-gorilla__handlers/task.json)，可以追踪同一仓库如何变成一道题。`upstream_commit` 记录上游版本，`workspace_commit` 记录作答起点。运行配置见[环境变量模板](core/loom.env.example)。

## 获取数据

[Hugging Face](https://huggingface.co/datasets/newmoon-ai/loom) · [题目索引](https://huggingface.co/datasets/newmoon-ai/loom/resolve/03620466c2031df748119e332cb8ea3cbc83cf88/index/tasks.csv) · [作答索引](https://huggingface.co/datasets/newmoon-ai/loom/resolve/03620466c2031df748119e332cb8ea3cbc83cf88/index/rollouts.csv) · [文件大小与校验值](https://huggingface.co/datasets/newmoon-ai/loom/resolve/03620466c2031df748119e332cb8ea3cbc83cf88/index/files.csv)

- **复现评分。** 先取 [gorilla/handlers 修复题](https://huggingface.co/datasets/newmoon-ai/loom/tree/main/01-缺陷修复/p19-01-gorilla__handlers)，下载约 323 MB。在装有 Harbor 的隔离 Docker 主机上按[复跑说明](https://huggingface.co/datasets/newmoon-ai/loom#replay-a-bug-fix)操作。请用该题自己的 `image.tar.gz` 和 `task.tar`，LOOM 已根据上游环境制作了新的答题起点。
- **训练用轨迹。** 可先[读取一个分包](https://huggingface.co/datasets/newmoon-ai/loom#read-one-training-shard)，无需 Docker 或模型。十个压缩分包合计约 **934 MB**，索引另计。[7,001 次作答](#作答与训练数据)与题目目录中的记录重合，每次只取一份。

全部题目目录约 **797.5 GB**，加载 Docker 镜像层或解压归档还需额外空间。复跑时请把参考解、隐藏测试和历史答卷与求解器隔离。

## 从仓库到题目

**开工时先选仓库环境和题型，具体出什么题由作者在候选轮提出。** LOOM 核对源码版本、镜像标识、启动记录和运行手册，把仓库材料与题型要求一起交给作者。作者和评审使用各自的会话，从设计跟进到验收。作答模型另开隔离会话，只拿到题面和起始环境。

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="docs/media/rounds-zh-mobile-dark.svg">
  <source media="(max-width: 600px)" srcset="docs/media/rounds-zh-mobile.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/rounds-zh-dark.svg">
  <img alt="作者提出方案，评审找反例。设计收敛后封包，评审仅批准本版试跑。对照、隔离作答和同卷复判后双方签字，接收方复验再导出。设计问题回候选轮，改题包须重新封包和实测。" src="docs/media/rounds-zh.svg" width="100%">
</picture>

[放大查看](docs/media/rounds-zh.svg) · [静态图](docs/media/rounds-zh.svg#still) · [深色版](docs/media/rounds-zh-dark.svg)

**两次交接。** 最后一轮设计评审给出 `CONVERGED` 后，作者按通过的方案实现题目。`READY` 表示双签和实测证据已核验，随后还要导出和接收复验。虚线标出退修位置。求解器答错，也可以得到有效的评分。

### 双 Agent 对抗

**候选怎么收敛？** 作者先在仓库里验证一个真实需求，提出任务和验收办法。评审独立寻找最省事的正确解法。若起始工程已经替求解器做了关键工作，作者可以换一个更值得解决的问题。合理的简便解法也应当得分。

新 P19 任务默认至少做两轮候选评审。首轮通过后，双方再核实最不确定的假设。首轮退修时，返修就算第二轮。第二轮仍有争议，可以继续到第三轮及以后。默认六轮仍未收敛时暂停，交给协调方处理。[候选调度规则](docs/P19-WORKSPACE.md#候选阶段的第二轮) · [十类选题示例](docs/P19-DIRECTIONS.zh-CN.md)

**实现阶段还要检验判分器。** 作者写好题面、起始工作区、测试和参考解，封存题包并从包内重建。评审先从公开要求推导预期，再用反例挑战参考解和判据。

例如迁移题要求去掉旧依赖。评审可以只改版本声明，让调用方仍依赖旧接口，验证这个不完整的改法会失分。再提交一个内部结构不同、符合公开接口的实现，检查它能否拿满分。前者检验漏判，后者检验误扣。

### 实测与独立复判

1. **初审许可。** 评审签发仅限当前题包的 `TRIAL` 后，Harbor 在同一题包上分别跑参考解和空提交。参考解必须得 1 分，未修改的起点必须得 0 分。
2. **一次真实作答。** 作答模型在断网容器中操作。系统保存会话和提交快照，再把**同一份提交**放进全新环境复判。这个过程不调用模型，前后两次的逐项结果和总分都要一致。
3. **逐项双签。** 作者和评审分别为每项结果找到题面或其指定公开材料中的依据。每一项失败都要单独解释。题面缺依据、参考解错误、误扣合格答案或缺少核心功能仍能满分，都要退修。
4. **接收复验。** 双签后核对来源与同仓重复情况。接收方验证重建和镜像加载，复验原答卷、参考解和空提交。导出工具再补齐镜像、说明、题卡和校验清单。

**退修回到哪一步？** 设计阶段的 `REVISE` 会把方案退回作者，保留原题号。题面、判据或环境变了，保留旧版，给新版重新做初审和实测。仅补充对账说明时沿用已有作答。

<details>
<summary>沿代码读一遍实际执行路径</summary>

| 阶段 | 入口与关键条件 |
| --- | --- |
| 准备与派单 | [`new_line.sh`](core/tools/new_line.sh) 调用 [`p19_input.py`](core/tools/p19_input.py) 核对原料并生成首轮输入。[`loomd.py`](core/tools/loomd.py) 根据每题的轮次和判决派单。 |
| 设计迭代 | [作者](core/tools/cand_round.sh)提出候选，[评审](core/tools/review_round.sh)独立验证。[提示词](tools/workspace/prompt.py)随阶段变化。[判决处理](core/tools/settle_verdict.sh)保留原判，[下一轮输入](core/tools/compose_round.py)决定继续核验还是进入实现。 |
| 封包与初审 | [`p19_author.py`](tools/p19_author.py) 调用 [`package.prepare`](tools/workspace/package.py) 封包、重建、登记摘要。[`workspace_coordinator.py`](tools/workspace_coordinator.py) 核对候选记录和归档，评审给出的 `TRIAL` 许可只对这一版有效。 |
| 实测与复判 | [`trial.run`](tools/workspace/trial.py) 先做两组对照，再调用 [`runner.single`](tools/workspace/runner.py)。它依次作答、保存、复判。`compare` 同时核对题包、答卷、用例结果和得分。 |
| 签收与导出 | [`evidence.final`](tools/workspace/evidence.py) 核验独立会话、初审记录和双签。`READY` 之后，[`p19_emit.py`](tools/p19_emit.py) 保留签字题包和首次作答的三个文件。[`p19_receive.py`](tools/p19_receive.py) 生成接收证据，[`release.export`](tools/workspace/release.py) 生成 v2 交付。 |

当前 `P19-checkpoint` 路径在实现阶段完成实测。[调度器](core/tools/loomd.py) 收到 `READY` 后跳过旧的 Harbor 作答阶段。补充独立作答属于[后续数据采集](tools/p19_rollout_set.py)。

</details>

[↑ 返回目录](#目录)

## 统一基建与题型适配

[Repo2Env](https://huggingface.co/datasets/newmoon-ai/repo2env) 提供带源码、工具链和运行手册的仓库环境。作者可以取出子系统、构造缺陷、补写测试和夹具。上游没有现成测试时，也可以围绕真实使用场景自己设计验证办法。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/system-zh-dark.svg">
  <img alt="仓库环境与题型适配器共同进入 LOOM。共用流程负责作者和评审协作、隔离运行与复判，产出可复跑的任务和每次作答的记录。" src="docs/media/system-zh.svg" width="100%">
</picture>

- **共用的基建**管理原料来源、角色会话、版本、容器和运行记录。每份答卷都能追溯到它对应的题包、提交内容和逐项判分结果。
- **题型适配器**规定作答者能看什么、需要交什么、如何计分。例如程序重建题允许观察原程序，判分时移除它，重新编译提交的源码。按规格建仓题从公开协议出发，用独立的下游项目检验成品。
- **每题的判分器**决定实际运行什么、观察什么。标准模板用 [`checks.py`](tools/workspace/template/tests/checks.py) 写行为检查，由 [`judge.py`](tools/workspace/template/tests/judge.py) 汇总结果。无论答卷是哪种语言，评估端都能核对每项检查的名称、状态和总分。

同一个 HTTP 中间件仓库，可以怎么考？

| 给 Agent 的工作 | 提交什么 | 怎样判断做对了 |
| --- | --- | --- |
| 修复代理头处理错误 | 代码补丁 | 重放请求，检查客户端地址是否正确，原有行为是否保持 |
| 把中间件迁到新接口 | 迁移后的实现 | 移走旧依赖，用下游程序重新编译并发起请求 |
| 给中间件补回归测试 | 测试代码 | 测试应放行正确实现和等价实现，同时抓住带缺陷的实现 |

第三种任务里，**测试本身就是答卷**。如果只要求在正确实现上全绿，缺少有效断言的测试也能过关。

<details>
<summary>题型规则如何进入运行环境</summary>

[`p19_stage.py`](tools/p19_stage.py) 在独立目录准备引擎。[`profile.py`](tools/workspace/profile.py) 读取各 [`ADAPTER.toml`](adapters) 的题型、子类和评分方式，合并[通用设计规则](tools/workspace/design.md)、[分题型要求](tools/workspace/lanes.json)与[实现要求](tools/workspace/implementation.md)，生成作者和评审各阶段的提示词及检查配置。当前流程允许作者自写全部测试，不设上游测试数量门槛。

在标准模板中，`checks.evaluate(run, check)` 是每题的评估入口。`run` 用普通用户身份执行程序，`check` 记录一项可观察的结果。判分器写出逐项报告 `ctrf.json` 和得分 `reward.txt`，执行器按题型重算得分，核对两者是否一致。

以测试工程为例，题型要求测试能识别缺陷。具体用哪个实现作对照、如何运行、哪些行为算正确，仍由作者写进该题的验证程序并交评审核实。引擎负责核对执行记录与计分一致性，检查是否符合题意则由作者和评审分别判断。

**要接入另一种任务，先确定可观察的结果。** 用[题型规则](tools/workspace/lanes.json)界定可见材料和交付物，用[判分模板](tools/workspace/template/tests)实现对照，再核对[评分方式](tools/workspace/lanes.py)及[题包约束](tools/workspace/package.py)。本版内置十类，新增类别还要同步更新原料接入、调度和验收校验。

</details>

## 十类任务

具体检查和数据随题包冻结。下表保留[2026/12/26 的交付快照](docs/STATUS.md)，最后一列与[公开索引](docs/STATUS.md#public-indexes)的作答数一致。两列作答有重叠，不能相加。

| 类别 | 判分要验证什么 | 题数 | 原交付作答 | 公开作答 |
| --- | --- | ---: | ---: | ---: |
| 01 缺陷修复 | 重放触发故障的操作，检查问题已修复且原有行为仍正常 | 103 | 491 | 494 |
| 02 功能开发 | 从公开入口调用新功能，核对结果、错误处理和旧接口兼容性 | 245 | 1,005 | 1,036 |
| 03 终端任务 | 在全新环境中恢复提交文件，检查产物和最终状态 | 244 | 1,056 | 1,081 |
| 04 程序重建 | 移除供观察的原程序，从答卷源码编译并对照运行结果 | 116 | 420 | 452 |
| 05 按规格建仓 | 从独立项目安装、导入或链接新实现，按公开协议调用 | 164 | 724 | 737 |
| 06 仓库重构 | 验证依赖边界确实改变，同时用调用方核对原有行为 | 191 | 823 | 848 |
| 07 依赖迁移 | 移除旧依赖重新构建，用相同输入核对迁移前后的结果 | 138 | 598 | 612 |
| 08 持续集成 | 将正确和错误的变更分别交给检查流程，核对放行、拦截和报告 | 130 | 470 | 499 |
| 09 测试工程 | 固定业务代码，让提交的测试放行等价实现、识别真实缺陷 | 174 | 734 | 754 |
| 10 环境与构建 | 在干净副本中重建，再让下游用户运行产物 | 115 | 475 | 488 |
| **合计** | **542 个来源仓库** | **1,620** | **6,796** | **7,001** |

**同样通过 8 项中的 6 项，得分可能不同。** 程序重建和按规格建仓按通过比例得 0.75 分，其余八类要求全部通过，因此得 0 分。两种方式都保留逐项结果。详见[计分函数](tools/workspace/lanes.py)和[结果校验](tools/workspace/runner.py)。

[按题型查数据](docs/data/pipelines.csv) · [按语言查数据](docs/data/languages.csv) · [统计口径与限制](docs/STATUS.md)

<details>
<summary>按题型查适配器配置、出题要求和计分方式</summary>

[工作区配置](tools/workspace/profile.py)从适配器读取题型、子类和计分方式，把下列出题要求加入对应角色的提示词，再接入统一的候选检查和验收流程。

| 适配器 | 源配置 | 出题要求 | 计分 |
| --- | --- | --- | --- |
| `01-bugfix` | [ADAPTER.toml](adapters/01-bugfix/ADAPTER.toml) | [缺陷修复](tools/workspace/lanes.json#L2-L5) | `binary` |
| `02-feature` | [ADAPTER.toml](adapters/02-feature/ADAPTER.toml) | [功能开发](tools/workspace/lanes.json#L6-L9) | `binary` |
| `03-terminal` | [ADAPTER.toml](adapters/03-terminal/ADAPTER.toml) | [终端任务](tools/workspace/lanes.json#L10-L13) | `binary` |
| `04-program-rebuild` | [ADAPTER.toml](adapters/04-program-rebuild/ADAPTER.toml) | [程序重建](tools/workspace/lanes.json#L14-L17) | `ratio` |
| `05-spec-to-repo` | [ADAPTER.toml](adapters/05-spec-to-repo/ADAPTER.toml) | [按规格建仓](tools/workspace/lanes.json#L18-L21) | `ratio` |
| `06-refactor` | [ADAPTER.toml](adapters/06-refactor/ADAPTER.toml) | [仓库重构](tools/workspace/lanes.json#L22-L25) | `binary` |
| `07-migration` | [ADAPTER.toml](adapters/07-migration/ADAPTER.toml) | [依赖迁移](tools/workspace/lanes.json#L26-L29) | `binary` |
| `08-ci-gates` | [ADAPTER.toml](adapters/08-ci-gates/ADAPTER.toml) | [持续集成](tools/workspace/lanes.json#L30-L33) | `binary` |
| `09-test-eng` | [ADAPTER.toml](adapters/09-test-eng/ADAPTER.toml) | [测试工程](tools/workspace/lanes.json#L34-L37) | `binary` |
| `10-env-build` | [ADAPTER.toml](adapters/10-env-build/ADAPTER.toml) | [环境与构建](tools/workspace/lanes.json#L38-L41) | `binary` |

</details>

<details>
<summary>按语言查看题量</summary>

Go 352 题、Ruby 294 题、Python 287 题、Rust 220 题、C 164 题、C++ 152 题、PHP 49 题、JavaScript 40 题、Java 36 题、C# 25 题。另有 1 题标记为 `native`，未归到具体语言。每道题只计一次，详见[原始分组](docs/data/languages.csv)。

</details>

### 作答与训练数据

12 月 26 日的交付目录里，1,294 道题各有 5 次作答，326 道各有 1 次，共 **6,796 次**。再加上 **205 次**单独复验的作答，共 **7,001 次**。

公开版把这 205 次复验作答归回各自的题目，每题有 1 到 5 次作答。每次都能找到[会话、提交和评分](docs/NATIVE-SESSIONS.md)。13 份公开会话的工具返回替换了临时通信令牌，校验值随之更新。题目目录和训练分包中的同一份会话逐字节一致。

训练快照保留了 6,605 条满分和 396 条未满分的轨迹。这个比例描述已收录的作答，不能用来估算新模型首次作答的成功率。完整镜像、生产题包和训练轨迹由数据仓单独管理。划分训练集和评测集时，把同一来源仓库及其关联变体放在同一侧。

[↑ 返回目录](#目录)

## 一道题里有什么

每题共用一份题包和镜像，每次作答增加三个文件。一次作答共 **8 个文件**，五次共 **20 个文件**。有子代理时另存其会话日志。下图展开题包和答卷，交付时各归档保持完整。

~~~text
<task-id>/
├── README.md                      如何加载、重建和复跑
├── task.json                      来源、版本、镜像标识与对照分数
├── SHA256SUMS                     题包、镜像和各次作答的校验值
├── task.tar                       Harbor 题包
│   └── pkg/                       题包唯一的根目录
│       ├── task.toml              运行限制、判分配置与镜像名
│       ├── instruction.md         发给作答模型的题面
│       ├── environment/           重建镜像时的构建目录
│       │   ├── Dockerfile         从固定基座重建起始环境
│       │   └── workspace/         起始文件，运行时位于 /workspace
│       ├── tests/                 交卷后由判分器使用
│       │   ├── test.sh            判分入口
│       │   ├── judge.py           运行检查、汇总结果（模板）
│       │   ├── checks.py          这道题的具体判据（模板）
│       │   └── hidden/            私有输入和预期输出（按需）
│       ├── solution/              参考解
│       │   └── solve.sh           在起始环境中应用参考解
│       └── LICENSE.md             上游来源、署名和许可
├── image.tar.gz                   作答前的镜像，可直接 docker load
└── rollout/                       每次真实作答单独保存
    ├── run-001/                   首次作答
    │   ├── session.jsonl          Claude Code 主会话（原生 JSONL）
    │   ├── subagents/             有子代理时保留其独立 JSONL
    │   ├── submission.tar.gz      交卷时保存的答卷
    │   │   ├── manifest.json      作答编号、题包摘要和路径映射
    │   │   └── files/             按清单编号的提交内容
    │   │       └── 0/             交卷时的 /workspace 快照
    │   └── verify.json            逐项结果、分数与独立复判记录
    ├── run-002/                   有后续作答时，按实际次数依次保存
    ├── run-003/                   每次都有主会话、提交和评分
    ├── run-004/
    └── run-005/
~~~

**起点和答卷分开保存。** `image.tar.gz` 是作答前的环境，可用 `docker load` 加载。也可以从 `task.tar` 里的 `pkg/environment/` 重建。复判时再按 `submission.tar.gz` 中的清单恢复交卷时的文件。

**作答模型只看题面和隔离环境里的起始文件。** `pkg/tests/`、`pkg/solution/` 和历史作答由评测方保管。图中的 `test.sh` 和 `solve.sh` 是必需入口，其他判分文件按题目实现而定。

**核对题包时看哪一个摘要？** 导出时会在 `task.toml` 加上本地镜像名。`task.json` 里的 `signed_task_sha256` 对应双签原件，`task_sha256` 对应你收到的 `task.tar`。

[交付与接收规范](docs/RELEASE.md) · [题包检查](tools/workspace/package.py) · [镜像清单校验](tools/workspace/release_image.py) · [答卷格式](tools/harbor_once.py)

[↑ 返回目录](#目录)

## 完整影片

[项目短片 · 0:28](docs/media/overview-zh.mp4?raw=true) · [工作流 · 0:24](docs/media/workflow-zh.mp4?raw=true) · [中英文宣传素材](docs/media/README.md)

[![一份题包，三份答卷。逐项对照同一个压缩协商故障的三种解法。](docs/media/story-poster-zh.jpg)](docs/media/story-zh.mp4?raw=true)

[一份题包，三份答卷 · 1 分 36 秒](docs/media/story-zh.mp4?raw=true) · [字幕](docs/media/story-zh.vtt) · [宣传图](docs/media/poster-zh.png)

从一条请求出发，看一处修复为什么只多通过一项检查。接着打开题包，看模型作答时能看到哪些文件，以及怎样从一份提交重新判分。最后回到 1,620 道题的统计。

[↑ 返回目录](#目录)

## 引用

研究中使用 LOOM 时，欢迎[引用本项目](CITATION.cff)。

~~~bibtex
@misc{newmoonai2026loom,
  author = {{NewMoon AI}},
  title  = {{LOOM}},
  year   = {2026},
  version = {0.1.0},
  url    = {https://github.com/newmoon-ai/loom}
}
~~~

## 许可

LOOM 代码采用 [Apache 2.0 许可](LICENSE)。上游代码、依赖、镜像以及模型输出分别适用各自的条款。[原有按钮素材](assets/LICENSE-Repo2Env)沿用 Repo2Env 的 MIT 许可。详见 [NOTICE](NOTICE)。

[↑ 返回目录](#目录)
