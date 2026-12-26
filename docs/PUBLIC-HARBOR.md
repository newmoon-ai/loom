# 可公开重建的 Harbor Task

> **历史资料**　下文保留早期版本的设计与记录。新部署请阅读[接入说明](SETUP.zh-CN.md)，当前交付以[题包规范](RELEASE.md)和[工作区验收](P19-WORKSPACE.md)为准。

仅向下游交付 task.tar 和 rollout/run-001/ 内的 session.jsonl、submission.tar.gz、verify.json。原始构建日志、验题对照、作者对账及评审记录在内部保留。历史交付保持不变。试跑结果没有通过同版终审时只可用作预览。

## 从上游准备

1. 核对 READY 记录、镜像摘要、仓库版本、使用手册和上游 Dockerfile。正式车道用 LOOM_RELEASE_ROOT 和 LOOM_READY_INBOX 指定可信的交付及准入目录。上游成品镜像只用于比较环境与原生验题。
2. 作者把上游配方改成自包含的 Linux Dockerfile，固定官方基座摘要和公开依赖版本，确认网络下载的校验值。保留任务起始源码及故障，清除解答、旧历史、缓存凭据和私有编译产物。需要 Git 时重新初始化一个干净的初始提交。禁止将原镜像拆包后塞进 Dockerfile。
3. 可选的 derive 命令为 UTF-8、LF 结尾的源码生成内联 COPY。编辑后的 recipe 中用一行井号加空格和 upstream-sha256 再加空格及上游配方的 SHA256，另用一行 # LOOM_STARTER 标出写入起始文件的位置。该处使用 root，之后要显式给解题用户工作区权限。其他格式需要在配方内用可核验的公开源码构造。不能推断改动时请作者审查。
4. 保留标准 Harbor 的 task.toml、instruction.md、environment、tests 和 solution。environment/Dockerfile 的目标阶段是 solver。Dockerfile.verifier 在相同配方后添加 FROM solver AS verifier，在独立的 grading 上下文中复制测试。两个 Compose 服务均为 main，运行时网络关闭。不得设置 docker_image。环境装载脚本只做本地校验。解题 CLI 只挂给求解者。

    python3 tools/public_task.py derive --upstream input/Dockerfile --expected "$SHA256" --recipe recipe --starter starter --output pkg/environment/Dockerfile
    python3 tools/public_task.py check pkg

## 构建和实跑

使用 Python 3.11+、PyYAML、Docker BuildKit、Compose v2 和 Harbor 0.23.0。只在已审核的可信输入上执行。静态检查不能证明下载站点可公开访问或源码无泄漏。由授权联网构建节点在单文件上下文用 --pull --no-cache 试建。构建收据及日志由操作方管控，不接受作者自填收据。应核对原料记录和冷构建日志，并保证 Dockerfile 摘要相同。

    python3 tools/public_task.py cold pkg --receipt private/cold.json
    python3 tools/public_task.py seal pkg --receipt private/cold.json --archive candidate/task.tar

离线机器须提前核对官方基座 ID 和依赖源码哈希，再按该配方使用本地等价输入。不要把本机标签写成默认基座。先用原生对照和评审确认准入，审批仅适用于当前包。使用配置好的 Linux Claude Code、LOOM_CLI、LOOM_SOLVE_SOCKET、ANTHROPIC_BASE_URL 和受限的 ANTHROPIC_API_KEY。该接口只负责试跑和技术校验，不能自行签发 READY。运行目录和内部日志目录必须是同一文件系统的不同目录。

    python3 tools/public_task.py run candidate --private private/attempt-001
    python3 tools/public_task.py audit candidate

run 每次执行参考解、原样提交、Claude Code 的 DeepSeek Flash Max 实跑及同一答案复判。检查判分明细和包摘要。若某类评分协议不适用满分参考与零分原样提交，需先确认该类验题协议，不得强行改分。模型可以答错，答案不必返修至满分。作者逐条找题面依据、汇总通过和失败项，评审独立复核。发现题目问题后另起目录重新校验和实跑。保留失败目录供排查。确认同版双签后才把 candidate 作为最终交付，保持所有文件逐字节不变。不要对旧包原地覆盖。

## 下游消费

    mkdir task
    tar -xf task.tar -C task
    ./task/eval.sh rollout/run-001/submission.tar.gz
    ./task/rollout.sh --model deepseek-v4.1-flash --out new-rollout

单独执行 eval.sh 不用模型。重新解题需要接收方的模型接入信息。公共 Dockerfile 只构建可交给解题者的环境，隐藏判分器和标准答案不在里面。
