# 操作手册(合成机)

`P=$LOOM_ROOT`。所有命令先 `. $P/code/tools/env.sh`。

## 0. 一次性准备(2026-11-21 已做完)

| 东西 | 位置 | 怎么来的 |
|---|---|---|
| 代码 | `$P/code` | Mac 上 `tools/sync_to_worker8.sh`(合成机 无外网,不能 git clone) |
| superset 原料 | `$P/superset/<repo_id>/…/image.tar.gz` | `tools/pull_superset.sh`(桶 → 共享盘,约 2 GB/s) |
| 原料清单 | `$P/pb200_inventory.json` | 156 上从桶里的 upload-receipt 汇总 |
| 私有 docker | `/var/run/docker-loom.sock`,数据在 300G tmpfs `/docker-pb` | tmux `pbloom-dockerd` 跑 `tools/dockerd_pb.sh` |
| 判分器 | 仓内 `grade/grade_fresh.py`，**无需安装任何外部评测器** （原先这里要求 `$P/venv` 里装 programbench —— 那条依赖已去掉：一批 5 条 04 线曾因「评测器不在这台机器上」全部 audited=BLOCKED，而审计判词是「作者侧必修 0 条」，即 5 道合格的题被一个不该存在的依赖锁死） |
| 测试运行器 wheel | `$P/assets/wheelhouse-testrunner/` | pytest / xdist / timeout,兼容 py3.8–3.12,装进 cleanroom 镜像 |
| Claude Code CLI | `$P/bin/claude`(2.1.311) | 桶 `zwj/tools/claude-code/2.1.311/linux-x64/claude` |
| 参考交付包 | `$P/assets/ref/pb-official-20261107/` | 11-07 的 PB 交付 |
| 官方测试样例 | `$P/assets/official-blobs/` | 桶 `bench-assets/programbench/pathA/blobs/`(只作写法参考) |

模型:`http://<model-url>` `<model-id>`,由 tmux `<model-id>`(别的会话管)提供。**不要动它,不要动 tmux `rollout`。**

## 1. 开线

```bash
bash $P/code/tools/new_line.sh <repo_id>          # 例:P-H-C__phc-winner-argon2
```

生成 `$P/lines/<line_id>/{BRIEF.md,REPO_ID,in/d1.txt,STATE=NEW}`。

## 2. 跑

自动(推荐):

```bash
tmux new-session -d -s pbloom-d "cd $P && . code/tools/env.sh && python3 code/tools/pbforged.py --max-agents 8 >> $P/logs/pbforged.log 2>&1"
```

手动一步(调试用):

```bash
bash $P/code/tools/cand_round.sh  <id> $P/lines/<id>/in/d1.txt    # 作者候选第 1 轮
bash $P/code/tools/review_round.sh <id> 1                         # 复核第 1 轮(会自动拼下一轮输入)
bash $P/code/tools/impl_round.sh  <id> $P/lines/<id>/in/i1.txt    # 作者实现第 1 轮 + 闸门 + 独立四臂
bash $P/code/tools/audit_round.sh <id> 1                          # 审计第 1 轮
```

控制文件:`<line>/STOP` 停一条线;`$P/PAUSE` 全局不起新轮(在跑的轮次跑完)。

## 3. 看

- `python3 $P/code/tools/status.py`:每条线一行。
- `$P/EVENTS.log`:`AUTHOR-START/END`、`REVIEW-START`、`VERDICT`、`AUDIT-START`、`COORD-NEEDED`。
- 每条线:`STATE`、`round.log`、`rounds/{author,reviewer}-rN.{jsonl,err,meta}`、`gates/`、`review/`、`snap/`。

## 4. 一轮里发生什么

| 阶段 | 脚本 | 产物 | 闸门 |
|---|---|---|---|
| 候选·作者 | `cand_round.sh` | `work/out/{candidate.json,CANDIDATE.md,probes/}` → `snap/dK` | `check_candidate.py` → `gates/dK-cand.txt` |
| 候选·复核 | `review_round.sh` | `review/dK-{findings,request}.md` + `dK-{CONVERGED,REVISE,ABANDON}` | 无;REVISE 时 `compose_round.py` 写 `in/d(K+1).txt`,CONVERGED 时写 `in/i1.txt` |
| 实现·作者 | `impl_round.sh` | `work/out/pkg/` → `snap/iN`(不含镜像 tar) | `check_package.py --image` → `gates/iN-pkg.txt`;`pb_arms.sh --out gates/iN-arms` 独立重跑 |
| 实现·审计 | `audit_round.sh` | `review/iN-{findings,request}.md` + `iN-{READY,REVISE}` | REVISE 时写 `in/i(N+1).txt`,READY 时 `touch READY` |

## 5. 磁盘与镜像

- superset 解压后放不下全部 193 个(tmpfs 300G)。`load_superset.sh` 按需载入,线结束后 `docker rmi $LOOM_ORG-src/<repo>:v1`。
- 每个 cleanroom 镜像 1–10 GB;交付后只留 `pkg/images/*.image.tar.gz`,daemon 里的删掉。
