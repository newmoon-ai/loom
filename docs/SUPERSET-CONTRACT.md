# 超集镜像契约：交付什么、Loom 认什么

> **历史资料**　下文保留早期版本的设计与记录。新部署请阅读[接入说明](SETUP.zh-CN.md)，当前交付以[题包规范](RELEASE.md)和[工作区验收](P19-WORKSPACE.md)为准。

统一输入只有一个超集 docker 镜像（`docs/MATERIAL.md`）。这份文件定义**它要长什么样**，
所以产原料的那条线照这个格式交付，Loom 这边一行代码都不用改。

下面每一条都是从真实超集镜像和 Loom 的代码里量出来的，不是凭空规定。
机器验收：`python3 tools/check_superset.py <镜像 id 或 盘上目录>`。

## 一、盘上的交付形状

```
<池根>/
  inventory.json                      池清单：一行一个仓
  <repo_id>/<run>/
    images/sha256-<config_digest>/
      image.tar.gz                    docker save | gzip
      sealed.json                     必需字段见下
    records/
      evidence-bundle.tar.gz          必须含 contracts/spec.json
```

- `repo_id` = `<owner>__<repo>`（小写，`/` 换成 `__`）。Loom 用它当原料名和线名。
- `sealed.json` **必需**：`config_digest`（= 镜像的不可变 id，`sha256:…`）、`manifest_digest`、`pipeline_tag`。
  Loom 的 `load_superset.sh` 按 `config_digest` 判断镜像是否已载入、并给它打 `<org>-src/<repo_lower>:v1` 的标签。
  **我们认 id 不认 tag** —— tag 是可变标签。
- `inventory.json` 每行至少：`repo`、`bytes`（归档大小）。有 `score` / `perfect` 更好（只用于简报展示）。
- `evidence-bundle.tar.gz` 里的 `contracts/spec.json` 必须能给出 `repo.url` 和 `repo.commit`，
  Loom 用它生成本线简报里的上游与提交。

## 二、镜像必须满足的八条

| # | 要求 | 为什么 | 怎么验 |
|---|---|---|---|
| 1 | `/repo2env/manifest.json` 存在，且含 `upstream_repo`、`head_sha`、`languages`、`test_cmd`、`test_runner`、`workdir`、`offline` | 作者第一轮就靠它判断这个仓能不能出题、怎么跑测试 | `python3 -c 'import json;json.load(open("/repo2env/manifest.json"))'` |
| 2 | `Config.WorkingDir` = 仓库目录（实测 `/workspace`），仓库在那里，**带完整上游 git 历史**，`HEAD` == `manifest.head_sha` | 缺陷修复和重构要用真实历史；commit 必须钉死 | `git -C /workspace rev-parse HEAD` |
| 3 | **存在非 root 的解题者账号 `agent`（uid 2000）**，工作区对它可写 | 十类的红线：解题者不能是 root，否则无视权限位把该藏的东西读出来 | `su agent -c 'test -w /workspace'` |
| 4 | **离线自足**：`manifest.offline` 声明依赖缓存位置（实测 `cargo_registry` / `wheelhouse` / `npm_cache` 等），且 `--network none` 下 `test_cmd` 能跑通 | 合成机和评测机都断网；装不上的依赖不是难度，是废题 | `docker run --network none … bash -lc "$test_cmd"` |
| 5 | `languages` 对应的工具链在镜像里（编译器、包管理器、测试运行器） | 同上 | `command -v` 逐个查 |
| 6 | 镜像可叠加：我们要在它之上派生任务镜像 | 任务镜像是从它派生的，派生后要能拍平成一层 | `docker build --build-arg BASE=<id>` 能成 |
| 7 | 无身份泄漏：没有内部账号、密钥、主机名、内部仓库地址 | 任务镜像由它派生，泄漏会一路带到交付物 | `tools/check_superset.py` 的扫描项 |
| 8 | 镜像 id 稳定：同一份交付重复载入得到同一个 id | 臂和判据都是对某个确定 id 验过的 | `docker load` 后比 `config_digest` |

### 关于 sudo：这条红线**不能靠继承**

实测（2026-11-26，`$LOOM_ORG-src/kipdata__kitesql`）：超集镜像里 `agent` 账号**能免密 `sudo` 拿到 root**
—— `su agent -c 'sudo -n id'` 返回 `uid=0(root)`，并且真能写 `/etc`。
（`/etc/sudoers.d/agent` 里 repo2env 留的注释写着「实测会要密码 → rc=1」，**那条注释在这个镜像上不成立**。）

超集是构建环境，有 sudo 本身不是错。但它意味着：

> **派生任务镜像时必须显式去掉 sudo（或那条 NOPASSWD 规则）**，不能假定「超集里没有所以任务镜像里也没有」。

共用的 `core/tools/leakscan.sh` 会在**任务镜像**上卡这一条，所以漏掉会在实现阶段被闸门抓住 ——
但那时已经浪费了一轮。十类的派生步骤里都要写上这一步。

## 三、Loom 实际读哪些字段（代码级，改字段名会直接打断流水线）

| 字段 | 谁读 | 用来做什么 |
|---|---|---|
| `sealed.json.config_digest` | `core/tools/load_superset.sh` | 判断是否已载入、打标签、作为**原料 id** |
| `inventory.json[].repo` / `.bytes` | `core/tools/make_brief.py` | 本线简报 |
| `contracts/spec.json` 的 `repo.url` / `repo.commit` | 同上 | 简报里的上游与提交；候选要把它写进 `instance_id` |
| `contracts/spec.json` 的 `probes[].command` | 同上 | 简报里「repo2env 当初验证环境时跑过什么」 |
| `/repo2env/manifest.json` | 作者与复核方（提示词要求必读） | 能不能出题、怎么构建、怎么跑测试、离线缓存在哪 |

`manifest.json` 里其余字段（`suite_entry`、`test_dirs`、`test_file_cmd`、`lint_cmds`、`console_scripts`、
`slow_tests`、`network_dependent_tests`、`service_dependent_tests`、`has_native_ext`、`judge_parallelism`、
`dependency_inventory`…）Loom 不强制，但**有就写上** —— 它们直接决定作者第一轮的判断质量：
`network_dependent_tests` 和 `service_dependent_tests` 让他知道哪些测试不能进判据，
`slow_tests` 让他估得出判据的超时，`console_scripts` 是程序重建类的候选入口。

## 三点五、哪些清理该上游做（实测 55%）

「镜像那部分是不是该上游给弄干净」—— 对一半，而那一半值得提。
分界线不是「谁方便」，是**同一个事实在两个镜像里的身份不一样**：

> 上游的超集镜像是**原料和构建环境**；我们派生出的任务镜像是**考场**。
> git 历史在超集里是原料（01/06/07 靠它出题），在考场里是答案。所以它只能由我们在派生时清。
> 但**建环境过程留下的垃圾**，和**谁都不需要的权限**，在两边都没有用 —— 那是上游该清的。

`core/tools/leaksweep.sh` 在 7 个真实超集镜像上的 55 条命中，按这条线分：

| 类目 | 命中 | 归谁清 | 理由 |
|---|---:|---|---|
| `tmp-residue` | 18 | **上游** | `/tmp/twd.*`、`/tmp/go-build*`、`/tmp/<仓名>-build-*`：构建中间产物和仓库副本，没有任何类别要用 |
| `patch-residue` | 6 | **上游** | `/repo2env/image_local_edits.patch` 这类补丁本身就是「改了哪里」的答案，原料阶段也不需要 |
| `sudo` | 4 | **上游** | `agent` 免密 sudo 拿 root。一个谁都不需要的权限不该留着 —— 解题者非 root 是红线，不该靠下游记得去摘 |
| `dep-cache` | 2 | **上游** | 依赖缓存要留，但**上游自己那一条**不该在自己的依赖缓存里（实测 gomodcache 里有 `go.etcd.io/raft`） |
| `repo2env` | 19 | 只能下游 | `/repo2env/manifest.json` 是作者第一轮的必读项（`test_cmd`/`languages`/离线缓存/`head_sha`），超集里必须有 |
| `git-history` | 6 | 只能下游 | 契约第四节明文「历史是原料的一部分」；上游清了，01/06/07 三类就没原料了 |

**30 条该上游清 / 25 条只能下游清 —— 55%。**

所以给产原料那条线的三条新要求（都不影响任何类别的出题能力）：

1. **封镜像前清 `/tmp` 和 `/var/tmp`。** 构建跑完就没用了。实测 7 个镜像 18 条命中，
   单个镜像里有 5 条，最大的一处 9.2 MB 里是整棵源码树的副本。
2. **不要留 `agent` 的免密 sudo**（`/etc/sudoers.d/agent` 的 `NOPASSWD`）。
   构建期要用就用，封镜像前撤掉。注：`/etc/sudoers.d/agent` 里 repo2env 留的注释写着
   「实测会要密码 → rc=1」，**那条注释在实测的镜像上不成立**。
3. **依赖缓存里不要有上游自己。** 它是被构建的那个仓，不该同时是自己的依赖。
   删掉那一条（只剩 `.info` 元数据也最好删；留的话在清单里写明「仅元数据、无源码」）。

另外两条是**我们这边不该指望上游做的**，写在这里是为了不被重复提：
`/repo2env` 要留（第二节第 1 条就要求它存在）、git 历史要留（第四节）、层数不限（第四节）。
它们由 `core/tools/derive_image.sh` 在派生任务镜像时清，并由 `core/tools/leakscan.sh` 复查。

> 上游做了这三条，下游**仍然要跑** `derive_image.sh` 和 `leakscan.sh` ——
> 一是剩下 45% 本来就只能在派生时清，二是这类红线不能靠「上次清过了」来保证。
> 上游做了的收益是：作者的 `leak_risks` 清单短一半，而漏列正是实测里**每一条**走到复核的线
> 都被点过的问题。

## 四、我们**不**要求什么

- 不要求层数（实测有 70 层的）。任务镜像的单层要求是**我们派生时**的事，不是你交付时的事。
- 不要求镜像小。实测 0.7–38 GB 都有；大镜像只影响并发（磁盘是真瓶颈），不影响能否出题。
- 不要求预装 `pytest` 之类的判据依赖 —— 判据层会在任务镜像上自己叠一层装。
- 不要求清掉 git 历史。**历史是原料的一部分**（缺陷修复、重构、迁移都要用）；
  清历史是我们派生任务镜像时的事。
- 不要求 `ENTRYPOINT`（实测是 `[sleep]`，Loom 一律用 `--entrypoint` 覆盖）。

## 五、一个最小自建例子（给外人，也给我们的 quickstart）

对外开源时，外人没有 repo2env。所以要给一份最小配方：从公开基础镜像 + 一个小仓现搭一个**玩具超集**，
满足上面八条中的 1–5、8（第 6、7 条自然成立），用来跑 `selftest/`。配方放 `selftest/superset-mini/`。

> 这一条现在还没做，是开源前的必做项之一（见 `docs/RELEASE.md`）。

## 六、交付前自己跑一遍

```bash
python3 tools/check_superset.py <池根>/<repo_id>        # 盘上的形状 + sealed/inventory/spec
python3 tools/check_superset.py --image <镜像 id>        # 镜像里的八条
```

逐条 PASS / FAIL，最后一行 `OVERALL`。有 FAIL 就不要交 —— 这些是 Loom 的作者在第一轮里就会撞上的东西。
