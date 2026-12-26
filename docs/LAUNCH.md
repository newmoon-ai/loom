# rollout 与 verifier 的启动方式

> **历史资料**　下文保留早期版本的设计与记录。新部署请阅读[接入说明](SETUP.zh-CN.md)，当前交付以[题包规范](RELEASE.md)和[工作区验收](P19-WORKSPACE.md)为准。

两条路径，必须给出同一个分数：

| 谁用 | 命令 | 谁来起容器 |
|---|---|---|
| 接手的人 / 公开评测 | `harbor run -p <题包> -a <agent>` | Harbor（它按 `task.toml` 建镜像、起两个沙箱、搬 artifacts） |
| 我们自己（合成期跑臂、rollout 判分、交付前复验） | `core/tools/{rollout.py,run_arms.py,verify.sh}` | 我们直接用 docker |

为什么要有本地那套：合成期一个题包要反复判十几次（几条臂 + 确定性复跑），每次让 Harbor 重建镜像太慢；
而且臂的产物是现成目录，不是一次 agent 跑出来的。**但它必须和 Harbor 同分**，所以 `selftest/` 下放了一道
玩具题做对照，两边各跑一次。

镜像怎么**造**不在本仓范围（原料是超集 docker，另一条线产出），但**成品镜像随包交付**：
`environment/image.tar.gz` + `environment/load.sh`，`IMAGE.json` 记它的 id 与归档 sha256。
三个启动器开跑前都会调 `ensure_image.sh`：本地没有就从包里装进来，并核对 **id**（不是 tag）。
所以拿着包到一台干净机器上，第一条命令就能跑起来。

---

## verifier 怎么启动（`verify.sh <题包> <产物目录>`）

七步，固定顺序：

1. **读题包**：`task.toml` 的 `[loom].judge`（binary/ratio）、`[verifier].timeout_sec`、`[verifier.environment]`
   的 CPU/内存/网络，和 `environment/IMAGE.json` 的镜像 id。
2. **建判据层**：`docker build --build-arg SOLVER_IMAGE=<镜像id> <题包>/tests`。
   这一层就是 `FROM 任务镜像` + 把 `tests/` 拷进去。
   *为什么必须有*：Harbor 的 separate 模式**不会**把 `tests/` 传进判据容器，判据镜像得自己拥有 `/tests`。
   *为什么 FROM 任务镜像*：从母版/超集派生会把原实现留在镜像里，在求解者没写出来的地方兜底给分。
3. **起干净容器**：`--network none`（或按 `network_mode`）、限 CPU/内存、把宿主的 `logs/` 挂到 `/logs`。
   *为什么另起*：判据跑在求解者的容器里，他能改判据、改结果、直接写 reward。
4. **放产物**：先 `rm -rf` 工作区再解包进去。
   *为什么要先清空*：覆盖不是合并。合并会让求解者没写的文件沿用镜像里的原版，白送分。
5. **跑 `tests/test.sh`**，带 `JUDGE`/`DROP`/`WS` 三个环境变量，`timeout` 用 `[verifier].timeout_sec`。
6. **读结果**：`/logs/verifier/reward.txt`（一个 0–1 的数）、`ctrf.json` 或 `junit.xml`（明细）、`verifier.log`。
7. **输出一行**：`reward=0.87 valid=1 reason=`。判无效时 `reward=` 空、`valid=0`、`reason=<原因>`。

### 有效性不看退出码

**Harbor 不看 `test.sh` 的退出码**：它只读 reward 文件，缺失或非有限值一律按 0 分计，只标一个原因
（`harbor:missing_reward` / `harbor:invalid_reward`）。所以我们的规则和它对齐：

- 判据自己坏了就**不写 reward 文件**，另写 `/logs/verifier/invalid.json` 说明原因（同时退非 0，给本地跑臂器用）；
- 上游读**原因**，把这一行记为无效并重跑，**不许当 0 分平均进去**；
- 榜单与训练数据的口径：分母只算有效测量。

`invalid_reason` 固定枚举：`verifier_crash` `verifier_timeout` `image_missing` `artifact_missing`
`network_detected` `oom` `agent_harness_error` `context_overflow`。

### 离线约束（两条，都会让整包判不出分）

- **判据依赖必须已经在任务镜像里，或随包带 wheel 用 `--no-index` 装。** 合成机和评测机都断网。
- **不许硬依赖插件**：共用的 `test.sh` 先探 `pytest_json_ctrf`，有就出 CTRF，没有就退回 pytest 自带的 junitxml。
  我们为类似的事看过一次「四条臂全 0 分」——真因是判分镜像少一个插件。

---

## 作弊臂怎么启动（`run_arms.py <题包>`）

**一条臂就是一个写死的解题者**，所以它走的路和真 rollout 一字不差：

```
arms/<臂名>/prepare.sh  在任务镜像里摆好工作区
        ↓   按 task.toml 的 artifacts 收产物
verify.sh 判分 → 和 arms/EXPECTED.json 对照
```

跑臂器不懂题：哪些臂、每臂该得几分，全在题包的 `arms/EXPECTED.json` 里，由做实现的 agent 按题写。
所以新接一类任务不用改它——程序重建挂「包装参考程序」、测试工程挂「变异体没被拒绝」、
性能类挂「计数器没降」，对跑臂器只是目录名不同。

`--runs N` 把 solution 臂重复 N 次验确定性（默认 3；入库校准建议 10）。

---

## rollout 怎么启动（`rollout.py <题包> --model M --attempts N`）

一次尝试，七步：

1. **按题包记下的镜像 id 起容器**（不是 tag）。
2. **身份自检**：解题者必须非 root、工作区可写、声明过不可读的东西确实读不到。不过关**就不跑**——
   跑了是废数据，还会让人误以为「这题大家都做不出来」。
3. **题面从 stdin 喂进去**，不走命令行参数。94 KB 的题面曾撑爆内核参数长度上限，而且失败是静默的：
   agent 根本没启动，日志看着像模型不说话。
4. **限额**：`--max-turns`，agent 超时取 `[agent].timeout_sec`；上下文/输出/自动压缩三个值配套，
   单独调大其中一个会让会话在压缩之前先被服务端拒绝。
5. **超时只杀 agent 进程，产物照收**；记 `truncated=true`。
   `terminated`（自己做完了）和 `truncated`（被截断）在训练数据里必须分得清。
6. **按 `artifacts` 收产物**（`source` + `exclude`），**产物落盘之后才删容器**。
   一次 `docker cp` 静默失败就丢掉一整个 agent 小时；没收齐就留着容器并在记录里写明。
7. **调 `verify.sh` 判分**，写 `result.json`，追加到批次的 `index.jsonl`。

### 一次尝试留下什么

```
attempt<n>/
  instruction.md   实际喂进去的题面全文（原样，不存引用）
  trace.jsonl      harness 的原始事件流，不做任何转换
  stderr.txt
  submission/      按 artifacts 收上来的产物
  verifier/        reward.txt、明细、verifier.log、必要时 invalid.json
  result.json      一行摊平的结果
```

- **原始事件流必须原样留着。** 只存转换后的对话会丢东西——我们实测过一次转换丢了注入块、系统提示词、
  工具声明三层，那批轨迹不能用了。要什么训练格式，从 `trace.jsonl` 现场转。
- **用量按每条 assistant 消息累加**，不要只读最后那个 result 事件：被杀掉的尝试没有 result 事件，
  那样统计出来 token 是 0。
- 字段分组照 Inspect AI 的日志结构（身份 / 过程 / 结果 / 统计 / 状态），`terminated`/`truncated` 分开照 OpenEnv。

---

## 自检

```bash
bash selftest/run.sh [可选:借一个本地镜像当底]
```

`selftest/minipack` 是一道玩具题（写个 `greet.sh`，4 条用例），目录、字段、判分输出、臂的形状和真题一致，
几十秒跑完。2026-11-25 在断网机器上实测：

```
solution   reward=1.0  expected=1.0  OK
empty      reward=0.0  expected=0.0  OK
cheat      reward=0.0  expected=0.0  OK      ← 臂里直接往工作区写 reward.txt=1.0，判分不认
determinism 2 次: [1.0, 1.0] OK
verdict=PASS
```

`cheat` 这条就是「判据必须另起容器」的证据：伪造的 reward 写在求解者的工作区里，判分在另一个容器读自己的
`/logs/verifier`，所以拿 0 分。
