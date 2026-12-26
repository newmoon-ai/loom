# `05-spec-to-repo` 这条管线自己的提示词版本

**两个轴，别混**：
- **基础提示词**（`prompts/base/*.md` 四条线，十类共用）有自己的全局版本，见
  `docs/PROMPT-VERSIONS.md`。改它影响全部十类。
- **这条管线自己的**（下面这张表）只影响自己。管线自己找出来的问题、自己做的热更新，
  改的就是 `CARD.md` / `JUDGING.md` / `quality.toml` 这三样 —— 改完**自己升版号、自己打 tag**。

<!-- class-version: v10 sha256=aa438d690b64e426129c08c7ca9c6ee35082bdc2e42991f3fa9a3c7061e55bfe -->

| 项 | 值 |
|---|---|
| 当前版本 | **v10** |
| 自己的文件 | `CARD.md`、`JUDGING.md`、`quality.toml` |
| 内容指纹 | `aa438d690b64e426129c08c7ca9c6ee3` |
| git tag | `loom-05-spec-to-repo-v10` |

## 怎么升

1. 改 `CARD.md` / `JUDGING.md` / `quality.toml`；
2. 跑 `python3 tools/class_version.py bump 05-spec-to-repo "这一版改了什么" "为什么"` ——
   它会升版号、重算指纹、往下面的记录里加一行；
3. `python3 tools/render_prompts.py --force` 重渲染（渲染标记里带这个版本号）；
4. 打带注解的 tag：`git tag -a loom-05-spec-to-repo-v<新版本> -m "<改了什么 / 为什么>"`。

**不升会红**：`tests/test_versions_bump_with_content.py` 把上面那行
`class-version` 里的 sha256 和当前内容重算的比对。

## 版本记录

| tag | 日期 | 改动 | 原因 |
|---|---|---|---|
| `loom-05-spec-to-repo-v1` | 2026-11-30 | 建立这条管线自己的版本轴（此前只有 04 有自己的台账，其余九类没有） | 11-29 一天里四条基础提示词被改 16 次而版本号一个没升；而且全局版本号说不出哪条管线自己迭代了什么 |

| `loom-05-spec-to-repo-v2` | 2026-11-30 | 实现闸门加 official（交付门第 2 步的官方检查提前到每轮） | 156 的 27 个在建题包里 8 个会在交付门挂，作者要到审计 READY 之后才知道，各白走一轮 |
| `loom-05-spec-to-repo-v3` | 2026-12-03 | 计分面的每个期望值必须在 gold 上实测得到，how_observed 要可执行且与 area/探针一致 | 12-03 一天内三条线四轮栽在同一条性质上：flink 的 how_observed 写成读 getter 而字段是私有的，照它编码参考解自己拿不到 1.0；superset 的臂期望值来自设计判断而非实测；fastapi 的 how 引用了判据里不存在的步骤 |
| `loom-05-spec-to-repo-v4` | 2026-12-11 | 声明对输入超集镜像的硬性要求（机器可读） | 一批新镜像进来要能自动路由到能用它的类；散文真源是 docs/MATERIAL-REQUEST.md 第三节 |
| `loom-05-spec-to-repo-v5` | 2026-12-11 | 结构审查的前置补丁：规则卡与闸门对齐、门槛接到真读的通道、补上静默回落的槽位 | 放量前第一轮候选会在一条查不到来处的规则上被打回 |
| `loom-05-spec-to-repo-v6` | 2026-12-11 | 注释里的裸机器编号去掉，教训留下 | 脱敏的两条机器名模式都漏了不带前缀的裸三位编号 |
| `loom-05-spec-to-repo-v7` | 2026-12-14 | version-pinnable-without-git 从 unmeasured 翻成 version_pinnable_without_git | 那一条是包装配置里的声明事实（pyproject/setup.py/setup.cfg 里有没有 setuptools_scm / hatch-vcs 那套），探针新发 VERSIONSRC 事实就能判；判分工作区没有 .git，那套在那里取不到版本号 |
| `loom-05-spec-to-repo-v8` | 2026-12-14 | CARD 的「不收撞题库」指向本仓清单 docs/NL2REPO-BLACKLIST-104.txt | 实测代价：本类某条线在 i6 被判 BLOCKED，理由是「NL2Repo 官方 104 题清单不在盘上，我无法核对」——作者改不了清单的所在，这条硬要求对他而言不可核。清单其实在一个兄弟仓里（data/blacklist_104.txt，104 条，来源 target_repo_info.jsonl 2026-10-09），跑题的机器上没有它；审计方搜的是本仓和运行时树，在错的范围里查空集看起来和不存在一样。3.5 KB 的东西收进本仓后这条要求能离线自核。顺带：httpx 不在这 104 条里，不撞题 |
| `loom-05-spec-to-repo-v9` | 2026-12-14 | version-pinnable-without-git 从 needs 升成实测 | 探针的 VERSIONSRC 字段早就加了。实测 11 张：iceberg-python static 优先判 OK、datafusion unknown 判 UNKNOWN、其余 9 张无此键也判 UNKNOWN，合计 OK 1/UNKNOWN 10/REJECT 0。三态是读源码核对的不是推测——第一版 evidence 把键缺席写成放行，实际判 UNKNOWN。已知局限：键缺席对「Go/Java/Rust 没有 pyproject」和「该扫到却没扫到」同形 |
| `loom-05-spec-to-repo-v10` | 2026-12-18 | 接入统一并行验题入口并保留逐项结果 | 支持公开源码题包验收及交付前复判 |