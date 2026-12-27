# What the numbers count · 统计口径

[English overview](../README.md#ten-task-types) · [中文首页](../README.zh-CN.md#十类任务) · [Snapshot](data/snapshot.json) · [Task types](data/pipelines.csv) · [Languages](data/languages.csv)

## Native session release · 原生会话版

The [native release](NATIVE-SESSIONS.md) preserves the 7,001 primary CLI files and 9 separate child logs from 8 runs. It places the 205 previously separate runs next to their tasks. The earlier tables describe the December 26 revision and remain reproducible.

原生会话版中，按每题实际作答次数从 1 到 5 统计，分别有 225、33、32、36、1,294 道题。共 1,620 道、7,001 次独立作答。9 个子代理文件归在各自主会话下。下文和 CSV 仍保留 12 月 26 日快照，便于复现实验。

## Scope

The 2026-12-26 snapshot covers completed deliveries. It includes 1,620 distinct task IDs, 1,620 distinct task archive hashes and 542 distinct source repository names. A repository can supply multiple scenarios. The files in this directory contain aggregate counts only. The quickstart belongs to the code repository and does not enter these totals.

| Unit | How to count | Result |
| --- | --- | ---: |
| Task | One task card and its matching archive | 1,620 |
| Source repository | Distinct `repo` across cards | 542 |
| Reference control | All checks pass with reward 1 | 1,620 |
| Unchanged control | Some checks fail and reward is 0 | 1,620 |
| Delivered run | One complete session, submission and verification record | 6,796 |
| Full score among delivered runs | All recorded checks pass | 6,407 |
| Additional reverified run | A training session with no delivered run directory | 205 |
| Training session | One unique session digest in the separate training manifest | 7,001 |
| Full score among training sessions | All recorded checks pass | 6,605 |

`1,294 × 5 + 326 × 1 = 6,796`. Each of the 6,796 records maps to exactly one training session. The training collection adds 205, giving 7,001 sessions in all. Of the 396 sessions below full score, 389 have corresponding delivery records and seven are additional sessions.

## Reproduce the counts

1. Pin the data revision in [snapshot.json](data/snapshot.json). Read each task's `task.json` and `SHA256SUMS`. Match the task ID to its directory and the archive and image digests to the file manifest. Group by the task's two-digit pipeline number or its `language` field.
2. Count each `rollout/run-*/verify.json` once. Check `valid`, the session and submission digests, and `passed + failed == tests`. A full score requires `passed == tests` with a positive test count. The two proportional lanes have 71 runs with rewards strictly between 0 and 1. Do not count every positive reward as a full score.
3. Join the separate training manifest to the task ID, task digest and card digest. For delivered runs, compare the verifier digest, original session digest and test counts. The training copy preserves additional model events, so the two session digests may differ. Count distinct training digests and verify each against its archive member.
4. Sum task and session counts across both CSV files. Count distinct repositories across the entire corpus. The per-row repository counts overlap. Run `python3 -m pytest -q tests/test_readme_status.py` to check that both README editions and the aggregate files agree.

The inventory and signed records support these counts. We checked the recorded task and image digests against the source file inventory and the contents of all ten training shards against the training manifest. We did not rebuild all 1,620 environments for this code release.

## Limits

- The solver field is `deepseek-v4.1-flash`. Delivered attempts were collected during task creation and extended unevenly. They cannot establish unbiased pass@1, pass@5 or pipeline completion rates. Failed synthesis attempts are outside this snapshot.
- Ten named programming languages appear in the task cards. One additional task carries the generic `native` tag. We preserve that label. A task may use a different language from its source repository.
- The raw training collection is access-controlled. The December 26 training export could contain redactions. The native release uses the original CLI file bytes. A full score is a verifier outcome, not a guarantee of trace quality, redistribution rights or independence across tasks.
- An evaluation split has to group upstream repositories and related variants before selecting runs. Sibling tasks may expose the same source. A disconnected solver cannot compensate for leakage in a training split.

## 中文说明

这份快照只统计 2026 年 12 月 26 日已完整交付的题。按题号和题包摘要分别去重，都得到 1,620 道。来源仓库按题目名片中的 `repo` 全局去重，共 542 个。同一个仓库可能有多个题型，各行仓库数不能相加。语言按实际题目的 `language` 统计，保留 1 条 `native` 原始标签，其余为十种具名语言。

6,796 份交付作答中有 6,407 份满分。训练快照在此基础上加入 205 条复验作答，其中 198 条满分。两部分合计 7,001 条，满分 6,605 条。04 和 05 共出现 71 份大于 0、小于 1 的交付成绩。是否满分按实际通过项数计算。

制表时逐项核对题目、镜像和答卷的登记摘要，核对十个训练分包与包内每条会话。本次发代码没有重新构建全部生产题。各题的作答次数不等，样本还经过生成与验收流程的选择。这些数字不能直接当作模型首次通过率、五次通过率或产线交付成功率。
