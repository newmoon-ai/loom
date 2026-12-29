# 接入自己的仓库环境

[返回首页](../README.zh-CN.md) · [English](SETUP.md) · [先试跑一道题](../examples/quickstart/README.zh-CN.md)

## 准备引擎

在 Linux 上用 Git 克隆仓库，安装 Python 3.11 或更高版本。进入仓库根目录，执行以下命令。准备引擎要读取 Git 的文件清单，下载的 ZIP 缺少 `.git`，只能用于演示。
~~~sh
campaign="$(mktemp -d)"
python3 -m venv "$campaign/venv"
. "$campaign/venv/bin/activate"
python -m pip install -r requirements.txt
python -IB tools/p19_stage.py "$campaign/engine"
python -IB - "$campaign/engine" <<'PY'
import hashlib, json, sys
from pathlib import Path
engine = Path(sys.argv[1])
record = json.loads((engine / "p19-station.json").read_bytes())
adapters = sorted((engine / "adapters").glob("[0-9][0-9]-*/ADAPTER.toml"))
assert len(adapters) == 10
for name, entry in record["files"].items():
    assert hashlib.sha256((engine / name).read_bytes()).hexdigest() == entry["sha256"]
print(record["parent"], record["engine"], len(adapters))
PY
~~~

最后输出源码提交、生成目录的摘要和适配器数目。应当有 10 个适配器。这个步骤在新目录里生成工作区配置，不会覆盖运行中的服务或调用模型。源码或提示词有改动时，换新目录重新执行。

## 运行真实合成

| 条件 | 需要准备的内容 |
| --- | --- |
| 仓库环境 | 经核对的 [Repo2Env](https://huggingface.co/datasets/newmoon-ai/repo2env) 环境，包含对应源码身份、镜像、Dockerfile 和手册。导入程序记录输入与启动元数据。 |
| 执行环境 | 具备 BuildKit、Compose v2 和 Harbor 0.23.0 的独立 Linux amd64 Docker 主机。离线缓存要对照[工具链配置](../tools/workspace/toolchains.py)核验镜像摘要。 |
| 模型接入 | 作者与评审各有会话，求解使用独立通道。模型凭据放在宿主机受控服务中。 |
| 调度 | 独立的运行目录、每队列一个调度器、私有证据目录、角色隔离程序和资源限制。引擎目录与运行目录分开。 |

[部署步骤](P19-WORKSPACE.md#部署)说明 `P19-checkpoint` 需要哪些变量和接收记录。[环境模板](../core/loom.env.example)只展示变量名和布局。生产站点的凭据、隔离策略和具体的检查点接入记录由运行方管理。只有 Repo2Env 镜像时可以探索仓库，完整生产流程还会核验原料的来源。

第一次先选一个[题型](../tools/workspace/lanes.json)和一份已验证原料。保留题号，修订题包时更新版本。协调器会把参考解、空提交、真实作答和独立复判绑定到同一份题包。按[接收说明](RELEASE.md)核对交付结果后，再扩大并发。准备引擎和成功构建镜像都不能单独算交付。

## 验证改动

在隔离检出中运行。适配器自测使用测试夹具，真实题目的作答表现要单独统计。
~~~sh
python -m pip install -r requirements-dev.txt
python tools/check_deps.py
python tools/check_tracked.py
python tools/check_desensitized.py
python -m pytest -q tests
python tools/selftest_adapter.py
python tools/selftest_adapter.py --probe-thresholds
~~~

[持续集成流程](../.github/workflows/ci.yml)还会检查脚本语法、十个适配器和生成的提示词。
