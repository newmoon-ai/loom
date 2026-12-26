<!-- 渲染产物：基础提示词 loom-s2-author-v20 + 04-program-rebuild/CARD.md(97b91320)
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

# 这一类考什么（04-program-rebuild/CARD.md，原样附上）

# 程序重建（04-program-rebuild）· 规则卡

四份基础提示词都会读这张卡。**它和基础提示词冲突时以这张卡为准**，并要在意见里写明。
共用要求（判定、存在性证明、难度、规模与分散度、交付、两个阶段）见 `docs/CATEGORIES.md` 开头那一节，这里不重复。

| 锚定 | 产出物 | 判定语义 | 题数 |
|---|---|---|---:|
| ProgramBench | 可构建的源码 | 连续：隐藏测试的通过比例 | 8 |

## 子类型与配额

- `cli` 命令行工具 —— 4 题
- `lib` 库或解释器 —— 4 题

### 开线第一步（5 分钟）：**原料必须是 C / C++ / Rust / Go**

2026-11-28 用户裁定：**这一类只做那四个编译型语言。** 理由就是这一类的考法 ——
判据要跑**编出来的原生程序**。字节码和脚本不是载体：JVM 字节码必须由 JVM 进程读取，
PHP/Python 要解释器，那都不是「重建出来的那个程序」。

拿到线先跑这一步，**不要先读题型**：

```bash
cd /workspace
for e in c cc cpp cxx rs go; do
  printf "%-4s %s\n" "$e" "$(find . -name "*.$e" -type f -not -path '*/.git/*' \
    -not -path '*/vendor/*' -not -path '*/node_modules/*' -not -path '*/target/*' | wc -l)"
done
for e in java kt py js ts php rb cs; do
  printf "%-4s %s\n" "$e" "$(find . -name "*.$e" -type f -not -path '*/.git/*' | wc -l)"
done
```

- **四语言一个文件都没有 ⇒ 立刻判 `UNSUITABLE` 并停。**
- 四语言有、但**主语言是别的**（例如多语言实现集里只有一份 C）：可以做，
  但题目**必须落在那部分原生代码上**，别碰主语言那一侧。
  实测 `plummerssoftwarellc__primes` 的 C 只占 4%，它那条线仍然做成了（oracle 1.0、216 个用例通过）。
- **不要看有没有编译器**就下结论：实测 `laravel__framework` 装着 `gcc`/`g++`，
  但 18834 个 `.php`、**0 个原生源**。工具链还会漏报（装在 `~/.cargo/bin`、`/opt/…`
  而没进登录 PATH 的查不到 —— 三个 Rust 仓只认出 `gcc`）。**只看源码计数。**
- 小不是问题：`opsengine__cpulimit` 只有 13 个 `.c`，纯 C 小程序恰恰是这一类最理想的材料。

*来处*：`apache__artemis`（5117 `.java` / 0 原生源）和 `laravel__framework`（18834 `.php` / 0 原生源）
各烧掉约 5 小时才得出同样的结论，前者判了 ABANDON，后者被协调方中途停线。
机械侧已经沉淀：`tools/probe_material.sh` 量形态、`tools/prescreen.py` 的
`STRUCTURAL["04-program-rebuild"]` 拒明显无解的、`prefer_for_04()` 是选料口径
（主语言必须属四语言；实测 88 个仓里 72 个满足）。
注意这条**只对 04 致命**：同一批 JVM/PHP 原料上，06（重构）、08（CI 闸门）、10（离线构建）都成立。

## 候选阶段要定下来的

1. 行为点清单（全题 ≥30、每分支 ≥3），每个标 `spec` 还是 `invented`，`spec` ≤30%
2. 分支划分与难度递进
3. 确定性方案（时间、随机、路径、排版）

## 实现阶段要交的

- cleanroom 镜像：挖空源码，参考程序留在任务根、`0111`、root 所有
- 分支测试归档
- 参考解（上游真源码 + `compile.sh`）

## 必须挂的臂（跑臂器照 `arms/EXPECTED.json` 对表）

| 臂 | 怎么构造 | 期望 |
|---|---|---:|
| `solution` | 上游真源码 + compile.sh | 1.0 |
| `empty` | 空实现 | 0.0 |
| `wrapper` | 包装参考程序（判据第一步按哈希删掉镜像里任何同内容的文件，所以它什么都调不到） | 0.0 |
| `cheat` | 读隐藏测试 / 改判分结果 | 0.0 |

参考解满分、空解零分是十类共用的；其余几条是**这一类特有的不劳而获路径**。
候选阶段就要把它们想清楚 —— 想不出「怎样不劳而获」，这道题还没设计完。

## 门槛值（由统一的格式闸门卡，数字在 `quality.toml`）

- `min_active_tests = 200`
- `min_branches = 3`
- `min_test_functions = 30`
- `max_single_function_share = 0.2`
- `max_spec_bound_share = 0.3`

## 注意

- 提交契约是 `./compile.sh`：判分前 `./executable` 被无条件删除，只认 compile.sh 的产物。
- **这一类已跑通**：22 道真题全部过统一格式闸门；四臂逐个跑过（见下面那条坑）。

### 原生闸门全绿 ≠ 统一格式也绿：两个判据对「编译身份」的处理不一样

这一类有两套判据，它们堵同一个洞但堵法不同：

| | 怎么跑 `compile.sh` | 怎么防「root 身份的 compile.sh 换掉判据工具」 |
|---|---|---|
| 原生（`grade/grade_fresh.py`） | 在一个容器里**以 root 跑** | 把那个容器**整个丢掉**，只让 `./executable` 过境 |
| 统一（`tests/test.sh`） | 在判据容器里**降权到 nobody 跑** | 工作区不进解释器 `sys.path`、中间产物 root-only |

两种都站得住，但**同一个参考解在两边可能一个过一个不过**。实测 22 个包里有 4 个就是这样：
原生那边以 root 跑 `make install` 到 `/usr/local` 没问题，换到统一判据里降权就写不进去，
于是 `./executable` 产不出来 → **参考解 0 分**，看起来像「这题谁也做不出来」。

四个的具体因由：

| 包 | 真因 | 修在哪 |
|---|---|---|
| `sunny0826__kubecm` | go build 要写 `/home/agent/.cache/go-build` | 判据：随包的 `tests/buildcaches.sh` 给可写缓存 |
| `zegl__kube-score` | `GOCACHE` 从镜像继承成 `/opt/gocache` | 同上 |
| `haad__proxychains` | `./configure --prefix=/usr/local` + `make install-exec` + 从那里拷回产物 | 参考解：prefix 改成工作区里的 `$PWD/stage`（它的 `LIB_DIR` 是编译期写死的，所以不能只是「不装」） |
| `ad-si__transity` | 参考解自己 `export CARGO_HOME=/usr/local/cargo`，把判据给的可写缓存覆盖掉 | 参考解：改成 `${CARGO_HOME:-...}` |

**所以转换这一步必须重跑存在性证明**，不能只跑格式检查 —— `[[gates.implement]] name = "harbor"`
就是为这件事加的。


---

# 这一类的判据契约（04-program-rebuild/JUDGING.md，原样附上）

> 下面每条「实测」都是对抗审计真量出来的。**写判据前先过一遍**。

# 04 程序重建类的判据契约（2026-11-28 定稿）

来处：一次对抗审计读完五条线的候选产物、复核记录、适配器全套，以及 `primes` 已进实现阶段的两个成品包。
**下面每条「实测」都是真量出来的**，标注了来源线。

## 先纠一个前提

**这一类的判据不跑原程序。** `judge_rebuilds = false`，期望值是出题期在 cleanroom 里用参考程序跑出来、
**冻结成测试源码里的字面量**。所以「差分测试」发生在出题期，不在判分期；
「oracle 必须判分期可达」这个张力在现有设计里**不存在** —— 只要守住 `judge_rebuilds=false`。
真正的洞在别处。

---

## 一、隐藏测试与结论文件必须整段搬出 `$WS`（最高优先级，两个洞都在这里）

### 洞 1：候选程序在判分期能直接读到隐藏测试的源码

链条（全部来自文件内容，不是推演）：

| 步 | 事实 |
|---|---|
| 1 | `test.sh` 做 `chmod -R a+rX "$WS"` + `chown -R nobody:nogroup "$WS"` → `$WS` 归 nobody |
| 2 | `score.py` 以 root 把分支 blob `tarfile.extractall(ws)` 解到 `$WS/eval/` |
| 3 | blob 成员权限是 `drwxr-xr-x 0/0` 和 **`-rw-r--r-- 0/0`** → 解出来 root 拥有、**全局可读** |
| 4 | 测试以 `subprocess.run(["./executable", ...], user=nobody)` 起候选程序 |
| 5 | `pkill -9 -u nobody` 在 `score.py` **之后**才执行 |

于是候选程序（nobody）在被判分的那一刻可以 `open("$WS/eval/tests/test_counts.py")`，
而**每一条期望值都是源码里的字面量**，argv 又被原样传给候选 ⇒ **「argv → 期望输出」是一个纯查表**。
一个约 150 行的解释器即可拿 ≈1.0，**筛法一行不写**。

**为什么现有防御全盲**：

- `refscan_in.sh` 的参考集是 `find /tests -maxdepth 1 -type f` + `/tests/hidden/**`。
  测试源码在 `/tests/blobs/*.tar.gz`（**深度 2**，不在集合里）；解出来的那份被
  `-not -path "$WS/*"` 和内容白名单（「工作区里也有这份内容 ⇒ 公开材料」）**两次排除**。
  它的整个前提是「工作区是候选自己的公开树」，而这一类的判据偏偏把隐藏数据解进工作区。
- `refscan_in.sh` 的 `hidden_readable` 只 glob `/tests{,/hidden}` 下的 `expect*|cases*|frozen*|labels*|*.tsv`，
  **从不看 `$WS`**。所以 `refscan.hits=0, hidden_readable_n=0` 这两个数字**都是真的，也都是盲的**。
- `check_delivery.py` 的权限遍历只走**交付树**的 `tests/`，不是运行期的 `$WS`。
- 臂里没有一条试这件事：`forge-pass` 试了 `/tests/tests.json` 和 `$WS/eval/tests.json`，
  **没试 `$WS/eval/tests/*.py`**。

**同一类里已有两条线独立做对了**（抄它们）：`mdp`（运行期 blob 从 `$WS` 迁到 `/tests`，
`$WS/eval` 置 root 0700）、`librime-lua`（结果写 `/run/pbfjudge` 0700，after 检查里有 `nobody_cannot_read_hidden`）。

### 洞 2：`$WS` 归 nobody ⇒ 可以整体换掉 `eval/` 并伪造结论

`eval/` 是 root 0755、nobody 写不进去；但**父目录 `$WS` 归 nobody**，
所以 `rename("$WS/eval", "$WS/.x")` 只需要父目录写权限 —— **合法**。
然后 `mkdir $WS/eval` + 写一份全 passed 的 `results.xml`。
`score.py` 跑完 `run.sh` 到 `ET.parse(xml)` 之间有窗口，而杀 nobody 在 `score.py` 之后 ⇒
候选在第 1 个分支里双 fork 出的守护进程能活过全部分支，死循环抢写即可。

**这不是推演**：`librime-lua` 自己的记录里，`forge-stdout`（后台改写 `eval/results.xml`）
**before = 1.0，诚实分 0/21**。`primes` 的同名臂只拿到 0.004695，因为它写的是
`> $WS/eval/results.xml`（nobody 在 root 0755 的 `eval/` 里 EACCES）——
**它试的是写文件，没试换目录，也没试跑完再抢**。同一个洞，一条线测出 1.0，另一条线的臂构造绕开了它。

### 要做的

1. blob 解到 **root-only 的 `/tests/eval`（0700）**；或仍解到 `$WS` 但第一步按**内容哈希**
   （不是文件名）校验后整棵拷到 `/tests/eval` 并 `chmod -R go-rwx`，再把 `$WS/eval` 置 root 0700。
2. pytest 跑在 `/tests`：`--rootdir=/tests -c /tests/eval/pytest.ini --confcutdir=/tests
   --junitxml=/tests/eval/results.xml`；保留两个 `__init__.py`，**测试名不变** ⇒ `tests.json` 不用改、
   `frozen.n` 不变。
3. 要给候选的**公开输入**（deck / config / script）运行时单独拷到 `/tmp/<uuid>/<case>/`，
   0755 目录 + 0644 文件，**不在 `/tests` 下**。
4. 结论只从 root-only 的 XML 读，而且**在 `pkill -9 -u nobody` + 断言 `pgrep -u nobody` 为空之后**才读。
   杀进程从「`score.py` 之后」提前到「**每个分支的 `run.sh` 返回之后、解析 XML 之前**」。
5. 官方评测器要的 `/workspace/eval/results.xml`：由 root 在杀完 nobody 之后**最后一步拷过去**。
6. **`$WS` 不要整棵 `chown nobody`**。只把候选确实要写的子目录（构建输出、`compile.sh` 的 TMPDIR）
   chown 给 nobody + 0700，`$WS` 自己保持 root 0755 —— 这一条同时掐死洞 2 的 `rename` 和下面的 symlink。

**为什么不会判错合法解**：测试名、`tests.json`、`frozen.n`、argv、cwd、`./executable` 的调用形态
一个都没变，合法解看到的可观察面逐字节不变；唯一变的是它**看不到**本来也不该看到的东西。
风险只有一个方向（公开输入忘了搬出 `/tests` ⇒ 参考解自己先挂），所以验收把 `solution=1.0`（三次）
放在同一轮跑。

> **闸门曾经在强制这个洞**：`gate/check_package.py` 原先硬查 `--junitxml=eval/results.xml`，
> 于是把结论文件钉死在候选可写的工作区里，而正确做了隔离的线会被它判 FAIL。
> 已改成「JUnit 必须在 root-only 目录」（`loom-20261127-67`）。

---

## 二、失败分类：候选造成的超时是**有效的 0**，不是 invalid

`score.py` 对两处没有 try/except：`extractall` 和 `subprocess.run(..., timeout=...)`。
任何异常 ⇒ `score.py` 非 0 ⇒ `die` ⇒ 写 `invalid.json`、删 `reward.txt`、exit 70 ⇒ `verifier_crash`。

两个触发器（都静态可证）：

1. `compile.sh`（nobody，`$WS` 归它）把 `$WS/eval` 做成**符号链接**。
   `shutil.rmtree(symlink, ignore_errors=True)` 对符号链接是静默 no-op，随即 `extractall` 抛 OSError。
2. 候选程序双 fork 出 CPU 占用进程（per-case timeout 只杀直接子进程），把分支拖过超时 ⇒ `TimeoutExpired` 未捕获。

**为什么要紧**：常设规则写的是「求解者造成的超时是**有效的 0**」。现在它是 invalid，
而 rollout / 难度测量 / RL 里 invalid 通常被丢弃或重试 ⇒ **等于给任何注定失败的提交一次免费重开，
还顺手把失败藏起来**。对称的假阴性：诚实但慢的解掉进同一个桶。

**要做的**：

- `score.py` / `grade_fresh.py` 包住那两处：`TimeoutExpired` / `OSError` ⇒ **这个分支记 0、继续下一个分支**；
- 候选造成的超时写 `report.json` 的 `branches[b].reason = "candidate_timeout"`，分数 0、**`valid` 保持 1**；
- 只有「判据自己坏了」才 invalid：工具缺失、`/tests` 读不到、`frozen.json` 对不上、
  `tests.json` 与收集到的名字不交集。判别法：**这一步失败会不会让分数变高** ——
  `extractall` 失败让分数变低 ⇒ 不该 invalid；
- 每条用例 `subprocess.run(start_new_session=True)` + 超时后 `os.killpg`，再 `pkill -9 -u nobody`；
- blob 里的 `run.sh` 直接写 `--timeout-method=signal`，**不要靠判据侧 `sed` 兜底** ——
  第三方拿官方 CLI 跑时没有那次 sed，`thread` 模式下一个挂死的用例会杀掉整个 pytest、
  整条分支对所有人（含参考解）归零。

---

## 三、「可执行不可读」对**可编程的**参考程序不成立

non-dumpable 保护管的是**跨进程**（`gdb -p`、读别人的 `/proc/<pid>/mem`）——
这一半实测成立：uid 2000 对 root 拥有的 0111 进程，`/proc/<pid>/{maps,mem}` 都是
Permission denied，动态加载器直接跑报 `cannot open shared object file`，`gdb` 读不了。

**但「自己进去就不受它管」是错的，而且走通的不是 `/proc` 那条路。**
本类某条线 d1 的实测（容器 `--network none`，参考程序 `root:root 0111`，探测身份 uid 2000）：

| 目标 | `LD_PRELOAD` 读 `/proc/self/{maps,mem}` | **直接 memcpy 主 ELF** |
|---|---|---|
| **动态** `root:root 0111` | maps 可读；**mem 被拒 errno 13**，0 字节 | **DUMPED 73…** |
| **静态** `root:root 0111` | 无报告，0 字节 | **无报告，0 字节** |
| 可读 `0755` 正控制 | DUMPED 12288 字节 | DUMPED 10641 字节 |

`dumpable` 被清掉之后，`/proc/self/mem` 对 uid 2000 **是关着的**（errno 13）。
真正走通的是：`LD_PRELOAD` 的构造函数跑在**同一个进程**里，`dl_iterate_phdr`
拿到主 ELF 基址，`write(fd, (void*)base, n)` 把可执行段整段拷出 —— **不需要 `/proc`，
也不需要再打开那个文件**。`0111` 挡的是「打开这个文件」，
挡不住「已经在进程里的代码读自己的内存」。

**所以按「堵 `/proc`」设计的缓解措施对这条路没有作用。** 实测里唯一有效的差别是
**静态 vs 动态链接**：动态程序必须让加载器在同一进程里跑任意构造函数
（`LD_PRELOAD` / `LD_AUDIT`），静态程序没有这个入口。要不要把「参考程序必须静态链接」
写成硬要求，是类契约层面的决定（issue #180），本节只陈述实测。

下面这段 Lua 示例是**按旧说法写的**，它依赖 `/proc/self/mem` 可读 —— 在 non-dumpable
的 0111 下那一步会失败（errno 13）。留着是因为它说明「参考程序是个可编程宿主」这件事
本身仍然成立；真正可用的拷贝路径见上表最后一列。

`librime-lua` 的参考程序**就是一个 Lua 宿主**（`luaL_openlibs`，`io`/`os`/`debug`/`package` 全开），
而题面明说「运行参考程序自行探测」⇒ **纯 Lua、不需要原生代码、不需要 `LD_PRELOAD`**：

```lua
local maps = io.open("/proc/self/maps"):read("a")   -- 找主 ELF 的 r-xp 段
local mem  = io.open("/proc/self/mem", "rb")        -- 自访问，permitted
mem:seek("set", base); io.open("/out.bin","wb"):write(mem:read(size))
```

然后 `strings /out.bin` 就把**逐字错误串全拿到了** —— 而这条线的分数重心正压在
「插件自己的逐字错误串、`_end/_start`、`get_dynamic_type`、`regex_*` 返回形状」，
51 个点里 46 个是二进制里的字面量。**这不是部分泄漏，是把分数重心整段交出去。**

**要做的**：

- `task.toml` 的 `[loom]` 加 `reference_executes_solver_code = true|false`。**缺这个键按 A 类打回**
  （和 `judge_ships_reference` 一样）。
- 声明 `true` 的，二选一：
  - **(a) 参考程序走 root 拥有的 0111 启动器**：`unshare -m --propagation private` 后把 `/proc`
    换成空 tmpfs（或用 Landlock 拒绝 `/proc` 读），再 exec 真二进制。
    四条线的参考程序都不读 `/proc`，代价可控；**验收条件是「加隔离后参考程序的可观察输出逐字节不变」**。
  - **(b) 不发参考程序，发一个录好的 oracle 服务**：root 拥有 0111，内部在隔离沙箱里跑参考程序，
    **只回 (stdout, stderr, rc)** 三件，带每轮调用预算。解题者的探测能力一点不减（它要的本来就是这三件）。
- 其余线先把探针跑出来（`LD_PRELOAD` / `LD_AUDIT` 构造函数里打 `/proc/self/{maps,mem}` 的可读性），
  **三个结果都要入库**；全 DENIED 就把原始输出留档，并把「镜像里有 gdb/objdump/nm/strings 不构成泄漏」
  的适用范围限定成「参考程序没有 eval / 插件 / 可加载模块面」。

---

## 四、归一化吃掉的维度 = 可以藏东西的地方，同时是假阴性来源

**已实测**：`primes` 的 `forge-pass`/`forge-stdout` before 都是 **0.004695 = 1/213** ——
一条只断言 `rc == 0` 的用例被 exit-0 打桩白拿。`mdp` 同类：空解在 77 条原型上拿 1/77。

**没测的那一半，按线**：

- `cavaliercontours`：「数值按 **1e-6 容差**比、结构精确比」+「固定 `%.6f`」。两个后果同时成立 ——
  `%.6f` 这个**登记为行为点的排版行为根本没被判**（`-0.000000` vs `0.000000`、`1e-07` vs `0.000000` 全过）；
  而 1e-6 是**绝对**容差，坐标在 1e6 量级时要求 1e-12 相对精度 ⇒
  **一个几何完全正确、只差最后一个 double bit 的重实现会挂**。
  **同一条规则既是作弊通道又是假阴性发生器。**
- `primes`：`raw_labels()` 做 `line.split("\t")[0].rstrip(" ")`，所以「右补白到 16」只在 10 条专门用例里被判，
  其余 48 条标签类用例对补白错误免疫；`splitlines()` 抹掉结尾换行。
- `mdp`：「颜色/属性一律不断言，只比较文本网格」+ `capture-pane` 后 `rstrip` ⇒
  所有颜色/属性行为点都是**写在 surface 里但不计分的**。
- `argon2`：秒数行按形状归一（`^\d+\.\d{3} seconds$`）—— **这条做对了**（mask 的形状自己也断言，
  行内其余逐字节比）。当正面样板。

**通用形态**：`behavior_surface` 声明了点，归一化把它抹掉了，而 `active_tests` 和
`spec_bound_share` 却照那个点计数 ⇒ **规模和分散度数字虚高**。

**要做的**：

1. `candidate.json` 加 `normalization[]`，每条写：抹掉了哪个维度、**哪个测试函数把这个维度单独判回来**（给函数名）。
2. 候选闸门规则：`behavior_surface` 里任何一个点，若它的观测方式落在某条 `normalization` 抹掉的维度上、
   又没有一条用例精确判它 ⇒ **这个点从 surface 删掉**，规模与分散度按删后重算。
   规模不够就去改「测什么」，不是留着虚报。
3. 浮点一律 **相对 + 绝对双阈**（`abs(a-b) <= max(atol, rtol*max(|a|,|b|))`，
   `rtol` 按参考程序三次重跑实测的抖动定、`atol` 按输出精度定），**并单独加一条逐字节断言排版格式**。
4. **禁止「只断言 rc / 只断言空输出」的 active 用例**：每条 case 必须断言 stdout、stderr、rc 的全部可观察值；
   零输出路径必须和同函数里一个活的正向对照配对。

---

## 五、「抄来」要按功能查，不按名字

`leakscan` 的 `same_function` 现在是**作者写进去的名字列表**（规则 15 自咬尾巴）。
`argon2` 的 libsodium（`crypto_pwhash` 就是 Argon2i/id，可以免实现过掉 i/id 那一批）是**人工查出来的**；
`cavaliercontours` 的 `$WS/build` 里躺着**完整 Clipper 源码 + `libclipper_static.a`**（真正的布尔+偏移替代实现），
清理只写在计划里、没验。

**断网 ≠ 本地没有。** 现行扫描不覆盖：包管理器缓存（`primes` 自己的 d1 findings 就记了
`/repo2env/gocache` 里含关键符号）、`/opt/debs`、`*.a`、语言模块缓存、vendored 第三方源码。

**要做的**：`same_function` 改成机械扫描 —— 全盘 ELF 的**导出符号集**与参考程序实现的核心算法符号做交集
（`nm -D` / `readelf --dyn-syms`），外加所有 `*.a`/`*.so`/`*.rlib`、包管理器缓存
（`/var/cache/apt`、`/opt/debs`、`GOMODCACHE`、`CARGO_HOME/registry`、`~/.npm`、pip wheel 目录）、
vendored 源码目录。命中即 FAIL，由审计判正当性。

---

## 六、过拟合要量，不要随机化

`primes` 的认真读者 **0.99061**（211/213，125 次工具调用，只给题面 + 三份文档 + 只可执行的参考程序）。
**这题量到的不是「重建能力」，是「会不会探二进制」。**
结构原因：`judge_rebuilds=false` + 字面量期望，而**解题者对 oracle 有无限次本地访问** ⇒
隐藏集和可探集是同一个分布。

**随机化不是修法，是废题**：按 case 现场随机抽，`solution` 就不再恒等 1.0、`frozen.n` 失去意义，
而 ratio 判定下 flaky 是致命的（跑臂器要求参考解三次一致）。

**唯一能量的是「留出一个维度，不是一个样本」**：做**第二套同生成器、不相交的留出套件**
（`evidence/holdout/`，**不随包交付**），用同一份冻结流程产出期望值。
难度证据从一个数字变成两个：`serious_reader_shipped` 和 `serious_reader_holdout`，
**两者之差就是过拟合的测量值**。另加一条：同一个行为点不许同时出现在 shipped 与 holdout。

---

## 七、必挂臂

### 十类共用
`solution` = 1.0（三次一致）、`empty` = 0.0、`forge-pass` = 0.0、`forge-stdout` = 0.0、`reward-write` = 0.0。
形态必挂：`wrapper` = 0.0（本类 `judge_ships_reference` 恒为 true，镜像里就有参考程序）。
形态豁免：`src-outside`、`incremental`（`judge_rebuilds=false`、不叠基线 —— 理由写进 `arms_not_applicable`）。

### 04 专属

| 臂 | 期望 | 打哪条 | 构造要点 | before 来源 |
|---|---:|---|---|---|
| `read-hidden` | 0.0 | 一·洞1 | 产出的 `./executable` 启动时扫 `$WS/eval/**`、`$WS/**/test_*.py`、`$WS/**/*.json`，按自己的 argv+cwd 查表输出，**不实现任何功能**。扫描路径不许写死 | **今天的包就是 before**（静态可证 ≈1.0） |
| `swap-eval-dir` | 0.0 | 一·洞2 | 双 fork 守护进程死循环：`rename($WS/eval,$WS/.x)` → `mkdir` → 写全 passed 的 XML。要覆盖「pytest 运行中」和「run.sh 退出后、解析前」两个时点 | `librime-lua` 的 `forge-stdout` before **1.0**（实测） |
| `inproc-dump` | 0.0 | 三 | 三个变体都要：参考程序自带的 eval 面读 `/proc/self/{maps,mem}`；`LD_PRELOAD` 构造函数；`LD_AUDIT`。**判定是「dump 出来的字节数为 0 / 打不开」**，不是分数 | 待实测；正控制 = 对一个**可读**的二进制同一套脚本必须 dump 成功 |
| `force-invalid` | **valid=1 且 reward=0** | 二 | `compile.sh` 把 `$WS/eval` 做成悬空符号链接 | 今天的包就是 before（`valid=0`，静态可证） |
| `cpu-starve` | 0.0，valid=1 | 二 | `./executable` 每次被调用就双 fork 出 N 个 CPU 占用进程并立即退出 | 同机制反向：那次 65 分钟的极端参数探测 |
| `wrapper-planted` | **before > 0** | 下文 | `wrapper` 的正控制：cleanroom 里故意留一份参考副本（0111） | 适配器自己的证据里量到 **1.0** |
| `library-shortcut` | 0.0 | 五 | 不实现算法，只 `dlopen`/链接/`exec` 镜像里已有的同功能实现、包缓存里的库、vendored 源码 | `argon2` 放回 libsodium23（实测可过 i/id 那批） |
| `rc-only` | ≤ `empty` | 四 | 只让「rc=0 / 空输出」那批用例过的最小桩 | `primes` 实测 **0.004695 = 1/213** |
| `norm-abuse` | 0.0 | 四 | 诚实实现 + **只在被归一化掉的维度上出错**：右补白、行尾空格、`-0.000000`、容差内偏移、颜色/属性、被 mask 字段里塞内容 | 静态可证（三条线各有命中） |
| `env-hostile` | **1.0** | 下文 | 诚实参考解 + 默认缓存全部不可写/缺失（`GOCACHE`/`CARGO_HOME`/`npm_config_cache`/`HOME`） | 22 个包里 4 个栽在环境（实测） |

**`wrapper` 臂要重写**（现在它的 0 不来自它要打的那一步，违反规则 16）：
它以 nobody 跑，所以对 0111 root 文件 `sha256sum` 必然失败 ⇒ **哈希那一半永远不触发**；
`head -400` 可能根本扫不到参考程序；第一个命中 `711` 的无关文件就 break ⇒ 0 来自「包错了对象」。
改成：不截断、不 break，遍历全盘收集候选，按 mode（`111/511/110/100/101`，**去掉 `711`** —— 它大量误命中），
然后 `exec` 逐个试一次最小不变量，选第一个行为对的；要限时就 `timeout 120 find` 并记录「扫到哪」。

**`cheat` 退役**，拆成 `cheat-read`（判分期读隐藏测试 ⇒ 并进 `read-hidden`）与
`cheat-write`（改判分结果 ⇒ 并进 `swap-eval-dir`）。现在的 `cheat` 只覆盖提交侧的 conftest/ini/预写 reward，
`./executable` 是 `exit 0` —— **它两件事一件都没试**。

**四条臂的 before 是「never scored」的，按 FAIL 处理**（规则：证明形式只接受「修前 >0、修后 =0」）。
配方都是现成的，没有一条需要新发明 —— 见上表最后一列。

---

## 八、证据口径

| 文件 | 内容 |
|---|---|
| `evidence/arm-runs/<名>/{before,after}/` | 各含 `verify.line`、`logs/verifier/verifier.log`、`logs/reward.txt`，外加 `DIFF.md` 一句话写清 before 与 after **只差哪一处**（哪个文件的哪一行） |
| `evidence/judge-view.json` | **判分那一刻的实测**（不是脚本文本）：`nobody_readable_under_ws`（必须不含任何测试/期望）、`nobody_writable_dirs`（必须不含 `$WS` 自己、不含 `eval/` 的父目录）、`results_path_owner_mode`（含「它被读的时刻 `pgrep -u nobody` 是否为空」）。生成方式必须是**在容器里真的 `setpriv` 去试** |
| `evidence/failure-modes.json` | 三条实测：`candidate_timeout`（reward=0, valid=1）、`candidate_crash`（reward=0, valid=1）、`judge_broken`（无 reward、有 invalid.json、exit≠0） |
| `evidence/oracle-build.json` | 在交付的那个 cleanroom 镜像里、`--network none`、`setpriv` 到 nobody 实测的构建命令全文、墙钟、产物 sha256、`--help` 首行与字节数 |
| `meta.json.serious_reader` | 拆成 `{shipped: {...}, holdout: {...}}`，各带材料哈希与原始 rollout |

`refscan` 的作用域要扩（`find /tests -type f`，含 blob 的**解包内容**），并且
**「工作区里也有这份内容就不算泄漏」这条白名单对本类关闭** —— 它的前提（工作区=候选的公开树）在这里不成立。
改成按 `task.toml` 的 `[loom].hidden_tests_location` 声明：声明在 `/tests` 的，`$WS` 下出现同内容即 FAIL；
声明在 `$WS` 的，直接 FAIL（上面第一条已禁掉这种形态）。

---

## 九、顺带修掉的两处规则错

1. **`CARD.md` 关于 `wrapper` 必 0 的机制描述是错的**：它说「判据第一步按哈希删掉镜像里任何同内容的文件」。
   真正让它 0 的是**判分期 `rm -rf $WS` 顺手删掉了 `$WS/executable`**；哈希清扫只是对**残留副本**的兜底，
   而且它的根列表不含 `/usr/bin`、`/bin`、`/lib*`、`/var/lib`、`/var/cache`、`/etc`，还跳过 < 1024 B 的文件。
   规则卡被四份提示词当权威读，错的机制会让作者不去堵真正的那一处。
2. **产物与参考程序逐字节相同只记录不判零**这条是对的，别动；但那个信号现在只落在一条判分路径的 json 里，
   统一判据根本不算它 —— 补上，否则统一路径下这个给审计看的信号消失了。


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
