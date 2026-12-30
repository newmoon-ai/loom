<p align="center">
<a href="docs/media/overview-zh.mp4?raw=true">
  <picture>
    <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="docs/media/hero-zh-dark.svg">
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/hero-zh.svg">
    <img alt="LOOM 宣传短片：十类编程任务共用一套数据基建，双 Agent 五步独立复判，换一个适配器就多一类任务。点击播放有声版。" src="docs/media/overview-zh.gif" width="100%">
  </picture>
</a>
</p>

<p align="center"><strong>LOOM · 可验证环境中的通用编程任务数据系统</strong></p>

<p align="center">
  <a href="README.md" lang="en">English</a> · <strong>中文</strong> &nbsp;|&nbsp; 论文（arXiv 即将发布） · <a href="https://github.com/newmoon-ai/repo2env">Repo2Env</a> · <a href="https://huggingface.co/datasets/newmoon-ai/loom">Hugging Face</a> · <a href="https://www.modelscope.cn/datasets/newmoonai/loom">ModelScope</a> · <a href="docs/media/overview-zh.mp4?raw=true" title="播放有声版">短片&nbsp;0:25</a> · <a href="#完整影片">完整影片&nbsp;1:16</a>
</p>

我们在构建多种 Agent 数据管线时发现，绝大多数流程高度相似且可以复用。构建通用的数据基建与评估适配机制，是推动 Agent 时代数据系统演进的关键：通用数据基建的每次迭代都能同时提升各类数据管线的合成质量，通用的评估适配机制则能够把 Benchmark 的要求或目标能力直接落入数据系统。

为此，我们提出 **LOOM**，一种面向可验证环境的通用数据系统设计，基于统一基建快速、低成本地扩展不同类别的数据管线。

依托开源环境构建项目 [Repo2Env](https://github.com/newmoon-ai/repo2env)，我们以极低成本构建了覆盖多种编程语言的 Docker 镜像，单仓库构建配方的模型调用费用中位数为 **0.04 美元**。在统一基建上，我们完成了缺陷修复、功能开发、仓库重构、依赖与平台迁移、测试工程、终端任务等 **10 条数据管线**的适配，可参照 DeepSWE、ProgramBench 等基准的任务范式合成同类编程任务，单题合成的模型调用费用中位数为 **1.16 美元**。

我们由 DeepSeek 合成的部分任务与轨迹已开源至 [Hugging Face](https://huggingface.co/datasets/newmoon-ai/loom) 与 [ModelScope](https://www.modelscope.cn/datasets/newmoonai/loom)。**我们未按模型通过率筛选题目**，鼓励社区针对具体管线优化适配器提示词与判据，进一步合成更高质量的任务。

<details id="目录">
<summary><strong>目录</strong></summary>

- [更新](#更新)
- [统一基建与题型适配](#统一基建与题型适配)
  - [统一基建设计](#统一基建设计)
  - [十类任务与适配器一览](#十类任务与适配器一览)
- [任务包结构与 Harbor 一键评测](#任务包结构与-harbor-一键评测)
- [快速复现](#快速复现)
- [完整影片](#完整影片)
- [引用](#引用)
- [联系我们](#联系我们)
- [MIT 许可](#mit-许可)

</details>

<details id="更新">
<summary><strong>更新</strong></summary>

- **2026/12/30**　项目代码切换至 MIT 许可，更新顶部宣传短片（基于 NewMoon AI 品牌镜头重制）、统一基建架构动画与工作流演示（以 `gorilla/handlers` 为例），重构中文首页结构，数据同步至 ModelScope。
- **2026/12/29**　[代码 v0.1.0](CHANGELOG.md) 加入中英文试跑指南，说明候选收敛、独立复判与[公开索引核对方法](docs/STATUS.md#public-indexes)。
- **2026/12/26**　开源 10 条编程任务管线与首批任务数据，公开[按题型统计](docs/data/pipelines.csv)与[按语言分布](docs/data/languages.csv)。

</details>

## 统一基建与题型适配

本项目全部基于 [Repo2Env](https://github.com/newmoon-ai/repo2env) 提供可验证环境。你可以在 [Hugging Face](https://huggingface.co/datasets/newmoon-ai/repo2env) 或 [ModelScope](https://www.modelscope.cn/datasets/newmoonai/repo2env) 获取对应的开源超集 Docker 环境。

### 统一基建设计

<a href="docs/media/workflow-zh.mp4?raw=true">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/media/system-zh-dark.svg">
    <img alt="LOOM 20 秒端到端工作流动画：以 gorilla/handlers 为例，展示 Repo2Env 超集环境进入统一数据基建，由 Author 与 Reviewer 推进五个阶段（含退修闭环），产出标准 Harbor 任务包并向上适配扩展 10 类编程任务流水线。" src="docs/media/system-zh.svg" width="100%">
  </picture>
</a>

[重看动画](docs/media/system-zh.svg) · [查看静态图](docs/media/system-zh.svg#still) · [深色版](docs/media/system-zh-dark.svg) · [工作流视频 0:22](docs/media/workflow-zh.mp4?raw=true)

以真实仓库 `gorilla/handlers`（`01-bugfix`）为例，动画完整演示一次从 Repo2Env 超集镜像进入双 Agent 五阶段基建、产出标准 Harbor 任务包，再向上适配至 10 类编程任务流水线的全过程。

- **双 Agent 推进五阶段闭环**：作者 Agent（Author）与评审 Agent（Reviewer）各自保持独立会话，依次推进**原料接入 → 候选对抗 → 实现封包 → 实测复判 → 双签导出**五个阶段。设计有漏洞则退回候选轮，题面、测试或环境改动则升版重封包并重测，直到逐项对账双签（`READY`）。
- **共用数据基建**：所有题型共享同一套调度与状态机（`loomd.py`）、容器与角色隔离、对照与作弊臂闸门（参考解必得 1 分，空提交与作弊臂不得满分）、Harbor 断网实测与全新环境同卷复判，以及同仓去重与接收复验流程。
- **评估适配机制**：每类任务仅通过独立适配器目录接入基建。[`ADAPTER.toml`](adapters) 声明题型、判分方式与闸门配置，[`lanes.json`](tools/workspace/lanes.json) 定义可见材料与出题规则，无需修改底层引擎即可向上扩展新题型或对齐目标 Benchmark 范式。

### 十类任务与适配器一览

下表合并展示 10 条管线的适配器配置、出题要求、判分验证方式与 [2026/12/26 快照](docs/STATUS.md)首批题量（详见[按题型统计](docs/data/pipelines.csv)与[按语言分布](docs/data/languages.csv)）：

| 类别 | 适配器 | 出题要求与判分验证 | 计分 | 题数 | 占比 |
| --- | --- | --- | --- | ---: | ---: |
| 01 缺陷修复 | [`01-bugfix`](adapters/01-bugfix/ADAPTER.toml) | [要求](tools/workspace/lanes.json#L2-L5) · 重放触发故障的操作，检查问题已修复且原有行为仍正常 | `binary` | 103 | 6.4% |
| 02 功能开发 | [`02-feature`](adapters/02-feature/ADAPTER.toml) | [要求](tools/workspace/lanes.json#L6-L9) · 从公开入口调用新功能，核对结果、错误处理和旧接口兼容性 | `binary` | 245 | 15.1% |
| 03 终端任务 | [`03-terminal`](adapters/03-terminal/ADAPTER.toml) | [要求](tools/workspace/lanes.json#L10-L13) · 在全新环境中恢复提交文件，检查产物和最终状态 | `binary` | 244 | 15.1% |
| 04 程序重建 | [`04-program-rebuild`](adapters/04-program-rebuild/ADAPTER.toml) | [要求](tools/workspace/lanes.json#L14-L17) · 移除供观察的原程序，从答卷源码编译并对照运行结果 | `ratio` | 116 | 7.2% |
| 05 按规格建仓 | [`05-spec-to-repo`](adapters/05-spec-to-repo/ADAPTER.toml) | [要求](tools/workspace/lanes.json#L18-L21) · 从独立项目安装、导入或链接新实现，按公开协议调用 | `ratio` | 164 | 10.1% |
| 06 仓库重构 | [`06-refactor`](adapters/06-refactor/ADAPTER.toml) | [要求](tools/workspace/lanes.json#L22-L25) · 验证依赖边界确实改变，同时用调用方核对原有行为 | `binary` | 191 | 11.8% |
| 07 依赖迁移 | [`07-migration`](adapters/07-migration/ADAPTER.toml) | [要求](tools/workspace/lanes.json#L26-L29) · 移除旧依赖重新构建，用相同输入核对迁移前后的结果 | `binary` | 138 | 8.5% |
| 08 持续集成 | [`08-ci-gates`](adapters/08-ci-gates/ADAPTER.toml) | [要求](tools/workspace/lanes.json#L30-L33) · 将正确和错误的变更分别交给检查流程，核对放行、拦截和报告 | `binary` | 130 | 8.0% |
| 09 测试工程 | [`09-test-eng`](adapters/09-test-eng/ADAPTER.toml) | [要求](tools/workspace/lanes.json#L34-L37) · 固定业务代码，让提交的测试放行等价实现、识别真实缺陷 | `binary` | 174 | 10.7% |
| 10 环境与构建 | [`10-env-build`](adapters/10-env-build/ADAPTER.toml) | [要求](tools/workspace/lanes.json#L38-L41) · 在干净副本中重建，再让下游用户运行产物 | `binary` | 115 | 7.1% |
| **合计** | **10 条管线** | **542 个来源仓库** | — | **1,620** | **100.0%** |

`ratio`（04 程序重建、05 按规格建仓）按通过检查项比例计分，`binary`（其余八类）要求全部通过才得 1 分，两种模式均保留逐项检查明细（见[计分实现](tools/workspace/lanes.py)与[统计口径说明](docs/STATUS.md)）。

<details>
<summary>按编程语言查看题量分布</summary>

Go 352 题、Ruby 294 题、Python 287 题、Rust 220 题、C 164 题、C++ 152 题、PHP 49 题、JavaScript 40 题、Java 36 题、C# 25 题，另有 1 题标记为 `native`。详见 [`docs/data/languages.csv`](docs/data/languages.csv)。

</details>

[↑ 返回目录](#目录)

## 任务包结构与 Harbor 一键评测

每道任务按标准 Harbor 题包结构交付，支持通过 Harbor 一键执行 rollout 与独立 verifier 判分。下图展开题包与答卷归档的内部层级（交付时各归档保持完整）：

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

起点和答卷分开保存。`image.tar.gz` 是作答前的环境，可用 `docker load` 加载，也可以从 `task.tar` 里的 `pkg/environment/` 重建。复判时再按 `submission.tar.gz` 中的清单恢复交卷时的文件。作答模型只能看到 `instruction.md` 与隔离容器中的起始 `/workspace`，`pkg/tests/`、`pkg/solution/` 与历史作答由评测方隔离保管。

**使用 Harbor 一键 rollout 与 verifier 复判**：

~~~sh
# 1. 加载起始镜像并解开 Harbor 题包
docker load -i <task-id>/image.tar.gz
tar -xf <task-id>/task.tar -C /tmp/loom-task

# 2. 使用 Harbor 对指定 Agent 一键 rollout 并自动判分
harbor run -p /tmp/loom-task/pkg -a <agent>

# 3. 无需调用模型，在新容器中复验原答卷、参考解（1 分）与空提交（0 分）
python3 -IB tools/p19_receive.py <task-id>/task.tar --public --roundtrip --verify-delivery --proof /tmp/loom-proof
~~~

详细验收与校验规范见[交付与接收规范](docs/RELEASE.md)。

[↑ 返回目录](#目录)

## 快速复现

下面给出从 Repo2Env 超集镜像出发，配置合成 Agent 并端到端导出任务包的最简路径。若只想在无 Docker、无模型密钥的环境下先验证封包与判分机制，可直接运行离线示例：`python3 -IB examples/quickstart/demo.py runs/encoding`。

### 1. 获取 Repo2Env 开源超集环境

从 [Repo2Env · Hugging Face](https://huggingface.co/datasets/newmoon-ai/repo2env) 或 [Repo2Env · ModelScope](https://www.modelscope.cn/datasets/newmoonai/repo2env) 下载目标仓库的五件套环境包（含 `image.tar.gz`、`Dockerfile`、`HANDBOOK.md` 等），导入执行站目录 `$LOOM_ROOT/superset/<repo_id>/` 并按站方流程登记原料元数据。

### 2. 准备引擎并配置合成 Agent API

在 Linux amd64 主机（Python 3.11+、Docker BuildKit、Compose v2、Harbor 0.23.0）上克隆仓库并准备引擎：

~~~sh
git clone --branch v0.1.0 --depth 1 https://github.com/newmoon-ai/loom.git
cd loom
python3 -m venv .venv && . .venv/bin/activate
python -m pip install -r requirements.txt
python3 -IB tools/p19_stage.py "$LOOM_ROOT/engine"
~~~

复制 [`core/loom.env.example`](core/loom.env.example) 为 `$LOOM_ROOT/loom.env`，配置合成与评审 Agent 的模型接口（支持 OpenAI 或 Anthropic 兼容端点）及目标题型适配器：

~~~sh
LOOM_ROOT=/path/to/campaign
LOOM_CORE=$LOOM_ROOT/engine/core
LOOM_ADAPTER=$LOOM_ROOT/engine/adapters/01-bugfix   # 可替换为任意 01–10 适配器

LOOM_MODEL=${LOOM_MODEL:-<model-id>}
LOOM_MODEL_URL=${LOOM_MODEL_URL:-https://api.example.com/v1}
LOOM_MODEL_KEY=${LOOM_MODEL_KEY:-<api-key>}
LOOM_CLI=$LOOM_ROOT/bin/claude                      # Agent harness（Claude Code CLI）
LOOM_DOCKER_HOST=unix:///var/run/docker-loom.sock
~~~

### 3. 输入超集 Docker 到端到端导出任务

导入超集镜像、为仓库开线并启动调度器。引擎会自动完成双 Agent 候选对抗、题包封存、对照与反作弊闸门、Harbor 隔离作答与同卷复判，直至双方签字达到 `READY`，最后导出标准交付包：

~~~sh
# 加载超集 Docker 镜像并核对原料、初始化任务线
bash "$LOOM_CORE/tools/load_superset.sh" <repo_id>
bash "$LOOM_CORE/tools/new_line.sh" <repo_id>

# 启动调度器推进多轮对抗合成与验收，直至输出 READY
. "$LOOM_CORE/tools/env.sh"
python3 -IB "$LOOM_CORE/tools/loomd.py" --max-agents 4

# 导出包含 task.tar、image.tar.gz、rollout/ 与 SHA256SUMS 的完整任务包
python3 -IB tools/p19_delivery.py export "$SIGNED_DIR" \
  --receipt "$RECEIPT" --output-root "$DIST_DIR" --proof "$PROOF_DIR"
~~~

完整的角色隔离、离线基座校验与批量生产部署说明见[接入说明](docs/SETUP.zh-CN.md)与[站点部署规范](docs/P19-WORKSPACE.md#部署)。

[↑ 返回目录](#目录)

## 完整影片

[![LOOM 完整介绍影片：从 Repo2Env 超集环境出发，以 gorilla/handlers 为例拆解双 Agent 五阶段统一基建、十类任务适配与 Harbor 一键复判。](docs/media/story-poster-zh.jpg)](docs/media/story-zh.mp4?raw=true)

[完整影片 · 1 分 16 秒](docs/media/story-zh.mp4?raw=true) · [字幕（VTT）](docs/media/story-zh.vtt) · [25 秒宣传短片](docs/media/overview-zh.mp4?raw=true) · [22 秒工作流动画](docs/media/workflow-zh.mp4?raw=true) · [中英文宣传素材](docs/media/README.md)

从 Repo2Env 超集镜像与真实仓库 `gorilla/handlers` 出发，依次拆解为什么需要通用基建、双 Agent 如何推进五阶段与退修闭环、统一基建如何通过轻量适配器扩展出十类编程任务，以及 Harbor 任务包如何实现四层隔离与一键复跑。

[↑ 返回目录](#目录)

## 引用

如果 LOOM 对你的研究有帮助，欢迎[引用本项目](CITATION.cff)（技术报告 arXiv 链接发布后将同步更新）：

~~~bibtex
@misc{newmoonai2026loom,
  author  = {{NewMoon AI}},
  title   = {{LOOM}},
  year    = {2026},
  version = {0.1.0},
  url     = {https://github.com/newmoon-ai/loom}
}
~~~

## 联系我们

如有合作、数据使用或问题反馈，欢迎通过以下方式联系 **NewMoon AI**：

- 邮箱：<hello@newmoonai.org>
- 官网：<https://newmoonai.org>
- GitHub：<https://github.com/newmoon-ai>
- Hugging Face：<https://huggingface.co/newmoon-ai>
- X：[@newmoon_ai](https://x.com/newmoon_ai)

## MIT 许可

LOOM 代码采用 [MIT 许可](LICENSE)。任务涉及的上游仓库代码、依赖、容器镜像、模型输出轨迹与品牌视觉资产分别适用各自条款。

[↑ 返回目录](#目录)
