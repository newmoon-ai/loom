# Claude Code 原生会话 · Native sessions

[交付格式](RELEASE.md) · [统计口径](STATUS.md) · [导出与校验工具](../tools/p19_native_sessions.py)

## 公开下载与私有原件 · Public and private copies

[公开版](https://huggingface.co/datasets/newmoon-ai/loom)中 13 份主会话的工具返回替换了临时通信令牌，相关校验值已更新。下载后对照公开版清单核验。公开版的题目目录和训练分包按同一会话提供相同字节。下文的原件逐字节比对只适用于私有采集归档。

The [public release](https://huggingface.co/datasets/newmoon-ai/loom) replaces temporary communication tokens in tool output in 13 primary sessions and updates their checksums. Verify downloads against the public manifest. The same public session has identical bytes in a task folder and in a training shard. Comparisons against the original capture below apply to the private archive.

## 从一道题找到原始文件

在私有数据仓的一道题下打开 `rollout/run-001/session.jsonl`。这是 Claude Code 在这次作答期间写下的事件日志。主文件只改了文件名，保留了原始字节。其他独立尝试放在同题的 `run-002/` 等目录。

| 位置 | 用途 |
| --- | --- |
| `agent/claude-code.txt` | 评测时捕获的控制台输出。用其中的 `system/init` 事件确定会话 ID。 |
| `agent/sessions/projects/-workspace/<session-id>.jsonl` | 主会话原件。私有训练目录中的文件名为 `session.jsonl`。 |
| `agent/sessions/projects/-workspace/<session-id>/subagents/agent-*.jsonl` | 由本次作答启动的子代理原件。文件名保持不变，放在该次作答的 `subagents/` 下。 |
| `rollout/run-001/submission.tar.gz` | 交卷时的工作区。 |
| `rollout/run-001/verify.json` | 得分、测试结果以及关联的文件摘要。 |

训练时可以只下载 `sft/`。先查 `manifest.jsonl`，按 `shard` 找到分包，再取其中的 `path`。用 `source_relative` 找回原始文件名，用 `delivery_run` 定位题目目录。两处的会话内容相同，训练只读一份。子代理属于发起它的那一次作答。

## 一次模型调用可能跨很多行

以下字段来自本批 Claude Code 2.1.346 的实际记录。其他 CLI 版本可能使用不同格式。

| 目标 | 如何读取 |
| --- | --- |
| 系统提示与工具定义 | 按 `shapeHash` 找 `api-request-shape`，读取 `shape.system` 和 `shape.tools`。 |
| 请求与上下文 | 从 `api-request` 的 `base`、`keep`、`tail` 跟踪前一次请求、保留的消息和追加的内容。引用可指向 `api-request-blob` 或此前的对话。 |
| 提示词和技能 | 在 `attachment` 中查 `prompt_snapshot`、`session_context`、`skill_listing`，以实际记录为准。 |
| 回复 | 用 `requestRef` 对应请求 ID。同一个回复可以有多条 `assistant` 事件，按原顺序读 `message.content` 里的 `thinking`、`text` 和 `tool_use`。 |
| 工具返回 | 将 `user` 事件中的 `tool_result.tool_use_id` 对应到工具调用的 `id`。一个回合可能有多次并行调用。 |

原件中的空块、重试和未满分作答也保留。缺少直接回复引用时，先查相邻的请求记录，不要凭空补写答案。技能清单只能说明列出了哪些技能。只有写入过会话的记忆和技能内容才可以从文件里找到。CLI 没有保证保存每次 HTTP 通信的所有头部、字节和服务端状态。

## 如何复核

从代码仓根目录执行，使用 Python 3.11 或更高版本。把 `TASK` 设为已下载的题目目录。先通过可信版本核对 `SHA256SUMS` 本身，再使用它检查这一份作答。以下命令离线运行，只打印结构统计和文件摘要。

~~~sh
RUN="$TASK/rollout/run-001"
python3 -IB tools/p19_native_sessions.py inspect "$RUN/session.jsonl"
python3 -IB tools/p19_native_sessions.py verify "$RUN" --checksums "$TASK/SHA256SUMS"
~~~

如果持有采集原件，可同时传入 `--trial "$TRIAL"`。这里的 `TRIAL` 是包含 `agent/` 的那次运行目录。工具按判分记录核对控制台摘要、模型、会话 ID、主文件和全部子代理文件。仅运行 `inspect` 只能确认当前文件的内容和摘要。

## 从签收记录制作私有副本

`SCORED` 指向同一次作答原有的三件套。使用一个全新的目标目录。目标的上级目录必须已存在。

~~~sh
python3 -IB tools/p19_native_sessions.py export "$TRIAL" "$SCORED" "$PRIVATE/run-001"
python3 -IB tools/p19_native_sessions.py verify "$PRIVATE/run-001" --trial "$TRIAL"
~~~

工具从控制台首个初始化事件锁定文件名。原件缺失、摘要不一致或子代理目录结构未知时停止，保留源文件。复制时不重写 JSONL。原判分记录保留在采集端，副本中的 `session_sha256` 更新为原生文件的摘要。`raw_cli_sha256` 仍指向控制台输出。发布多道题时要同步生成题卡、校验清单和分包索引，并复核两处内容。

[历史评测导出](../tools/harbor_once.py)会把标准输入与控制台事件组合成供签收和复判的记录。两个流程都使用过 `session.jsonl` 这个文件名。要确认来源，请核对训练清单里的 `format`、`source_relative` 和 `sha256`。原始会话可能包含题目答案和环境信息，只放在受控数据仓，勿提供给正在作答的模型。

## Reading a native run

The private dataset stores a byte-for-byte copy of the primary Claude Code session as `rollout/run-001/session.jsonl`. Optional files in `subagents/` belong to the same attempt. Training shards contain the same bytes. Use either copy once. The manifest records the original filename, SHA-256, shard and matching attempt.

The commands above inspect an event stream, verify a downloaded run against trusted checksums, or copy a scored trial into a new private directory. Supply `--trial` to compare every JSONL with the producing trial. The historical evaluation record and the CLI console output are retained separately. The exported score record updates only its session digest.

A request can refer back to earlier messages. A reply can span multiple events. Follow request IDs and tool call IDs before building training samples. The log preserves what the CLI recorded, including empty blocks and retries. It gives no guarantee of a complete HTTP capture or the full contents of every available skill and memory file.
