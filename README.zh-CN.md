<p align="center">
<a href="docs/media/overview-zh.mp4?raw=true">
  <picture>
    <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="docs/media/hero-zh-dark.svg">
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/hero-zh.svg">
    <img alt="LOOM 短片。改了代码，问题修好了吗？同一组测试对照三份答卷。点击播放 28 秒配乐版。" src="docs/media/overview-zh.gif" width="100%">
  </picture>
</a>
</p>

<p align="center"><strong>Repo2Env 保存环境，LOOM 把仓库变成能验收的编程题。</strong></p>

<p align="center">
  <a href="#试跑一道题"><img src="assets/start-zh.svg" alt="构建示例" width="136" height="48"></a>&nbsp;
  <a href="#十类任务"><img src="assets/data-zh.svg" alt="实验数据" width="136" height="48"></a>
</p>

<p align="center">
  <a href="README.md" lang="en">English</a> · <strong>中文</strong> &nbsp;|&nbsp; <a href="docs/media/overview-zh.mp4?raw=true">短片&nbsp;0:28</a> · <a href="#完整影片">详解&nbsp;1:36</a> · <a href="docs/media/README.md">宣传素材</a>
</p>

客户端已经说了不接受 gzip，网关还是发回压缩内容。只修这一次请求，下一台客户端换个写法，问题又出现了。怎么判断 Agent 真的修好了？

LOOM 把故障现场做成一道题。Agent 得到题面和能离线运行的起始代码。提交后，判分器用同一组检查分别验证原代码、参考解和 Agent 的改动。你可以看到改对了什么，也能查到哪一步引入了新问题。

我们从 **542 个仓库**做出了 [**1,620 道题**](#十类任务)，覆盖缺陷修复、仓库重构、测试工程等十类工作。这里提供生成管线、可复跑的例子和汇总数据。

<details id="目录">
<summary><strong>目录</strong></summary>

- [更新](#更新)
- [试跑一道题](#试跑一道题)
  - [一道题里有什么](#一道题里有什么)
- [十类任务](#十类任务)
  - [作答与训练数据](#作答与训练数据)
- [从仓库到题目](#从仓库到题目)
  - [完整影片](#完整影片)
- [接入自己的环境](#接入自己的环境)
- [引用](#引用)
- [许可](#许可)

</details>

<details id="更新">
<summary><strong>更新</strong> · 十类任务与断网演示</summary>

- **2026/12/26**　[28 秒短片](docs/media/overview-zh.mp4?raw=true)、[工作流动画](#从仓库到题目)和[带章节的完整演示](#完整影片)上线。

- **2026/12/26**　加入[可复跑的压缩协商示例](examples/quickstart/README.zh-CN.md)、[十类任务统计](docs/data/pipelines.csv)和[按语言统计](docs/data/languages.csv)。

</details>

## 试跑一道题

在 Linux 或 macOS 上准备 Python 3.11 或更高版本。进入仓库根目录，选一个还不存在的输出目录。下面的命令只运行仓库自带的三个例子，无需 Docker、网络或模型账号。

~~~sh
python3 -IB examples/quickstart/demo.py runs/encoding
~~~

它调用 LOOM 的[封包器](tools/workspace/package.py)生成 `task.tar`，重新解包并核对内容，再运行包里的[八项行为检查](examples/quickstart/checks.py)。

| 答卷 | 通过 | 得分 |
| --- | ---: | ---: |
| [原代码](examples/quickstart/starter/choose.py) | 4/8 | 0 |
| [只处理一种请求](examples/quickstart/partial.py) | 5/8 | 0 |
| [参考解](examples/quickstart/reference.py) | 8/8 | 1 |

最小修复能识别 `gzip;q=0`，遇到 `gzip;q=0, deflate` 又选了 gzip。参考解跳过客户端拒绝的编码，继续寻找可用选项。

打开 `runs/encoding/results.json` 看每项结果。[断网容器复跑](examples/quickstart/README.zh-CN.md#在容器里复跑)得到相同的三组结果。这个教学例子单独计数，不在 1,620 道题里。

### 一道题里有什么

快速演示生成题包和对照结果。完整交付还包括可直接加载的镜像和模型的实际作答。

~~~text
<task-id>/
├── README.md                 运行方法和预期结果
├── task.json                 来源、版本、镜像和对照分数
├── SHA256SUMS                文件校验值
├── task.tar                  Harbor 题包
├── image.tar.gz              答题前的环境
└── rollout/
    └── run-001/              一次作答，后续作答另建目录
        ├── session.jsonl     对话与工具事件
        ├── submission.tar.gz 提交的工作区
        └── verify.json       各项检查和得分
~~~

`task.tar` 解开只有 `pkg/`。其中 `environment/` 只放 `Dockerfile` 和 `workspace/`。给新 Agent 作答时，只交给它 `instruction.md` 和隔离容器里的 `/workspace`。测试、参考解和历史作答留在容器外，交卷后再判分。

[题包规范](docs/RELEASE.md) · [用 Repo2Env 从真实仓库出题](https://github.com/newmoon-ai/repo2env/tree/eea949201dc8b5926367bc07319d11eb9b3fbee7/examples/bugfix/loom01)

[↑ 返回目录](#目录)

## 十类任务

同一套环境可以考不同的能力。以 `gorilla/handlers` 为例，修复题要求恢复客户端地址和压缩行为，迁移题要求替换网关中间件，测试工程题则要写出能发现回归的测试。

| 类别 | 要完成的工作 | 题数 | 交付作答 | 训练轨迹 |
| --- | --- | ---: | ---: | ---: |
| 01 缺陷修复 | 复现并修复故障，保护原有行为 | 103 | 491 | 494 |
| 02 功能开发 | 在现有代码上实现新需求 | 245 | 1,005 | 1,036 |
| 03 终端任务 | 操作工具并留下可核验的结果 | 244 | 1,056 | 1,081 |
| 04 程序重建 | 观察程序行为，交付能重新编译的源码 | 116 | 420 | 452 |
| 05 按规格建仓 | 从公开规格搭起可运行的项目 | 164 | 724 | 737 |
| 06 仓库重构 | 调整模块边界，保持外部行为 | 191 | 823 | 848 |
| 07 依赖迁移 | 替换依赖，让下游调用方继续工作 | 138 | 598 | 612 |
| 08 持续集成 | 让自动检查拦住错误改动，放行正确改动 | 130 | 470 | 499 |
| 09 测试工程 | 写出能区分正确与错误实现的测试 | 174 | 734 | 754 |
| 10 环境与构建 | 让干净环境也能构建并使用产物 | 115 | 475 | 488 |
| **合计** | **542 个来源仓库** | **1,620** | **6,796** | **7,001** |

程序重建和按规格建仓按通过比例计分。其余八类要求全部检查通过才得 1 分。可在[判分规则](tools/workspace/lanes.py)里核对。

[按题型查数据](docs/data/pipelines.csv) · [按语言查数据](docs/data/languages.csv) · [统计口径与限制](docs/STATUS.md)

<details>
<summary>按语言查看题量</summary>

Go 352 题、Ruby 294 题、Python 287 题、Rust 220 题、C 164 题、C++ 152 题、PHP 49 题、JavaScript 40 题、Java 36 题、C# 25 题。另有 1 题标记为 `native`，未归到具体语言。每道题只计一次，详见[原始分组](docs/data/languages.csv)。

</details>

### 作答与训练数据

1,294 道题各有 5 次交付作答，326 道各有 1 次。训练快照包含这 **6,796 次**作答，另有 **205 次**经过复验的作答，共 **7,001 条**。两列有重叠，不能相加。

训练快照保留了 6,605 条满分和 396 条未满分的轨迹。这个比例描述已收录的作答，不能用来估算新模型首次作答的成功率。完整镜像、生产题包和训练轨迹由数据仓单独管理。划分训练集和评测集时，把同一来源仓库及其关联变体放在同一侧。

[↑ 返回目录](#目录)

## 从仓库到题目

<a href="docs/media/workflow-zh.mp4?raw=true">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/media/system-zh-dark.svg">
    <img alt="从 Repo2Env 取回仓库，作者和评审共同固定题包。参考解、空提交与模型作答共用同一题包，独立复判后交付。" src="docs/media/system-zh.svg" width="100%">
  </picture>
</a>

[工作流短片 · 0:24](docs/media/workflow-zh.mp4?raw=true) · [重看动画](docs/media/system-zh.svg) · [查看静态图](docs/media/system-zh.svg#still)

1. **选场景。** 作者在 [Repo2Env](https://github.com/newmoon-ai/repo2env) 准备的仓库环境中复现问题或设计需求。评审检查题目能否从给定材料推导，是否与已有题重复。
2. **做成题包。** 作者准备起始工作区、题面、测试和参考解。缺少原有测试时，作者为要考的行为补写检查。
3. **用同一道题验收。** 先跑参考解和空提交，再让模型断网作答，独立复判保存的提交。作者和评审核对结果。若题包改变，更新版本后重新验证。
4. **交付。** 给通过验收的题包配上镜像、任务信息和校验文件。接收方既能加载镜像，也能从 Dockerfile 重建。

[十类适配器](adapters) · [候选和实现](docs/CONVERGENCE.md) · [验收流程](docs/P19-WORKSPACE.md)

### 完整影片

[![一份题包，三份答卷。逐项对照同一个压缩协商故障的三种解法。](docs/media/story-poster-zh.jpg)](docs/media/story-zh.mp4?raw=true)

[一份题包，三份答卷 · 1 分 36 秒](docs/media/story-zh.mp4?raw=true) · [字幕](docs/media/story-zh.vtt) · [宣传图](docs/media/poster-zh.png)

从一条请求出发，看一处修复为什么只多通过一项检查。接着打开题包，看模型作答时能看到哪些文件，以及怎样从一份提交重新判分。最后回到 1,620 道题的统计。

[↑ 返回目录](#目录)

## 接入自己的环境

在 Linux 上用一份干净的 Git 检出，先把十个适配器和执行工具准备到独立目录。需要 Git、Python 3.11 及以上版本和 [运行依赖](requirements.txt)。

~~~sh
campaign="$(mktemp -d)"
python3 -m venv "$campaign/venv"
. "$campaign/venv/bin/activate"
python -m pip install -r requirements.txt
python -IB tools/p19_stage.py "$campaign/engine"
~~~

命令会写出 `p19-station.json`，记录所用源码和文件摘要。此时还没有启动模型或提交作业。真实合成还需准备隔离的 Docker、Harbor 0.23.0、仓库环境、模型接入与本地调度配置。详见[接入说明](docs/SETUP.zh-CN.md)。

<details>
<summary>按编号查看适配器和质量要求</summary>

| 标识 | 题型说明 | 质量要求 |
| --- | --- | --- |
| `01-bugfix` | [CARD.md](adapters/01-bugfix/CARD.md) | [quality.toml](adapters/01-bugfix/quality.toml) |
| `02-feature` | [CARD.md](adapters/02-feature/CARD.md) | [quality.toml](adapters/02-feature/quality.toml) |
| `03-terminal` | [CARD.md](adapters/03-terminal/CARD.md) | [quality.toml](adapters/03-terminal/quality.toml) |
| `04-program-rebuild` | [CARD.md](adapters/04-program-rebuild/CARD.md) | [quality.toml](adapters/04-program-rebuild/quality.toml) |
| `05-spec-to-repo` | [CARD.md](adapters/05-spec-to-repo/CARD.md) | [quality.toml](adapters/05-spec-to-repo/quality.toml) |
| `06-refactor` | [CARD.md](adapters/06-refactor/CARD.md) | [quality.toml](adapters/06-refactor/quality.toml) |
| `07-migration` | [CARD.md](adapters/07-migration/CARD.md) | [quality.toml](adapters/07-migration/quality.toml) |
| `08-ci-gates` | [CARD.md](adapters/08-ci-gates/CARD.md) | [quality.toml](adapters/08-ci-gates/quality.toml) |
| `09-test-eng` | [CARD.md](adapters/09-test-eng/CARD.md) | [quality.toml](adapters/09-test-eng/quality.toml) |
| `10-env-build` | [CARD.md](adapters/10-env-build/CARD.md) | [quality.toml](adapters/10-env-build/quality.toml) |

</details>

可以把下面这段话和仓库地址一起交给接手的 Agent。

> 先读 [接入说明](docs/SETUP.zh-CN.md)，在新目录复现压缩协商示例的 4/8、5/8、8/8。再核对我提供的仓库环境与题型。用同一题包跑参考解、空提交和断网模型作答，独立复判后，按[交付格式](docs/RELEASE.md)核对文件。把通过、失败和没有实测的部分分开记录。

[↑ 返回目录](#目录)

## 引用

研究中使用 LOOM 时，欢迎[引用本项目](CITATION.cff)。

~~~bibtex
@misc{newmoonai2026loom,
  author = {{NewMoon AI}},
  title  = {{LOOM}},
  year   = {2026},
  url    = {https://github.com/newmoon-ai/loom}
}
~~~

## 许可

LOOM 代码采用 [Apache 2.0 许可](LICENSE)。上游代码、依赖、镜像以及模型输出分别适用各自的条款。[导航按钮](assets/LICENSE-Repo2Env)沿用 Repo2Env 的 MIT 许可。详见 [NOTICE](NOTICE)。

[↑ 返回目录](#目录)
