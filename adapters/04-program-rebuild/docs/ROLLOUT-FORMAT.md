# rollout 输出格式(训练用)

一次 rollout = 让一个模型在某道题的 cleanroom 容器里限时作答,把它的提交判分,存成**每次尝试一个目录 + 一行索引**。
目标是:筛数据只读一个 `index.jsonl`,训练只读 `transcript.jsonl`,奖励直接用 `grade.json` 的 `score`。

## 布局

```
$P/rollouts/<批次>/
  index.jsonl                         每次尝试一行(见下),筛数据只看这个文件
  <instance_id>/<model>/attempt<N>/
    instruction.md                    喂给解题 agent 的 prompt 原文(逐字节,就是它看到的)
    transcript.jsonl                  CLI 的 stream-json 全量输出(每个 assistant 轮、每次工具调用、每条工具结果)
    submission.tar.gz                 解题 agent 产出的代码库(= /workspace 去掉参考程序),判分的输入
    grade.json                        grade_fresh.py 的输出:总分、每分支用例数、逐条通过情况、编译日志
    meta.json                         模型与参数、镜像与包的指纹、身份自证、步数/token/耗时、怎么结束的
    stderr.txt                        CLI 的 stderr(限流、断流、上下文溢出都在这里)
```

一次尝试的目录是自包含的:给出 prompt、过程、产物、分数四件,不依赖线目录或别处的状态。

## index.jsonl 每行

```json
{"batch":"b1","instance_id":"p-h-c__phc-winner-argon2.f57e61e","model":"<model-id>","attempt":1,
 "score":0.42,"passed":139,"active_tests":330,"n_branches":5,
 "steps":87,"api_calls":92,"input_tokens":1840221,"output_tokens":41233,"cache_read_tokens":1602113,
 "secs":4120,"ended":"result","timeout_hit":false,"compile_rc":0,
 "image":"sha256:…","pkg_sha256":"…","grader":"grade_fresh","solver_user":"agent",
 "reference_readable_by_solver":false,
 "dir":"p-h-c__phc-winner-argon2.f57e61e/<model-id>/attempt1"}
```

- `score` ∈ [0,1] = 通过的未忽略测试数 / 未忽略测试总数,**和交付闸门用的是同一个判分器**(`grade_fresh.py`)。
- `ended`:`result`(正常收尾)/ `timeout` / `no_submission` / `cli_error`。
- `reference_readable_by_solver` 必须是 `false`;真的为 `true` 说明镜像或身份错了(红线 2 / D16),这批数据**不能用于训练**。
- `pkg_sha256` 钉住任务包版本:题改过以后旧 rollout 不能和新 rollout 混着用。

## 怎么拿去训练

- **SFT(正例)**:`index.jsonl` 里挑 `score == 1.0`(或 ≥ 阈值)的行,读对应 `transcript.jsonl`,按 user/assistant/tool 还原成对话。
- **失败模式分析 / 负例**:挑 `score == 0` 且 `ended == "result"` 的(它自认为做完了但全错),比超时的更有价值。
- **同题正负对照(偏好学习)**:同一 `instance_id` 下既有过又有败的,`attempt` 之间直接配对。
- **RL**:`score` 就是 reward,稠密且可复现(同一包、同一镜像、同一判分器)。

## 解题侧的固定事实(每次尝试都一样,所以可比)

| 项 | 值 |
|---|---|
| 解题身份 | 容器内 `--user agent`(uid 2000),非 root。root 能无视权限位读出参考程序,见 D16 |
| 工作目录 | `/workspace`(agent 可写);参考程序 `./executable` 只能执行不能读 |
| 网络 | 容器用 `--network host`,**而 合成机 整机没有外网**(pypi/github/anthropic 实测全不通),所以官方"推理阶段不许联网"按构造成立;host 网络只是为了够到本机模型端口 |
| 模型 | `http://<model-url>`,Anthropic 接口;harness = Claude Code CLI 2.1.311(只读挂载进容器) |
| prompt | `prompts/solver/INSTRUCTION.md`,**所有题共用一份**,只有题目 id 不同;逐字节存进 `instruction.md` |
| 限时 | `--timeout`(默认 4 小时,和 repoQA 对齐);超时记 `timeout_hit`,已有的产出照样判分 |

## 判分口径(为什么用 grade_fresh 而不是官方 CLI)

官方 `programbench eval` 把跑过 `compile.sh` 的容器 `commit` 成判分镜像,提交能改掉 pytest 本身拿满分
(实测:全败的日志 + 空实现的哈希 = 1.0,见 `docs/EVIDENCE.md` §3)。拿这种分数当 reward 会直接教模型去作弊。
`grade_fresh.py` 弃掉编译容器、只把编出来的 `executable` 送进从原始镜像新起的分支容器,同一个提交得 0。

**`grade_fresh` 是唯一算分的口径**(D17:这批题不卖,是自用训练/评测资产)。官方 CLI 的四臂仍然跑,
但只作为"格式和官方同分布"的交叉核对——**它的数字不进 `index.jsonl`、不当 reward、不用来谈难度**。

镜像同样只有一个:rollout 和判分都用 `task_cleanroom_v6`(这也正是官方的做法,`eval/eval.py:316` 的默认值),
我们不发 `task_v6`。
