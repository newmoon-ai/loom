<p align="center">
  <a href="#try-a-task">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/media/hero-en-dark.svg">
      <img alt="LOOM · Coding task synthesis and evaluation" src="docs/media/hero-en.svg" width="520">
    </picture>
  </a>
</p>

<p align="center">
  <strong>English</strong> · <a href="README.zh-CN.md" lang="zh-CN">中文</a> &nbsp;|&nbsp; <a href="#from-repository-to-task">Workflow</a> · <a href="#ten-task-types">Task types</a> · <a href="#inside-a-task">Delivery layout</a>
</p>

**LOOM turns runnable repositories into ten types of coding tasks with a shared grading and replay workflow.** An author agent designs a task. A reviewer agent looks for counterexamples to the design and tests. A solver works in isolation. Evaluators can grade the saved submission again in a fresh environment.

[Code v0.1.0](CHANGELOG.md) · [542 repositories](docs/STATUS.md) · [1,620 tasks](#ten-task-types) · [7,001 attempts](#agent-runs-and-training-data)

- **[Try a task](#try-a-task)** · Package one example and grade three prepared answers offline with Python 3.11+ on Linux or macOS. No Docker, network or API key needed.
- **[Use your own repository](#use-your-own-environment)** · [Stage the engine](#stage-the-engine) with Linux, Git, Python 3.11+ and PyYAML. [Generation](#generate-a-task) also needs a verified environment, Docker, Harbor, models and a configured station.
- **[Get the data](#get-the-data)** · Replay one task or read the training traces on [Hugging Face](https://huggingface.co/datasets/newmoon-ai/loom). The training example needs Python 3.10+ and `huggingface_hub`.

<details id="contents">
<summary><strong>Contents</strong></summary>

- [Updates](#updates)
- [Try a task](#try-a-task) · [Use your own environment](#use-your-own-environment) · [Get the data](#get-the-data)
- [From repository to task](#from-repository-to-task)
  - [Adversarial review by two agents](#adversarial-review-by-two-agents)
  - [Execution and independent replay](#execution-and-independent-replay)
- [Shared infrastructure and task adapters](#shared-infrastructure-and-task-adapters)
- [Ten task types](#ten-task-types) · [Agent runs and training data](#agent-runs-and-training-data)
- [Inside a task](#inside-a-task) · [Full walkthrough](#full-walkthrough)
- [Citation](#citation) · [License](#license)

</details>

<details id="updates">
<summary><strong>Updates</strong></summary>

- **2026/12/29**　[Code v0.1.0](CHANGELOG.md) adds a bilingual first run, mobile diagrams and instructions for [design review](#adversarial-review-by-two-agents), replay and [checking the public indexes](docs/STATUS.md#public-indexes).
- **2026/12/27**　New diagrams show [shared infrastructure](#shared-infrastructure-and-task-adapters) and [revision paths](#from-repository-to-task). The [delivery tree](#inside-a-task) now shows what is inside the task and submission archives.
- **2026/12/26**　Added an [offline example](#try-a-task), [films and posters](docs/media/README.md) and results by [task type](docs/data/pipelines.csv) and [language](docs/data/languages.csv).

</details>

## Try a task

For a first run, get the tagged source. Skip this step if you already have the checkout.

~~~sh
git clone --branch v0.1.0 --depth 1 https://github.com/newmoon-ai/loom.git
cd loom
~~~

Run from the repository root with Python 3.11+ and a new output directory. The demo uses the standard library to **package, unpack and grade three prepared answers** to a compression negotiation task. It executes trusted example code on the host. Keep untrusted submissions out of this demo. See [Generate a task](#generate-a-task) for live authoring and solving.

~~~sh
python3 -IB examples/quickstart/demo.py runs/encoding
~~~

On Linux amd64 with Python 3.12.3, three runs took **about 0.55 seconds each**. The two output files totaled **about 42 KB**, excluding the checkout and Python.

LOOM's [packager](tools/workspace/package.py) builds `runs/encoding/task.tar`, unpacks it, checks the contents and runs the [eight behavioral checks](examples/quickstart/checks.py) in the archive.

| Submission | Checks passed | Reward |
| --- | ---: | ---: |
| [Original code](examples/quickstart/starter/choose.py) | 4/8 | 0 |
| [Fix one literal header](examples/quickstart/partial.py) | 5/8 | 0 |
| [Reference solution](examples/quickstart/reference.py) | 8/8 | 1 |

The narrow fix handles `gzip;q=0`. Give it `gzip;q=0, deflate` and it picks gzip again. The reference skips the refused encoding and finds the next acceptable one.

See `runs/encoding/results.json` for each outcome. Replaying in offline containers gave the same three results. This teaching example sits outside the 1,620-task collection.

**Want isolation?** [Container replay](examples/quickstart/README.md#replay-in-containers) needs Linux amd64 Docker, BuildKit and the pinned Python base. The [two Harbor controls](examples/quickstart/README.md#compare-with-harbor) also require Compose v2 and Harbor 0.23.0. Fetching the base may require a network connection. Neither replay needs model access.

## Use your own environment

### Stage the engine

Use a clean **Git clone** of LOOM on Linux with Python 3.11+, `venv` and `pip`. Run from the repository root. The offline demo works from a ZIP. Staging reads the Git index and needs a clone. Install [PyYAML](requirements.txt) from a package index or a local wheel cache.

~~~sh
campaign="$(mktemp -d)" || exit 1
python3 -m venv "$campaign/venv"
. "$campaign/venv/bin/activate"
python -m pip install -r requirements.txt
python -IB tools/p19_stage.py "$campaign/engine"
~~~

Check `$campaign/engine/p19-station.json` for the source revision and file hashes. The engine now contains ten task adapters. Staging starts no jobs and calls no models. One staging run took about 1.1 seconds and used 8.7 MiB for the engine, excluding virtual environment setup and dependency installation. [Verify the staged files](docs/SETUP.md#stage-the-engine).

### Generate a task

For a new task, configure the [`P19-checkpoint` station](docs/SETUP.md#plan-a-live-run) before opening a line of work.

1. **Import a verified environment.** Start with [Repo2Env](https://huggingface.co/datasets/newmoon-ai/repo2env). The station importer must record the source, matching image, Dockerfile, handbook, startup and intake evidence. A Git URL or an image alone lacks these records.
2. **Prepare execution and roles.** Use an isolated Linux amd64 host with Docker BuildKit, Compose v2, Harbor 0.23.0 and the [pinned toolchains](tools/workspace/toolchains.py). Configure separate author and reviewer sessions, a trusted CLI and the isolated [DeepSeek V4.1 Flash solver](tools/workspace/runner.py) with reasoning effort set to `max`. The operator supplies model access, role isolation, private storage and a dispatcher per queue.
3. **Start from one [task type](#ten-task-types).** With the [station configuration](docs/P19-WORKSPACE.md#部署) and intake in place, [`new_line.sh`](core/tools/new_line.sh) validates the input and prepares the first prompt. [`loomd.py`](core/tools/loomd.py) schedules the rounds. Follow the [workflow](#from-repository-to-task) through to [receiver verification](docs/RELEASE.md).

Follow [gorilla/handlers in Repo2Env](https://huggingface.co/datasets/newmoon-ai/repo2env#try-gorilla-handlers) to its [LOOM task card](https://huggingface.co/datasets/newmoon-ai/loom/blob/main/01-缺陷修复/p19-01-gorilla__handlers/task.json). The card records the source as `upstream_commit` and the solver's starting point as `workspace_commit`. See the [environment template](core/loom.env.example) for station settings.

## Get the data

[Hugging Face](https://huggingface.co/datasets/newmoon-ai/loom) · [Task index](https://huggingface.co/datasets/newmoon-ai/loom/resolve/03620466c2031df748119e332cb8ea3cbc83cf88/index/tasks.csv) · [Run index](https://huggingface.co/datasets/newmoon-ai/loom/resolve/03620466c2031df748119e332cb8ea3cbc83cf88/index/rollouts.csv) · [File sizes and checksums](https://huggingface.co/datasets/newmoon-ai/loom/resolve/03620466c2031df748119e332cb8ea3cbc83cf88/index/files.csv)

- **Reproduce a score.** Start with [the gorilla/handlers bug fix](https://huggingface.co/datasets/newmoon-ai/loom/tree/main/01-缺陷修复/p19-01-gorilla__handlers) (about 323 MB to download). Follow the [replay instructions](https://huggingface.co/datasets/newmoon-ai/loom#replay-a-bug-fix) on an isolated Docker host with Harbor. Use that task’s `image.tar.gz` and `task.tar`. LOOM prepares a new starting workspace from the upstream environment.
- **Train on runs.** [Read one shard](https://huggingface.co/datasets/newmoon-ai/loom#read-one-training-shard) without Docker or a model. The ten compressed shards total about **934 MB** before indexes. The [7,001 sessions](#agent-runs-and-training-data) overlap with the task directories. Count each attempt once.

All task directories together occupy about **797.5 GB** before loading Docker layers or unpacking archives. Keep solutions, hidden tests and recorded answers separate from a solver’s inputs.

## From repository to task

**Start with a repository environment and a task type. The author proposes the actual assignment in the candidate round.** LOOM checks the source revision, image identity, startup record and handbook, then gives the author the repository brief and task requirements. The author and reviewer work in separate sessions throughout design and acceptance. A third, isolated session gives the solver just the instructions and starting environment.

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="docs/media/rounds-en-mobile-dark.svg">
  <source media="(max-width: 600px)" srcset="docs/media/rounds-en-mobile.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/rounds-en-dark.svg">
  <img alt="The author proposes a task and the reviewer challenges it. After design approval, the reviewer permits one frozen archive. Controls, an isolated solve, replay and both signatures precede receiver checks and export. A design flaw returns to the proposal. A changed archive needs approval and new measurements." src="docs/media/rounds-en.svg" width="100%">
</picture>

[Open the diagram](docs/media/rounds-en.svg) · [Still image](docs/media/rounds-en.svg#still) · [Dark version](docs/media/rounds-en-dark.svg)

**Follow the two handoffs.** A final `CONVERGED` sends the approved design to the author for implementation. `READY` means both signatures and the trial evidence have been checked. Export and receiver checks still follow. Dashed arrows show where revisions resume. A solver can get the answer wrong and still receive a valid score.

### Adversarial review by two agents

**When is a design ready?** The author probes a real use case and proposes a task and a way to judge it. The reviewer independently looks for the simplest correct solution. If the starter already does most of the work, the author can choose a more substantial problem. A valid shortcut should earn credit.

New P19 tasks go through at least two design rounds by default. After first-round agreement the pair checks the assumption they are least sure of. If the first review requests changes, the revision counts as round two. Unresolved questions can lead to a third round or more. After six rounds without agreement, the scheduler pauses for an operator decision by default. See the [scheduling rules](docs/P19-WORKSPACE.md#候选阶段的第二轮) and [design examples](docs/P19-DIRECTIONS.zh-CN.md) (in Chinese).

**The verifier also has to pass scrutiny.** The author prepares the instructions, starter, tests and reference solution, then freezes the archive and rebuilds from it. The reviewer derives expected behavior from the public requirements and challenges both the reference and the checks.

Consider a migration that must remove an old dependency. The reviewer can change only the version declaration, leave a call to the old API and check that this incomplete fix loses credit. Then they can try a valid implementation with a different internal structure and check that it earns full credit. These probes test both false acceptance and false rejection.

### Execution and independent replay

1. **Approve one version.** Once the reviewer grants `TRIAL` for one archive, Harbor runs the reference solution and the unchanged starter on the same archive. The reference must score 1 and the unchanged starter must score 0.
2. **Collect one real attempt.** The solver works in an offline container. LOOM captures the session and submission, then grades **the same submitted files** in a fresh environment without another model call. Every check and the overall score must agree.
3. **Obtain both signatures.** Each agent connects the observed results to the instructions or public files they name. Every failure needs an individual explanation. Unsupported requirements, an incorrect reference, a rejected valid answer or full credit for missing core behavior require revision.
4. **Verify delivery.** After sign-off, LOOM checks provenance and overlap between related tasks. The receiver verifies the rebuild and image load and rechecks the submission and both controls. The exporter adds the image, instructions for recipients, task card and checksums.

**Where does a revision resume?** During design, `REVISE` sends the proposal back to its author under the same task ID. A change to the instructions, tests or environment requires a new frozen version, approval and measurements. Clarifications to review notes can reuse the recorded run.

<details>
<summary>Follow the execution path in the code</summary>

| Stage | Entry points and decisions |
| --- | --- |
| Intake and scheduling | [`new_line.sh`](core/tools/new_line.sh) calls [`p19_input.py`](core/tools/p19_input.py) to verify inputs and prepares the first prompt. [`loomd.py`](core/tools/loomd.py) dispatches work according to the current round and verdict. |
| Design iterations | The [author](core/tools/cand_round.sh) and [reviewer](core/tools/review_round.sh) get [role-specific prompts](tools/workspace/prompt.py). [Settlement](core/tools/settle_verdict.sh) records the verdict. The [composer](core/tools/compose_round.py) prepares either a follow-up review round or the first implementation round. |
| Freeze and approve | [`p19_author.py`](tools/p19_author.py) calls [`package.prepare`](tools/workspace/package.py) to package, rebuild and record digests. [`workspace_coordinator.py`](tools/workspace_coordinator.py) checks the design and archive. The reviewer's `TRIAL` applies only to this version. |
| Run and replay | [`trial.run`](tools/workspace/trial.py) performs both controls and calls [`runner.single`](tools/workspace/runner.py) to solve, capture and regrade. `compare` checks the archive and submission identities, individual results and score. |
| Accept and export | [`evidence.final`](tools/workspace/evidence.py) validates separate sessions, initial approval and both signatures. After `READY`, [`p19_emit.py`](tools/p19_emit.py) stores the signed archive and the three files from the first attempt. [`p19_receive.py`](tools/p19_receive.py) records receiver evidence and [`release.export`](tools/workspace/release.py) builds the v2 delivery. |

The current `P19-checkpoint` path measures the task during implementation. After `READY` the [scheduler](core/tools/loomd.py) skips the legacy Harbor solve stage. [Additional independent attempts](tools/p19_rollout_set.py) are collected separately.

</details>

[↑ Contents](#contents)

## Shared infrastructure and task adapters

[Repo2Env](https://huggingface.co/datasets/newmoon-ai/repo2env) supplies a repository environment with source code, a toolchain and a handbook. The author can isolate a subsystem, introduce a fault or write new tests and fixtures. A repository with no existing tests can still support a task with observable outcomes.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/system-en-dark.svg">
  <img alt="A repository environment and a task adapter feed one workflow for authoring, review, isolated execution and replay. It produces a runnable task and a record of each attempt." src="docs/media/system-en.svg" width="100%">
</picture>

- **Shared infrastructure** tracks provenance, role sessions, versions, containers and execution records. Each score is tied to a specific task archive, submission and set of check results.
- **The adapter** specifies what the solver sees, what it must deliver and how the score is computed. A reconstruction task lets the solver observe a program, then removes it and builds the submitted source. A specification task starts from a public contract and tests the new project through a separate client.
- **The task verifier** decides what to run and what to observe. In the default template, [`checks.py`](tools/workspace/template/tests/checks.py) defines behavioral checks and [`judge.py`](tools/workspace/template/tests/judge.py) reports their outcomes. The evaluator can validate check names, statuses and scores across programming languages.

Consider three assignments in the same HTTP middleware repository.

| Assignment | Submission | Evidence of success |
| --- | --- | --- |
| Fix proxy header handling | A code patch | Replay requests and check client addresses and existing behavior. |
| Migrate to a new middleware API | The migrated code | Remove the old dependency, rebuild a downstream client and make a request. |
| Add regression tests | A test suite | Accept valid implementations, including equivalent rewrites, and reject a faulty one. |

In the third assignment, **the tests are the submission**. A suite with no meaningful assertions can pass on a correct implementation. Running it against a faulty implementation reveals what it can detect.

<details>
<summary>How the runtime gets its task rules</summary>

[`p19_stage.py`](tools/p19_stage.py) prepares a separate engine directory. [`profile.py`](tools/workspace/profile.py) reads the task type, subtypes and scoring mode from each [`ADAPTER.toml`](adapters). It combines the [shared design policy](tools/workspace/design.md), [task-specific guidance](tools/workspace/lanes.json) and [implementation requirements](tools/workspace/implementation.md) into prompts and checks for each stage. The author may write the entire test suite. There is no minimum number of upstream tests.

The default template calls `checks.evaluate(run, check)`. Each task uses `run` to execute programs as an unprivileged user and `check` to record an observed outcome. The verifier writes the individual results to `ctrf.json` and the score to `reward.txt`. The runner recomputes the score using the task type and checks that both agree.

For test engineering, the adapter asks for tests that distinguish good implementations from faulty ones. The author chooses the variants, exercises them and encodes the expected behavior in the verifier. The reviewer challenges those choices. The engine can check consistency between execution records and scores. The two agents still have to establish that the checks measure what the task asks for.

**To adapt another kind of task, start with an observable result.** Specify the visible materials and deliverable in the [task guidance](tools/workspace/lanes.json), write checks with the [verifier template](tools/workspace/template/tests) and confirm the [scoring mode](tools/workspace/lanes.py) and [package constraints](tools/workspace/package.py). This release supports ten task types. A new category also requires corresponding changes to intake, scheduling and validation.

</details>

## Ten task types

Each task freezes its own checks and fixtures. The table preserves the [2026/12/26 delivery snapshot](docs/STATUS.md). The last column matches the [public run index](docs/STATUS.md#public-indexes). The two run counts overlap.

| Task type | What the verifier checks | Tasks | Original runs | Public attempts |
| --- | --- | ---: | ---: | ---: |
| 01 Bug fix | Reproduce the fault, verify the fix and check for regressions. | 103 | 491 | 494 |
| 02 Feature | Exercise the public API, error handling and compatibility with existing callers. | 245 | 1,005 | 1,036 |
| 03 Terminal | Restore the files in a fresh environment and inspect the artifacts and final state. | 244 | 1,056 | 1,081 |
| 04 Program reconstruction | Remove the original executable, compile the submission and compare its behavior. | 116 | 420 | 452 |
| 05 Spec to repository | Install, import or link the new implementation from a separate client and exercise the public contract. | 164 | 724 | 737 |
| 06 Refactoring | Verify the new dependency boundary and confirm existing client behavior. | 191 | 823 | 848 |
| 07 Dependency migration | Remove the old dependency, rebuild and compare results on the same inputs. | 138 | 598 | 612 |
| 08 Continuous integration | Run valid and faulty changes through the submitted checks and inspect decisions and reports. | 130 | 470 | 499 |
| 09 Test engineering | Run the submitted suite against fixed variants to accept equivalent behavior and detect faults. | 174 | 734 | 754 |
| 10 Environment and build | Build in clean copies and use the resulting artifact from a downstream application. | 115 | 475 | 488 |
| **Total** | **542 source repositories** | **1,620** | **6,796** | **7,001** |

**Six passes out of eight can mean two different scores.** Program reconstruction and spec-to-repository tasks award 0.75 for this result. The other eight types require all checks to pass, so six passes earn 0. Both modes retain the individual outcomes. See the [score calculation](tools/workspace/lanes.py) and [result validation](tools/workspace/runner.py).

[Results by task type](docs/data/pipelines.csv) · [Results by language](docs/data/languages.csv) · [Methods and limitations](docs/STATUS.md)

<details>
<summary>Find the adapter, design rules and scoring mode for each task type</summary>

The [workspace profile](tools/workspace/profile.py) reads each adapter's type, subtypes and scoring mode. It incorporates the linked design rules into the role prompts and applies shared candidate and acceptance checks.

| Adapter | Source config | Design rules | Scoring |
| --- | --- | --- | --- |
| `01-bugfix` | [ADAPTER.toml](adapters/01-bugfix/ADAPTER.toml) | [Bug fix](tools/workspace/lanes.json#L2-L5) | `binary` |
| `02-feature` | [ADAPTER.toml](adapters/02-feature/ADAPTER.toml) | [Feature](tools/workspace/lanes.json#L6-L9) | `binary` |
| `03-terminal` | [ADAPTER.toml](adapters/03-terminal/ADAPTER.toml) | [Terminal](tools/workspace/lanes.json#L10-L13) | `binary` |
| `04-program-rebuild` | [ADAPTER.toml](adapters/04-program-rebuild/ADAPTER.toml) | [Program reconstruction](tools/workspace/lanes.json#L14-L17) | `ratio` |
| `05-spec-to-repo` | [ADAPTER.toml](adapters/05-spec-to-repo/ADAPTER.toml) | [Spec to repository](tools/workspace/lanes.json#L18-L21) | `ratio` |
| `06-refactor` | [ADAPTER.toml](adapters/06-refactor/ADAPTER.toml) | [Refactoring](tools/workspace/lanes.json#L22-L25) | `binary` |
| `07-migration` | [ADAPTER.toml](adapters/07-migration/ADAPTER.toml) | [Dependency migration](tools/workspace/lanes.json#L26-L29) | `binary` |
| `08-ci-gates` | [ADAPTER.toml](adapters/08-ci-gates/ADAPTER.toml) | [Continuous integration](tools/workspace/lanes.json#L30-L33) | `binary` |
| `09-test-eng` | [ADAPTER.toml](adapters/09-test-eng/ADAPTER.toml) | [Test engineering](tools/workspace/lanes.json#L34-L37) | `binary` |
| `10-env-build` | [ADAPTER.toml](adapters/10-env-build/ADAPTER.toml) | [Environment and build](tools/workspace/lanes.json#L38-L41) | `binary` |

</details>

<details>
<summary>Browse task counts by language</summary>

Go 352, Ruby 294, Python 287, Rust 220, C 164, C++ 152, PHP 49, JavaScript 40, Java 36 and C# 25. One additional task carries the label `native` without a specific language. The [source groups](docs/data/languages.csv) count each task once.

</details>

### Agent runs and training data

On December 26, the delivery directories held five attempts for 1,294 tasks and one for 326 tasks, totaling **6,796 runs**. Another **205 reverified runs** brought the total to **7,001 sessions**.

The public release places the extra 205 attempts alongside their tasks. Each task now has one to five attempts. Each run has a [session, submission and score](docs/NATIVE-SESSIONS.md). In 13 public sessions, temporary communication tokens in tool output were replaced and checksums updated. The task directory and training shard contain identical copies of each public session.

The snapshot retains 6,605 full scores and 396 other outcomes. This describes the collected runs and cannot estimate a new model's first-attempt success rate. We store production archives, images and training traces separately. Keep every task from the same source repository and its related variants on one side of a train/evaluation split.

[↑ Contents](#contents)

## Inside a task

Each attempt adds three files to a shared task and image, giving **8 files** for one run and **20 files** for five. Runs with subagents also preserve their separate logs. The tree expands the task and submission archives for illustration. Both stay intact on disk.

~~~text
<task-id>/
├── README.md                      How to load, rebuild and replay
├── task.json                      Source, version, image ID and control scores
├── SHA256SUMS                     Checksums for both archives and every run
├── task.tar                       Harbor task archive
│   └── pkg/                       Single archive root
│       ├── task.toml              Runtime limits, grading settings and image tag
│       ├── instruction.md         Instructions shown to the solver
│       ├── environment/           Docker build context
│       │   ├── Dockerfile         Rebuild from the pinned base
│       │   └── workspace/         Initial contents of /workspace
│       ├── tests/                 Private checks used after submission
│       │   ├── test.sh            Verifier entry point
│       │   ├── judge.py           Run checks and report results (template)
│       │   ├── checks.py          Task-specific checks (template)
│       │   └── hidden/            Private inputs and expectations, if needed
│       ├── solution/              Reference solution
│       │   └── solve.sh           Apply the reference solution
│       └── LICENSE.md             Provenance, attribution and licenses
├── image.tar.gz                   Starting image for docker load
└── rollout/                       One directory per independent attempt
    ├── run-001/                   First run
    │   ├── session.jsonl          Native Claude Code session log
    │   ├── subagents/             Separate JSONL files when subagents ran
    │   ├── submission.tar.gz      Captured submission
    │   │   ├── manifest.json      Trial ID, task digest and path mapping
    │   │   └── files/             Numbered entries in the manifest
    │   │       └── 0/             Snapshot of /workspace at submission
    │   └── verify.json            Per-check results, score and replay
    ├── run-002/                   Additional runs when available
    ├── run-003/                   Session, submission and score for each run
    ├── run-004/
    └── run-005/
~~~

**The starting point and the answer are stored separately.** Use `docker load` on `image.tar.gz` to restore the starting image, or rebuild it from `pkg/environment/` in `task.tar`. For replay, restore the submitted files according to the manifest in `submission.tar.gz`.

**The solver receives only the instructions and the isolated starting workspace.** The evaluator keeps `pkg/tests/`, `pkg/solution/` and previous runs out of reach. The required entry points are `test.sh` and `solve.sh`. Other verifier files can vary by task.

**Which hash should match?** Export adds a local image tag to `task.toml`. In `task.json`, `signed_task_sha256` identifies the signed original and `task_sha256` identifies the `task.tar` you received.

[Delivery specification](docs/RELEASE.md) · [Task checks](tools/workspace/package.py) · [Image validation](tools/workspace/release_image.py) · [Submission format](tools/harbor_once.py)

[↑ Contents](#contents)

## Full walkthrough

[Overview · 0:28](docs/media/overview-en.mp4?raw=true) · [Workflow · 0:24](docs/media/workflow-en.mp4?raw=true) · [Media kit in both languages](docs/media/README.md)

[![One task, three submissions. Compare each verdict for the compression example.](docs/media/story-poster-en.jpg)](docs/media/story-en.mp4?raw=true)

[One task, three submissions · 1 min 36 s](docs/media/story-en.mp4?raw=true) · [Captions](docs/media/story-en.vtt) · [Poster](docs/media/poster-en.png)

Follow a request through a patch that passes just one more check. Open the package, see what the agent can access, then regrade a saved submission. The last chapter explains how we counted 1,620 tasks.

[↑ Contents](#contents)

## Citation

If you use LOOM in your research, please [cite the software](CITATION.cff).

~~~bibtex
@misc{newmoonai2026loom,
  author = {{NewMoon AI}},
  title  = {{LOOM}},
  year   = {2026},
  version = {0.1.0},
  url    = {https://github.com/newmoon-ai/loom}
}
~~~

## License

LOOM uses the [Apache 2.0 license](LICENSE). Upstream code, dependencies, images and model outputs retain their own terms. The [button artwork](assets/LICENSE-Repo2Env) comes from Repo2Env under the MIT license. See [NOTICE](NOTICE).

[↑ Back to contents](#contents)
