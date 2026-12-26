# P19 单题工作区交付与本地验收

01 至 10 每个版本均在同一个最终工作区题包上完成验收。超级 Docker 提供原料，允许加工、增补模块和自写全部测试。原仓测试数量不决定能否出题。优先保留有意义的真实接口、运行方式和行为，注明许可与改造。同仓另题须能说明独立的情境、行为、判据。

04、05 按通过的测试数除以总测试数计分，空提交应全部失败。其余管线按整题计分，全部通过得 1 分，空提交须至少失败一项。各线都要求参考解通过全部测试。04 的观察程序只允许非特权作答用户执行，Git 和答卷排除根目录的观察程序。判分时独立构建提交中的源码。

作者在候选与实现两阶段都用任务使用者的口吻写需求。工作区自写说明补充复现入口和公开事实。接收方的外层 README 由交付工具生成，负责运行、期望结果与故障定位。

## v2 交接清单

每题一个以题号命名的目录。八个文件如下。

    README.md
    task.json
    SHA256SUMS
    task.tar
    image.tar.gz
    rollout/run-001/session.jsonl
    rollout/run-001/submission.tar.gz
    rollout/run-001/verify.json

task.tar 只含 pkg/，内部为 task.toml、instruction.md、LICENSE.md、tests/、solution/、environment/。environment/ 只有 Dockerfile 和 workspace/。不交付 Compose、站内入口、独立验收日志和私有收据。模型只能获取指令与隔离工作区，隐藏测试和参考解由验证器在答题后使用。

接收方在可信环境先核对整批摘要，再在单题目录执行 sha256sum -c SHA256SUMS。五行覆盖 task.tar、image.tar.gz 及三份作答文件。请按本题 README.md 的断网设置加载镜像、核对镜像 ID、运行 oracle 和 nop。使用 docker load 后通过 --no-force-build 复用本地镜像。可用 --force-build 改走题内 Dockerfile。环境为支持 BuildKit 的 Linux amd64 和 Harbor 0.23.0。

公开 Dockerfile 已指定官方基座摘要。下游需要能访问该基座或持有已核实的对应缓存。构建过程中不再联网下载依赖。仅在可联网的独立构建机实际通过公开拉取和构建后才记录公网冷构建成功。不得把本站覆盖参数写入题包。

作者和评审共同核验无镜像标签的四个原件。签字后由接收工具仅在 task.toml 的 [environment] 下加入 docker_image。task.json 中的 signed_task_sha256 与 verify.json 中的 archive_sha256 对应签字原件，task_sha256 对应 v2 交付包。三份作答文件均保留原始字节。生成工具核对反向还原后的归档摘要，按独立接收记录加载镜像并逐项对照三组成绩。答题运行时须同时隔离 Docker 网络、模型侧网页工具和其他任务的文件。

## 站内作者和评审

阅读本轮指令及 tools/workspace/design.md、implementation.md。作者从 work/ 操作。封存后不得在原版修题。

    cd "$LINE_DIR/work"
    p19() { "$LOOM_PY" -IB "$LOOM_CORE/../tools/p19_author.py" "$@"; }
    p19 bases
    p19 init v1
    # 编辑 source/v1/pkg/，完成题面、起点、测试、答案和许可证
    p19 prepare v1
    printf '%s\n' v1 > out/VERSION

评审用 p19 inspect v1 独立检查同一包，通过初审后才由作者执行一次 p19 run v1。该命令完成参考解与空提交、一次真实解题和原样复判。先查收据和实际进程，禁止重复发起未知状态的操作。作者与独立评审核实每条测试、原始成绩和答卷，在同一个归档及验证记录上分别签字。无发布许可，仅作本地验收。

## 对账自检

初审评审员决定同意试跑时，在当轮 `review/iN-findings.md` 中独立一行写 `PUBLIC_TRIAL`、一个半角空格和本版归档的 SHA256。整行仅出现一次，不带 Markdown 标记。可在创建 TRIAL 标记前运行 `p19 check-initial v1`，版本号使用当前封存版本。此命令只检查当轮草稿与归档的对应关系，不创建标记，不签发许可，不启动作答。

已有授权试跑和复判的版本，在作者或评审各自的轮次写完对账草稿后，可以调用 p19 check-review v1。命令重新读取实际验收记录和草稿，仅核对本轮签名、覆盖、引用和判定的一致性。作者与评审各自负责核实实测结果与题面约定的含义。此操作不改变判决，不生成签名，不触发模型或 Docker 作业。

自测时可将工作区复制到临时容器，按归档目录 0755、文件 0644、可执行项 0755 的权限检查，站内原稿保持私有。先冻结预期依据和输入。含答卷的代码以非 root 用户编译和执行，运行后检查初始答卷未改变。判分程序自身的编译失败、夹具安装失败与用例漏执行均属无效测量。

## 非模型诊断

手工测试和真实环境存在 PID 1、解包权限等差别时，可以在初审授权前对已封存的归档执行一次 p19 probe v1。作者从 work/ 调用，评审从 review/ 调用。各自的 p19-probes 目录保留原始 Harbor 日志、对照结果与测试 ID 差集。输出仅供定位问题，不授予试跑许可，不触发求解，不计入验收或交付。已有同等实测时无须重复。
