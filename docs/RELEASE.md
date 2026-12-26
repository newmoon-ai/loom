# LOOM delivery format · 交付格式

[English](../README.md#inside-a-task) · [中文](../README.zh-CN.md#一道题里有什么) · [Station procedure](P19-WORKSPACE.md)

## One task, one source package

The task archive has one root directory, `pkg/`. Archive members are ordinary files and directories. The build context is `pkg/environment/`. The image archive stays beside `task.tar`. A recipient can either load the image or build from source.

~~~text
<task-id>/
├── README.md
├── task.json
├── SHA256SUMS
├── image.tar.gz
├── task.tar
│   └── pkg/
│       ├── task.toml
│       ├── instruction.md
│       ├── LICENSE.md
│       ├── environment/
│       │   ├── Dockerfile
│       │   └── workspace/
│       ├── tests/test.sh
│       └── solution/solve.sh
└── rollout/
    └── run-001/
        ├── session.jsonl
        ├── submission.tar.gz
        └── verify.json
~~~

The tree shows required entry points. Tests, solutions and workspaces may contain other files. The first run brings the outer delivery to eight files. Each further attempt adds a complete three-file directory. The current snapshot has either one or five delivered attempts per task.

The source package is frozen before measurement. The v2 exporter adds a local image binding to `task.toml` and verifies that removing it recovers the signed source. The signed and distributed digests identify different representations. Always pair the task card, checksums and runs from one release.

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

完整交付把 `task.tar`、`image.tar.gz`、`README.md`、`task.json`、`SHA256SUMS` 和作答目录放在同一级。一次作答共八个文件，五次作答共二十个文件。`task.tar` 中的 `environment/` 只有 Dockerfile 和起始工作区。不放 Compose、额外的 Dockerfile 或调度脚本。

评测方先按可信清单验文件，再在隔离主机加载或重建镜像。只把题面和起始工作区交给 Agent。模型交卷后再评分。判分程序失效与答错题要分开记录。验收原件、带本地镜像名的 v2 题包和多次作答记录各自绑定摘要，不能跨版本混用。

生产题包、成品镜像和个人作答另行管理。需要分训练与评测时，应先按来源仓库及关联变体分组，再选择题目与作答。
