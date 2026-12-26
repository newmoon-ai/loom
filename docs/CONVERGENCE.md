# One task through LOOM · 从候选到交付

[Setup](SETUP.md) · [接入说明](SETUP.zh-CN.md) · [Output](RELEASE.md)

| Step | What changes | What stays fixed |
| --- | --- | --- |
| Candidate | The author explores the environment, proposes a scenario and specifies success. The reviewer can request a redesign. | Source identity, category and reviewed evidence |
| Implementation | The author prepares a workspace, instructions, checks, reference solution and reproducible build. | The agreed problem and public contract |
| Validation | A verifier measures the starter and reference, then an isolated solver attempts the frozen task. An independent process regrades the saved submission. | Archive digest and test definitions for that version |
| Delivery | The author and reviewer sign the evidence. The exporter adds receiver documentation, image binding and checksums. | The signed source and the actual attempt |

The author can create new fixtures and tests even if an upstream repository ships none. Each check needs a reason a solver can infer from the prompt or from material it can read. A reviewer should try both plausible incorrect attempts and alternative correct ones. A broken environment, exposed answer, incorrect reference or invalid rejection requires repair. A changed package starts a new measurement cycle.

A full score belongs to the particular submission. A valid task can have a failed solver attempt. Running another attempt, exporting an existing task or transferring an archive does not create another task.

## 中文说明

候选阶段同时完成出题和评审。作者从一个可运行的仓库环境中找场景、设计缺陷或提出需求。没有现成测试时，作者可以自己写。评审检查题目能否从给定材料推导，是否与同仓已有题重复。

实现阶段交付同一份可验收题包。参考解、空提交、真实作答和独立复判都绑定这一版题包。题包变化要重新验收。复判以已保存的模型提交为输入，不需要第二个模型重做。模型没有满分，也可能是有效题目。

[题型规则](../tools/workspace/lanes.json) · [工作区协调](../tools/workspace_coordinator.py) · [验收与发布](P19-WORKSPACE.md)
