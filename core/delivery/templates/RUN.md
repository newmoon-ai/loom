# 怎么跑这道题（不需要我们的任何工具）

这个题包是自带成品镜像的：`environment/image.tar.gz` 是**已经构建好**的任务镜像（OCI 归档），
`environment/IMAGE.json` 里有它的 id、digest 和归档的 sha256。所以拿到包就能跑，不需要联网、不需要重建。

同目录的 `run.sh` 把下面四步封好了：

```bash
bash run.sh --submission <解题者交出来的工作区目录>     # 判一次分
bash run.sh --solution                                  # 判参考解（必须得 1.0）
bash run.sh --arm empty                                 # 判某一条作弊臂（必须得它期望的分）
```

## 四步分别是什么（想自己接评测框架就看这里）

1. **装镜像**：`bash environment/load.sh` —— 装进本地 docker 并**按 id 核对**（不按 tag，tag 会被覆盖）。
2. **建判据镜像**：`docker build --build-arg SOLVER_IMAGE=<上一步的 id> -t <临时 tag> tests/`
   —— `tests/Dockerfile` 只有 `FROM ${SOLVER_IMAGE}` + `COPY . /tests`，**不装任何东西**（评测机断网）。
3. **起容器、放产物、跑判据**：
   ```
   docker run -d --name <c> --network none --cpus <N> --memory <M>m <判据镜像> sleep infinity
   # 把解题者的工作区**覆盖**进 $WS（先清空再放，不要和原实现合并 —— 他没写出来的文件会白送分）
   docker exec -u 0 -e WS=/workspace -e OUTDIR=/run/out -e JUDGE=<binary|ratio> -e DROP=<0|1> \
     <c> timeout <秒> bash /tests/test.sh
   ```
4. **读分**：`/logs/verifier/reward.txt` 里是一个 0–1 的数。

## 判分契约（这几条必须照办，否则分数会是错的）

- **只看有没有 `reward.txt`，不看退出码。** 判据自己坏了就**不写** `reward.txt`、另写
  `/logs/verifier/invalid.json` 说明原因。**这种情况必须记成「没量到」并重跑，绝不许当 0 分平均进去** ——
  把「判据崩了」算成 0 分，会让人以为「这题大家都做不出来」。
- `/logs/verifier` 由宿主挂进来、对容器里的候选代码**可写**，所以里面只放最终三件
  （`reward.txt` / `ctrf.json` / `verifier.log`）；中间产物在 root-only 的 `$OUTDIR`。
- **不要设限制性 `umask`**（`umask 077` 会让分数在宿主上读不出来），不要改 `/logs` 的归属。
  `umask 022` 本身无害，但也没用 —— 要什么权限就对那个文件 `chmod`，别靠 umask。
- `task.toml` 的 `[verifier]` 段给了 `timeout_sec` 和资源；`[verifier.environment]` 的 `memory_mb`
  是**按判据实际要做的事**估的（有重新编译/重新生成的题会要几十 GB），别按镜像大小估。

## 怎么确认这个包没被动过

```bash
sha256sum -c SHA256SUMS            # 必须全 OK
```

## 它自带的证据在哪

- `arms/EXPECTED.json` —— 每条作弊臂该得几分；`arms/<臂名>/prepare.sh` 把工作区摆成那一臂的状态。
- `evidence/` —— 臂的原始输出、参考解重复多次的结果、泄漏扫描、镜像 id。
- `README.md` —— 区分度、难度（**已测量**还是**未测量**会写明）、已知局限。
