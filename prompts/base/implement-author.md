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
