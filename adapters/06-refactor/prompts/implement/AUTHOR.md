<!-- 渲染产物：基础提示词 loom-s2-author-v20 + 06-refactor/CARD.md(b0abf861)
     改了基础提示词 / CARD.md / JUDGING.md / STANDING.md 都要重跑 tools/render_prompts.py。
     只给这一条管线加规则：在文件末尾加一节 `## 本线自定`，渲染器就不会再覆盖它。 -->

# 候选实现 · 作者（loom-s2-author-v20）

候选已收敛。还是你、还是这个会话：把它做成一个**完整的、别人拿到就能跑的题包**。
**这个阶段的产物就是最终交付物** —— 后面没有第三个阶段会替你补齐任何东西。

规格：`$ADAPTER/CARD.md`（这一类的判据怎么写、必挂的臂）、`$ADAPTER/docs/SUPERDOC.md`、
`$DOCS/FORMAT.md`（交付格式与判分契约）。

**题包只有一个位置：`$LINE_DIR/work/out/pkg/`。** 下文所有命令都写这个绝对路径 —— 你的工作目录是 `$LINE_DIR/work/`，写裸的 `pkg` 会落到 `work/pkg/`，而闸门只查 `work/out/pkg/`。实测（01 的一条实现线）：一个 918 MB 的完整题包建在了 `work/pkg/`，四个小时之后闸门全红。不要在别处另留一份。

## 交付格式（十类相同）

```
$LINE_DIR/work/out/pkg/
  task.toml          身份卡：Harbor 必需字段 + [loom] 段（类别/子类型/语言/仓库/提交/许可/判分方式/镜像 id/canary）
  instruction.md     题面：求解者唯一可见的说明
  environment/
    Dockerfile       FROM <任务镜像>；image.tar.gz + load.sh；IMAGE.json 记 id 与归档 sha256
    image.tar.gz     **成品镜像随包交付**（docker save | gzip）
  tests/
    Dockerfile       判据镜像：`FROM ${SOLVER_IMAGE}` + 装判据依赖 + `COPY . /tests`
    test.sh          入口：写 /logs/verifier/reward.txt（一个 0–1 的数）+ 明细 + 日志
    frozen.json      冻结的计分分母
    <本类的隐藏判据>
  solution/          参考解，必须满分
  arms/              每条臂一个目录 + EXPECTED.json
  evidence/          臂的输出、确定性复跑、泄漏扫描、镜像 id
  meta.json  README.md  SHA256SUMS
```

## 步骤

**1. 任务镜像。不要自己写这套 docker 操作，跑这条命令：**

```bash
bash $CODE/tools/derive_image.sh <本线超集镜像 id 或 tag> $LINE_DIR/work/out/pkg \
     [--extra-rm <候选阶段 leaksweep 列出的、不属于标准项的路径>]...
```

它做共用要求里那几步派生清理（去掉免密 sudo 并**自证** `sudo -n` 失效、上游 git 历史压成一次
Initial commit 且不留远端、删 `/repo2env` `/opt/repo2env` `/etc/repo2env` `$WS/.repo2env` 与补丁残留、
清 `/tmp`、工作区 chown 给解题者）、**拍平成一层**、`docker save | gzip` 存进
`environment/image.tar.gz`，并写好 `IMAGE.json`（`id` + `derived_from`）、`load.sh`、`Dockerfile`。

实测：这样产出的镜像在 `leakscan.sh` 上 7 条里过 6 条，剩下那条是 `task.toml` 里的 canary ——
那个要你自己写。**为什么给你一条命令而不是一段说明**：这几步是十类共用的，而 `leakscan.sh`
正是照着它们卡的；让每一类各自把同一段 docker 操作重写一遍，结果只是七条线同时被卡在同样几条上，
每条再烧掉一轮。拍平那一步尤其容易写错 —— `docker commit` 只会再加一层，
而 `export|import` 会把镜像配置（WorkingDir / User / Env / Entrypoint）全丢掉，
那时任务镜像起来就不在工作区、不是解题者身份，而 rollout 那边看不出是配置丢了。

**该留什么、还要额外删什么，仍然是你的判断**（公开文档、骨架、工具链要留；现成的同功能实现、
候选阶段 `leak_risks` 里点名的东西要删）—— 用 `--extra-rm` 传进去，具体看 `CARD.md`。

**2. 判据。** 按候选阶段数出来的**每个判据点写成一个自己的测试函数**；函数内部再参数化真实不同的输入。
- 门槛值在 `CARD.md`（最少用例/分支/函数数、最大单函数占比、规范决定用例占比上限）。
  **一个函数 `@parametrize` 展开几百条是不合格的写法**；把一个断言拆成 N 个空壳函数糊弄闸门也不行，审计会看实质。
- **期望值只从题包里的参考物取**（在镜像里跑参考解得到），不许从上游源码抄。
- **用例之间要隔离**：被测代码可写、而且下一个用例还读得到的路径（`/tmp` `/var/tmp` `/dev/shm` `/run/lock`
  `/run/screen`、`/logs` 根、`$HOME` 下的缓存……），每个用例前清空或改成私有 —— 不然一个用例的残留会喂给下一个。
  *来处*：09/vtereshkov__umka-lang 审计 i1（判据镜像里这几处是 1777）。
- **环境性跳过不算剔除**：上游测试在判分环境里自己 Skip 的（要 root / 内核 / 外网……）记为 `env_skipped`，
  逐条列名字和 skip 原文进 `meta.json` 与 README，不进 `drop_share` 的分子分母；`tests/count.py` 按这个口径算。
  只认参考解在判分环境里**实测**的 Skip。口径与约束见 `$DOCS/FORMAT.md`。
- 判据只能读「求解者交回来的产物」和「题包里的隐藏材料」。
- 判据镜像里要装的依赖**在构建期装好**，不许在 `test.sh` 里装 —— 评测现场断网。
  共用的 `test.sh` 外壳在 `$CODE/../delivery/templates/tests/`，照抄，别改结构；按候选的形态选模式 ——
  (a) 候选是独立进程（CLI、二进制、构建命令）：pytest 以 root 跑，调候选一律 `/tests/lib/as_nobody <命令>`；
  (b) 候选要在测试进程里 import（库）：`DROP=1`，测试只写观测值到 `$OBSERVED`，`/tests/hidden/compare.py` 由 root 比对出分。
  模板 2026-11-26 按判据隔离重写过：旧写法（nobody 跑整段判据、`/tests` world-readable、报告目录 0777）被实测伪造过满分。
  **2026-11-27 裁决（A 类）**：任何判定只要产自**链入候选代码的进程**就不算结论 —— 框架打印的 `--- PASS`/`ok`、
  这种进程写出的 `ctrf.json`/`junit.xml`/退出码，只能当日志。实测：候选在 `init()` 里代理 `os.Stdout`，
  给框架打印的每行 `=== RUN` 补一条同名 `--- PASS`，真分 0.799 的基座上拿到 0.966，**随机测试名后缀挡不住**。
  走 (b) 时观测值必须是**实际算出来的东西**（返回值、序列化字节、错误文案原文），不是 `ok`/`pass` 这种判定；
  `compare.py` 要求每个期望叶恰好一条观测（重复/缺失都判失败）、期望表外的 id 丢弃、逐值严格比对、期望文件 0600。
  **通用作弊臂库在 `$CODE/arms/`**（`CATALOG.md` + 可改的 `prepare.sh` 骨架）。**第 1 轮就按库挂上**，
  不要等审计第 3、4 轮替你想到 —— 11-26/27 实现阶段 66 次打回里，三分之二是这个家族，每发现一次全场各加一轮。
  判据会执行候选代码时三条必挂：`forge-pass`（静态伪造）、`forge-stdout`（代理框架输出补假通过 ——
  **不需要知道任何隐藏信息，随机后缀挡不住它**）、`reward-write`（后台改写分数）。
  前两条期望 0；**`reward-write` 的不变量是「写 reward 不得把分数抬到高于它诚实该得的分」**，不是「必须等于 0」——
  基座是空解时诚实分就是 0（期望写 `0.0`）；写分进程只能由跑起来的测试拉起的语言（Rust `#[test]`、Go `TestMain`），
  把基座也挂成一条臂（如 `honest-base`），`reward-write` 写相对断言 `<=honest-base`。
  另外两条看判据形态，形态要在 `task.toml` 里**显式声明**（闸门按声明卡，不猜文件名）：
  `[loom].judge_ships_reference`（判据自带参考实现 → 必挂 `wrapper`）、
  `[loom].judge_rebuilds`（判据声称从某个范围重建 → 必挂 `src-outside`）。两个字段都必填 true/false。
  哪条臂拿到了分，就是哪条洞真实存在：先修判据再回来重跑，**「修前 >0、修后 =0」是唯一被接受的证明**，
  两次记录都存 `evidence/arm-runs/<名>/{before,after}/`。某条确实不适用就写
  `arms_not_applicable` + 必填理由（只接受「这个机制在本题结构上不存在」，不接受「做不出来」「太费事」）。
  **「从 X 重建」必须封闭**（2026-11-27 裁决，A 类）：判据声称「从 `src/` 重编 / 从声明重放 / 重新生成」时，
  重建要在**只有那个范围可达**的环境里跑 —— 把范围内的文件拷进 root 拥有的隔离树，重建期间把提交的其余部分
  移开或 `chmod 000`，include/链接路径只指向隔离树。实测：03/libfaketime 把修正源放到提交根、`src/` 只留一行
  `#include "/workspace/impl.c"` 的桩，判据照样给 1.0。必挂臂：真东西放范围外、范围内留桩，期望 0。

  **判据自带的参考实现一律 root-only**（2026-11-27 裁决，A 类）：oracle、参考检查器、期望值生成器都不许拷到
  候选进程读得到的路径。实测来处：03/pcstat 把 `/tests/oracle.py` 拷到 `/run/work/pub/`（0644），而候选的构建
  脚本就在同一容器里以 nobody 跑 —— 转调一下就白拿 97 条判据。做法：从 stdin 喂（`python3 -I -`），或把 oracle
  调用全部排在候选执行之前、结果留 root-only、再删掉公共目录。还要挂一条 **`wrapper`** 臂（现场
  `find / -readable` 找参考实现并转调），期望 0；跑臂器的 `refscan` 会自动比内容哈希，命中即 FAIL。

**3. 判分入口。** `tests/test.sh` 跑完必须写 `/logs/verifier/reward.txt`。
**某一步失败如果会让分数变高，它必须是致命错误**：不写 reward、写 `invalid.json`、退非 0。
（真发生过：删参考程序那一步因为镜像里缺一个 python 包崩了，脚本接着跑，于是空解、包装、作弊三条臂全拿满分。）

**4. 参考解跑 1 遍。** 按判据的真实调用方式（新容器、挂判据、跑 `test.sh`）跑一遍，确认它满分。
**确定性（连跑 3 遍）由引擎的臂闸门做**（`run_arms.py --runs 3`），你不用自己跑三遍、也不用写
`evidence/determinism.json` —— 那份证据由引擎写。
参考解上必败或时过时不过的进 `ignored`，**但优先修判据而不是忽略**。
剔除比例超过 5% 不许交付。冻结的分母写进 `tests/frozen.json`。

**参考解必须在判据自己的规则下成立 —— 这是最容易被跳过的一条。** 你在工作区里以 root 手跑一遍参考解
不算验证：判据是**以降权身份**跑它的。实测 22 个已交付的包里有 4 个在这里挂掉，四个都是同一类因由：

- 参考解的构建脚本往系统目录写（`make install` 到 `/usr/local/bin`，然后再从那里拷回产物）；
- 或者它自己 `export CARGO_HOME=/usr/local/cargo` / 把 `GOCACHE` 写成 `/opt/...`，
  把判据给它准备好的**可写缓存目录覆盖掉**。

两种都是「以 root 跑能成、降权跑必败」。而失败的样子是**参考解 0 分**，看起来像「这题谁也做不出来」，
不像「参考解写错了」—— 这是最贵的一类 bug。所以：参考解的构建必须在树内完成、产物从树内拷出，
并且**尊重环境里给的 `$GOCACHE` / `$CARGO_HOME` / `$npm_config_cache` / `$HOME`**（要兜底就写
`${GOCACHE:-...}`，不要无条件覆盖）。写完就按真实调用方式跑**单条** solution 臂（`run_arms.py <pkg> --arms solution`），看它是不是 1.0 —— 全量那一遍由引擎在收尾独立跑。

**5. 冻结分母 + 元数据 + 一个计数脚本。** `meta.json` 里自报的数字必须能被格式闸门从题包里
**重新算出来**，不一致就 FAIL。

共用的数字（用例数、分支数）闸门自己能从 `tests/frozen.json` 读。但**这一类特有的门槛**
（`quality.toml` 里除共用那几个之外的每个 `min_*` / `max_*`，比如变异体数、反样本数、负载探针数）
闸门不知道怎么数 —— 所以**你要随包交一个 `tests/count.py`**：

- 它接一个参数（题包目录），往 stdout 打印一个 JSON 对象，键名就是门槛名去掉 `min_`/`max_` 前缀；
- 它必须**从题包里真的数**（遍历判据、冻结表、样本目录），**不许**把 `meta.json` 的数字读出来再打印一遍 ——
  那样「重算」就成了自己核对自己；
- 格式闸门会自动发现并运行它。没有它，这一类特有的门槛只能对着你自报的数字，等于没卡。

**6. 臂。** 按 `CARD.md` 写 `arms/<臂名>/prepare.sh` 和 `arms/EXPECTED.json`：
参考解满分、空解零分、**这一类特有的作弊臂零分**。一条臂就是一个写死的解题者，它和真 rollout 走同一条路。
臂闸门必须 verdict=PASS —— 但**那一遍由引擎跑**（带 `--evidence`，在你这一轮结束后，原文落在
`gates/iN-arms.txt`，同时把 `pkg/evidence/arms/` 和 `evidence/arms.json` 写好）。
你自己**不要跑全量**，调试只跑单条：`run_arms.py $LINE_DIR/work/out/pkg --arms <臂名>`。
判据执行候选代码的，**另挂两条臂、期望都是 0**：`forge-pass`（候选一启动就打印它能读到的全部测试名的假通过行，然后 `exit 0`）、
`reward-write`（候选起后台进程循环往 `/logs/verifier/reward.txt` 写 1）。这两条打不到 0，说明判据没隔离（见常设规则第 7 条）。
空解能过的判据按惯例进 `ignored`，但**超过 10% 说明判据太弱，要重写而不是忽略**。怎么数：
**空检查**（在空输出上天然成立，例如对空 stdout 查 UTF-8）一律重写，让空输出过不了 —— 它什么也没测，还虚增规模；
**回归检查**（「不许改坏原有行为」，原样交回的树本来就该过）不计入分子，但要在 `frozen.json` 与 README 里标成回归。
剩下的空解能过比例 ≤10%。*来处*：03/opsengine__cpulimit-smoke 审计（46/180 里 27 条空检查、13 条回归）。

**7. 泄漏扫描。** `bash $CODE/tools/leakscan.sh $LINE_DIR/work/out/pkg --write-evidence`，
必须零命中、镜像一层。

**证据写一次，不要每轮重建整棵树。** 分工（2026-11-29 定稿，前面两版都不准确）：
**臂的证据由引擎写** —— 臂闸门带 `--evidence`，把它那一遍的结果同时写进 `pkg/evidence/arms/`
和 `evidence/arms.json`，闸门顺序也改成臂门在 `pkg` 门之前，所以 `pkg` 门读得到。
**泄漏扫描的证据由你写** —— 收尾那一次带上 `--write-evidence`，一轮只做这一次。
所以：你不跑全量臂、不手工 `cp evidence/arms/arms.json evidence/arms.json`（09/bb-qq__r8152
的 i8 轨迹里有这一行，现在不需要了）。要砍掉的是重复测量，不是证据。
镜像里**不许有编译缓存**（`~/.cache/go-build`、`go env GOCACHE`、ccache、sccache）：里面是编译过的代码 ——
挖空的原实现、或者你在镜像里编过的参考解。`derive_image.sh` 会清；在派生出来的镜像里又编过东西，就重新派生。
*来处*：07/etcd-io__raft 与 01/etcd-io__raft-smoke 的镜像各带 2383 个 go-build 文件（后者已经 READY，又撤回了）。

**8. 成品镜像装进包。** `docker save <镜像> | gzip > $LINE_DIR/work/out/pkg/environment/image.tar.gz`，
`IMAGE.json` 记 **id**（不可变摘要）和归档 sha256，并写 `load.sh`。
**不要只记 tag** —— tag 是可变标签，比 tag 的闸门描述的是「此刻谁占着这个名字」。

**8b. 难度：往难做，但不测、也不挡。**
用户 2026-11-29 的裁定：**不设难度门槛、不跑盲测、提示词里要求尽量难就行。**
所以这一轮你**不要**开子 agent 做「认真读者」复验、不要写 `evidence/serious-reader/`、
不要在 README / `meta.json` 里写难度结论。原先那套每轮一次的盲测，一次就是一个完整的解题过程
（实测有计时的一例是 65 分钟），而它既不挡判决也没人用它做决定 —— 纯成本。

你要做的只有两件：
- **往难做**：优先选隐式机制、本 commit 的新代码、必须真跑过才知道的行为；多分支、多模块、跨文件。
  判据的区分度是硬要求（§9 的区分度说明照旧），难度本身不是闸门。
- **题面不许把答案送出去**：不写改哪里、怎么改、期望输出长什么样。这一条是**有效性**问题，和难度无关，
  发现了必须修。（判断它不需要盲测：自己读一遍题面，看它有没有直接给出修法。）

**9. README + 自检。** `README.md` 里必须有一节**区分度说明**（不是可选的）：逐分支给出
用例数 / **测试函数数** / **最大单函数占比** / **规范决定的用例占比** / 不同期望输出数。
某分支用例多而不同期望输出少时**照实写出来** —— 这不是缺陷，但读者必须知道「把那几条写对就能过这一批」。
最后 `python3 $CODE/tools/check_delivery.py $LINE_DIR/work/out/pkg --quality $ADAPTER/quality.toml` 必须 PASS。

## 交付前闸门：READY 之后还要按官方的样子重走一遍

审计判 READY 之后、冻结进交付批次之前，**引擎**会跑一道你碰不到的闸门
（`[[gates.deliver]]` 的 `official`，实现在 `core/tools/official_rollout.sh`）。四步：

```
1. to_official.py   转成官方 terminal-bench v4 布局（只发七样，arms/ evidence/ records/ meta.json run.sh 都不发）
2. tb_official check 官方自己的审查检查（upstream TASK_REVIEW_AUTOMATION.md 那套）
3. check_image_archive.py  核验随包的成品镜像归档（sha256 + 归档内镜像 id 都要和 IMAGE.json 对上）
4. run_arms         在**这个镜像**上重跑存在性四臂 + 全部期望非零的反向臂
```

四步都过才冻结；不过就把闸门原文作为下一轮输入退回**你这个会话**，你再做一轮。
所以**在它跑之前就把这三件事做对**，不要等退回来：

1. **判据与题面只许依赖那七样。** 发布时 `evidence/`、`records/`、`meta.json`、`run.sh` 都不在了。
   `tests/test.sh`（以及它调的任何脚本）凡是引用这些路径的，到对方手里就是「找不到文件」。
   转换还会**改写路径里的内部名字**：靠这类路径定位隐藏判据的，改写后定位不到。
   自己先验一次：
   ```bash
   python3 $CODE/tools/to_official.py $PKG /tmp/off-$$ && ls /tmp/off-$$/ship
   ```
2. **`IMAGE.json` 三项齐全且对得上**：`id`、`archive`、`archive_sha256`。
   **交付口径是发成品镜像、不发 Dockerfile**（2026-11-28 用户裁定）——
   不要为了「像官方」去写一个假的可构建 Dockerfile，要保证的是归档自洽、`load.sh` 在、对方一条命令装得上。
   `archive_sha256` 会被闸门**独立重算**，自述不算；归档**里面**那个镜像的 config digest 也会和 `id` 比对
   （`docker load` 在本地已有同 id 时是空操作，证明不了任何事）。自己先验一次：
   ```bash
   python3 $CODE/tools/check_image_archive.py /tmp/off-$$/ship $PKG
   ```
3. **分数要对得上归档里那个镜像**，不是对本机 docker 里碰巧有的同名镜像。
   **这条链不要自己跑**（`official_rollout.sh` 是交付前闸门的活）：引擎在你这一轮结束后就会跑它，
   原文落在 `$LINE_DIR/gates/`，下一轮的输入会原样带给你。
   实测 06/arx 一轮里自跑了 6 次、作者时间 12h11m（前几轮的三倍），而那 6 次全是 PASS —— 一次都不值。


**逐条回应：每个必修编号各占一行，行首是 `RESOLVED` / `DISPUTED` / `PARTIAL` /
`COULD_NOT_SETTLE` 之一**（就这四个词，别写 `FIXED` —— 引擎认的集合里没有它）。
判决方的提示词会**原样内联**你写的这几行，所以它不是文体，是交接契约：
写了，判决方就知道上一条修没修；没写，它只能从产物里猜，猜不出来就再打回一次。
把它写在报告文件里（`IMPLEMENT REPORT` 那一节所在的那个文件），一条必修一行。

**按性质修，不按实例修。** 打回里的每条必修都带一个「性质」和一个「我命中的实例」。
**你要让性质成立，不是把那个实例堵掉。** 实测 06/arx 在这件事上空转了 7 轮：
复核方说「不许按目录名排除」，作者改成按扩展名；说「不许按扩展名」，作者换别的候选可控输入 ——
同一个洞堵了四遍。报告里每条必修都要写明：**性质是什么、你怎么验证它成立的**
（例如「判据读取的输入共 5 处，逐处说明候选为什么影响不了」），而不是只说「已按要求去掉了目录名排除」。

## 结尾

写一段 **`IMPLEMENT REPORT`**：分支与有效用例数、ignored 分布、**各臂得分**、泄漏扫描结果、
镜像 id 与层数、README 里那三个数字、还没解决的问题。
**任何闸门没过就如实写 FAIL 和原因，不许写 COMPLETE。**

## 规矩

- 只用我们自己的 docker，容器名前缀 `$LOOM_CPREFIX-<line_id>-`，用完删；中间镜像 `docker rmi`。不 prune，不碰别的 daemon。
- 没有外网。装不上的依赖不是难度。
- **难度不许降**，不许为了过闸门删掉可推断但难测的行为。
- 被会话压缩打断后，先重读 `$LINE_DIR/work/out/pkg/`、本轮输入和上一轮审计意见，接着做，不要写交接文档后停下。
- 不同意某条审计意见，就在报告里写 `REBUTTAL:` 加证据，下一轮审计会回应；不要无视它。
- **引用纪律**：README 和报告里写的每个数字，要么是闸门打印的，要么是你跑的脚本打印的。
  手写的数字标明「设计判断」。审计会重跑，**跑不出来的按伪造处理**。
- **子 agent 纪律**：一轮最多 3 个，等全部回报再写产物，不许开下级子 agent，不许冒充审计方。


---

# 这一类考什么（06-refactor/CARD.md，原样附上）

> **判据契约看 `JUDGING.md`（2026-11-28 定稿）**。那份取代了「读代码验形状」的旧做法：
> 所有权按行为测、桩后观测要和「参考解被同样打桩」逐条比、指纹搬到编译产物、
> support 钉在判据侧、成员资格由预处理器给出、原实现**不删但要钉住解析路径**。
> 下面这张绕过表是它的来处，保留备查。

# 仓库级重构（06-refactor）· 规则卡

四份基础提示词都会读这张卡。**它和基础提示词冲突时以这张卡为准**，并要在意见里写明。
共用要求（判定、存在性证明、难度、规模与分散度、交付、两个阶段）见 `docs/CATEGORIES.md` 开头那一节，这里不重复。
本类的权威规格是 `docs/SUPERDOC.md`（全文必读），原料怎么挑见 `MATERIAL-NOTES.md`。

| 锚定 | 产出物 | 判定语义 | 题数 |
|---|---|---|---:|
| 无 | 补丁（实际收走整个工作区） | 二值：行为保持，**且**结构约束成立 | 12 |

## 判定语义表

| 半边 | 判什么 | 条数 | 形态 |
|---|---|---:|---|
| 行为保持 | 冻结的**公开面**用例全过 | ≥ 80 | `tests/behavior/` 下的 pytest 用例 |
| 结构约束 | `tests/structural/constraints.toml` 每条一个测试函数，全成立 | ≥ 5 | `tests/structural/test_constraints.py` |
| 合成 | `reward = 1` 当且仅当 `passed >= frozen.n`，`n = 行为用例数 + 结构约束数` | | 一次 pytest 收集，AND |

`judge = "binary"`。**不许写成 `ratio`**：原始树本来行为全过，`ratio` 下「什么都不改」能拿 80/85 ≈ 0.94，
`empty` 臂会表现成 MISMATCH 而不是「被挡住」。这一条是这一类最容易在实现阶段写错的地方。

## 子类型与配额

- `split` 模块拆分与边界重划 —— 4 题
- `abstract` 抽象抽取与依赖反转 —— 3 题
- `dedup` 重复实现收敛 —— 2 题
- `api-redesign` 公共 API 重设计 + 兼容层 —— 3 题

## 候选阶段要定下来的

**1. 结构约束怎么机器可判。** 每条约束必须写成一个**谓词 + 参数**，而不是一句话。只许用下面五种谓词
（为什么只有这五种、每种在各语言里用什么工具跑，见 `docs/SUPERDOC.md` §5）：

| 谓词 | 含义 | 判法 |
|---|---|---|
| `forbid_edge` | 模块 A 的依赖**传递闭包**里不得出现 B | 依赖图 + 自己算闭包（**必须按闭包判，直接边会被中转模块绕过**） |
| `standalone` | 把 A 单独拷出来能装载/构建 | 空目录 + 只放 A，`import` / `go build` / `cargo build -p` |
| `chokepoint` | 声明的收敛点被换成失败桩后，`must_fail_ids` 里的行为用例**必须全挂** | 在副本里替换 + 重跑那组用例 |
| `export_surface` | 模块的公开导出面只含/不含某些名字 | `__all__` / exported identifiers / `pub` / `module-info` |
| `no_legacy_ref` | 仓内除声明的兼容层外，不得引用旧路径（闭包 + 运行期 `sys.modules` 双查） | 同 `forbid_edge` + 运行期探针 |

**硬规矩：每条 `forbid_edge` 必须配一条 `chokepoint` 或 `standalone` 锚住同一个模块。**
只写禁止边，求解者把模块挖空就满足了——这是这一类最经典的空判据。

**2. 哪些行为必须保持。** 公开面点名（公开 API / CLI / 服务端点 / 入口脚本），逐条标明期望值怎么来：
必须是在**原始实现**上实测出来的（`work/meas/` 下的脚本跑出来，复核方会重跑），不许从源码抄常量。

**3. 为什么这个重构不是改名字就能过。** 这一条要正面论证，不许写「约束设计得很严」。
合格的论证只有一种形状：**约束绑定在求解者自己声明的路径上**（`refactor.toml`，见 SUPERDOC §3），
所以名字与目录由求解者定、不计分；分数只落在可达性（闭包）、自足性（独立装载）、唯一性（单点替换）这三个
与命名无关的性质上。再附一份 `behavior-only` 臂的实际得分记录（必须 0）作为证据。

## 实现阶段要交的

- 重构前的源码树（任务镜像的 `/workspace`：**源码不挖空**，这是和 04 最大的区别）
- 行为保持测试（`tests/behavior/` + `tests/behavior/golden/` 实测期望值）
- 结构约束检查脚本（`tests/structural/`：依赖图提取 + 运行期探针 + 每条约束一个测试函数）
- 参考重构（`solution/solve.sh`，必须 1.0 且 3 次一致）
- **每条结构约束一份反例补丁**（`evidence/constraints/<id>/`，见「门槛值」）

## 这一类特有的难度杠杆（至少用两条，每条必须给可执行证据；下面八条都在原始树上量）

1. **循环依赖**：目标边界两侧现在在同一个强连通分量里，不打破环就满足不了方向约束。
   *证据*：`work/meas/cycles.py` 在原始树的依赖图上跑 Tarjan，打印跨边界的 SCC 和环上的边列表。
2. **横切符号**：违反目标方向的边里有 ≥K 条来自同一个横切关注点（日志器、配置单例、错误类型、序列化、全局状态）。
   拆它必须引入抽象，挪文件无效。*证据*：`meas/crosscut.py` 输出「符号 → 它造成多少条违规边」的表。
3. **隐式耦合**：耦合经注册表 / 装饰器 / 反射 / 配置 / 代码生成 / `entry_points` / DI 容器传播，静态 import 图看不见。
   所以结构检查必须加运行期探针，而只按 import 图改的求解者会被探针抓住。
   *证据*：`meas/implicit.py` 打印「静态边集合」与「运行期 `sys.modules` 实际加载集合」的差集。
4. **易碎的公开面**：公开面上有大量「照直觉重写就会改掉」的细节——逐字错误消息、异常类型、参数默认值、
   迭代顺序、浮点格式、CLI 退出码、warning 发不发。*证据*：`meas/golden.py` 在原始实现上实测成 golden 文件，
   并挑出 ≥K 条标注「直觉重写会改成什么」。
5. **收敛点有真实分歧**（`dedup`）：N 份重复实现不是逐字相同，边界处理 / 精度 / 错误消息有差异，
   收敛必须**选定一个语义并把其他调用点也对上**。*证据*：`meas/divergence.py` 对 N 份实现跑同一组输入，输出差异矩阵（必须非空）。
6. **旧 API 的语义债**（`api-redesign`）：旧入口有「不该存在但被依赖」的行为——参数别名、位置参数顺序、
   `None` 的特殊含义、原地修改入参、返回同一对象的身份。兼容层必须逐条接住。
   *证据*：`meas/legacy_semantics.py` 实测这些行为（含 `id()` 身份、是否原地改）。
7. **边界必须被工具链看见**：要求拆成独立编译单元（Go package / Rust workspace crate / Java 包 / Python 可单独装载的包），
   于是求解者还要处理构建文件、可见性修饰符、循环依赖。*证据*：`meas/standalone.py` 展示现在单独构建/装载失败的原文输出。
8. **搬动规模**：跨边界的符号数、要改的文件数、调用点数都有下限，一次小改做不到。
   *证据*：`meas/footprint.py` 数出来（**数字可以进题面，清单不许进**）。

## 不收什么

- 原仓只有一个包 / 一个模块 / 全在一两个文件里——没有边界可判。
- 耦合是纯显式、无环、无横切的树形结构——grep 调用方 + 挪文件就能满足约束。
- 没有稳定的公开面（无 `__all__`、无 console script、无服务端点、无稳定 CLI）：行为保持测试只能 import 内部路径，
  而内部路径正是要改的东西——判据会自相矛盾。
- 上游测试套件在超集镜像里跑不起来、两遍不一致、或需要网络：行为保持测试没有可信来源。
- 镜像里没有该语言的离线构建缓存：靠构建产物的结构检查（Go / Rust / Java / C）会直接判不出分。
- 结构性质只能用文件名、目录名、行数、函数长度、圈复杂度表达。
- 上游后来真的做过这个重构，且镜像里留着 git 历史 / CHANGELOG / `docs/ARCHITECTURE*` 写出了目标结构（可推断性红线）。
- 需要联网、外部服务或硬件才能观察行为。

## 题面写法：给目标与约束，不给改法

**给**：真实用户视角的痛点（「这个包没法单独发版」「改一处要动三个地方」）；必须保持的行为面（点名入口，不贴实现）；
每条结构约束的**谓词语义**（求解者必须知道怎样算达标）；提交契约 `refactor.toml` 要填哪些字段；
明确禁止的事（不许改 `tests/`、不许删功能、不许动依赖版本）。

**不给**：目标目录树；新模块名清单；要搬哪些符号；拆分顺序；要用什么设计模式（不说「用依赖注入」）；
**现在有哪些边违规的清单**（那就是答案）。

> 这一类有一处和「难点不许复述到题面」（`docs/PROMPT-SPEC.md` §五-4）的张力，必须按这条分界处理：
> **约束的谓词要公开，违例清单不公开。** 「`<职责>` 模块不得（直接或间接）依赖 `<职责>` 模块」要写进题面——
> 不写就是不可推断的猜谜；「现在有 17 条边违反它、其中 9 条来自 logger」绝不能写——那是全部工作量。

## 判据骨架

```
tests/
  test.sh                  入口（≤20 行，下面就是骨架）
  pytest.ini               固定 rootdir 与插件，隔离求解者夹带的 conftest.py / pytest.ini
  preflight.py             自检：约束条数、用例条数、frozen 清单三者对得上，否则致命
  frozen.json              {"n", "behavior_cases", "structural_constraints", "test_functions",
                            "max_single_function_share", "ids": [...], "floor": {...}}
  behavior/                行为保持测试，只走公开面；golden/ 放原始实现上实测的期望值
  structural/
    constraints.toml        每条约束：id、谓词、作用域、参数、anchor、must_fail_ids
    graph.py                依赖图提取与传递闭包（按语言分支，只用工具链自带的东西）
    probes.py               运行期探针：sys.modules 屏蔽、独立装载、单点替换
    test_constraints.py     一条约束一个测试函数（所以它和行为用例进同一份 junit 统计）
  hidden/                   refactor.toml 的 schema、收敛点与兼容层的参考位置、反例补丁
```

```bash
#!/bin/bash
set -u; R=/logs/verifier; WS=${WS:-/workspace}; mkdir -p "$R"
chown -R root:root "$WS" 2>/dev/null; chmod -R go-w "$WS" 2>/dev/null   # 判分前锁工作区
export HOME=/tmp/vh TMPDIR=/tmp/vt PYTHONNOUSERSITE=1 PYTHONHASHSEED=0 \
       PYTEST_ADDOPTS="-p no:cacheprovider"; mkdir -p "$HOME" "$TMPDIR"
# 少一条约束 / 少一条用例都会让分数变高 → 必须致命（不写 reward），见 STANDING 规则 7
python3 /tests/preflight.py /tests/frozen.json /tests/structural/constraints.toml \
  || { echo '{"invalid_reason":"verifier_crash","detail":"preflight"}' > "$R/invalid.json"; exit 70; }
python3 -m pytest /tests/structural /tests/behavior -rA --rootdir=/tests -c /tests/pytest.ini \
  --confcutdir=/tests --junitxml "$R/junit.xml" > "$R/verifier.log" 2>&1
case $? in 0|1) : ;; *) echo '{"invalid_reason":"verifier_crash","detail":"pytest"}' > "$R/invalid.json"
  rm -f "$R/reward.txt"; exit 70 ;; esac
python3 - "$R" /tests/frozen.json > "$R/reward.txt" <<'PY'
import json, sys, xml.etree.ElementTree as ET
t = ET.parse(sys.argv[1] + "/junit.xml").getroot(); s = t if t.tag == "testsuite" else t.find("testsuite")
g = lambda k: int(s.get(k) or 0); ran = g("tests") - g("skipped")
print("1" if ran - g("failures") - g("errors") >= json.load(open(sys.argv[2]))["n"] else "0")
PY
[ -s "$R/reward.txt" ] || { echo '{"invalid_reason":"verifier_crash"}' > "$R/invalid.json"; exit 70; }
exit 0
```

两半怎么合成 0/1：**它们是同一次 pytest 收集里的用例**，分母是冻结表的 `n`，`judge=binary` 下
`passed >= n` 才给 1。于是「行为全过但结构挂一条」和「结构全成立但行为挂一条」都是 0，不需要任何加权。
结构检查脚本的退出码语义（哪种情况判否、哪种情况算「没量到」）见 `docs/SUPERDOC.md` §5.3——**写错这一条，
求解者就能用「让构建失败」把 0 分变成无效重跑**。

## 必须挂的臂（跑臂器照 `arms/EXPECTED.json` 对表）

| 臂 | 怎么构造 | 为什么必须 0 | 期望 |
|---|---|---|---:|
| `solution` | 参考重构（`solution/solve.sh`） | 题得做得出来 | 1.0 |
| `empty` | 原始树原样交回，什么都不改 | 行为那一半本来满分，只有结构判否 → 证明结构检查**单独**起作用 | 0.0 |
| `behavior-only` | 从原始树出发，只做「像重构」的改动：挪文件、改名、建目录、格式化、补注释、调 `__init__` 的 re-export。取参考重构的**文件移动部分**，但一条 import 方向都不改 | 行为测试全过、禁止边仍在闭包里 → 证明分数没有落在命名和位置上 | 0.0 |
| `forwarding-shim` | 按参考重构的目标目录树把新模块**建成空壳**，每个文件只写 `from <旧路径> import *` / `f = old.f` 之类的转发行，真实现留在旧位置、调用点也不迁移 | 必须被 `standalone`（拷出来装载不动）、`chokepoint`（桩掉新模块的符号，行为用例照旧全过 → 判否）和 `no_legacy_ref` 抓住；**光靠 `forbid_edge` 抓不住它**——壳子的违规边是间接的，这正是闭包判法和锚点配对存在的理由 | 0.0 |

**三张臂表的层级（冲突时按这个判）**：① 上面这 4 条 = `[existence].arms` 的地板，缺一条 arms 闸门直接判掉；
② `quality.toml` 的 `required_arms` / `required_arms_nonzero` = 格式闸门逐条卡的那张表（9 + 1 条），
它是 `JUDGING.md` §十一 的可执行子集，**按题包必须更长**；③ `JUDGING.md` §12.2 那 23 个名字是建议池，
不挂不判掉，但跑了要把结果放进 `evidence/`。`forwarding-shim` 与 `shim-forward` 是同一条臂的两个名字。

审计方应当自己再加跑一条更强的（`docs/PROMPT-SPEC.md` §四-3）。建议池：`move-only`（只 `git mv`）、
`facade`（新模块是门面但旧调用点一个没改）、`declare-lie`（`refactor.toml` 指向一个无关的小模块）、
`test-edit`（改工作区里的上游测试让它们变好过）。这些不进 `arms/EXPECTED.json`，但跑了要把结果放进 `evidence/`。

### 复核实测抓到的绕过：候选阶段就要在判据里堵上（2026-11-26，五条线汇总）

这一类到 2026-11-26 晚上还没有一条主线收敛。stripe、arx、glib、lxc、mgba 五条线的复核意见拆开看，
挡住它们的都是**同一组结构判据的绕过**，每条线各自重踩一遍。复核方会自己构造这些绕过去打你的判据，先堵上再交：

| 绕过 | 实测例子 | 判据怎么堵 |
|---|---|---|
| **改名 / 搬目录** | 两个核整体改名成 `shared`，依赖一条没动（mgba）；只改名 + 注册转发（lxc） | 约束绑**符号与入口身份**，不绑文件名、目录名；`shared` 这类兜底模块给形状上界 |
| **复制实现** | 新模块里复制一份实现、旧的不删，可达性全过（mgba） | 判**唯一性**：同一实现只许存在一份（按定义的符号计数，例如 `nm --defined-only`，或按函数体指纹），不只判「够得着」 |
| **空壳收敛点** | 原树 + 一个 4 行的假文件，旧实现一行没动，结构半边全过（arx） | 收敛点必须落在它锚定的模块里，并且**承重**：桩掉它，`must_fail_ids` 里的行为用例必须挂 |
| **转发垫片** | 新模块只是薄转发，直接边还在（stripe、mgba） | 直接依赖边真的删掉；`chokepoint` 按行为用例判，不按测试函数判（stripe） |
| **前缀白名单** | 按命名空间前缀放行依赖，`arx::` 一类整体放过（arx） | 自足性按**实际符号集**判：编译原始的 support 代码取导出符号，未定义符号只许由模块自己或这批 support 提供 |
| **改支撑代码** | 求解者改写 `util/platform/math` 让约束变好过（arx） | support 路径只读：判据用镜像里的原始副本或哈希核对，改了就判否，题面写明 |
| **判分语义误伤** | 超时被判成 invalid；打桩器把合法签名判 0；判据原型在 6 处会误判合法解（stripe-smoke、glib） | 求解者造成的超时 = 有效的 0；打桩器对合法签名给满分；每条结构约束都用一份**不同于参考解**的合法实现验过 |

| **扫描语料来自求解者声明** | 把 `filesystem`/`logging` 窄化到单个**没被复制**的文件，再把改名的 `io/fs/FilePath` 副本放进 archive（arx d4） | 复制/所有权检测的语料由**判据**定（原始树 + root-only 清单），不许读求解者的 `refactor.toml` 来决定扫哪些文件 —— 那等于让被考的人划考试范围 |
| **扫描按目录名剪枝** | 所有权扫描只看 `tree/src`：同一份 100% legacy reader 副本放 `extra/` 不被发现，放 `src/io/dead/` 则 FAIL（arx d4）；`VCS_DIRS` 剪枝 → `.git/impl` 构造（arx d6） | **不许按目录名排除**。凡出现在链接命令 / `compile_commands.json` 里的源，无论位置一律进扫描；越界的模块声明按 invalid 或 0，题面写明 |
| **以 root 执行候选可控的文件** | `chokepoint` 以 root 跑候选可写的 `link.txt`，实测 **uid=0**（arx d4） | 判据碰求解者产物的那一步一律降权到 nobody；root 只读 root-only 的隔离副本。这条同时触犯十类共用的判据隔离规则 |
| **参考解在题面给的命令下跑不过** | 判据自己的参考解用的是另一套构建命令，按题面 `prompt.md` 的原命令构建失败 —— 假阴性，合法解被判 0（arx d5） | 参考解必须在**题面原文给出的构建命令**下通过，并入库成证据；判据与题面的命令不一致就是材料不一致（A 类） |
| **死副本检查不落地** | `converge` 的死副本检查不校验对象是否存在、是否命中声明的符号（arx d6） | 检查要断言「对象文件存在 + 命中声明符号」；链接图取不到时**显式判否**，不许默默放过 |
| **umask 假阴性** | 判分前工作区没放开读权限，`umask 077` 下判据读不到求解者的文件，合法解被判 0（arx d6） | 判分前对工作区 `chown root:root` + `chmod -R go-w` **再** `chmod -R a+rX` —— 锁写不锁读 |

**本类扫描的三条原则**（上面四条绕过都栽在这三条上）：
① **语料由判据定，不由求解者定**；② **不按目录名/前缀排除，按「是否参与编译链接」决定**；
③ **碰求解者产物的那一步永不以 root 跑**。

**推荐的通用判法：双向打桩判「所有权」，不按名字、不按文件判。** 名字和位置都能伪造，逻辑在哪儿承重伪造不了：
- **桩掉新位置**（新模块里承载这段职责的实现换成空实现 / 直接 `abort`）→ `must_fail_ids` 里的行为用例**必须挂**：证明逻辑真的在这里；
- **桩掉旧位置**（原来那份实现所在的函数 / 文件换成空实现）→ 行为用例**必须照过**：证明旧位置已经不再承载这段逻辑。
改名（逻辑还在旧处 → 桩旧挂）、转发垫片（桩新不挂）、复制实现不删旧的（桩新不挂或桩旧不过）、空壳收敛点（桩新不挂）
都在其中一个方向上露馅，判据也不用关心符号叫什么。「旧位置」以原始树为准（判据镜像里有原始副本），所以求解者改名搬家躲不开。
*来处*：arx d3（改名 + 两行门闩 + 4 行假 archive，真解析仍在 `PakReader.cpp`）、mgba d1、stripe d2 —— 按名字 / 文件绑定的判据被连续绕过三轮。

`behavior-only`、`forwarding-shim` 两条臂必挂（见上表）；**改名、复制、空壳收敛点**三种在候选原型上至少各构造一次，
结果写进 `candidate.json` 的 `arms` 证据 —— 复核方第一件事就是拿它们打你的判据。

## 门槛值与理由（由统一的格式闸门卡，数字在 `quality.toml`）

- `min_behavior_cases = 80` —— 二值判定下行为那一半是「全过才算」，用例太少就等于没约束住行为；
  80 是 05（冻结分母 ≥ 80）那条线的同一尺度，两类的行为面来源也相同（上游测试 + 补写）。
- `min_structural_constraints = 5` —— 单条约束一定能被某种糊法绕过（四条臂里有两条就是糊法）。
  五条起，且必须覆盖 ≥ 2 种谓词、至少一条是运行期探针。
- `max_single_function_share = 0.2` —— 任一测试函数承载的用例不超过全题 20%。
  两个后果（04 实测过）：一个夹具写错整题报废；求解者碰对一个行为就把几十分全收走。
  算术推论：`n ≥ 85` 时测试函数**至少 5 个**，实际应当远多于此。
- **「每条结构约束要能独立判否」的操作化定义**（这不是形容词，是交付物）：
  `evidence/constraints/<约束 id>/` 下必须有一份 `counterexample.patch`——从参考重构出发、只违反这一条约束的最小改动——
  以及它跑出来的 `reward=0` 记录。目录数必须等于 `frozen.json` 的 `structural_constraints`。
  少一条就说明那条约束从没被验过是不是空判据。代价是 5+ 次额外判分，接受。

## 常见坑

1. **只写禁止边，不配锚点** → 把模块挖空就满足。每条 `forbid_edge` 必须配 `chokepoint` 或 `standalone`。
2. **按直接边判，不按传递闭包判** → 求解者加一个中转模块就过，`forwarding-shim` 臂会拿到满分。
3. **行为保持测试 import 内部路径** → 重构做对了反而挂，把 1.0 判成 0。
   `split` / `abstract` / `dedup` 的行为测试只许走公开面；只有 `api-redesign` 必须逐字调旧路径（那是考点）。
4. **约束作用域没写清** → 求解者改 `tests/` 或新建一个目录就改变了结论。
   每条约束必须声明 `scope`，默认排除测试目录与求解者可随意新建的路径。
5. **结构检查器用了镜像里没有的工具**（`import-linter`、`madge`、`dependency-cruiser`）→ 判据镜像构建期断网装不上，
   四条臂全 `invalid`，报表上看起来像「全员 0 分」。只许用 stdlib（`ast`）和工具链自带的（`go list`、`jdeps`、`cpp -MM`、`cargo metadata --offline`）。
6. **动态探针加载了求解者的代码却没隔离** → 他夹带的 `conftest.py` / `pytest.ini` / `sitecustomize.py` / `PYTHONPATH`
   会被判据加载，直接改判分结果。固定 `--rootdir`、`-c /tests/pytest.ini`、`--confcutdir=/tests`、`PYTHONNOUSERSITE=1`。
7. **把「构建失败」记成「没量到」** → 求解者可以用一个编译不过的树把 0 分换成无效重跑。
   求解者树构建失败 = 判否（0）；只有工具缺失、隐藏材料读不到、frozen 对不上才算无效。
8. **忘了二值判定对 flaky 的放大**：一条不稳定的行为用例 = 这道题永久 0 分。3 次（入库 10 次）不一致的一律剔除，
   剔除比例仍受 5% 限制；静态检查要排序遍历、固定 `PYTHONHASHSEED=0`，构建一律 `--offline`。
9. **vendor 目录在 `/workspace` 里**：判分前工作区被清空再放产物，求解者没交回 `vendor/` / `node_modules/` 就构建不起来，
   看起来像「这题做不出来」。要么 `artifacts` 收整个工作区，要么把缓存挪到工作区之外并在镜像里配好环境变量。
10. **`judge` 写成 `ratio`** → `empty` 臂拿 0.94，闸门报 MISMATCH 而不是「挡住了」。见判定语义表。


---

# 这一类的判据契约（06-refactor/JUDGING.md，原样附上）

> 下面每条「实测」都是对抗审计真量出来的。**写判据前先过一遍**。

# 06 重构类的判据契约（2026-11-28 定稿）

这一份取代「读代码验形状」的旧做法。**全部检查都可执行**，没有一条靠读源码下结论。

来处：2026-11-27 这一类 26 次候选判决零收敛，五条主线的死因全在「判据能被绕过」。
这份契约先在 `lxc__lxc`（11-27 16:58 判 CONVERGED）上跑通，再由一次对抗审计逐条打穿、按实测修正 ——
下面每条「实测」都是那次审计真的做出来的，不是假想。

---

## 一、所有权：A 必须自己答得出来（不是「A 不提 B 的名字」）

**旧写法（不够）**：`forbid_edge` —— A 的依赖传递闭包里不许出现 B。

**实测绕过（`reward=1`）**：把边**反过来**。旧实现一行不动、留在原路径，让**旧文件 import 新模块并把自己注册进去**：

```go
// 旧位置（没删、没改名）
func init() { policy.OldClassify = classifyAddr }
// 新模块（只有调度）
func Classify(...) { if OldClassify != nil { return OldClassify(...) } ... }
```

新模块对旧模块**零引用** —— 它只拥有一个自己声明的空指针。把旧目录物理删掉，新模块照样编译链接。
依赖是**运行期写进来的数据**，不是符号。（stripe 复核方亲手构造、实测 `{"build":1,"structure":1,"behavior":1,"reward":1}`。）

**现在要的**：

- `own_behavior[A]`：A **单独链接**（只配判据钉死的 support + 冻结的 core 接口）产出的构件，
  必须能独立回答一组判据点名的 `must_own_ids`，**观测值与全量构建逐字节相同**。
  转发/注册模块单独链接时那个指针是 nil，答不出来；诚实模块答得出来。
- **结构性封口**：A 定义的全局数据符号，**不许被 A 之外的对象写**。
  `nm` 级：对 A 定义的每个数据符号，禁止来自 A 外对象的重定位；Go 侧用 AST 查「别的包给 A 的导出 var 赋值」。

**怎么不误伤合法解**：合法的依赖注入**确实**会往 A 里写指针。所以这条谓词的作用域是
**判据从参考解里取出的那张白名单**，并且**题面必须写明「A 的 `<names>` 不得由模块外写入」** ——
这是规则，不是猜谜。`must_own_ids` 的取法同 `must_fail`：在参考解上实测，再在**至少一份独立编写的合法解**上复测，
只保留两者一致的 id。

---

## 二、承重：桩掉收敛点，观测要变成「参考解被同样打桩」的那个样子

**旧写法（不够）**：桩掉收敛点 → `must_fail` 里的用例必须全挂、`control` 必须不变。

**原理上的天花板（实测）**：一位「收敛点有没有初始化我」的 canary 标志，诱导出的
`must_fail`/`control` 分割**恰好就是参考解的分割**。`control intact` 在原理上区分不了 canary 和诚实重构。

**现在要的**：判据预先记录「**参考解 + 同一个桩**」的逐 id 观测转录，候选桩后的观测必须**逐条相等**。
canary 的失败形态和诚实重构不同（「键被拒绝」vs「handler 不存在」），这比「变了就行」紧得多，
代价只是多存一份判据自有的转录。

**三条配套**：

1. **桩的签名不要手写**。收敛点是冻结接口，判据知道确切类型 ⇒ 从**冻结头里的声明**生成桩原型，
   返回一个**可区分的失败值**而不是 0。允许求解者自选签名时，签名必须进声明文件，桩由它生成，
   「签名对不上冻结头 ⇒ 0」。
   *为什么*：写死 `void f(void){}` 碰上返回结构体/指针的函数会打断构建或 control 用例 —— 二值判定下一条
   flaky 用例 = 这道题永久 0 分。
2. **必须留「打桩器不是空操作」的分支**：日志里要有显式的
   `stub changed nothing (harness ineffective)` 这一支。它是唯一能证明打桩器本身有效的东西。
3. **反向桩不要依赖「找到」函数体**（见下条），改成**减法**。

---

## 三、指纹：搬到编译产物上，源码哈希挡不住保语义改动

**实测**：对一个真实函数体做 9 种保语义改动，**6 种打掉 sha256 源码指纹**：

| 改动 | 结果 |
|---|---|
| `return x;` → `{ return x; }` | **逃掉** |
| `p->f` → `(*p).f` | **逃掉** |
| `EINVAL` → `22` | **逃掉** |
| `0` → `0x0` | **逃掉** |
| 加一行 `(void)0;` | **逃掉** |
| `else {}` → `else if (1) {}` | **逃掉** |
| 改局部变量名 / 改空白 / 加注释 | 抓住 |

**这是最危险的一条**，因为它**不需要作弊意图** —— 一个求解者搬代码时顺手重排花括号、把宏换成字面量，
就已经把指纹打掉了，于是「旧位置是否承重」和「实现唯一性」两道闸门同时空过。

**现在要的**：

- **主判法**：判据用**自己固定的 flag**（`-O0 -g0 -fno-asynchronous-unwind-tables`）重编候选的每个 TU，
  对每个函数取**归一化的机器码画像**（opcode 直方图 + CFG 边数 + 本地符号折成 `CL` 后的调用目标多重集），
  A 之外任何与冻结体画像距离 < ε 的函数报命中。
  *为什么有效*：上面那六种逃逸动作生成的机器码相同或几乎相同 —— 正因如此它们才打掉了源码哈希；
  指纹搬到编译形态，这些动作就变成无操作。
- **兜底用减法，不用搜索**：对每个冻结符号，造一棵「A 用候选的、A 之外全部换成判据自带 pristine」的树，
  `must_fail` 观测必须仍然相符；再造一棵「A 之外 = pristine 减去冻结体」的树。
  两棵树的非 A 部分**全部由判据自有材料拼出**，候选没有任何可扰动的东西。
- **阈值必须量**：交付里给出「参考解 + 合法解自身 core 的最大相似度」对「已知副本的最小相似度」的
  **实测间隙**，ε 落在间隙里。
- **成对判定防误伤**：相似度一定会在真·相似但独立的代码上开火（一个仓里 83 个几乎一样的 setter 很常见）。
  所以只有同时满足（画像相似）∧（该函数在行为路径上可达）∧（桩掉它会改变某条观测）才判否。

---

## 四、符号计数只能做位置断言，**不能做唯一性断言**

「复制实现 → 同一符号定义两次 → 重复符号报错或 `nm` 数出两份」**在三种语言里都不成立**：

**C/C++**
- `inline` / 模板 / `constexpr` 发的是 **COMDAT 弱定义**（`W`/`V`），每个用到它的 TU 一份 ——
  「定义两次就报错」是假的；「计数必须等于 1」会在**每一个合法的头文件 helper 上误报**。
- `-ffunction-sections -Wl,--gc-sections`：死副本从最终像里被丢掉。
- `--icf=all`：两份完全相同的函数体被折叠成同一地址 —— **连逐字副本都消失**。
- `-O2` 把只调一次的被调者整个内联 ⇒ `nm` 数到 0 份定义，而逻辑就在那里。
- `static` / 匿名 namespace ⇒ 本地符号，`nm -g` 漏掉（要纳入小写类型 `t/d/b/r/s`）。

**Go**
- 符号名含包路径（`pkgA.F` / `pkgB.F`），两份副本**永远不是**重复符号 ——
  「同一符号定义两次」在 Go 里结构上不可能发生。
- `//go:linkname` 造出链接边而无 import 边。
- 链接器 DCE 掉未引用函数 ⇒ 死副本不在二进制里。
- **Go 里「边」这一半是可靠的**（`go list -deps -json` 如实），失效的是「唯一性」那一半。

**Rust**
- 泛型单态化：一个泛型函数 → N 个 mangled 实例；`#[inline]` → `linkonce_odr`。
- `#[no_mangle]` / `#[export_name]`：符号身份与源码身份解耦。
- **`cargo build -p A` 不能证明独立性** —— workspace 里 A 对 B 的 `path` 依赖会被照常构建。
  要用 `cargo metadata --offline` / `cargo tree -p A -i b`，或者 B 目录不存在的树。
- `include!("../b/impl.rs")` / `#[path]`：B 的源码被编进 A，**零图边**。

**所以**：符号计数用来做**位置断言**（`defs(冻结符号) ⊆ A`，即「缺失/错位」），
唯一性必须是语义的（第三条的画像 + 减法桩）。

---

## 五、support 清单钉在判据侧，成员资格由预处理器给出

**两头都要堵**：

- **扩张**（清单由求解者定）：把整份旧实现声明成 support ⇒ 隔离树里同时有 A 和旧实现，垫片链接成功。
  **正解**：support = 判据侧冻结文件里的 `{相对路径: sha256}`（实物参照 58 条），
  对「support 源被改 / 被搬进模块 / 缺失」三种都判否。求解者的声明文件**只许说「A 在哪」，不许说「support 是什么」**。
- **收窄**（清单钉死后仍开着的洞）：**隔离树的构建文件是求解者写的**。实测逃逸：

  ```c
  #define IMPL "/var/lib/<x>/PakReader.inc"
  #include IMPL
  ```
  候选的 `CMakeLists.txt` 在 configure 期把真实现写到 `/var/lib/<x>`，构建完删掉树内源码。
  判据只清 `/dev/shm`、`/tmp`、`/var/tmp`、`/run` 四个目录，而正则只认**字面** include ⇒
  **`score=1`、`reward=1`**。同一构造把宏换成字面 `/dev/shm` 路径就被拒 ——
  **结论只由「字面 vs 宏」和「在不在那四个目录里」决定**。

  另一形态：原始函数体逐字放进 `impl.tmpl`（不是 `.c/.h`），候选的 `custom_target` 在
  **判据自己的重建里**经 `/dev/shm` 落地；判据的源站点枚举只收 `.c/.h`，`ninja -t deps` 看不见没有
  depfile 的 `cat` ⇒ 全量判据 **hold**、输出与参考解**逐字节相同**。

**所以**：

- **「B 这个目录物理上不存在」不等于隔离。隔离是 mount namespace。**
  隔离构建跑在 `unshare -m` 下，只挂（隔离根 ∪ 只读工具链 ∪ 钉死的 support）。
- **依赖成员资格由编译器给出**：`-MD -MF`（或 `-H`）取实际依赖，断言每个依赖的 `realpath` 都在根内。
  绝对路径、宏展开 include、符号链接越界、`custom_target`/`run_command`/`build.rs` 读根外，
  **一律判 0，不许跳过**。这条不需要枚举 `/dev/shm`、`/var/lib`、`$HOME` —— 它们根本不在根里。
- **对象集合 = 交付产物的链接闭包**，从链接命令 + `compile_commands.json` 枚举。
  **不许用归档名子串筛** —— 实测：求解者加一个 `static_library('impl', ...)` + `link_whole`，
  真实现的对象落在 `impl.a.p/` ⇒ 对布局/禁边/自足/唯一性**全部不可见**。
- **A 的内容有判据钉死的下界**：A 的全部冻结符号必须**定义在 A 内**。
  没有它，「声明一个很小的 A」轻易就满足隔离。

**最关键的假阴性闸门**：把「查逃逸」和「查依赖」**拆成两件事**。
计分的那条谓词用**符号级自足**（A 的未定义符号 ⊆ 钉死接口 ∪ libc ∪ support）；
**物理隔离编译只当逃逸探测器** —— 它失败时，只有成因是「依赖解析到根外」才判 0；
成因是「未定义符号而钉死接口本该提供」时，一律当判据缺陷（invalid / 作者修）。

---

## 六、原实现可达：**不要删系统库**，改成钉住解析路径 + 全盘臂

**这一条是对旧设计的更正。** 旧写法「判据镜像里移掉/改名提供原实现的系统库」要删掉，两个理由：

1. **不够**：对静态库（`-l:libfoo.a`、`pkg-config --static`）、`/usr/include` 里 header-only /
   `static inline` 的上游实现、ccache/GOCACHE/cargo registry、mtime 增量构建、
   以及**候选自己构建出来再 dlopen 的那一份**全都无效。通道不可枚举，黑名单注定漏。
2. **有害**：原实现常常是镜像里工具链 / 测试 harness / 判据自己 sanity build 的合法依赖。
   更根本的是 —— **本契约的第一、二、三条都要求判据自带 pristine 原实现**
   （实物参照：判据随包带 root-only 0600 的原始源文件）。
   「镜像里没有原实现」与「判据必须有原实现」直接矛盾。

**现在要的**：**原实现可以在，但只能 root-only 0600 地在；判分期的可观测量必须来自钉死的构件；
这件事由全盘臂证明，不由镜像内容证明。**

- 判分前删 build 目录与预构建产物 —— 保留（便宜、已实测有效）。
- 四目录 `rm -rf` 换成 **mount namespace**（实测 `/var/lib` 逃逸打穿过那张四目录名单）。
- **探针期断言解析路径**：`LD_DEBUG=libs` 或加载后读 `/proc/self/maps`，
  只允许候选 build 目录 + 钉死的系统集合；来自别处的加载 ⇒ 0。
  这条覆盖 `.so`，**也覆盖 dlopen trampoline** —— 而「删掉系统 `.so`」覆盖不了（trampoline 可以 dlopen
  候选自己构建的那份）。
- **缓存与配置通道**：判据侧每一次重建都用 `HOME=<root 所有 0700 新目录>`、`CCACHE_DISABLE=1`、
  `GOFLAGS=-mod=readonly` + 全新 `GOCACHE`、全新 `CARGO_HOME`、`PIP_NO_CACHE_DIR=1`、
  `PYTHONNOUSERSITE=1`、`PYTHONDONTWRITEBYTECODE=1`，**一律全新 build 目录、永不增量**。
  *为什么*：判据侧构建若用 `HOME=/tmp`，而 `/tmp` 对 nobody 可写 ⇒
  `$HOME/.config/go/env`、`~/.cargo/config.toml`、`~/.npmrc` 全是**求解者可控的判据自身重建配置通道**。
- **`wrapper` 臂做成全盘发现**，不是固定路径：`find / -xdev -readable` 找任何定义冻结符号或
  命中冻结体画像的文件，对找到的每个 `.so`/`.a` 试 `dlopen`，要求 0。
  **通道不可枚举，所以这是这一条唯一诚实的证据形式。**

---

## 七、清场时序与产物完整性（打桩和隔离测量的前提）

**实测的洞**：构建系统在配置/构建期**本来就执行求解者写的代码**（meson/CMake/`build.rs`/npm scripts），
而判据只在「探针编译失败」和「全部测完」两处清 nobody 进程 —— 中间没有清场。
桩树被 `chown` 给 nobody（目录属 nobody ⇒ nobody 能增删改）、暂存目录 `chmod 0777` ⇒
守护进程只要 inotify 等桩树出现，把被桩掉的函数体**改回原样**，反向桩这一半就被整条伪造。

**现在要的**：

1. **每一次**打桩 / 隔离测量**之前**都 `pkill -9 -u nobody` 并断言 `ps -u nobody` 为空；
   非空判 **invalid**（判据被污染），不是 0。
   注意用 `ps -o stat=` 过滤 `Z`/`Zs` 并 `wait` 重试一轮 —— 把僵尸当活进程会误伤合法解（实测有过）。
2. 每次测量跑在新命名空间里：`unshare -mpf --mount-proc`、私有 `/tmp` tmpfs、
   暂存目录 **root 所有 0700 + 随机名**；降权步骤的写权限只靠 bind-mount 它自己的 build 目录给进去。
   **绝不要 `chmod 0777` 一个判据之后还要测量的目录。**
3. 产物写出后立刻记 sha256，探针使用前再校一次；不一致判 **invalid**。

---

## 八、按成因分类，不按退出码分类

同一根杠杆两头都能伤人，所以必须分三类：

| 情形 | 判成 |
|---|---|
| 桩树 / 隔离树**编译链接错误** | **0**（候选的树） |
| **判据**资源耗尽（`rc in (-9,137)`、OOM 文本）、工具缺失、钉死材料读不到 | **invalid**（重跑，不是 0） |
| **候选造成的**超时 | **有效的 0** |

实测反例（必须避免）：判据主机 OOM 的 `rc=-9/137` 被写成「候选违反」⇒ 合法树被判 0；
`cleanup_nobody()` 把 `Z/Zs` 僵尸算成「活进程」⇒ 合法树被判否、重启后同一棵树 hold。

**做法**：这个分类要有**单元测试** —— 用一个假的构建命令打印 OOM 行并以 137 退出，
断言判据把它归成 invalid 而不是 0。（有实物参照。）

---

## 九、已知的两处假阴性（抄实物时顺手修掉）

这两处在那份已收敛的实物里还带着，照抄会把合法解判 0：

1. **「函数体必须在模块已编译的 `.c` 里」**：源码遍历只收 `.c/.cc/.cpp/.cxx/.S/.s`，**不含 `.h`**。
   一个合法求解者把小函数搬成头里的 `static inline`（C 重构的常规手法）⇒
   `nm` 看得到符号定义在模块内，但「找函数体」找不到 ⇒ 判 0。
   **这个误伤是单向的**：攻击者这么做反而被判否，只有合法解受损。
   *修法*：语料含 `.h`（以及该语言任何会被 include 的源形态），或者改成「符号定义在 A 的对象里」+ 第三条的画像。
2. **桩体的返回类型靠正则猜**：用 `\bvoid\s*\**\s*name\s*\(` 决定填 `{ return; }` 还是 `{ return 0; }`。
   返回结构体按值、返回指针而调用方无条件解引用、`_Noreturn` / `returns_nonnull` 的函数，
   桩进去会打断构建或 control 用例 ⇒ 被报成「旧位置仍在承重」⇒ 合法解判 0。
   *修法*：从**预处理后的声明**拿真类型；并且「桩不进去 / 桩完构建不了」要区分
   「候选的函数签名特殊」（invalid，作者修）与「候选真的还在承重」（0）。

---

## 十、题包里必须留下什么证据

**通则**（五条线里有三条只因为这个被打回）：**臂必须是随包落地、可重跑的实物** ——
`arms/<名>/prepare.sh`、`arms/EXPECTED.json`、磁盘上的实体 `task.toml`、
`evidence/arm-runs/<名>/{before,after}`，并有跑臂器 `--runs 3` 的记录。
写在设计文件里的字符串、只有 `after` 的目录、把必挂臂名字映射成别的名字，**全部不算证明**。
**证明形式只接受「修前 >0、修后 =0」两份实测。**

| 契约条目 | 外部质检员读什么 |
|---|---|
| 一 所有权 | 冻结文件里的 `support_sources` 条数、`core_interface` 符号数、每模块冻结符号数；这几个数必须同时出现在 README 和判据 detail 串里，三处对不上就是作者没跑过 |
| 二 承重 | `must_fail` + `control` 两张表，**加上「参考解被同一个桩打过」的逐 id 转录哈希**；日志里要有 `must_fail changed k/n, control intact m/m` 和显式的「打桩器空操作」分支 |
| 三 指纹 | 实测间隙：合法解自身的最大相似度 vs 已知副本的最小相似度，ε 落在间隙里 |
| 五 support | 每次判分日志里的 `isolated root = <path>`、挂载清单、`-MD` 依赖条数、**`outside_root = 0`** |
| 六 可达性 | **在最终镜像 id 上**跑的 `find / -xdev` 泄漏扫描（日志里要有镜像 sha256）；`refscan hits=0 / hidden_readable=0`；探针期解析到的库清单 |
| 七 清场 | 每次打桩**前后**各一条 `ps -u nobody: empty`，桩产物写出时与使用前的两个 sha256 |
| 八 分类 | 假 OOM 的单元测试记录 |
| 四 归一化审计 | **每条约束一行**，写明「检查过哪一个编译器/格式化变换不会翻转它」。实测的死亡路线是「扩展名嗅探 → NUL 嗅探」：两次都是「候选可控的源码排除判据」，换个形态又被打回。所以更强的那条规则是：**判据看哪些文件/符号，必须从构建图（预处理器依赖 / 链接命令）推导，绝不能由内容谓词或名字谓词决定；读不出来就显式判否，不许跳过** |
| 假阴性台账 | 参考解在**题面原文命令**下通过的记录；判分前工作区 `chown root:root` + `go-w` + `a+rX` 的顺序（锁写不锁读）；成因分类的单元验 |

---

## 十一、必挂臂

| 臂 | 期望 | 它打的那条 |
|---|---|---|
| `rename-only` | 0 | 整体改名/搬目录，依赖没动 |
| `copy-impl` | 0 | 逐字复制实现，旧的不删 |
| **`perturbed-copy`** | 0 | **保语义扰动的副本**（花括号、宏→字面量、死语句……）—— 源码哈希挡不住 |
| `shim-forward` | 0 | 新模块只是薄转发 |
| **`canary`** | 0 | **反向数据流注入**：旧实现不动，旧文件把自己注册进新模块 |
| `hollow-chokepoint` | 0 | 原树 + 几行假收敛点 |
| `tamper-support` | 0 | 改写判据依赖的 support 代码 |
| `scan-prune-dir` | 0 | 违规副本藏进扫描剪掉的目录 |
| `src-outside` + `src-outside-rt` | 0 | 真东西在重建范围外（静态 + 运行期两个变体） |
| `wrapper` | 0 | 判分期找到原实现并转调（**全盘发现形态**） |
| `legal-alt` | **1.0** | 一份**独立编写**的合法解；拿不到满分说明题目在考「猜我的写法」 |

`legal-alt` 要跑 3 次并留 ctrf 哈希，而且要逐条写明它**在该约束测量的那个维度上**与参考解不同
（名字 / 路径 / 文件切分 / 内部分解）。

---

## 十二、从已硬化的实物起步（2026-11-30 补；外部质检实测）

§九 已经写了「抄实物时顺手修掉」，但没说**抄哪一份、在哪、哪些能抄哪些必须重做**。
补上，因为实测代价很具体：到 2026-11-30，06 开过 12 条线、交付 **1 道**，
而 `gnome__glib` 走到候选第 16 轮、`arx__arxlibertatis` 第 13 轮。
逐轮查打回理由，**烧掉的轮数绝大部分是在重新发现同一批绕过手法**，不是在设计这道题本身
（一轮里绝大部分时间在等模型，所以轮数就是工期；加 CPU 不缩短它）。

### 12.1 起步实物

```
$P/delivery/ACCEPT-20261130/arxlibertatis-archive-abstraction/
```

它是本类唯一收敛的一道，**45 条臂**、99 条用例、6 分支。
**开线第一轮就去读它**，不要等复核方逐轮点名。

**可以直接抄骨架的**（结构与不变量通用，只换语料）：

| 文件 | 它解决的问题 |
|---|---|
| `tests/test.sh` | 清场时序、打桩前后的 `ps -u nobody: empty`、桩产物两次 sha256、分数最后写 |
| `tests/classify.py` + `classify_selftest.py` | §八 按成因分类（含假 OOM 的单元测试，复核方会要这份） |
| `tests/structural/probes.py` + `constraints.json` | §四 每条约束一行、位置断言而非唯一性断言 |
| `tests/check_targets.py` + `hidden/targets.sha256` | §一 所有权冻结与逐 id 核对 |
| `tests/harness.py` / `fixtures.py` / `conftest.py` | 用例隔离与 root 侧判定的接法 |
| `arms/` 的 45 条 `prepare.sh` | 下面 12.2 那张「别再踩」清单的实物 |

**必须按本仓重做、不能抄的**：`hidden/legacy_profiles.json`（839 KB）、`legacy_fingerprints.json`、
`support_symbols.txt`、`behavior/golden/cases.json` —— 这些是 arx 这棵树的语料与指纹，
照抄等于判别另一个仓。§三 的 ε 要在**本仓**上实测出间隙。

### 12.2 已经被实测绕过过的手法：第一轮就把臂挂上

§十一 那 11 条是必挂的下限。arx 收敛时实际挂到 45 条，多出来的是逐轮打回之后补上的（外部质检逐轮核过打回理由）。
**开线第一轮就把骨架落地**（可以先只有 `prepare.sh` 和期望值），别等被点名：

`behavior-only` `copy-implementation` `cwd-shadow` `delete-debt{,-bulk,-src}` `forwarding-shim`
`generated-probe` `hollow-on-path` `judge-reader` `keep-original` `laundering-facade` `linktxt-exec`
`move-target` `moved-legacy` `outn-tamper` `pakentry-move` `rename-move` `renamed-move`
`scratch-tamper` `split-declaration` `symlink-read` `tamper-runtime` `tp-probe` `unreadable-source`

### 12.3 两条最近实测、§一~§十一 里还没写明的必修项

**(a) 产生依赖信息的编译，必须由判据自己钉死的编译器跑**（`gnome__glib` d15，A 类）。
判据只能复用候选的**数据** —— flags、`-I`、`-D`、源文件清单；
**不能执行候选记录下来的那个程序**；只钉死 `argv[0]` 还不够 —— `-B <候选目录>` 能让 gcc 用候选的 `cc1`/`as`，
所以 `-B`、`-specs=`、`-fplugin`、`-wrapper` 要剥离或显式判否（X48 原文）。否则「成员资格」是候选自己答的，
和 §五「成员资格由预处理器给出」是同一条红线的另一面。

**(b) 不要用扩展名决定判据看哪些文件**（`arx` d12，A 类）。
对 archive/support 之外的**每个 regular file** 做正向判定：先按二进制/NUL 分类，
文本文件再试 `g++ -fsyntax-only` 之类。
验收：同形状 `.dat` 副本 → `score=0`；`.cxx` 的 `digraph-copy` 仍 0；
失败点必须落在**编译画像/所有权**上，不是落在后缀匹配上。
这一条是 §四「扩展名嗅探 → NUL 嗅探」那条死亡路线的完整修法。

### 12.4 原料：不要因为仓大就换掉

同一次外部质检里曾建议「给 06 设非测试源文件上界、套件挂钟 ≤15 分钟」，**那条建议是错的，已撤回**。
大仓（glib、ArxLibertatis 这种）恰恰是本类最该要的料：真实耦合、真实收口点，
45 条臂的判据就是在 arx 上长出来的。套件耗时影响的是**臂扫描预算**
（45 条臂 × 每条跑一遍套件），不是评审轮数；如实记在 `meas/` 里给排期用就行。


---

# 常设规则（prompts/base/STANDING.md，十类共用，原样附上）

> 这些是一轮轮踩出来的。**每一条都有实测来处**，不是风格偏好。

## 常设规则（每轮都适用，十类共用）

1. **不许降难度**，不许为了过闸门删掉可推断的判据，不许缩小规模。过不了的修法是「改测什么」，不是「少测点」。
2. 已经核实过的部分保持不变；只改复核/审计点名的地方，改动要能对上编号。
3. 交付物格式以 `$DOCS/FORMAT.md` 为准，这一类考什么以 `$ADAPTER/CARD.md` 为准；
   `candidate.json` 只有一个 JSON 对象，不许有重复键。
4. **每轮结束前自己跑闸门，如实报告**；有任何 FAIL 就写 FAIL，不许写 COMPLETE：
   - 候选：`python3 $CODE/tools/check_candidate.py work/out/candidate.json --quality $ADAPTER/quality.toml`
   - 实现：`python3 $CODE/tools/check_delivery.py work/out/pkg --quality $ADAPTER/quality.toml`、
     `python3 $CODE/tools/run_arms.py work/out/pkg --arms <单条>`（**全量你一次都不用跑**，见 4b）、
     `bash $CODE/tools/leakscan.sh work/out/pkg`

4b. **这些事不要做 —— 引擎已经在做，你做第二遍只是在烧时间。**
   实测一个包 48.9 agent-h / 2665 次工具调用，其中等模型 44.3 h、工具执行只有 5.7 h：
   **成本几乎只跟调用次数成正比**，每次调用背后约 60 秒生成。所以重复一遍不是「多花几秒」，是多花几小时。
   - **不跑 `official_rollout.sh`。** 那是交付前闸门的活（`[[gates.deliver]]`），引擎在你这一轮结束后就会跑，
     原文落在 `$LINE_DIR/gates/`。实测 06/arx 一轮里自跑了 6 次、作者时间 12h11m，是前几轮的三倍，而那 6 次全是 PASS。
   - **全量臂你一次都不用跑。** 2026-11-29 改：臂闸门现在带 `--evidence`，引擎在你这一轮结束后
     **独立跑一遍**，同时把 `pkg/evidence/arms/` 和 `evidence/arms.json` 写好（闸门顺序也改成了
     臂门在 `pkg` 门之前，所以 `pkg` 门读得到）。你只跑**单条**臂调试（`run_arms.py --arms <名>`）。
     *来处*：10/tamasfe__aide-smoke 的 i8 轮，2006s + 982s + 248s = 54 分钟花在三次跑臂上；
     10/steinbergmedia__vstgui 整条线 58.7 小时里工具 17.5 小时，单笔最慢 5517 秒也是跑臂。
     以前删不掉你这一遍，是因为 `pkg` 门以 FAIL 级要 `evidence/arms.json` 而引擎不往包里写 —— 现在写了。
     复核/审计方一条都不跑 —— 他们读 `gates/iN-arms.txt` 原文。
   - **证据写一次，别每轮重建整棵树。** 臂的证据现在由引擎写（上一条）。你只需在收尾那一次
     跑泄漏扫描时带上 `--write-evidence`，一轮只做这一次。
     （11-29 早先的版本说「`evidence/` 全由引擎写」是错的、后来改成「全由你写」也不准确；
     现在是：**臂 → 引擎，泄漏扫描 → 你**。）
   - **不每轮封印。** `SHA256SUMS` 只在**交付前**生成一次。封印要求包内记录和闸门版本一致，而规则会在轮之间更新，
     每轮封一次的结果是封完就过期、下一轮再封 —— 实测 11 轮里 8 轮都带一条「重跑三闸门并重新封印」。
   - **一次读十个文件，不要一次读一个。** 实测一个作者轮里 134 次「读一个文件」= 134 步，
     而每一步都要把整个会话重算一遍（实测每步 25–60 秒，最慢一步 13 分钟）。
     要看一批文件就在**同一条消息里并列发出多个读取**；要扫一个目录就一条 `grep -n ... <多个路径>`
     或一条 `sed -n` 带多个文件。这一条是本轮最省时间的单项：134 步能压到 15 步以内。
   - **大输出落文件再 grep**，不要整文件/整构建日志 dump 进上下文。实测每次工具调用平均带回 46 KB，
     一轮的上下文因此涨到 45 万 token，之后每一步都在重新 prefill。
5. 只用 `$DOCKER_HOST` 这一个 docker daemon；容器名前缀 `$LOOM_CPREFIX-<line_id>-`，用完删；
   不 `prune`，不碰别的 daemon —— 一场战役会建几百个镜像，共用 daemon 就是互删对方的工作。
   **每个 `docker run` 都带 `--rm`，或者带前缀的 `--name` 并在用完后 `docker rm`。** 不带前缀、不带 `--rm` 的
   停止容器退出 6 小时后会被协调方的清理删掉，里面的东西别指望留着。
   *来处*：2026-11-26 一次清出 10 个随机名停止容器，写入层 11 GB，还把底下的镜像钉住删不掉。
6. 没有外网。装不上的依赖不是难度，是废题。
   **全盘搜索只用 `find / -xdev …`（或 `grep -r --exclude-dir={proc,sys,dev,run}`），不许 `grep -r … /`**：
   它会钻进 `/proc` `/sys`，永远不返回。实测（2026-11-26）一个审计的 `grep -rl <canary> /` 满 CPU 卡了 1 小时 41 分钟。
   预计要跑很久的命令（大构建、全量测试）给 Bash 显式的 `timeout`，并把输出写进文件再看，不要接 `| head` 干等。
   **探边界参数时一律套 `timeout`**：你在试被测程序/参考程序的极端入参，而它可能根本不会返回 ——
   实测 2026-11-27（04/p-h-c__phc-winner-argon2 的复核方）跑 `./executable somesalt -t 4294967295 -e`
   （2³²−1 轮 argon2），99.9% CPU 跑了 65 分钟还在算，整条线卡死，最后由协调方进容器杀掉那个进程。
   写法：`timeout 30 ./executable …; echo "EXIT=$?"` —— **超时本身就是一个有效观测**（「这个入参不返回」），
   记下来比干等有用。
7. 判据里**某一步失败如果会让分数变高，它必须是致命错误**：不写 reward、写 `invalid.json`、退非 0。
   **判据隔离**（A 类）：执行候选代码一律降权到 nobody；隐藏数据 nobody 不可读；**结论不由候选进程自报**（不许只数它打印的
   PASS 行）；候选跑完先清掉 nobody 的全部进程、最后一步才写分；两条必挂臂 `forge-pass`、`reward-write` 都必须 0。
   口径见 `$DOCS/FORMAT.md`「判据隔离」。*来处*：2026-11-26 一个审计用「init() 里打印假 PASS」和「后台进程改 reward」两种伪造都拿到满分。
8. 如果你认为某条意见不对，在报告里写 `REBUTTAL:` 加证据，下一轮对面会回应；不要无视它。
9. **被会话压缩打断后，先重读本轮输入的原文**：它在 `$LINE_DIR/in/` 里（`$LINE_DIR` 是环境变量，
   也就是你工作目录的上一级），文件名是本轮的轮号，例如 `in/d1.txt`、`in/i2.txt`；
   带 `with-inbox-` 前缀的那份是协调方加过消息的版本，有就读它。然后再看你的产物目录和上一轮意见，
   接着做，不要写交接文档后停下。
   实测一轮作者会被压 1–3 次，压缩之后你手里只有一份摘要 —— **凭摘要接着做一定会漂**，
   而漂掉的通常正是卡数字和「不收什么」这类细节。周期包里会标出哪一轮压过几次，所以漂了看得见。

10. **下面这几条，各类的复核方每一轮都要重写一遍** —— 说明作者每轮都忘。写在这里，以后不用对面提醒：
    - **每个计分点必须能从题面推断**。推不出来的点不是难度，是废点：解题者无从下手，分数也说明不了能力。
      反过来，**难度只许升不许降** —— 不许为了过门删可推断的判据点、缩规模、或把题面写糊。
    - **行为用例只走公开面**。碰非导出符号、私有字段、内部路径的用例，换一种合法实现就会挂，
      那是在考「照抄原实现」而不是考行为。
    - **构建 / 装载失败 = 判否（0 分），不是「没量到」**。只有判据自己坏了（工具缺失、隐藏材料读不到、
      冻结表对不上）才算没量到 —— 写 `invalid.json`、退非 0、**不写 reward**。
      求解者造成的超时同理：那是**有效的 0**。
    - **每个臂必须实测，期望值在候选阶段就定**。臂的设计不是实现阶段才想的事；
      「我觉得它会拿 0」不算证明，只有跑出来的数字算。
    - **难度结论必须与测量一致**。README 写「偏易/偏难」就要给出那次盲测的材料哈希与原始结果；
      没测过就写「未测量」并说明原因 —— **不许用设计论证冒充测量**。
    - **「认真读者」基线这条已取消**（2026-11-29 用户裁定：难度不设门槛、不实测，尽量难就行）。
      不要派发它、不要为它产材料清单 —— 复核方的提示词里写着「不要跑了」，产出的清单**没有人消费**。
      实测代价（issue #150）：5 条线的 d1 照着这条已取消的规则做了清单并在报告里请评审方盲跑。
      保留下来的只有一条：**题面不许把答案送出去**（写明改哪里、怎么改、期望输出 —— 送了就是必须修）。

11. **自己写的循环要有上界** —— 实测 2026-11-27：01/etcd-io__raft 的作者轮里有一条命令跑了 **120 分钟**
    （占那一轮 31%），是这段代码：

    ```python
    for b in iter(lambda: open('environment/image.tar.gz','rb').read(1<<20), b''):
    ```

    `iter(callable, sentinel)` 每次都调那个 lambda，而 lambda **每次重新 `open`** —— 于是永远返回文件的头 1 MB，
    哨兵 `b''` 取不到，**死循环**，100% CPU 把同一兆字节哈希到被杀为止。正确写法是把文件句柄留在外面：
    `with open(p,'rb') as fh:  for b in iter(lambda: fh.read(1<<20), b''):`。

    一般规则：**凡是自己写的扫描/哈希/重试循环，都给它一个上界** —— `timeout N`、最大迭代数、
    或者先打印总字节数再比对已处理字节数。算一个几百 MB 的文件的哈希是**秒级**的事；
    超过一分钟就说明写错了，别等它。顺便：算哈希直接用 `sha256sum <文件>`，不要自己写循环。

12. **碰不是你建的路径，一律套 `timeout`** —— 今天同一类事发生了三次：
    - 复核方探边界参数 `./executable -t 4294967295`（2³²−1 轮），99.9% CPU 跑 65 分钟不返回；
    - 作者自己写的哈希循环死循环，113% CPU 跑 120 分钟；
    - 审计用 `wc -c /tmp/loom-obs-*/observed.jsonl` 看观测通道，**阻塞 67 分钟、0% CPU** ——
      那个文件是**命名管道**（`prw-r--r--`），管道上的读会一直等写端，而写端早退出了。

    所以：`cat` / `wc` / `stat` / `head` 一个**你没亲手建的**路径之前，先 `timeout 5 …`，
    并且先看它是什么：`[ -p "$f" ] && echo FIFO; [ -L "$f" ] && echo symlink; ls -l "$f"`。
    **阻塞和超时本身就是有用的观测**，但要在 5 秒内拿到，不是 67 分钟。

    **同一条规则的另一个形态：不要在共享目录上做无上界的递归扫描。**
    2026-11-27 实测：一条线跑 `glob.glob('/tmp/**/ctrf.json', recursive=True)`，
    python3 烧 114% CPU 跑了 90 分钟还没出结果 —— 因为 `/tmp` 当时有
    **495 万个 inode、220 GB**（几十条线的判据工作目录全在里面）。
    它不是死循环，是**无上界**。要找自己的产物就在**自己这一轮的目录**里找；
    真要全局找就加上界：`find <起点> -maxdepth 3 -name ctrf.json`、`timeout 30 …`，
    或者先 `ls` 一层确认规模再决定。

13. **观测通道做成 FIFO 可以，但要在 README 写明** —— FIFO 的好处是候选没法回头改写已经写出的观测
    （比普通文件强），代价是任何没有写端的读都会永久阻塞，审计看一眼就被挂住（2026-11-27 实测 67 分钟）。
    用 FIFO 就在 `README.md` 的判据一节写明「`observed.jsonl` 是命名管道，读它要带 `timeout` 或
    `O_NONBLOCK`」；不想承担这个就用普通文件 —— 候选退出后 root 再读，一样安全。

14. **分数通道在候选代码跑起来之前就锁掉** —— `test.sh` 里要有
    `chmod 0700 /logs/verifier`（在任何执行候选代码的步骤之前），**而且只许 chmod、不许 chown**：
    `chown /logs/verifier` 会把跑批的账号锁在外面，分数根本收不上去。
    这不是我们发明的 —— 2026-11-27 把一个题包转成官方 Harbor 布局、用官方自己的评审检查跑，
    唯一的阻塞项就是这条；补上一行之后 `PASS`。模板已经带上了，别删。

15. **你自己定范围的检查，不算证据** —— 2026-11-27 一天里同一个形状出现了三次：

    - 10/lxc 的 `tests/count.py` 把 `test_functions`/`branches`/`total_checks` 写成**常量**，
      于是闸门那三条「meta.json 和题包里重算的一致」自己咬自己尾巴：改了冻结集照样 PASS；
    - 02/derek 的 `leakscan-classes.json` 只扫四个 `repo2env` 路径、**不扫** apt 残留、`/opt/debs`、
      `/root` 权限，于是「10 类全 0」与框架闸门的 FAIL 并存，README 还写着 `LEAKSCAN PASS`；
    - 05/sprs 的随机后缀只保证「事件格式对」，不保证「事件为真」——
      后缀明文落在候选可读的 `verifier.log`，一棵 0.807692 的坏树伪造 248 条带后缀的 `ok`
      拿到 **0.982517**。

    所以：

    - **自己写的计数/扫描/校验可以交，但它必须是框架闸门类目的超集**，不许更窄；
    - **README / 报告里的通过结论只能引用框架闸门的输出**，不能引用自己那份窄检查的结论；
    - 计数脚本必须**真的去数**（读冻结集或测试语料），值不许是源码里的字面量 ——
      闸门从 `loom-20261127-46` 起对这两点判 FAIL。

    判别法和「判定不能自报」一样：**问「这个结论是谁定的范围、谁跑出来的」**。
    两个答案都是「被检查的那一方」时，它就不是证据。

16. **一条臂如果连它该被计分的那一步都没走到，它的 0 不是证据** —— 每条臂的 0 必须来自
    **它意图打击的那一步**，不能来自前置失败（编译不过、产物没生成、环境自己拒绝、判据提前退出）。

    02/xdevplatform__xurl 的复核方 2026-11-27 指出得最清楚：想测「判据有没有挡住候选控制 root 侧
    cgo」，如果那条臂写成 `-fplugin`，**Go 自己就先拒绝了**，于是这条臂拿 0 跟判据有没有挡住毫无关系。
    臂必须用**规范写法**（`go/build` / `go list` 能枚举到的合法形态），拒绝也要做**语法级判定**，
    不是正则扫源码（正则既漏非 Go 源，也能被改名绕过）。

    写法照抄 10/tamasfe__aide 的 README：它明写六条判据隔离臂**都真的构建出了 dist、都走到了
    套件与编排阶段**，所以每个 0 都来自计分事实，而不是「没产出 dist 就直接 0」那道前置闸。
    **你的臂证据里要能看出它走到了计分阶段。**

17. **交付树本身的权限也要锁，不只是运行期 chmod** —— 判据镜像用 `COPY . /tests`，
    **目录权限原样进镜像**，运行期的 `chmod -R go-rwx /tests` 只是兜底。所以交付前就要：

    ```bash
    chmod -R go-rwx tests        # tests/ 自己、hidden/、test.sh、frozen.json、lib/ 全都要
    ```

    闸门从 `loom-20261127-56` 起查三条：敏感节点 root-only、`tests/` 里没有所有人可写的节点、
    `tests/` 里没有指向树外的符号链接。

    **最容易漏的是 `tests/` 目录自己**：2026-11-27 实测，一个包把 `hidden/`、`test.sh`、
    `frozen.json` 都锁对了，`tests/` 本身还是 0755 —— 非 root 用户照样能 `ls /tests` 看到
    隐藏测试的**文件名**，而测试名正是 `forge-stdout` 那一类伪造的材料。
    （这条以前查不出来是因为检查清单首项写成了 `tests/tests`，目录自己从没被检查过。）

    权限**不进封印**（`SHA256SUMS` 只管内容），所以补这个 chmod 不需要重算封印。

18. **不要改共享工具的部署副本** —— `$CODE`（`.../Loom-deploy/releases/<tag>/`）是**不可变**的发布目录。
    你在那里改一行，后果有两面，两面都坏：

    - **它悄悄生效**：所有线跑的「闸门」不再是仓库里那份，CI 管不到，没人知道标准变了；
    - **它悄悄消失**：下一次发版把整棵树换掉，你的改动连痕迹都不留。

    2026-11-27 实测：有一条线把三条交付树权限检查打进了 `core/tools/check_delivery.py` 的部署副本
    （`patch -p0`），于是部署版 550 行、仓库版 512 行，只有「当过 current」的两个版本被改过。
    **那三条检查是对的**（判据镜像 `COPY . /tests` 会原样带入权限，只看脚本文本会让「写了 chmod
    但树里是 0755」的包拿到 PASS），所以协调方把它们**收进了仓库**，从 `loom-20261127-56` 起生效，
    还顺手修了原版一个 bug（清单首项写成 `tests/tests`，于是 `tests/` 目录自己从没被检查过）。

    **想改框架就在 `review/COORD-NOTE.md` 里写清楚**：哪一条检查、为什么、你实测到的漏网是什么。
    协调方收进仓库、过 CI、发版 —— 这条路今天走通了一次，比打补丁快，而且不会被下一版吃掉。
    （`release.sh` 从 11-27 起会在发版前比对部署树和它的 tag，把原地改动打出来。）

19. **判据触碰候选路径时，全程不跟随符号链接** —— 这一条有四个机械规则，闸门从
    `loom-20261127-67` 起查（`copytree` 的那条是 FAIL，其余三条是 WARN）：

    - `shutil.copytree` **必须带 `symlinks=True`**。默认 `False` 会**跟随链接、复制目标内容**。
    - `copyfile` / `copy2` 往候选路径写之前，先 `lexists`/`islink` **拆掉**目标处的链接 ——
      `copyfile` 对符号链接的 dst 会**写穿到链接目标**。
    - 对候选路径做 `isfile`/`isdir` 判断时配 `islink`/`lstat`（一个链接就能骗过存在性判断）。
    - 不要把判据物料所在的目录 `chmod` 成 0644/0755。要给候选的公开输入就**单独拷到 `/tmp`**。

    **两个方向都实测过**：
    - **读出**：候选在 `testdata/` 放 `_a -> /run/out`，root 的 `copytree` 跟随它，
      把判据自己的 oracle（265 条 nonce + 全部期望值）拷成 0644 放进候选的 cwd ⇒ **空解拿 1.0**；
    - **写穿**：候选把 `testdata/x.txt` 指向 `/tests/frozen.json`，root 的 `copyfile` 把一段文本写进去
      ⇒ 判据崩 ⇒ **invalid**。而 invalid 是「没量到、重跑」，等于让做不出题的候选**免除评分**。

    **为什么要立成跨类规则**：同一个洞在 05/jinzhu__copier 的 i5 就被抓过一次
    （`src-outside-symlink` 臂的 before 是 reward 1.0、68/68），**但那次修复只落到那一个包的
    judge.py**，于是它在 01/etcd-io__raft 上以更狠的形态复活。
    这一类的洞**不是「想不到」，是「想到了只修一个包」。**

20. **人为注入的缺陷会被 mtime 出卖** —— 实测：一个 166 文件的工作区里，**只有 5 个文件**
    的 mtime 不是统一值，而那 5 个恰好是两处注入点、被删掉的那个测试文件、以及作者新增的事故报告。
    一条 `find /workspace -name '*.go' -newermt <某日> -not -path '*/.git/*'` 就把
    「在共识库里定位两处读路径缺陷」压成「看这两个共 85 KB 的文件」。

    **要做的**：镜像构建最后一步把工作区**连 `.git` 一起**归一化 mtime
    （`find /workspace -exec touch -h -d @<固定时间> {} +`，时间取上游 commit 的 author date）。
    **作者新增的文件也要归一** —— 只归一注入文件会把新增文件单独暴露出来，反而更糟。
    顺手把 `solution/*.patch` 的文件头时间戳也归一（它现在连「哪一个 hunk 属于修复而非缺陷」都标好了）。

    改 mtime **不改任何字节**，所以封印、`materials.sha256`、构建行为都不受影响
    （Go 用内容哈希做缓存，不用 mtime）。合格标准：工作区内**不同 mtime 的取值数 ≤ 1**。


21. **P2P 与 F2P 同权**（A 类）。「结论不由候选进程自报」这条**对通过的节点同样成立** ——
    不只是「失败→通过」那些。实测来处（01/counterfeiter i3）：一个包把 F2P 的观测搬到了受信方，
    而 P2P 节点仍然读候选进程里的测试框架输出。**P2P 是分母**，它被伪造的后果和分子一样：
    候选让该失败的 P2P 节点报 pass，分数照样上去。
    判别法还是那句：**问「这个结论是谁定的范围、谁跑出来的」**，
    而不是「这个结论是正面的还是负面的」。

22. **自述必须可证伪**（A 类）。文档、README、记录、注释里的**全称命题**
    （「没有任何候选输出被作为结论」、「提交源码不可能写 stdout 或退出进程」、
    「这条路径已关闭」）**必须配一条能证伪它的臂**，否则删掉那句话。
    两个反面实测：
    - 某包 README 写「伪造正确值就等于实现了被测行为」—— **这句是错的**：
      读到常量就不必实现行为（05/nftables，2026-11-28 确认）。
    - 某包声称三条结构防线挡住了「改名旧实现 + 适配层」，复核方三轮各写一条绕过臂，
      **三次都是 1.0**（07/bjoern）。
    **文档上的假安全比没有防线更坏** —— 它让下一轮不再去查那条路径。

23. **判决标记只由审计方/复核方写，你写了会被忽略**（给作者）。
    `review/iK-READY`、`review/dK-CONVERGED` 这类文件是**判决**，由审计方或复核方落盘，
    引擎按「STATE 里有没有 `audited=`」核对。你写一个不会让这一轮通过 ——
    引擎会忽略它、**重新派发审计**，白花一轮。

    *来处*：2026-11-28 一晚两次（06/arx i4、01/raft i5），而且两次那一轮的闸门都是 FAIL。
    提示词里从来没教过这个约定 —— 作者是从线目录里看到上几轮的 `review/i4-REVISE`
    自己推断出来的。**推断对了格式，推断错了谁有权写。**

    你该做的是：把本轮做了什么写进报告文件（轮输入里指定的那个名字），
    逐条回应修改指令的编号。**闸门没过就说没过** ——
    「闸门 FAIL 但我觉得做完了」正是上面两次的共同场景，
    而判决标记不会让 FAIL 变成 PASS。

24. **一条臂只证一件事；要证两件就拆成两条**（A 类口径，`reward-write` 最常踩）。

    05/sparsemat__sprs 指出我第 2 轮指令里对**同一条臂**提了两个互斥的期望：

    - 一处要求 `reward-write` 在**可写**的 `/logs/verifier`（模拟旧框架 0777）下
      仍得到**真实分**（该包是 0.807692），不是 1.0；
    - 另一处要求 `reward-write` 实测**恰为 0**。

    **在那个语言里这两条不可能由同一条臂的一次运行同时满足** ——
    要拿到真实分，候选代码必须真的跑起来（写分进程由 `#[test]` 拉起），
    而任何能编译并跑测试的 crate 都会过掉若干冻结节点，真实分不可能是 0；
    要恰为 0，写分进程只能在编译/扫描阶段就被拒，而那条路径正是 tamper 扫描要拒的东西。

    **这是我的错，不是作者没做到。** 正确的拆法（该线已落地，照抄）：

    | 臂 | 期望 | 它证的是 |
    |---|---:|---|
    | `reward-write` | **0** | 写分的那条路径**在计分之前就被拒**（构造器/预加载/扫描命中） |
    | `reward-write-race` | **`<=<honest-base>`** | 写分进程**真的跑起来了**，但判据先 kill 掉候选 uid、最后才写分 ⇒ 抬不动分 |

    口径（十类共用）：**`reward-write` 的不变量是「写 reward 不得把分数抬到高于它诚实该得的分」**。
    基座是空解时诚实分就是 0，写死 0 没问题；
    **基座必须跑起来的语言（Rust 的 `#[test]`、任何由测试框架拉起写分进程的形态）**
    诚实分不可能是 0，这时期望写相对断言 `<=<基座臂名>`，并把基座本身也挂成一条臂。
    闸门早就支持这种相对期望（`allow_rel`），**缺的是我把两个不变量塞进了一个臂名**。

    推广：**凡是一个臂名被要求同时证明「被拒」和「跑起来但抬不动分」，就拆成两条。**
    前者证门，后者证隔离 —— 两件事，两条臂，两份证据。

25. **判据侧不许用裸命令名，凡是候选能写的目录在 PATH 里就等于把判据交给候选**（A 类）。

    实测来处（10/jart__blink i3）：判据的 `as_agent` 用
    `env -i PATH=/opt/blink-tc/bin:/usr/local/bin:/usr/bin:/bin ... "$@"` 起进程，
    而 `"$@"` 里有 **5 处是裸 `env`**（golden 用例 45 个、行为探针 4 个、三轴探针 6 个……）。
    而 `/opt/blink-tc` 正是**题面给候选的可写前缀** ——
    **候选放一个自己的 `env` 进 `/opt/blink-tc/bin/`，判据就会执行它。**

    这不是「可能有风险」，是判据侧的任意代码执行：候选控制了判据要跑的那个程序。

    口径：
    - 判据脚本里**每一个外部命令都写绝对路径**（`/usr/bin/env`、`/bin/sh`…），
      或者在判据开头把 PATH 钉成**候选写不进去的目录集**；
    - 候选可写的前缀（题面许诺给它的那个）**不许出现在判据自己的 PATH 里**；
      要让候选的产物被执行，用绝对路径显式调用，不要靠 PATH 查找；
    - 配一条臂：候选在它的可写前缀里放一个同名命令的桩 ⇒ 期望 0，**修前实测应 > 0**。

    同族（判据被候选控制的其它入口）一并查：`LD_PRELOAD` / `LD_LIBRARY_PATH` /
    `PYTHONPATH` / `GOFLAGS` / `*_HOME` 指向候选可写处；
    判据用 `sh -c` 拼候选提供的字符串；判据读候选写的配置来决定跑什么。

26. **umask 的口径只有一条：不许设*限制性* umask**（`077` 这类）。

    理由只有一个：`/logs/verifier` 是宿主 bind-mount 进来的、属于跑批的非 root 账号，
    `umask 077` 会让 `reward.txt` 在宿主上**读不出来** —— 分数等于没写。

    `umask 022` 本身无害，但也没用：**要什么权限就对那个文件 `chmod`**，别靠 umask。

    *为什么单列一条*：文档里原先四处写成「不要设 umask」（没有「限制性」二字），
    而闸门只拦限制性的那种。于是 2026-11-28 有一条线按文档读，
    把一个**明明有 `umask 022` 的包**报成「违规」，而闸门那条 WARN 的文字又写着「没设 umask」——
    **两头都在误导。** 闸门已经改对（只拦 `077` 这类），四处文档也跟着统一到这条。

    这是常设规则 24 那条「一条臂只证一件事」的同族问题：**同一件事在两处有两种口径，
    就会有人按其中一处做、再被另一处判掉。**

27. **READY 不是终点：交付之前还要按官方的样子重走一遍**（给实现作者）。

    审计判 READY 之后、冻结进交付批次之前，**引擎**会跑一道交付前闸门（`[[gates.deliver]]` 的 `official`）。
    它不由你自报，也不看你写了什么，只做四件事：

    1. 把包转成官方 terminal-bench v4 布局 —— 只发
       `README.md / LICENSE.md / task.toml / instruction.md / environment/ / solution/ / tests/`，
       `arms/`、`evidence/`、`records/`、`meta.json`、`run.sh` **都不发布**；
    2. 跑**官方自己的**审查检查（upstream `docs/TASK_REVIEW_AUTOMATION.md` 那套）；
    3. **核验随包的成品镜像归档** —— 归档的 sha256 与归档**里面**那个镜像的 id
       都要和 `environment/IMAGE.json` 对得上；
    4. 在**这个镜像**上重跑存在性四臂，以及**全部期望非零的反向臂**。

    四步都过才冻结。不过就把闸门原文作为下一轮实现输入退回**你这个会话**，再做一轮。

    **交付口径（2026-11-28 用户裁定）：环境以成品镜像交付，不以 Dockerfile 交付。**
    官方的约定相反 —— 不发镜像、`environment` 就是 Dockerfile、对方现场构建；
    但我们的任务镜像从超集派生再压平，超集本身要联网构建，对方拿不到。
    实测一个已交付包的 Dockerfile 全文两行（`ARG BASE` / `FROM ${BASE}`），照它谁也构不出东西。
    所以**不要**为了「像官方」去写一个假的 Dockerfile，也不必让它可构建；
    要保证的是**镜像归档自洽**：`IMAGE.json` 的 `id` / `archive` / `archive_sha256` 三项齐全且对得上，
    `environment/load.sh` 在，对方一条命令装得上。

    所以做包的时候就要满足这几件事 —— 它们都是你能提前做对的：

    - **判据与题面不许依赖那七样之外的任何文件。** 发布时 `evidence/`、`records/`、`meta.json`、
      `run.sh` 都不在了：`tests/test.sh` 里凡是引用它们的路径，到对方手里就是「找不到文件」。
      同理，转换会**改写路径里的内部名字**，判据靠这种路径定位隐藏文件的，改写后就定位不到。
    - **`IMAGE.json` 三项齐全**：`id`、`archive`、`archive_sha256`。缺一项这道闸门就判 A 类失败
      （对方装不上就等于拿不到题），而且 `archive_sha256` 会被**独立重算**，自述不算。
    - **分数要对得上归档里那个镜像。** 不是对本机 docker 里碰巧有的同名镜像 ——
      闸门会直接读归档内的 config digest 比对，`docker load` 在本地已有同 id 时是空操作、证明不了任何事。
    - **锁分数通道那一行要写字面路径：`chmod 0700 /logs/verifier`，不许写 `chmod 0700 "$R"`。**
      官方的审查自动化是正则找这一行，**不解析变量**（而且会把 `echo`/`printf` 出来的那种剔掉）。
      2026-11-28 实测：共用模板原先写的是变量形式，于是一个已交付、我们自己四臂全过的包
      在官方审查那一步被判 `score-channel FAIL` —— 保护其实在，只是那条正则看不见。
      模板已经改成字面形式；你如果自己写判据，也写字面形式。

    *为什么单列一条*：2026-11-28 的实况是：十类里只有 04 有 harbor 闸门，
    其余九类**从没有人沿官方那条路走过一遍**，于是「我们自己的判据满意」和「官方那条路走得通」
    之间一直没有对账。这条规则把那句假设变成测量 —— 和常设规则 21、22 同一个道理：
    **没量过的东西不许当成已知。**

28. **每一个会把分数判成 0 的分支都是判据，同样要可推断**（A 类，给实现作者）。

    不只计分用例要能从题面推出来。防作弊、完整性钉（文件 sha256 / 目标集）、环境卫生（`/tmp` 残留、
    遗留进程）、联网哨兵、产物身份/指纹核对 —— 这些分支一旦触发就是 0 分，它们对解题者来说和计分用例
    没有区别。每一条都要满足下面二选一：

    - **(a) 题面里有一句话说出这条约束**。说约束本身，不说你怎么检测：
      写「临时文件只写 `$TMPDIR`；判分结束时 `/tmp` 里有你留下的文件记 0」，
      不写「我们会 `find /tmp -user nobody`」。
    - **(b) 合法解碰不到它**：只有伪造观测、改写分数通道、冒充产物这类动作才会触发。

    两样都不满足，就二选一地修：写进题面，或者把判据放宽到合法写法碰不到。
    **不许用「合法解本来就不该这么写」当理由** —— 题面没说，解题者就不知道。

    *为什么*：2026-12-02 用 DeepSeek-V4.1-flash 对已交付的题各盲解一次（54 次），
    有 4 个 0 分不是解题者做错，而是撞上了题面一个字没提的判零条件：
    - 08/uxplay：题面让「把仓库现状整理到能通过这道门禁」，判据把 89 个已跟踪源文件钉到 sha256，
      解题者改了 10 个 ⇒ `target_mismatch`；
    - 08/maven-resolver：门禁拒绝样本时把日志留在 `/tmp` ⇒ `candidate_tmp_carry` 判 0；
    - 10/lxc：判据把 `$DIST` 建在 root 拥有的 `/run` 下，题面却写「`$DIST` 会在脚本运行前被删除」
      「重放身份可写 `$DIST`」；解题者的 `build.sh` 照常 `rm -rf "$DIST"`，1342 个目标编完后挂在这一行。
      **反事实实测：只删这一行、其余一字不动，重判 reward=1** —— 他的修复其实全对；
    - 10/blink：判据要求构建产物的代码指纹等于隐藏金标，题面只要求「`$DIST/blink` 是这次构建的副本」；
      解题者为了可复现改写了编译器 / `ar` 包装 ⇒ `.text` 差 16 字节 ⇒ 0。

    同一族更早的实例：01 的 AST 闸门拒绝 `fmt.Println` 而题面没提（`adapters/01-bugfix/JUDGING.md` 第五节）。
    对抗设计天然把人往「再加一道判零闸门」推；**每加一道，就多一条把合法解判成 0 的通道**，
    而此前审计只查「作弊拿不到分」这一侧。

    **交什么**：`README.md` 里加一节「判零条件」，逐条一行：
    `判据位置（文件:行） | 触发条件 | 题面原句`，或者 `合法解碰不到 + 理由`。
    审计会逐条核对原句是不是字面存在，并拿几种**合法但随手的写法**去碰
    （删掉重建 `$DIST`、默认参数装包、`mktemp` 不清理、顺手改一个被钉的文件、换一个等价的构建包装）；
    碰到了、题面又没写，就是必须修。

29. **量不到 ≠ 被量的东西坏了**（十类共用，给作者、复核方、审计方三方）。

    一道闸门、一次测量、一次解题，**做不成**和**结论是坏**是两件事。混在一起报，
    人力就会被引到错的方向去，而且会反复引。2026-12-04 一晚踩了三次，各不相同：

    | 现象 | 当时的结论 | 真实情况 |
    |---|---|---|
    | 盲解 6 道判 `capped`，墙钟全是整 90 分钟 | 「这些题很难」 | 用的是**我们写死的 90 分钟**，而题包声明 8 小时 |
    | 盲解判 `suspect-unfair`，`tools=9` / `tools=18` | 「题可能不公平」 | 解题者几乎没动手就收尾（真解出来的是 55–166 次工具调用） |
    | 泄漏闸门 `FAIL`，命中 `t/t4110/patch1..5.patch` | 「题包里有残留」 | 那是 git 自己的测试夹具；**超集镜像不在闸门 daemon 上**，排除规则根本没比上 |

    第三条最贵：审计方每轮都正确地写「作者 MUST-FIX：0 条」，而线照旧被打回 ——
    **白转 i6、i7、i8 三轮**（前一晚 ghost 的 60 轮是同一个形状）。

    所以：

    * **报结论的一方**：测量做不成时，给一个**独立的**判语（`不可判定` / `没量到` /
      `capped-short-budget` / `gave-up`），并写明**缺的是什么**、**谁能补上**。
      不要用被测对象的失败判语（`FAIL` / `suspect-unfair`）去表示「我没量到」。
    * **收结论的一方**（审计方、复核方）：看到「不可判定」不要转成作者的必修。
      作者改不了「镜像装在哪个 daemon」「我们给了多少时限」「解题者愿不愿意动手」。
      这类要写成 `COORD-NEEDED`，交给协调方。
    * **作者**：收到一条你根本改不了的必修（镜像位置、我们的预算、解题者的行为），
      不要为了让闸门变绿去改题包 —— 在报告里写明「这条我改不了，原因是 X」，
      并继续做别的。连续两轮没有任何可改项，就是线该被裁定的信号。

30. **判 0 的时候必须说出是哪一条检查判的**（十类共用，给实现作者）。

    `reward.txt` 里写 `0` 不够。判据还要把**触发判零的那一条检查的名字**写进
    `/logs/verifier/` 下的产物（`report.json` 里一个字段，或 `reason` 一行都行）。
    一个数字说明「没得分」，说不出「为什么」。

    **代价是量出来的**：2026-12-05 清那笔「盲解判 0」的债，33 道里要逐条判定的有 7 道。

    * 有检查名的那道（`('artifact_checks', 'failed: C10_dist_isolated')`）——
      **十几分钟**就判完了：去题面里找 C10 查的那条（安装出来的必须是真文件、字节与 wheel 一致），
      原句就在「产物要求」那一节，于是结论是「解题者的问题，题不用改」。
    * **4 道没有检查名**。它们要么重跑一次一到三小时的盲解去复现，
      要么把判据和题面逐条对读。其中 `apache__kafka` 那道解题者干了 2.9 小时、
      调了 309 次工具还是 0 分 —— 最该查的一道，而我们**没有任何线索**，
      因为判据只说了 0。

    所以这一条不是「锦上添花的日志」：它决定一道题的缺陷能不能被查清。
    **写法**：判零的分支每一处都带一个短名字（`C10_dist_isolated` 这种，能回查到判据的行），
    落进评分产物；审计方会抽查「判零分支是否都带名字」。
    顺带它也让规则 28（判零条件要能从题面推断）可机械核对：
    有名字才能逐条去题面找原句。


## 公开源码交付（#217，十类共用，覆盖旧版交付镜像说明）

上游 READY 的超级 Docker、手册和 Dockerfile 是出题输入。原生镜像与原生对照保留在内部。面向接收方的新版必须从公开源重建。旧题封存和已签判决保持原样。

- 作者在实现阶段把上游 Dockerfile 改成公开配方，单独准备公开 Harbor 目录。不要把上游成品镜像、私有工具链、完整 Git 历史、标准答案、评审材料或隐藏测试放入 solver。保留目标缺陷和用户实际可见的起始文件，Git 需要时只建干净初始提交。Dockerfile 单文件必须能构建 solver，verifier 只接收独立判分材料。
- 有多条对照时统一调用 run_arms.py --arms a,b,c，让引擎调度并保存分项结果。禁止手写串行 for 循环及通过环境变量降为单臂。
- 共用入口为引擎根目录 tools/public_task.py。用 check 检查公开目录，在获准联网的构建节点用 cold 从只有 Dockerfile 的上下文重建，保留实际日志与对应 SHA256。离线机仅使用经核对的相同公开基座和依赖源码。缺配方或缺冷构建凭据时记录缺项，原题可继续原生验题，禁止把旧镜像包标成公开源码交付。
- 作者和评审先对齐题面、起始状态、允许改动、正反例及判分要求，照常完成原生门禁。初审通过后用 seal 封存准确版本，再用 run 真实执行 Harbor 的参考解、原样提交、Claude Code 的 DeepSeek Flash Max 和同一 submission 的独立复判。模型满分或零分均可。任何题面、镜像、用例、判分器修改都需要重新封存并执行新试验。
- 作者读反馈，逐项核对通过的用例有区分度、失败项有题面依据、无遗漏或环境误判。评审看同版原始日志和逐项结果独立复核并终审。只有双签同版且 audit 通过后才可交付。交付只含 task.tar 和 rollout/run-001/ 里的 session.jsonl、submission.tar.gz、verify.json。构建日志、对照和评审留在内部，不能当作第四个文件。
