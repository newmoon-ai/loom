"""Generate the recipient card and instructions exclusively from validated observations."""
import tomllib
from . import package,toolchains,provenance
from .package import need,read
from .release_archive import FORMAT,ROLLOUT,RUN,tag,version_label

from . import lanes
LANES={key:v[0] for key,v in lanes.LANES.items()}
ORIGINS={'upstream':'基于上游源码制作','subset':'取用了部分上游源码','reimplementation':'独立改写或跨语言移植'}


def score(record):
    return {k:record[k] for k in ('passed','tests','reward')}


def card(folder,pkg,source,iid,digests,controls):
    cfg=tomllib.loads((pkg/'task.toml').read_text())
    loom=cfg['loom']
    task=cfg['task']
    spec=cfg['environment']
    ref=tag(folder.name,task.get('version'),source['archive'],iid)
    need(ref==spec['docker_image'],'wrong task tag')
    verify=read(folder/RUN/'verify.json')
    git=package.git_proof(pkg/'environment/workspace')
    tool=toolchains.selected(pkg)
    need(verify['valid'] is True and score(verify)==score(verify['eval']),'invalid original or replay')
    kind=lanes.judge(loom['category'])
    need(kind==loom['judge']==lanes.by_name(task['name']) and
         verify['reward']==lanes.expected(kind,verify['passed'],verify['tests']),'incorrect release score')
    need(set(controls)=={'oracle','nop'},'need reference and no-op')
    for arm,record in controls.items():
        n=record['passed']
        need(set(record)=={'passed','tests','reward'} and type(n) is int and 0<=n<=record['tests']==verify['tests']
             and record['reward']==lanes.expected(kind,n,record['tests'])==int(arm=='oracle'),'bad expected control')
    need(all(digests[r]==source['files'][r] for r in ROLLOUT),'changed rollout')
    note={}
    selected=toolchains.settings(tool)
    if 'runtime' in selected:note['runtime_image']=selected['runtime']['pin']
    if 'observation_sha256' in git:note['observation_sha256']=git['observation_sha256']
    return dict(**note,schema=FORMAT,task_id=folder.name,name=task['name'],version=task.get('version'),
                description=task['description'],category=loom['category'],**provenance.fields(pkg),
                workspace_commit=git['commit'],workspace_tree=git['tree'],workspace_files=git['files'],
                docker_image=ref,docker_image_id=iid,docker_platform='linux/amd64',
                base_image=toolchains.settings(tool)['pin'],working_dir='/workspace',
                task_sha256=digests['task.tar'],image_sha256=digests['image.tar.gz'],
                signed_task_sha256=source['archive'],signed_task_checksum=verify['task_checksum'],
                harbor_version=verify['harbor_version'],agent_user=cfg['agent']['user'],
                verifier_user=cfg['verifier']['user'],runtime_network='none',judge=kind,
                required_resources={k:spec[k] for k in ['cpus','memory_mb','storage_mb','gpus'] if k in spec},
                controls=controls,rollout=dict(directory='rollout/run-001',model=verify['model'],
                    tool_calls=verify['tool_calls'],valid=True,solve=score(verify),replay=score(verify['eval'])))


def manual(c):
    ref=c['docker_image']
    iid=c['docker_image_id']
    resources=c['required_resources']
    parents=f"公开父镜像固定为 `{c['base_image']}`。"
    registries='Docker Hub'
    if 'runtime_image' in c:
        parents+=f"语言运行环境来自 `{c['runtime_image']}`。"
        if c['runtime_image'].startswith('mcr.microsoft.com/'):
            registries+=' 和 Microsoft Container Registry'
    scoring=('全部检查通过才得 1，空提交可能通过部分回归项，\n其奖励应为 0。' if c.get('judge','binary')=='binary'
             else '得分为通过的检查项数除以总检查项数。空提交应为 0 分。')
    def line(title,record):
        value=record['reward']
        show=str(int(value)) if value in (0,1) else str(value)
        return f"| {title} | {record['passed']} / {record['tests']} | {show} |"
    details=(
        line('参考解 `oracle`',c['controls']['oracle']),
        line('空提交 `nop`',c['controls']['nop']),
        line('保存的模型答卷',c['rollout']['solve']),
        line('同一份答卷独立复判',c['rollout']['replay']))
    language=c['language']+('（按参考实现标注，题面允许的其他实现同样有效）'
                            if c.get('language_basis')=='reference' else '')
    from . import observer
    observing=c['category']==observer.CATEGORY
    capture=('答题文件快照，不含 `.git` 和根目录的观察程序' if observing else '完整工作区快照')
    status=observer.OBSERVING.replace('\n','\n    ') if observing else observer.CLEAN
    note=('\n本题附有仅供观察的原生程序 `/workspace/executable`。请按下述非特权身份运行。'
          '程序未写入 Git，采集答卷时排除它，验题时从答卷源码重新编译。\n' if observing else '')
    return f"""# {c['task_id']}

{c['description']}

{LANES[c['category']]} · {version_label(c['version'])} · `{c['instance_id']}`

接收方可先用 `docker load` 运行本地镜像，也可以解包后从 Dockerfile 重建。
评测只用 `pkg/` 中的材料和待测代码。`rollout/` 保存一份真实模型作答，供复核和研究。
如需让新模型作答，只提供题面 `pkg/instruction.md` 和隔离容器中的初始 `/workspace`。
请勿把整个题目目录挂进作答容器。{note}

## 1. 核对交付

下列命令在本题目录用 Bash 执行。接收环境为 Linux x86-64、Docker Engine、BuildKit、
Docker Compose v2 和 Harbor {c['harbor_version']}。请使用提供 `harbor run` 的任务评测工具。
本题声明 {resources['cpus']} 个 CPU、{resources['memory_mb']} MiB 内存、
{resources['storage_mb']} MiB 存储。无需 GPU。为镜像解压、构建缓存和日志另外留出磁盘空间。

```bash
set -eu
sha256sum -c SHA256SUMS
jobroot="$(mktemp -d)"
umask 022
tar -xpf task.tar -C "$jobroot"
pkg="$jobroot/pkg"
printf '任务和作业目录 %s\\n' "$jobroot"
```

五行均应为 `OK`。单题清单覆盖题包、成品镜像和三份作答文件。整批交付另有集合清单，
用于核对本说明、`task.json` 和单题清单本身。先从可信渠道核对集合摘要。
核验出现任何差异时，请停止并换用完整副本。下列步骤共用本节建立的临时目录和变量。

## 2. 加载镜像，断网检查起点

```bash
image='{ref}'
expected_id='{iid}'
if docker image inspect "$image" >/dev/null 2>&1
then
    test "$(docker image inspect -f '{{{{.Id}}}}' "$image")" = "$expected_id"
fi
docker image load -i image.tar.gz
test "$(docker image inspect -f '{{{{.Id}}}}' "$image")" = "$expected_id"
docker run --rm --pull=never --network=none --user 2000:2000 \\
    --cap-drop=ALL --security-opt=no-new-privileges "$image" sh -ec '
    test "$PWD" = /workspace
    test "$(id -u)" = 2000
    test ! -e /tests; test ! -e /solution
    test -z "$(git remote)"; {status}
    test "$(git rev-parse HEAD)" = {c['workspace_commit']}
    set -- /sys/class/net/*/ifindex
    test "$#" = 1; test "$1" = /sys/class/net/lo/ifindex
    echo "Starter OK"
'
```

应输出 `Starter OK`。镜像名和 `pkg/task.toml` 的 `[environment].docker_image` 相同。
该标签用于本地导入，无需登录镜像仓库。新容器打开的是答题前的快照，没有模型提交、
评分结果、参考解和私有测试。使用 `docker load`，`docker import` 会丢失镜像配置。
请勿以默认 root 身份启动作答进程。

## 3. 用 Harbor 做参考解和空提交对照

镜像本身不控制容器网络。以下配置由接收方临时创建，位于题包外，仅用于当前作业。
它要求容器断网，禁止从仓库拉取同名作答镜像。建议所有正式作答都使用同等隔离。
禁止把宿主 Docker 套接字、其他题目、历史对话、私有缓存、测试或参考解挂给作答者。
需要模型服务时，由受控的宿主评测器负责推理，作答容器保持断网。

```bash
printf '%s\\n' 'services:' '  main:' '    network_mode: none' \\
   '    pull_policy: never' > "$jobroot/offline.yaml"
for role in oracle nop
do
    harbor run -p "$pkg" -a "$role" --no-force-build \\
        --extra-docker-compose "$jobroot/offline.yaml" \\
        --jobs-dir "$jobroot" --job-name "loaded-$role" \\
        -n 1 -k 1 --max-retries 0
done
find "$jobroot" -path '*/verifier/reward.txt' -print -exec cat {{}} \\;
```

| 运行 | 通过数 / 总数 | 奖励 |
| --- | ---: | ---: |
{details[0]}
{details[1]}
{details[2]}
{details[3]}

测试在作答结束后由 root 执行 `/tests/test.sh`。Harbor 在 `oracle` 模式运行
`/solution/solve.sh`。每次用独立容器。{scoring}对照时请在每个作业的 `verifier/` 查看 `reward.txt`、`ctrf.json`
和 `verifier.log`。环境启动失败、超时或缺少结果时，请先排查执行错误。
模型作答与参考解分别记录，真实答卷可能未通过全部检查。

## 4. 从题包重建

可跳过第 2、3 节，直接在第 1 节后执行。构建仅使用 `pkg/environment/` 作为上下文。
{parents}首次解析父镜像需要 Docker 引擎可访问
{registries}，或提供对应摘要的可信缓存。容器运行和 Dockerfile 内的编译步骤仍保持断网。

```bash
printf '%s\\n' 'services:' '  main:' '    network_mode: none' \\
    '    build:' '      network: none' > "$jobroot/rebuild.yaml"
harbor run -p "$pkg" -a oracle --force-build \\
    --extra-docker-compose "$jobroot/rebuild.yaml" \\
    --jobs-dir "$jobroot" --job-name rebuilt-oracle \\
    -n 1 -k 1 --max-retries 0
```

复建的参考解应得到表中相同结果。核对起始 Git 树和行为即可。构建时间和元数据可能
改变镜像 ID。若提示拉取失败，先看父镜像解析是否可用。完全离线时请优先使用第 2 节。
若任务已跑过，请使用新的临时目录，避免复用旧作业结果。

## 5. 作答证据与版本

- `task.json` 是机器可读的题目名片，包含来源、工具链、平台、镜像、工作区身份和实测结果。
- `rollout/run-001/session.jsonl` 记录 {c['rollout']['model']} 的一次正式作答和
  {c['rollout']['tool_calls']} 次工具调用。该文件可能包含解决方法。
- `rollout/run-001/submission.tar.gz` 保存提交时的{capture}，位于 `files/0/`。
  复判时用空白可写卷恢复整个快照，避免已删除的起始文件重新出现。`manifest.json`
  记录采集范围。保留文件权限，按 `2000:2000` 运行。
- `rollout/run-001/verify.json` 保存第一次判分和独立容器中的同答卷复判。
  逐项核对应使用检查名称与状态。不要只看总奖励。

三份作答证据保持签收时的原始字节。`verify.json` 和提交清单中的 `archive_sha256`
指向正式作答时已签收的原包，对应 `task.json.signed_task_sha256`。
v2 只在 `pkg/task.toml` 的 `[environment]` 下增加一行 `docker_image`。
v2 的 `task_sha256` 对应现有 `task.tar`，可直接用 `SHA256SUMS` 核对。
两版的题面、起始代码、Dockerfile、测试、参考解和许可内容完全一致。

## 6. 来源与使用

上游 `{c['repo']}`，提交 `{c['upstream_commit']}`，上游语言 `{c['upstream_language']}`。
本题{ORIGINS[c['provenance']]}，任务语言 {language}。起始快照包含
{c['workspace_files']} 个跟踪文件，Git 树为 `{c['workspace_tree']}`。
请使用随包的起始快照。上游提交只用于溯源。

请保留 `pkg/LICENSE.md`、代码及镜像中所附的第三方许可、署名和声明。
模型输出的使用范围还需结合实际服务合同核对。训练和留出数据按来源组划分，
同仓题目可能共享代码。同一次作答只公开当前题的输入。
"""
