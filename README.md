<a href="#shared-infrastructure-and-task-adapters">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/hero-en-dark.svg">
  <img alt="LOOM · NewMoon AI infrastructure for coding task synthesis and evaluation" src="docs/media/hero-en.svg" width="100%">
</picture>
</a>

<p align="center">
  <strong>English</strong> · <a href="README.zh-CN.md" lang="zh-CN">中文</a> &nbsp;|&nbsp; <a href="#from-repository-to-task">Workflow</a> · <a href="#ten-task-types">Task types</a> · <a href="#inside-a-task">Delivery layout</a> · <a href="#use-your-own-environment">Setup</a> · <a href="#full-walkthrough">Films</a>
</p>

**LOOM provides shared infrastructure for generating coding tasks and evaluating agents.** An author agent designs a task and its tests in a runnable repository. A reviewer agent looks for counterexamples. Ten task types share the same execution workflow, which captures each submission and the evidence needed to grade it again.

Consider three assignments in the same HTTP middleware repository.

| Assignment | Submission | Evidence of success |
| --- | --- | --- |
| Fix proxy header handling | A code patch | Replay requests and check client addresses and existing behavior. |
| Migrate to a new middleware API | The migrated code | Remove the old dependency, rebuild a downstream client and make a request. |
| Add regression tests | A test suite | Accept valid implementations, including equivalent rewrites, and reject a faulty one. |

In the third assignment, **the tests are the submission**. A suite with no meaningful assertions can pass on a correct implementation. Running it against a faulty implementation reveals what it can detect.

We built [**1,620 tasks**](#ten-task-types) from **542 repositories**. This repository contains the generation and evaluation code, a runnable example and aggregate results.

<p align="center">
  <a href="#try-a-task"><img src="assets/start-en.svg" alt="Try it now" width="136" height="48"></a>&nbsp;
  <a href="#ten-task-types"><img src="assets/data-en.svg" alt="View data" width="136" height="48"></a>
</p>

<details id="contents">
<summary><strong>Contents</strong></summary>

- [Updates](#updates)
- [Shared infrastructure and task adapters](#shared-infrastructure-and-task-adapters)
- [From repository to task](#from-repository-to-task)
  - [Adversarial review by two agents](#adversarial-review-by-two-agents)
  - [Execution and independent replay](#execution-and-independent-replay)
- [Ten task types](#ten-task-types)
  - [Agent runs and training data](#agent-runs-and-training-data)
- [Inside a task](#inside-a-task)
- [Use your own environment](#use-your-own-environment)
- [Try a task](#try-a-task)
  - [Full walkthrough](#full-walkthrough)
- [Citation](#citation)
- [License](#license)

</details>

<details id="updates">
<summary><strong>Updates</strong></summary>

- **2026/12/27**　New diagrams show [shared infrastructure](#shared-infrastructure-and-task-adapters) and [revision paths](#from-repository-to-task). The [delivery tree](#inside-a-task) now shows what is inside the task and submission archives.
- **2026/12/26**　Added an [offline example](#try-a-task), [films and posters](docs/media/README.md) and results by [task type](docs/data/pipelines.csv) and [language](docs/data/languages.csv).

</details>

## Shared infrastructure and task adapters

[Repo2Env](https://github.com/newmoon-ai/repo2env) supplies a repository environment with source code, a toolchain and a handbook. The author can isolate a subsystem, introduce a fault or write new tests and fixtures. A repository with no existing tests can still support a task with observable outcomes.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/system-en-dark.svg">
  <img alt="A repository environment and a task adapter feed one workflow for authoring, review, isolated execution and replay. It produces a runnable task and a record of each attempt." src="docs/media/system-en.svg" width="100%">
</picture>

- **Shared infrastructure** tracks provenance, role sessions, versions, containers and execution records. Each score is tied to a specific task archive, submission and set of check results.
- **The adapter** specifies what the solver sees, what it must deliver and how the score is computed. A reconstruction task lets the solver observe a program, then removes it and builds the submitted source. A specification task starts from a public contract and tests the new project through a separate client.
- **The task verifier** decides what to run and what to observe. In the default template, [`checks.py`](tools/workspace/template/tests/checks.py) defines behavioral checks and [`judge.py`](tools/workspace/template/tests/judge.py) reports their outcomes. The evaluator can validate check names, statuses and scores across programming languages.

<details>
<summary>How the runtime gets its task rules</summary>

[`p19_stage.py`](tools/p19_stage.py) prepares a separate engine directory. [`profile.py`](tools/workspace/profile.py) reads the task type, subtypes and scoring mode from each [`ADAPTER.toml`](adapters). It combines the [shared design policy](tools/workspace/design.md), [task-specific guidance](tools/workspace/lanes.json) and [implementation requirements](tools/workspace/implementation.md) into prompts and checks for each stage. The author may write the entire test suite. There is no minimum number of upstream tests.

The default template calls `checks.evaluate(run, check)`. Each task uses `run` to execute programs as an unprivileged user and `check` to record an observed outcome. The verifier writes the individual results to `ctrf.json` and the score to `reward.txt`. The runner recomputes the score using the task type and checks that both agree.

For test engineering, the adapter asks for tests that distinguish good implementations from faulty ones. The author chooses the variants, exercises them and encodes the expected behavior in the verifier. The reviewer challenges those choices. The engine can check consistency between execution records and scores. The two agents still have to establish that the checks measure what the task asks for.

</details>

## From repository to task

**Start with a repository environment and a task type. The author proposes the actual assignment in the candidate round.** LOOM checks the source revision, image identity, startup record and handbook, then gives the author the repository brief and task requirements. The author and reviewer work in separate sessions throughout design and acceptance. A third, isolated session gives the solver just the instructions and starting environment.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/rounds-en-dark.svg">
  <img alt="Design, implementation and delivery. A rejected design returns to the author. A changed archive needs new approval and measurements. Both agents sign before downstream verification." src="docs/media/rounds-en.svg" width="100%">
</picture>

### Adversarial review by two agents

**Task design starts in the candidate round.** The author probes a key behavior in the source environment and proposes a task and a way to judge it. The reviewer independently tests the assumption most likely to invalidate the proposal. If evidence is missing, the reviewer explains what to check next. Implementation begins once they agree on the design.

**The verifier also has to pass scrutiny.** The author prepares the instructions, starter, tests and reference solution, then freezes the archive and rebuilds from it. The reviewer derives expected behavior from the public requirements and challenges both the reference and the checks.

Consider a migration that must remove an old dependency. The reviewer can change only the version declaration, leave a call to the old API and check that this incomplete fix loses credit. Then they can try a valid implementation with a different internal structure and check that it earns full credit. These probes test both false acceptance and false rejection.

### Execution and independent replay

1. **Approve one version.** Once the reviewer grants permission, Harbor runs the reference solution and the unchanged starter on the same archive. The reference must score 1 and the unchanged starter must score 0.
2. **Collect one real attempt.** The solver works in an offline container. LOOM captures the session and submission, then grades **the same submitted files** in a fresh environment without another model call. Every check and the overall score must agree.
3. **Obtain both signatures.** Each agent connects the observed results to the instructions or public files they name. Every failure needs an individual explanation. A solver mistake is a valid outcome. Unsupported requirements, an incorrect reference, a rejected valid answer or full credit for missing core behavior require revision.
4. **Verify delivery.** After sign-off, LOOM checks provenance and overlap between related tasks. The receiver verifies the rebuild and image load and rechecks the submission and both controls. The exporter adds the image, instructions for recipients, task card and checksums.

**Where does a revision resume?** A flawed design returns to the candidate round under the same task ID. A change to the instructions, tests or environment requires a new frozen version, approval and measurements. Clarifications to review notes can reuse the recorded run. A broken verifier invalidates the measurement, so the solver receives no score for that run.

<details>
<summary>Follow the execution path in the code</summary>

| Stage | Entry points and decisions |
| --- | --- |
| Intake and scheduling | [`new_line.sh`](core/tools/new_line.sh) calls [`p19_input.py`](core/tools/p19_input.py) to verify inputs and prepares the first prompt. [`loomd.py`](core/tools/loomd.py) dispatches work according to the current round and verdict. |
| Design iterations | The [author](core/tools/cand_round.sh) proposes a task and the [reviewer](core/tools/review_round.sh) records findings. [Stage-specific prompts](tools/workspace/prompt.py) define what to test each round. [`settle_verdict.sh`](core/tools/settle_verdict.sh) sends `REVISE` back to design and advances `CONVERGED` to implementation. |
| Freeze and approve | [`p19_author.py`](tools/p19_author.py) calls [`package.prepare`](tools/workspace/package.py) to package, rebuild and record digests. [`workspace_coordinator.py`](tools/workspace_coordinator.py) checks the design and archive. The reviewer's `TRIAL` applies only to this version. |
| Run and replay | [`trial.run`](tools/workspace/trial.py) performs both controls and calls [`runner.single`](tools/workspace/runner.py) to solve, capture and regrade. `compare` checks the archive and submission identities, individual results and score. |
| Accept and export | [`evidence.final`](tools/workspace/evidence.py) validates separate sessions, initial approval and both signatures. After `READY`, [`p19_emit.py`](tools/p19_emit.py) stores the signed archive and the three files from the first attempt. [`p19_receive.py`](tools/p19_receive.py) records receiver evidence and [`release.export`](tools/workspace/release.py) builds the v2 delivery. |

The current `P19-checkpoint` path measures the task during implementation. After `READY` the [scheduler](core/tools/loomd.py) skips the legacy Harbor solve stage. [Additional independent attempts](tools/p19_rollout_set.py) are collected separately.

</details>

[↑ Contents](#contents)

## Ten task types

The second column describes what a verifier should establish. Each task freezes its own checks and data. The counts come from the [2026/12/26 delivery snapshot](docs/STATUS.md).

| Task type | What the verifier checks | Tasks | Delivered runs | Training sessions |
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

The December 26 snapshot above counted 1,294 tasks with five attempts and 326 with one. Its **6,796 delivered runs** and **205 additional reverified runs** make up the **7,001 training sessions**. The two columns overlap.

The [native session release](docs/NATIVE-SESSIONS.md) adds those 205 runs to the task directories. Each of the 7,001 attempts now pairs the original session with its submission and score. The training shards contain identical session bytes. Read either copy once.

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
    │   ├── session.jsonl          Original Claude Code log in the native release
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

**To adapt another kind of task, start with an observable result.** Specify the visible materials and deliverable in the [task guidance](tools/workspace/lanes.json), write checks with the [verifier template](tools/workspace/template/tests) and confirm the [scoring mode](tools/workspace/lanes.py) and [package constraints](tools/workspace/package.py). This release supports ten task types. A new category also requires corresponding changes to intake, scheduling and validation.

[Deployment and verification](docs/P19-WORKSPACE.md) · [Create a repository task with Repo2Env](https://github.com/newmoon-ai/repo2env/tree/eea949201dc8b5926367bc07319d11eb9b3fbee7/examples/bugfix/loom01)

[↑ Contents](#contents)

## Try a task

This example demonstrates **packaging and grading** with three prepared answers to one compression negotiation task. It runs without author, reviewer or solver calls. Use Python 3.11 or later on Linux or macOS. The demo needs neither Docker nor network access. Choose a new output directory from the repository root.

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

### Full walkthrough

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
  url    = {https://github.com/newmoon-ai/loom}
}
~~~

## License

LOOM uses the [Apache 2.0 license](LICENSE). Upstream code, dependencies, images and model outputs retain their own terms. The [navigation buttons](assets/LICENSE-Repo2Env) come from Repo2Env under the MIT license. See [NOTICE](NOTICE).

[↑ Back to contents](#contents)
