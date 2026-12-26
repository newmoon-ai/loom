# 轨迹：两个 agent 的原始记录

两个 agent 的轨迹是这条产线**唯一的一手证据**。后面要迭代提示词、要查「这个判断是哪一轮谁下的」、
要让外部监督方复核我们有没有自己放水，都只能靠它。所以轨迹不是副产品，是交付的一部分。

## 一条线留下什么

```
lines/<线>/
  BRIEF.md                         原料：超集镜像 id（统一输入，见 docs/MATERIAL.md）
  in/d1.txt  in/review-d1.txt      **每一轮实际喂进去的原文**（含上一轮意见与闸门原文）
  in/i1.txt  in/audit-i1.txt
  rounds/<角色>-rN.jsonl           **harness 的原始事件流，不做任何转换、不删**
  rounds/<角色>-rN.err / .meta     stderr；一行元数据（角色、轮次、退出码、会话 id、用量）
  snap/d1/  snap/i1/               每轮产物快照（复核方读的是快照，作者还在改工作区）
  gates/<轮>-<闸门>.txt / .json    协调方**自己重跑**的闸门原文
  review/<轮>-findings.md          复核/审计意见原文（固定九段）
  review/<轮>-request.md           给下一轮的指令（含逐轮累加的 STANDING RULES）
  review/<轮>-{CONVERGED,REVISE,ABANDON,READY}   判决标记
  session.author  session.reviewer **会话 id，永不删**（删了就续不上同一个会话）
  LINE.jsonl                       机器可读的链：轮次 → 输入 → 产物 → 闸门 → 判决 + 用量与墙钟
```

## 三条纪律

1. **原始事件流一律不删、不改写。** 要别的格式就现场转。
   *为什么*：有一次转换器丢了注入块、系统提示词、工具声明三层，那批 7000 条轨迹就不能用了。
2. **每一轮的输入也要留。** 只留 agent 的输出，等于只有半边对话：下次想知道「它当时看到的是什么」就没了。
   `in/` 下的文件是轮次输入的原文，包含对面的意见和闸门原文。
3. **用量按每条 assistant 消息累加**，不要只读最后那个 `result` 事件 —— 被超时杀掉的轮次根本没有 result。

## 工具

```bash
python3 $CODE/tools/transcripts.py index  <线目录>   # 重建 LINE.jsonl（幂等）
python3 $CODE/tools/transcripts.py export <线目录>   # 生成人读的 transcript/TRANSCRIPT.md
python3 $CODE/tools/transcripts.py verify <线目录>   # 链条完整性：输入/原始流/快照/判决/会话 id
```

`export` 出来的 `TRANSCRIPT.md` 是给**人和外部监督 agent** 读的索引：逐轮列出会话、步数、工具调用分布、
用量、墙钟、这一轮最后说的话（也就是报告），再把判决和意见原文链过去。
原始文件仍然在原处 —— 它只是索引，不是替代品。

## 两种包，互不依赖

| | 任务包 | **生成周期包** |
|---|---|---|
| 给谁 | 评测、训练、接手的人 | **外部监督方**、以后迭代提示词的人 |
| 装什么 | Harbor 目录 + 成品镜像 + 隐藏判据 + 参考解 + 臂 + 证据 | 全量轨迹：每轮输入原文、原始事件流、产物快照、闸门原文、意见与判决 |
| 体积 | 176 MB – 1.66 GB（镜像占大头） | 几 MB – 几十 MB |
| 要不要读对方 | **不需要** | 不需要 |

**轨迹不进任务包。** 评测一道题不需要知道它是怎么被做出来的；反过来，看过程的人也不需要那个 1.6 GB 的镜像。
任务包里的 `records/` 放的是质量与校准记录，不是轨迹。

## 生成周期包

```bash
python3 $CODE/tools/transcripts.py bundle <线目录>          # 打一条线 → cycles/<批次>/<线>/
```

一条线的包长这样：

```
cycles/<批次>/<线>/
  README.md        **给外面 agent 的说明**：这条线在做什么、轮数、判决、用量，以及「看什么读哪里」的对照表
  TRANSCRIPT.md    逐轮索引：会话、步数、工具分布、用量、墙钟、这一轮最后说的话（报告）
  LINE.jsonl       机器可读的链：一行一轮，输入 → 产物 → 闸门 → 判决
  BRIEF.md         原料（统一输入：一个超集 docker 镜像的 id）
  in/              **每一轮喂进去的原文** —— agent 当时看到的是什么
  rounds/          harness 的原始事件流，未做任何转换
  snap/            每轮交出来的东西（不含镜像）
  gates/           **协调方自己重跑的闸门**（不是 agent 自报的；不一致时以它为准）
  review/          对面的意见、指令、判决标记
  SHA256SUMS       外面的人能自证这份轨迹没被动过
```

批次目录下的 `INDEX.md` 是一张表：每条线一行（类别、轮数、判决、步数、工具调用、用量、状态），
外面的 agent 先看它，再决定进哪条线。
