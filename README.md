<p align="center">
<a href="docs/media/overview-en.mp4?raw=true">
  <picture>
    <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="docs/media/hero-en-dark.svg">
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/hero-en.svg">
    <img alt="LOOM. Does the fix hold on the next request? Click for the 28-second film with sound." src="docs/media/overview-en.gif" width="100%">
  </picture>
</a>
</p>

<p align="center"><strong>Repo2Env saves environments. LOOM turns repositories into coding tasks you can grade.</strong></p>

<p align="center">
  <a href="#try-a-task"><img src="assets/start-en.svg" alt="Try it now" width="136" height="48"></a>&nbsp;
  <a href="#ten-task-types"><img src="assets/data-en.svg" alt="View data" width="136" height="48"></a>
</p>

<p align="center">
  <strong>English</strong> · <a href="README.zh-CN.md" lang="zh-CN">中文</a> &nbsp;|&nbsp; <a href="docs/media/overview-en.mp4?raw=true">Film&nbsp;0:28</a> · <a href="#full-walkthrough">Walkthrough&nbsp;1:36</a> · <a href="docs/media/README.md">Media kit</a>
</p>

A client refuses gzip. The gateway sends it anyway. An agent fixes the reported request, but the next client sends a slightly different header and hits the same bug. How do you know the fix holds?

LOOM turns the incident into a runnable task. The agent gets the problem and a working copy of the code in an offline environment. After submission, the verifier checks the original code, a reference solution and the agent's changes against the same tests. You can see which behaviors improved and which regressed.

We built [**1,620 tasks**](#ten-task-types) from **542 repositories**, spanning ten kinds of software engineering work. This repository contains the pipeline, a runnable example and aggregate results.

<details id="contents">
<summary><strong>Contents</strong></summary>

- [Updates](#updates)
- [Try a task](#try-a-task)
  - [Inside a task](#inside-a-task)
- [Ten task types](#ten-task-types)
  - [Agent runs and training data](#agent-runs-and-training-data)
- [From repository to task](#from-repository-to-task)
  - [Full walkthrough](#full-walkthrough)
- [Use your own environment](#use-your-own-environment)
- [Citation](#citation)
- [License](#license)

</details>

<details id="updates">
<summary><strong>Updates</strong> · Ten task types and an offline example</summary>

- **2026/12/26**　Watch the [28-second film](docs/media/overview-en.mp4?raw=true), the [workflow animation](#from-repository-to-task) or the [full walkthrough](#full-walkthrough).

- **2026/12/26**　Added a [reproducible compression example](examples/quickstart/README.md) and results by [task type](docs/data/pipelines.csv) and [language](docs/data/languages.csv).

</details>

## Try a task

Use Python 3.11 or later on Linux or macOS. From the repository root, choose a new output directory. This command runs only the three bundled examples. It needs no Docker, network access or model account.

~~~sh
python3 -IB examples/quickstart/demo.py runs/encoding
~~~

LOOM's [packager](tools/workspace/package.py) builds `task.tar`, unpacks it, checks the contents and runs the [eight behavioral checks](examples/quickstart/checks.py) in the archive.

| Submission | Checks passed | Reward |
| --- | ---: | ---: |
| [Original code](examples/quickstart/starter/choose.py) | 4/8 | 0 |
| [Fix one literal header](examples/quickstart/partial.py) | 5/8 | 0 |
| [Reference solution](examples/quickstart/reference.py) | 8/8 | 1 |

The narrow fix handles `gzip;q=0`. Give it `gzip;q=0, deflate` and it picks gzip again. The reference skips the refused encoding and finds the next acceptable one.

See `runs/encoding/results.json` for each outcome. [Replaying in offline containers](examples/quickstart/README.md#replay-in-containers) gave the same three results. This teaching example sits outside the 1,620-task collection.

### Inside a task

The quickstart produces a task archive and control results. A full delivery also includes a ready-to-load image and actual agent runs.

~~~text
<task-id>/
├── README.md                 How to run and what to expect
├── task.json                 Source, version, image and controls
├── SHA256SUMS                File checksums
├── task.tar                  Harbor task
├── image.tar.gz              Starting environment
└── rollout/
    └── run-001/              One directory per attempt
        ├── session.jsonl     Conversation and tool events
        ├── submission.tar.gz Submitted workspace
        └── verify.json       Test outcomes and score
~~~

`task.tar` contains a single `pkg/` directory. Its `environment/` holds just `Dockerfile` and `workspace/`. Give the agent only `instruction.md` and the isolated `/workspace`. Keep tests, solutions and past runs outside the solver container. Grade after submission.

[Package specification](docs/RELEASE.md) · [Generate a bugfix task with Repo2Env](https://github.com/newmoon-ai/repo2env/tree/eea949201dc8b5926367bc07319d11eb9b3fbee7/examples/bugfix/loom01)

[↑ Contents](#contents)

## Ten task types

One environment supports different kinds of work. For `gorilla/handlers`, one task asks the agent to fix client address and compression behavior. Another asks it to migrate gateway middleware. A third asks for tests that catch regressions.

| Task type | What the agent does | Tasks | Delivered runs | Training sessions |
| --- | --- | ---: | ---: | ---: |
| 01 Bug fix | Reproduce and fix a fault while preserving existing behavior | 103 | 491 | 494 |
| 02 Feature | Add a capability to an existing codebase | 245 | 1,005 | 1,036 |
| 03 Terminal | Operate tools and leave verifiable results | 244 | 1,056 | 1,081 |
| 04 Program reconstruction | Observe a program and deliver buildable source | 116 | 420 | 452 |
| 05 Spec to repository | Build a working project from a public specification | 164 | 724 | 737 |
| 06 Refactoring | Change module boundaries while preserving behavior | 191 | 823 | 848 |
| 07 Dependency migration | Replace a dependency and keep callers working | 138 | 598 | 612 |
| 08 Continuous integration | Block faulty changes and admit valid ones | 130 | 470 | 499 |
| 09 Test engineering | Write tests that distinguish good and faulty implementations | 174 | 734 | 754 |
| 10 Environment and build | Make a clean build work and use its output | 115 | 475 | 488 |
| **Total** | **542 source repositories** | **1,620** | **6,796** | **7,001** |

Program reconstruction and spec-to-repository tasks score the fraction of checks passed. The other eight types award 1 only when all checks pass. See the [scoring rules](tools/workspace/lanes.py).

[Results by task type](docs/data/pipelines.csv) · [Results by language](docs/data/languages.csv) · [Methods and limitations](docs/STATUS.md)

<details>
<summary>Browse task counts by language</summary>

Go 352, Ruby 294, Python 287, Rust 220, C 164, C++ 152, PHP 49, JavaScript 40, Java 36 and C# 25. One additional task carries the label `native` without a specific language. The [source groups](docs/data/languages.csv) count each task once.

</details>

### Agent runs and training data

1,294 tasks have five delivered runs each. The other 326 have one each. The training snapshot includes these **6,796 runs** and **205 additional reverified runs**, for **7,001 sessions**. The two columns overlap.

The snapshot retains 6,605 full scores and 396 other outcomes. This describes the collected runs and cannot estimate a new model's first-attempt success rate. We store production archives, images and training traces separately. Keep every task from the same source repository and its related variants on one side of a train/evaluation split.

[↑ Contents](#contents)

## From repository to task

<a href="docs/media/workflow-en.mp4?raw=true">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/media/system-en-dark.svg">
    <img alt="A Repo2Env environment becomes a frozen task. Run the controls, collect an offline submission, then regrade it independently before delivery." src="docs/media/system-en.svg" width="100%">
  </picture>
</a>

[Workflow film · 0:24](docs/media/workflow-en.mp4?raw=true) · [Replay diagram](docs/media/system-en.svg) · [Still diagram](docs/media/system-en.svg#still)

1. **Find a scenario.** The author reproduces a fault or designs a change in a [Repo2Env](https://github.com/newmoon-ai/repo2env) environment. A reviewer checks whether the supplied materials support the task and whether it duplicates existing work.
2. **Build the task.** The author prepares a starter workspace, instructions, checks and a reference solution. When upstream tests are missing, the author writes tests for the behavior at issue.
3. **Check the same archive.** Run the reference and the unchanged starter, collect an offline agent attempt and independently regrade its submission. The author and reviewer check the evidence. A changed archive gets a new version and fresh validation.
4. **Deliver.** Package the verified task with its image, metadata and checksums. A recipient can load the image or rebuild it from the Dockerfile.

[Adapters](adapters) · [Author and reviewer workflow](docs/CONVERGENCE.md) · [Validation steps](docs/P19-WORKSPACE.md)

### Full walkthrough

[![One task, three submissions. Compare each verdict for the compression example.](docs/media/story-poster-en.jpg)](docs/media/story-en.mp4?raw=true)

[One task, three submissions · 1 min 36 s](docs/media/story-en.mp4?raw=true) · [Captions](docs/media/story-en.vtt) · [Poster](docs/media/poster-en.png)

Follow a request through a patch that passes just one more check. Open the package, see what the agent can access, then regrade a saved submission. The last chapter explains how we counted 1,620 tasks.

[↑ Contents](#contents)

## Use your own environment

Start from a clean Git checkout on Linux. Stage all ten adapters and the execution tools into a separate directory. This step uses Git, Python 3.11 or later and the [runtime dependencies](requirements.txt).

~~~sh
campaign="$(mktemp -d)"
python3 -m venv "$campaign/venv"
. "$campaign/venv/bin/activate"
python -m pip install -r requirements.txt
python -IB tools/p19_stage.py "$campaign/engine"
~~~

The command records the source revision and file hashes in `p19-station.json`. It starts no jobs and calls no models. For live synthesis you also need an isolated Docker host, Harbor 0.23.0, a repository environment, model access and local scheduling configuration. See the [setup guide](docs/SETUP.md).

<details>
<summary>Browse the ten adapters and their checks</summary>

| Adapter | Task design | Quality checks |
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

Give an agent the repository URL and the following starting point.

> Read the [setup guide](docs/SETUP.md). Reproduce the 4/8, 5/8 and 8/8 outcomes in a new directory. Check the supplied repository environment and task type. Run the reference, unchanged starter and offline agent on the same task. Regrade the saved submission independently and check the [delivery files](docs/RELEASE.md). Report what passed, what failed and what was left untested.

[↑ Contents](#contents)

## Citation

If you use LOOM in your research, please [cite the software](CITATION.cff).

~~~bibtex
@misc{newmoonai2026loom,
  author = {{NewMoon AI}},
  title  = {{LOOM}},
  year   = {2026},
  url    = {https://github.com/newmoon-ai/loom}
}
~~~

## License

LOOM uses the [Apache 2.0 license](LICENSE). Upstream code, dependencies, images and model outputs retain their own terms. The [navigation buttons](assets/LICENSE-Repo2Env) come from Repo2Env under the MIT license. See [NOTICE](NOTICE).

[↑ Back to contents](#contents)
