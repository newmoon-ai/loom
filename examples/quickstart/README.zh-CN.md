# 换一种请求，修复还有效吗？

[返回 LOOM](../../README.zh-CN.md#试跑一道题) · [English](README.md) · [实测结果](example.json)

先看[题面](instruction.md)。客户端发来 `gzip;q=0, deflate`，明确拒绝 gzip，仍然接受 deflate。原代码选中了 gzip。只修 `gzip;q=0` 这个字符串，也处理不了这次请求。

## 生成并检查题包

在仓库根目录执行。使用 Python 3.11 或更高版本，输出目录每次选一个新名字。

~~~sh
python3 -IB examples/quickstart/demo.py runs/encoding
~~~

~~~text
starter    4/8   reward 0
partial    5/8   reward 0
reference  8/8   reward 1
~~~

示例只把 [choose.py](starter/choose.py) 放进起始工作区。它调用 LOOM 固定版本的 Python 环境配方、[封包检查](../../tools/workspace/package.py)、[判分模板](../../tools/workspace/template/tests)和[二值计分规则](../../tools/workspace/lanes.py)。封包后重新解开，用同一组测试检查三份答卷。打开 `results.json` 可以逐项比较。

快速演示在宿主机运行本仓自带的可信代码，请勿用它执行外部提交。它生成源码题包，不调用出题模型、不生成答题轨迹，也不签发生产交付物。

## 在容器里复跑

在有 Docker 和 BuildKit 的 Linux amd64 隔离机器上，从仓库根目录运行以下命令。第一次需要能拉取[指定 Python 基座](upstream.Dockerfile)，或已准备好对应缓存。

~~~sh
bash examples/quickstart/replay.sh runs/encoding-docker
~~~

每份答卷都从独立的断网容器开始。脚本确认起始 Git 状态和网卡，交卷后再放入判分器，逐项对照快速演示的结果和得分。判分器以 UID 2000 运行待测代码。每个角色目录都保留 `ctrf.json`、`reward.txt` 和 `verifier.log`。

离线机器已有完全相同的基座时，可以把 `LOOM_DEMO_BASE` 设为它的本地标签。脚本会先核对镜像 ID，退出时清理自己启动的容器。Docker 可能保留构建缓存。

## 用 Harbor 复核

同一份 `task.tar` 在 Harbor 0.23.0 上实测，空提交 `nop` 通过四项，参考解 `oracle` 通过八项，得分与上表一致。故意只修一种请求的答卷由复跑脚本单独检验。

在装有 Harbor 0.23.0、Docker BuildKit 和 Compose v2 的 Linux amd64 隔离机器上，先运行本文第一条命令，再从仓库根目录执行以下步骤。构建时可能需要获取公开基座，答题容器保持断网。
~~~bash
set -eu
work="$(mktemp -d)"
tar -xpf runs/encoding/task.tar -C "$work"
printf '%s\n' 'services:' '  main:' '    network_mode: none' '    build:' '      network: none' > "$work/offline.yaml"
for agent in nop oracle
do
  harbor run -p "$work/pkg" -a "$agent" --force-build \
    --extra-docker-compose "$work/offline.yaml" \
    --jobs-dir "$work/jobs" --job-name "$agent" -n 1 -k 1 --max-retries 0
done
find "$work/jobs" -path '*/verifier/reward.txt' -print -exec cat {} \;
~~~

[完整交付目录](../../docs/RELEASE.md) · [接入自己的环境](../../docs/SETUP.zh-CN.md)
