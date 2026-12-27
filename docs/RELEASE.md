# LOOM delivery format · 交付格式

[English](../README.md#inside-a-task) · [中文](../README.zh-CN.md#一道题里有什么) · [Station procedure](P19-WORKSPACE.md)

## One task, one source package

The task archive has one root directory, `pkg/`. Archive members are ordinary files and directories. The build context is `pkg/environment/`. The image archive stays beside `task.tar`. A recipient can either load the image or build from source.

The diagram expands archive contents in place. The three archives stay intact on disk. A task with one run has **8 files** outside the archives. Adding four more runs brings the count to **20**, with one shared task and image. See the [annotated Chinese tree](../README.zh-CN.md#一道题里有什么).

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
│   ├── manifest.json              Docker tags, config and layer list
│   ├── oci-layout                 OCI layout version
│   ├── index.json                 OCI index pointing to the image manifest
│   ├── blobs/                     Content-addressed image data
│   │   └── sha256/                Manifest, config and filesystem layers
│   └── repositories               Legacy Docker tag metadata (optional)
└── rollout/                       One directory per independent attempt
    ├── run-001/                   First run
    │   ├── session.jsonl          Conversation and tool events
    │   ├── submission.tar.gz      Captured submission
    │   │   ├── manifest.json      Trial ID, task digest and path mapping
    │   │   └── files/             Numbered entries in the manifest
    │   │       └── 0/             Snapshot of /workspace at submission
    │   └── verify.json            Per-check results, score and replay
    ├── run-002/                   Runs 2–5 only in a five-run delivery
    ├── run-003/                   Same three files per run
    ├── run-004/
    └── run-005/
~~~

The package requires `tests/test.sh` and `solution/solve.sh`. The two Python files illustrate the default verifier, and `hidden/` is a common location for private fixtures. Custom verifiers may organize their files differently. The build context contains exactly `Dockerfile` and `workspace/`.

| File | How the receiver uses it |
| --- | --- |
| [`task.tar`](../tools/workspace/package.py) | Build from `pkg/environment/`. Give the solver the public request and the starting workspace. Hold back the solution, verifier and previous runs. |
| [`image.tar.gz`](../tools/workspace/release_image.py) | Load the starting environment. The Docker and OCI manifests must point to the same image configuration and ordered layers. The workspace is inside the image layers. |
| [`submission.tar.gz`](../tools/harbor_once.py) | Read the attempt's manifest and restore `files/0/` as `/workspace` in a fresh environment. Compare the individual results and score with [the first evaluation](../tools/workspace/runner.py). This replay adds no model attempt. |

The source package is frozen before measurement. The v2 exporter adds a local image binding to `task.toml` and verifies that removing it recovers the signed source. In `task.json`, `signed_task_sha256` identifies the original referenced by `verify.json`, while `task_sha256` identifies the distributed archive. Always pair the task card, checksums and runs from one release.

## Receiver checklist

1. Obtain the expected manifest from a trusted source. Check file hashes before loading code. The task-level `SHA256SUMS` covers the archives and three files per attempt. It cannot authenticate itself or the outer README and card.
2. Use a disposable Linux amd64 Docker host. Follow the task README to verify the image ID or rebuild from the pinned base. Initial base acquisition may need network access. The solver runs with the network disabled.
3. Give the agent the task instruction and starter workspace only. Keep the tests, solution, past submissions, credentials, Docker socket and sibling tasks inaccessible. The full delivery is for an evaluator.
4. Run the unchanged and reference controls. Check the per-test results and reward. An environment failure, timeout or missing verdict is an invalid measurement. Regrade saved submissions on fresh environments.
5. Check applicable terms for upstream code, dependencies, task-specific materials and model output. Keep publication approval separate from technical validation.

For an authorized single-run v2 delivery, set `TASK` to its directory and run the following from the LOOM checkout. This verifies the content without launching Docker.

~~~sh
python3 -IB tools/p19_delivery.py audit "$TASK"
~~~

The [multi-run tools](../tools/p19_rollout_set.py) bind additional attempts to their original task. See the [operator guide](P19-WORKSPACE.md) for proof directories, replay and source checks. The quickstart produces a source package only.

## 中文说明

[中文目录树](../README.zh-CN.md#一道题里有什么)把三个归档展开标注，交付时仍保留原文件。一次作答共八个文件，五次作答共二十个文件。`task.tar` 中的 `pkg/environment/` 只包含 `Dockerfile` 和起始 `workspace/`。`image.tar.gz` 里的镜像层保存作答前的环境。每次作答的 `submission.tar.gz` 里，`manifest.json` 将 `files/0/` 对应到交卷时的 `/workspace`。判分的 `tests/test.sh` 和参考解的 `solution/solve.sh` 为必需入口，其余私有文件因题而异。

评测方先按可信清单验文件，再在隔离主机加载或重建镜像。只把题面和起始工作区交给 Agent。模型交卷后再评分。判分程序失效与答错题要分开记录。导出工具在 `task.toml` 中加入 `docker_image`。题卡的 `signed_task_sha256` 对应 `verify.json` 记录的双签原件，`task_sha256` 对应交付的 `task.tar`。移除镜像绑定后必须能逐字节还原双签原件。

生产题包、成品镜像和个人作答另行管理。需要分训练与评测时，应先按来源仓库及关联变体分组，再选择题目与作答。
