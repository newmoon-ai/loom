# repo2env `r2e-smoke` 镜像试用反馈

> **历史资料**　下文保留早期版本的设计与记录。新部署请阅读[接入说明](SETUP.zh-CN.md)，当前交付以[题包规范](RELEASE.md)和[工作区验收](P19-WORKSPACE.md)为准。

**试用方**：Loom（下游出题方）
**试用日期**：2026-12-05
**方式**：只按镜像自带的 `/repo2env/HANDBOOK.md` 操作，像第一次拿到这批镜像的使用者
**镜像**：`r2e-smoke/go-chi__chi:v1`（go，§6 称 6/6 世代验过）、`r2e-smoke/qos-ch__logback:v1`（jvm，§6 称 0/110）、`r2e-smoke/psf__requests:v1`（python，§6 称 0/17）
**参考文档**：镜像内 `/repo2env/HANDBOOK.md`、`repo2env-preview/docs/DELIVERY_CONTRACT.md`

每一条都附实跑的命令与真实输出。标注「推断」的是未完全验证的部分。

---

## 先说跑通了的

| 项 | 结果 |
|---|---|
| chi 的 §0+§1+§3+§4 一条命令跑完 | `repo2env test: 290 tests, 0 failed, format gotest, floor 127, rc 0`，46 秒 |
| chi 结果与账本逐位一致 | 实跑 `results_sha256=7d6ad2055ea6…`，`ledger --commit 5ac7a8277d4d` 同值 |
| logback 两次运行可复现 | 实跑 `d03a0dec2aba…`，与账本 `results_sha256` / `stable_results_sha256` 同值 |
| `checkout` 接受 12 位短 sha | §6 表里的 `5ac7a8277d4d` 直接可用 |
| `/opt/toolkit` | 存在、空、对 uid 2000 只读 —— 与 §0 描述一致 |
| `steps.tsv` 列格式 | `step / status / rc / secs / cmd`，与预期一致 |
| `bin/verify` 抓到了代理污染 | 见 #4 |

**依赖确实在镜像里**，靠 `/repo2env/bin/checkout <sha>` 铺开：casey__just 上跑完 `$CARGO_HOME` 从空变 258 MB，`steps.tsv` 记 `fetch ok 2s` / `build ok 26s`，之后 `cargo build --offline` 0.1 秒完成。**不跑这个入口直接构建会得到 `no matching package`，那是使用方法错，不是镜像坏** —— 我们第一次就这么误判过。

---

## P0

### 1. logback 的 `eras_covered=0` 是 floor 口径造成的，不是镜像坏

在一个**已入账**提交上按 §4 跑：

```
repo2env test: 564 tests, 2 failed, format surefire, floor 1144, rc 1
results_sha256=d03a0dec2aba5496aaab3f2e35beb818c4be3f91002bcf51716b13c731ef4ff1
bin/test 退出码 = 2
```

账本自己记的也是 564：

```
{'test_counts': {'failed': 2, 'passed': 540, 'skipped': 22, 'total': 564},
 'expected_total': 1144, 'expected_total_floor': 456, 'expected_total_floor_strong': 1144,
 'results_sha256': 'd03a0dec2aba…', 'stable_results_sha256': 'd03a0dec2aba…',
 'test_ran': False, 'test_ok': False, 'fail_class': 'test_failed'}
```

三次独立运行 `results_sha256` **完全一致**，这一行仍被判 `test_ran: False`。

强 floor 的算法是**源码静态 grep**：

```
{"strong":{"marker_ere":"@(Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate)([^A-Za-z]|$)",
 "marker_files_ere":"(^|/)src/test/.*\\.(java|kt|scala|groovy)$",
 "method":"git grep -c marker lines in blob contents"}}
```

同一提交**带网络**跑能收到近两倍：

```
无 --network none：repo2env test: 1045 tests, 1 failed, floor 0, rc 1
有 --network none：577 tests, 3 failed
```

**影响（整批里最贵的一条）**
1. 一张**逐位可复现**的镜像被自己的门判成 `eras_covered=0`，8 行全部作废；下游按这个数筛镜像会直接丢掉它。
2. `bin/test` 在已入账提交上返回 **2**，而文档说 2 = "nothing was collected" —— 会被读成「收集不到测试/镜像坏了」。
3. 同一口径在 Go 上反向：chi 的 `floor_strong=127`、实收 290（表驱动子测试把运行时数量抬高），轻松过门。**静态注解计数对 JVM 高估、对 Go 低估。**
4. 弱 floor 是 456，**564 本来是过的** —— 这 8 行作废只因为选了 strong。

**建议**：不要用源码静态计数去卡 `--network none` 下的运行时计数。要么对每个仓在**同条件下**实测一次作基线，要么 `--network none` 时自动降级到 weak floor（logback 用 456 这 8 行全部入账）；同时把 `bin/test` 实际执行哪个 floor 写进 §4，并把 exit 2 区分「0 收集」和「低于 floor」。

（**推断，未验证**：1144 接近带网络时的 1045，怀疑静态计数只在有网络、全模块编译时才接近可达；没有逐模块核对 surefire 的 include/exclude。）

### 2. requests 149/149 提交 `dep_missing`，但 pytest 的 wheel 就在缓存里

按 §0/§1/§4 在一个已测提交（era i0 的 warm point）上跑：

```
repo2env checkout: 579cd9f23319ebc65b71613f59e2b7b37d67276d ready
checkout rc=0
steps.tsv: install ok 0 4 python -m pip install --no-index --no-build-isolation -e .
test rc=2
/usr/local/bin/python: No module named pytest
repo2env test: 0 tests, 0 failed, format none, floor 333, rc 1
```

pytest 其实在缓存里：`/repo2env/cache/python/wheelhouse/pytest-9.2.0-py3-none-any.whl`

**决定性**：用仓库自己声明的测试依赖离线装一次 ——

```
$ cat /workspace/requirements-dev.txt
-e .[socks]
pytest>=2.8.0,<9
pytest-cov
pytest-httpbin==2.1.0
httpbin~=0.10.0
trustme
wheel

$ python -m pip install --no-index --no-build-isolation -r /workspace/requirements-dev.txt
ERROR: Could not find a version that satisfies the requirement pytest<9,>=2.8.0 (from versions: 9.2.0)
ERROR: No matching distribution found for pytest<9,>=2.8.0
```

wheelhouse 全部 19 个文件里，`pytest-cov` / `pytest-httpbin` / `httpbin` / `trustme` **一个都没有**，pytest 只有 9.2.0 一个版本，而仓库 pin 的是 `<9`。

**影响**：这张镜像对出题完全不可用 —— 窗口内 149 个提交没有一个绿基线，连 1 个测试都收不到。更麻烦的是 §5 的 legend 写 `dep_missing = 镜像没留下这个提交需要的东西`，会把排查引向「缓存少东西」，而实际是两个独立缺陷叠加：(a) python profile 的 install 步骤根本不读 `requirements-dev.txt` / `[test]` extra；(b) wheelhouse 种 pytest 时取了最新版，没按各世代的 pin 解析。

**建议**：python profile 的 install 加上仓库自己的测试依赖来源，wheelhouse 按每个世代的 pin 解析测试依赖版本；把 `dep_missing` 的文案改成「安装步骤没把它装上，或缓存里没有满足 pin 的版本」。

### 3. python wheelhouse 装着仓库自身的 8 个发行版 —— 离线一行 pip 就能拿到未来版本的完整源码

```
$ ls /repo2env/cache/python/wheelhouse | grep ^requests
requests-2.32.3  requests-2.32.5  requests-2.33.0  requests-2.33.0.dev1
requests-2.33.1  requests-2.34.0  requests-2.34.0.dev1  requests-2.34.2

$ /repo2env/bin/checkout 579cd9f23319   # workspace 停在 2.32.3
$ python -m pip install --no-index --force-reinstall --target /tmp/leak requests==2.34.2
Successfully installed requests-2.34.2
$ grep version /tmp/leak/requests/__version__.py
__version__ = "2.34.2"
```

**对照（这两个生态是对的）**：JVM 的 m2 里 `ch/qos/` 只有 `cal10n`、`reload4j`，没有 logback 自己；Go 的 mod 缓存只有 `.info`、没有 `.zip`（`go get` 报 `no such file or directory`）。

**影响**：solver 在**完全离线**条件下一行 pip 就能拿到未来版本的参考实现 —— **所有基于 requests 的题全部失效**。契约 §6 自己明写消费者会检查「the wheelhouse does not contain the repository's own distribution」，而 `bin/verify` 的 10 项检查里**没有 leakscan 项**（label 有 `repo2env.leakscan.sha256`，运行时不复核），用户无法自查。

**建议**：种 wheelhouse 时按 repo 名排除仓库自身的发行版（JVM/Go 侧已经是对的，照着做）；把 leakscan 加进 `bin/verify` 的输出项。

### 4. 按契约 `docker run -d` 容器立刻退出，必须 `-dit`，两份文档都没写

```
$ docker run -d --name x --network none --user 2000:2000 … r2e-smoke/go-chi__chi:v1
rc=0
STATE: x | Exited (0) 4 seconds ago | "/usr/bin/tini -- /u…"
$ docker exec -u agent x id
Error response from daemon: container … is not running

$ docker run -dit --name x … r2e-smoke/go-chi__chi:v1
STATE: x | Up 4 seconds
$ docker exec -u agent x id
uid=2000(agent) gid=2000(agent) groups=2000(agent)
```

**根因**：`Cmd=["/bin/bash","-i"]`，没有 tty 时交互式 bash 立即退出。

**误判路径**（上游应该知道）：看到 `Exited (0)` 的第一反应是「entrypoint 坏了」，只有去 `docker inspect --format '{{json .Config.Cmd}}'` 才发现是 `-i`。文档没有任何地方提到起长驻容器要 `-t`，而 §0 又明确写「Do not add `--entrypoint`」，所以用户不会想到该自己加参数。

**影响**：**最容易被误判成「镜像坏了」的一条**。契约说「exec 进一个已经起着的容器」，照字面做拿到的是 `container is not running`。

**建议**：§0 的长驻容器形式写成 `docker run -dit …`；或把 `Cmd` 改成不依赖 tty 的形式（如 `["sleep","infinity"]`），交互用 `docker exec -it`。

---

## P1

### 5. HANDBOOK 全文 0 次 `docker exec`，与契约 §6 的消费模型正面冲突

```
chi:      docker-exec=0  docker-run=5
requests: docker-exec=0  docker-run=5
logback:  docker-exec=0  docker-run=5
```

- HANDBOOK §0：`docker run --rm … sh -c '/repo2env/bin/checkout <sha> && /repo2env/bin/test'`，并写「A `--rm` container keeps no state … must all happen in ONE container. One replay = one container」
- 契约 §6：「It is run via `docker exec -u agent` into a container that is already up, which is how the consumer's harness works — running it with `docker run` produces failures that are artefacts of the method, not the image.」

两种我都实测能工作（`docker exec x /repo2env/bin/checkout 5ac7a8277d4d` → `ready`, rc=0, 12s），所以这是**纯文档冲突**，但它直接决定出题流水线怎么写。

**建议**：§0 增加一段「长驻容器 + `docker exec`」的受支持形式（含必须的 `-dit`），并说明它与 `--rm` 单次回放在评分语义上的差别。

### 6. `--network none` 下失败的 socket 测试被归因成 `repo_failure`，且 §5 与 §6 自相矛盾

```
--network none（§0 强制）：
  error  ch.qos.logback.core.net.DefaultSocketConnectorTest.testConnect
  error  ch.qos.logback.core.net.server.ServerSocketListenerTest.testAcceptClient
  failed ch.qos.logback.core.net.DefaultSocketConnectorTest.testConnectionFails
带网络，同一提交：1045 tests, 1 failed（三个 socket 测试全过）
```

- logback §5：「`repo_failure`: 3 test(s)…」，legend 定义是「the suite ran and **the repository was red there**」
- 同一份 §6：「No pair of this window has a failure the ledger attributes to the repository itself (`repo_failure` 0), so **every candidate here is the environment moving under the commit**」
- §4 其实已有现成类别：退出码 `18 = the suite needs an external service`，没用上

**影响**：出题方照 §5 会以为 logback 在那些提交真的红，可能基于一个「仓库 bug」出题，而实测是沙箱造成的。§5 说 3 个、§6 说 0 个并据此下结论，读者无法判断信哪个。（requests 的 §6 也打印同一句「every candidate here is the environment moving…」，而它一个候选都没有。）

**建议**：把「需要网络/绑端口」的失败单列一类（复用 `exit 18` 或 `external_data_drift`）；让 §6 的 `repo_failure` 计数与 §5 同源，候选数为 0 时不要输出那段结论。

### 7. logback 锚点提交（镜像 `head_sha`）离线恢复直接失败

```
$ /repo2env/bin/checkout 021059efc4b7
repo2env checkout: [fetch] mvn -B -o -q dependency:go-offline
[ERROR] … DependencyResolutionException: The following artifacts could not be resolved:
  org.slf4j:log4j-over-slf4j:jar:3.0.0-rc0-SNAPSHOT (absent)
checkout rc=12
steps.tsv: fetch failed 1 4 mvn -B -o -q dependency:go-offline
```

label `repo2env.head_sha` 和 §6 的 anchor 都是这个提交，`/workspace` 默认也停在它 —— **新用户最自然的第一步就撞上**。而 §5 把它归成 `fetch / exit_nonzero_unexplained / -`（"what the log said" 一栏是空的），而日志里原因写得很清楚（`(absent)`）。

**建议**：fetch 的归因规则加 `could not be resolved|(absent)` → `dep_missing`；建缓存时把 upstream 的 SNAPSHOT 依赖一起种进去，或把锚点挪到不依赖 SNAPSHOT 的提交。

### 8. 测试依赖缺失时 `checkout` 仍报 `ready` / rc=0

同 P0#2：`checkout … ready` + rc=0，紧接着 `bin/test` 就是 `No module named pytest`。

§1 的退出码表写 `0 = ready: the commit is checked out, its toolchain selected, dependencies restored and built`；`12 = dependencies were not all in the cache`；`13 = dependencies did not install`。

**影响**：`checkout` 是文档指定的唯一入口，它说 ready 就意味着「可以出题了」。现在它在一个连测试 runner 都没有的环境上说 ready —— 下游批量筛镜像会把 149 个不可用提交全部当「环境就绪」收下，失败推迟到评分阶段才暴露。

**建议**：install 之后加一个 confirm 步并把失败映射到 12/13。Go profile 已经有 confirm（`go list -deps -test ./...`），python 侧缺；最小实现是 `python -c "import pytest"`。

### 9. §0 的「无代理」前提只写在正文，命令本身不执行它

在这批镜像的产地照 §0 起容器：

```
$ docker exec x sh -c 'env | grep -i proxy'
HTTPS_PROXY=http://<内网代理>:10809
HTTP_PROXY=http://<内网代理>:10809
http_proxy=…  https_proxy=…  NO_PROXY=localhost,127.0.0.1,…
```

镜像自己是干净的（`ALL_PROXY=` / `HTTP_PROXY=` / `NO_PROXY=*` 全空），污染来自宿主 `~/.docker/config.json` 的 `proxies` 条目；用空的 `DOCKER_CONFIG` 起容器即恢复为空。

容器自己的 `verify` 第一行就是红的：

```
$ docker exec x /repo2env/bin/verify
failed  proxy_env  HTTP_PROXY:set HTTPS_PROXY:set http_proxy:set https_proxy:set NO_PROXY:not-star no_proxy:not-star
ok      offline_switches  go
not_measured  egress  nonce=… no interface but lo (started with --network none); run once without it
rc=16
```

§0 写了「Whoever starts this image starts it with a docker client config that has no `proxies` entry (an empty `DOCKER_CONFIG`)」—— 但这个前提靠人记住。Go 侧实测无害（`GOPROXY=file://`，污染/干净两次 `results_sha256` 完全相同）；requests 侧也无差别（`pip --no-index`）。但 §0 自己就描述过 Python/`urllib` 被劫持后报 `ENETUNREACH` 的下游事故。

**建议**：把 `DOCKER_CONFIG=<空目录>` 直接渲染进 §0 的命令（实测这一条就够）；让 `verify` 的 `proxy_env` 失败信息直接点名「宿主 docker client config 的 `proxies` 条目」。

### 10. §0 的命令照抄必错：`<image-digest>` 是 shell 重定向符

```
$ docker run --rm --network none --user 2000:2000 … <image-digest> sh -c 'true'
phaseA.sh: line 8: image-digest: No such file or directory
rc=1
```

digest 本身是有的（`RepoDigests=["r2e-smoke/go-chi__chi@sha256:119bdd7a…"]`），纯粹是占位符形式选错。**文档里第一条命令就失败，而且报的是 `No such file or directory`，和「占位符没替换」毫无关系** —— 新用户的第一反应是 daemon 或镜像有问题。

**建议**：占位符改成 shell 安全的形式，并在代码块上方给一行赋值（`IMAGE=sha256:…` + 命令里用 `"$IMAGE"`）；或渲染时直接写进真实 digest。

### 11. `steps.tsv` / `var/steps/` / `test.killed` 在三份 HANDBOOK 里出现 0 次

```
steps.tsv   chi=0 requests=0 logback=0
var/steps   chi=0 requests=0 logback=0
test.killed chi=0 requests=0 logback=0
```

但它们是排障的唯一分步证据：

```
steps.tsv:  fetch ok 0 0 go mod download / install ok 0 1 go list -deps -test ./... / build ok 0 11 go build ./...
var/steps/: build.log(42B) checkout.log(0B) fetch.log(82B) install.log(67B)
```

运行时还出现过引用未文档化文件的提示：`killed 1 process(es) the suite left running (listed in /repo2env/var/test.killed)`。

§4 专门提醒过 `last_results.tsv` 要「read it in the same `sh -c`」，但对 `steps.tsv` 一个字没有 —— **`--rm` + 不在同一个 `sh -c` 里读 = 分步日志永久丢失**。（另：`checkout.log` 恒为 0 字节、`steps.tsv` 里也没有 `checkout` 行，容易让人以为日志没写成功。）

**建议**：§4 那段改成同时点名 `steps.tsv`、`steps/*.log`、`test.killed`，并在 §1 退出码表后加一句「失败时先看 steps.tsv」。

### 12. 缺 10 个常用命令，且无处公布工具清单

```
HAVE bash git go zstd jq python3 make curl sed awk tar
MISS patch vim rg fd strace lsof file unzip tree xxd
```

§0 只承诺「bash, coreutils, git and the C.UTF-8 locale are present」—— 镜像本身自洽、没撒谎。但契约 §6 说验收脚本检查「19 commands exist」，脚本里实际是 21 个（`vim nano less ps pgrep pkill make gcc patch xxd jq rg fd tree strace lsof file unzip curl git python3`），其中 **10 个不存在**。

**影响**：`patch` 缺失对 coding agent 影响最大（很多 harness 用 `patch` 落 diff，`git apply` 之外的回退路径没了）；`file`/`unzip` 影响处理二进制/压缩包的题。更根本的是镜像没公布真实工具清单，用户只能一个一个试。

**建议**：二选一并写清 —— 要么把那 21 个装进基座，要么把契约那条降级成「建议」；同时在 §0 直接列出保证存在的命令清单（并明确「没有 `patch`，请用 `git apply`」）。

---

## P2

| # | 问题 | 现象 / 影响 | 建议 |
|---|---|---|---|
| 13 | 窗口外/未入账提交 floor 变成 0 | chi 窗口外提交 `133 tests, floor 0, rc 0`（窗口内同仓 floor 127）；logback 未入账提交 `577 tests, floor 0, rc 1`。「测试太少」这道保险正好在最需要的地方失效，扩窗口时容易收下一批假绿。反直觉：**未验证**提交（floor 0 → rc=1）比**已验证**的（floor 1144 → rc=2）看起来还正常 | §1 窗口外那段加一句「窗口外没有 floor（floor=0），exit 2 不生效，绿色不代表套件跑全了」 |
| 14 | `bin/verify` 无退出码表，rc=16 与 `checkout` 的 16 撞车 | §1 只有一句话描述 verify；唯一的退出码表属于 `checkout`，其中 `16 = an offline switch is missing, or the network was reachable` —— 而 verify 的 16 实际是代理变量。且 `egress` 项需要**不带** `--network none` 的容器，而 §0 要求一律 `--network none`，照文档走 verify 永远不可能全绿 | 给 verify 自己的退出码表；写明 `egress` 需单独起带网络的容器、`not_measured` 是预期状态 |
| 15 | `coverage.json` 没有 `eras` 键，实际叫 `intervals` | §6 标注 `source=coverage.json`、通篇用 era，而 `jq '.eras'` 取到 null；机器可读的键是 `intervals` / `warm_points` / `warmed_commits` | 统一命名，或在 §6 注明对应键 |
| 16 | 契约与镜像实际不符三处 | 契约写 `agent:1000:1000` / `Cmd /bin/bash` / `LANG=en_US.UTF-8`；镜像实际 `2000:2000` / `/bin/bash -i` / `C.UTF-8`（label `repo2env.runtime.nonroot_user=agent:2000:2000` 是对的）。照契约写死 uid 的 harness 在契约 B2（检查 `/workspace` 属主）上会假阳性；Cmd 差异直接导致 P0#4 | 契约跟着镜像更新（label 是权威），或注明「以 label `repo2env.runtime.*` 为准」 |
| 17 | 文档可发现性 | 唯一的使用说明只在 `/repo2env/HANDBOOK.md`；label 有 `entry.checkout/.ledger/.seal/.test/.verify`，**没有** `entry.handbook`；`/etc/motd` 是 Debian 默认版权文字；`/etc/profile.d/` 为空。拿到镜像的人第一步就得猜，最可能猜成 `docker run --rm <img> cat …` —— 正是契约说会产生方法性假失败的用法 | 加 `repo2env.entry.handbook` label；`/etc/motd` 写一行「Read /repo2env/HANDBOOK.md first; run /repo2env/bin/verify to self-check」 |
| 18 | `ledger --commit/--era` 输出单行未格式化 JSON | §4 把它描述成可读内容，参数列表 `[--summary | --commit | --era | --jsonl]` 暗示只有 `--jsonl` 是 JSON；实际 `--commit` 输出约 5 KB 单行 JSON，需自备 jq/python（chi 里有 jq，别的镜像不一定） | 非 `--jsonl` 输出人读格式，或在参数列表注明 |
| 19 | go 缓存 `.info` 文件名泄漏窗口内未来提交的短 sha 与日期 | `v5.2.6-0.20260219131331-a54874f0e2f1.info` 等，正好是 §6 各世代的 warm point。源码取不到（`.zip` 不在），属元数据级提示，但对「适配更新的依赖」这类题仍是线索 | §7 明确写「superset 镜像的缓存按设计包含整个窗口，出题前必须先走 `bin/seal`」—— 目前 seal 的说明在 §1 末尾，容易被当成可选步骤 |
| 20 | chi §5「已知坑」零行却渲染「The rows above are examples」 | 生成器 bug，让人以为表格渲染失败、怀疑文档被截断 | 行数为 0 时不要渲染那句 |

---

## 一句话总结

**设计是好的，就绪度不够。** 依赖确实在镜像里、`bin/checkout` 确实能把它铺开、结果确实逐位可复现（三张都验证了）。挡住下游的是四件事：

1. **判定口径**（P0#1）—— 把一张可复现的镜像自己判死；
2. **python 侧不可用**（P0#2）—— 149/149 提交无绿基线；
3. **答案泄漏**（P0#3）—— wheelhouse 带着仓库自己的未来版本；
4. **起容器的方式没写对**（P0#4）—— 照契约做拿到 `container is not running`。

前三条修完，这批镜像对我们就是**比单提交快照更强的原料**（多世代依赖 + 镜像内入口 + 逐段证据）。
