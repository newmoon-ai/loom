# Changelog · 变更记录

## v0.1.0 · 2026-12-29

The first tagged source release brings ten adapters into one authoring, review and replay workflow. [Try the offline example](examples/quickstart/README.md) with Python 3.11+ or [stage the engine](docs/SETUP.md) from a Git checkout. Production runs require a configured station.

- New P19 tasks use `interaction-v2`. The first revision counts as round two. Review can continue until the design is accepted or the scheduler pauses for an operator.
- The [bilingual guide](README.md) follows a repository through design, measurement, sign-off and replay. Desktop and mobile workflow diagrams have light and dark versions.
- The [public indexes](docs/STATUS.md#public-indexes) cover 1,620 tasks and 7,001 attempts. Task archives, images and sessions live in the data repository. Each task carries its own source notices.

首个代码标签包含十类适配器、[离线示例](examples/quickstart/README.zh-CN.md)和[部署指南](docs/SETUP.zh-CN.md)。[中文版首页](README.zh-CN.md)说明候选如何收敛、同一份答卷如何复判，以及公开版作答与早期交付快照的关系。只想试跑示例可以直接解压源码，准备合成引擎需要 Git 克隆。

## 2026-12-26

This NewMoon AI snapshot brings the ten workspace adapters, the verifier and the delivery tools together on one branch. It includes the [offline quickstart](examples/quickstart/README.md), a [delivery specification](docs/RELEASE.md) and [aggregate results](docs/STATUS.md). The code uses Apache 2.0. Production artifacts stay in separate storage.

## 早期工程记录

以下记录保留已修复问题的背景。早期分支的版本、流水线和归档布局只适用于当时的实现。新部署请从[接入说明](docs/SETUP.zh-CN.md)开始。

### 判零条件必须在题面找得到原句（2026-12-02 盲解质检）

用 DeepSeek-V4.1-flash 对已交付题各盲解一次（54 次），4 个 0 分不是解题者做错，而是撞上题面没写的判零条件：
08/uxplay（题面让「整理仓库」、判据钉死 89 个源文件 sha256）、08/maven-resolver（`/tmp` 残留 ⇒ 0）、
10/lxc（`$DIST` 父目录不可写，`rm -rf "$DIST"` 必挂；**只删这一行重判 = 1.0**）、10/blink（代码指纹必须等于隐藏金标）。
此前对抗设计只查「作弊拿不到分」，「合法解被判 0」这一侧没有检查动作。

- 常设规则 28（`prompts/base/STANDING.md`）：每个判 0 的分支都要么有题面原句、要么合法解碰不到；README 加「判零条件」表。
- `s2-audit` v17：审计第 3b 条，逐条对题面原句，并用随手的合法写法去碰。
- `08-ci-gates`：第六节的「假阴性论证」更正（题面没写的契约不是契约、JVM 不看 `TMPDIR`），首选每例独立 `/tmp`；
  新增第七点五节「钉目标集的粒度要和题面允许的改动一致」。
- `10-env-build`：新增第五点五节（`$DIST` 语义、联网哨兵口径、指纹判据的出口条件两半都要满足）。

## tag 台账（2026-11-29 ~ 11-30）

每个修复一个 tag，**每条都在生产里验过**（不是"提交了"，是在跑的线上能观测到）。
这一批七个洞有个共同特征：**它们都不报错** —— 表现是"慢""没产出""看起来跑完了"。

| tag | 修了什么 | 生产证据 |
|---|---|---|
| `loom-20261129-13` | 一轮跑**两遍**全量臂（闸门顺序 `pkg→arms` 逼出来的：`pkg` 门以 FAIL 级要 `evidence/arms.json` 而引擎不往包里写）。臂门加 `--evidence` 并提到 `pkg` 之前 | 十类闸门顺序 + `--evidence` **10/10**；发布后 **13 个包**的 `evidence/arms.json` 由引擎重写。代价实测：10/tamasfe 的 i8 轮里 2006+982+248 秒 = 54 分钟花在三次跑臂上 |
| `loom-20261129-14` | `ANTHROPIC_API_KEY` 写死成 `sk-local-Loom`，换到鉴权端点每轮 401 而 CLI **静默结束**（看起来像轮次正常跑完） | `LOOM_MODEL_KEY` 命中 2 处，写死的 key 已不存在；156 走中转能起轮 |
| `loom-20261129-15` | 闸门 stdout 被截断就丢判决（`run_gates.sh` 只 grep stdout，声明的 `json` 只被拷走） | **4 份闸门原文**写着「判决取自 …arms.json；stdout 被截断」：`regexp2 i12`、`amfora i7`、`cpulimit i14`、`pcstat i10` —— **救回四个满绿题包** |
| `loom-20261129-16` | 冻结副本已存在时 `exit 2` 在写 `DELIVERED` 之前，标记永远补不上 ⇒ 收割白重试 + 账目两头不对（实物 18 / 标记 20） | **5 条线**有「补记」行：cpulimit、pcstat、sprs、blink、aide |
| `loom-20261129-17` | `load_superset.sh` 把"找 tar"排在"标签是否已存在"之前 ⇒ 预装镜像的料源第一行就 `exit 2`，而 BRIEF 偏偏让作者跑这个脚本 | 标签检查已在第 15 行、早于找归档 |
| `loom-20261129-18` | `make_brief.py` 把**超集底座**也套了 `$LOOM_ORG` ⇒ 换 org 时 BRIEF 指向一个永远不存在的镜像（第一条车道 org 恰好是 `loom`，所以从建库起没暴露） | `loom-src/` 命中 4 处，可变命名空间消失；在第二条车道实测渲染出 `loom-src/apache__flink:v1` |
| `loom-20261129-19` | `model_up()` 只认本地推理服务的形状（`GET /v1/models` + `max_model_len`）⇒ 中转端点永远 DOWN ⇒ **一条线都不派发**（线开出来、输入就绪、守护在跑，只有一行 `MODEL DOWN`，26 分钟零动静） | `_probe_messages` 命中 2 处；156 的 `MODEL UP` |
| `loom-20261130-20` | ① 作者的**角色提示词**只在 `d1`/`i1` 发一次 ⇒ 改了 `implement-author.md` 之后已过 i1 的线永远读不到（16 条在飞的线收到的是矛盾的两份：角色提示词说"收尾跑全量臂"、FIXED.md 说"别跑"）。放进同一个哈希包。② 四条基础提示词 11-29 一天被改 **16 次而版本号一个没升** ⇒ 升版 + 建台账 + 加闸门。③ 每条管线有了**自己的**版本轴（此前只有 04 有） | 见下一节的验证 |

### 版本轴（两个，别混）

- **基础提示词**（十类共用）：`docs/PROMPT-VERSIONS.md`，当前
  `s1-author-v8` / `s1-review-v7` / `s2-author-v20` / `s2-audit-v14`。
- **每条管线自己的**：`adapters/<类>/docs/PROMPTS.md` 里的 `<!-- class-version: vN sha256=... -->`，
  覆盖 `CARD.md` / `JUDGING.md` / `quality.toml`。管线自己找出来的问题改的就是这三样 ——
  自己升版号、自己打 `loom-<类>-v<N>` 的 tag。

`tests/test_versions_bump_with_content.py` 把两个轴都卡住：**改了内容不升版号就红**
（四种突变全抓到：改管线文件不升、改基础提示词不升、删掉版本行、文件头与台账不一致）。


### 加了什么
- **交付前闸门（`[[gates.deliver]]` 的 `official`，十类共用）**：审计判 READY 之后、冻结之前，
  引擎跑完整的四步 —— 转成官方布局（只发七样、不带镜像）→ 跑官方自己的审查检查 →
  **核验随包的成品镜像归档** → 在这个镜像上重跑存在性四臂与全部反向臂。
  不过就不冻结，闸门原文作为下一轮实现输入退回同一个作者会话。
  新增 `core/tools/official_rollout.sh` + `core/tools/to_official.py`；
  `deliver.sh` 成为唯一一道门（闸门没过不冻结）；04 用 `--from` 先走它自己的归一化。
  常设规则 27、实现作者 v19、实现审计 v13 把这件事写进提示词层；
  `tests/test_every_class_has_the_delivery_gate.py` 钉住「每类都有且必过」。
  *为什么*：实现闸门量的是「工作树里这个包 + 本机现成的那个镜像」，而发布出去的是
  转成官方布局之后的那棵树配着随包的镜像归档 —— 两者之间的三条裂缝此前从未对账
  （十类里只有 04 有 harbor 闸门）。
- **交付口径定稿（2026-11-28 用户裁定）：环境以成品镜像交付，不以 Dockerfile 交付。**
  官方的约定相反（不发镜像、`environment` 就是 Dockerfile、对方现场构建），我们不走那条路，
  原因是量出来的：任务镜像从超集派生再压平，超集本身要联网构建，对方拿不到；
  实测一个已交付包的 Dockerfile 全文两行（`ARG BASE` / `FROM ${BASE}`），照它谁也构不出东西。
  于是交付前闸门的第三步是 `core/tools/check_image_archive.py`：
  `IMAGE.json` 的 `id`/`archive`/`archive_sha256` 三项齐全、sha256 **独立重算**一致、
  归档**里面**那个镜像的 config digest 与 `id` 相同（不靠 `docker load` ——
  本地已有同 id 时它是空操作，证明不了归档内容）。`rebuild_not_applicable` 声明随之取消。
- 一套两阶段合成引擎（`core/`，十类共用），十类任务各一个适配器（`adapters/`）。
- 统一交付格式 + verifier 契约 + rollout 契约（`docs/FORMAT.md`），**成品镜像随包交付**。
- 统一的启动方式：`verify.sh` / `run_arms.py` / `rollout.py` / `ensure_image.sh`（`docs/LAUNCH.md`）。
- 原料契约与机器验收：`docs/SUPERSET-CONTRACT.md` + `tools/check_superset.py`。
- 生成周期包：轨迹单独成包给外部监督方看（`docs/TRANSCRIPTS.md`），不进任务包。
- 四份基础提示词 + 每类一张规则卡，`tools/render_prompts.py` 渲染成十条独立管线。
- 闸门：`check_adapter`（适配器完整性 + 引擎干净度，双向）、`check_candidate`、`check_delivery`、
  `leakscan`、`run_arms`（支持相对期望值如 `<solution`）。

### 已经验证过的
- 第 4 类（程序重建）端到端：两道真题转成统一格式，四条臂 1.0 / 0 / 0 / 0；
  把本地镜像删掉后启动器能自己从包里装回来并核对 id。
- 启动链路：`selftest/minipack` 玩具题，作弊臂往工作区写 `reward.txt=1.0` 仍然得 0。

### 修过的（都是实跑或读码发现的）
- `verify.sh` 从任务镜像起容器，导致判据层装的依赖不生效 → 改为从判据镜像起。
- 共用判据外壳把求解者工作区放进 `sys.path`，提交里的 `sitecustomize.py` 能先于一切钩子执行。
- `/logs` 对候选代码可写：中间产物改落容器内 root-only 目录，评分前清掉预埋的 reward。
- 每类自己的门槛值全是死键（闸门不读）→ 通用匹配 `min_*`/`max_*`，候选阶段缺字段直接 FAIL。
- `artifacts` 的 source 写成文件会静默收不到产物 → 硬检查「是目录且等于工作区」。
- 闸门的 TSV 解析：tab 是 IFS 空白，空字段塌缩导致必过闸门的 FAIL 被吞掉。
- 引擎按 `$P/code` 猜自己的位置，导致每 30 秒重启一轮。
- 提示词指向不存在的文档路径（`$P/code/docs/…`）→ 引擎导出 `$DOCS`，实现阶段的输入直接内嵌交付格式。
