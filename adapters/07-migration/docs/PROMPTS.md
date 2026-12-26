# `07-migration` 这条管线自己的提示词版本

**两个轴，别混**：
- **基础提示词**（`prompts/base/*.md` 四条线，十类共用）有自己的全局版本，见
  `docs/PROMPT-VERSIONS.md`。改它影响全部十类。
- **这条管线自己的**（下面这张表）只影响自己。管线自己找出来的问题、自己做的热更新，
  改的就是 `CARD.md` / `JUDGING.md` / `quality.toml` 这三样 —— 改完**自己升版号、自己打 tag**。

<!-- class-version: v9 sha256=c3766ff8d37671ac1343b3a3b31cf0e677e5fb96f24876de79ca7adf57682ccc -->

| 项 | 值 |
|---|---|
| 当前版本 | **v9** |
| 自己的文件 | `CARD.md`、`JUDGING.md`、`quality.toml` |
| 内容指纹 | `c3766ff8d37671ac1343b3a3b31cf0e6` |
| git tag | `loom-07-migration-v9` |

## 怎么升

1. 改 `CARD.md` / `JUDGING.md` / `quality.toml`；
2. 跑 `python3 tools/class_version.py bump 07-migration "这一版改了什么" "为什么"` ——
   它会升版号、重算指纹、往下面的记录里加一行；
3. `python3 tools/render_prompts.py --force` 重渲染（渲染标记里带这个版本号）；
4. 打带注解的 tag：`git tag -a loom-07-migration-v<新版本> -m "<改了什么 / 为什么>"`。

**不升会红**：`tests/test_versions_bump_with_content.py` 把上面那行
`class-version` 里的 sha256 和当前内容重算的比对。

## 版本记录

| tag | 日期 | 改动 | 原因 |
|---|---|---|---|
| `loom-07-migration-v1` | 2026-11-30 | 建立这条管线自己的版本轴（此前只有 04 有自己的台账，其余九类没有） | 11-29 一天里四条基础提示词被改 16 次而版本号一个没升；而且全局版本号说不出哪条管线自己迭代了什么 |

| `loom-07-migration-v2` | 2026-11-30 | 实现闸门加 official（交付门第 2 步的官方检查提前到每轮） | 156 的 27 个在建题包里 8 个会在交付门挂，作者要到审计 READY 之后才知道，各白走一轮 |
| `loom-07-migration-v3` | 2026-12-04 | JUDGING 补第十节：归属观测的语言无关口径（工具链产生/取自计分那一次执行/不许白名单）+ 反事实做法 + d1 就要定下观测形式 | 三个仓（biome、airflow、ghost）各花六轮死在同一条性质上 —— 第一节那套归属标准只有 Go 的可操作形式，其余语言的作者只能自己发明，发明出来的都被正确否掉 |
| `loom-07-migration-v4` | 2026-12-11 | 声明对输入超集镜像的硬性要求（机器可读） | 一批新镜像进来要能自动路由到能用它的类；散文真源是 docs/MATERIAL-REQUEST.md 第三节 |
| `loom-07-migration-v5` | 2026-12-11 | 注释里的裸机器编号去掉，教训留下 | 脱敏的两条机器名模式都漏了不带前缀的裸三位编号 |
| `loom-07-migration-v6` | 2026-12-12 | (c) 防 vendoring 改成按内容判；CARD 门槛值那一节补键名、改掉落后于配置的两行 | 按位置判会让参考迁移自己 (c) FAIL、solution 拿不到 1.0、撞 §8 红线 10 —— 判据会判死标准答案 |
| `loom-07-migration-v7` | 2026-12-12 | 声明 history-depth：这一类要的历史深度以世代数计 | 18 条要求里此前没有一条提到历史深度，而那正是卡住这四类的东西；探针现在从镜像 label 采 eras_total，所以它可机器判了。min_eras=2 是从机制推出的下界，不是量出来的 |
| `loom-07-migration-v8` | 2026-12-13 | target-set-nonempty 从 unmeasured 改成 offline_target_set：两个决定性为零的形状（声明 0 条运行期依赖、离线缓存 0 个带源码的发行版）现在开线前就能拒 | 实测五条 07 线四条判废，死因全是同一条结构性事实，每条烧了 9.5-14 分钟约 3.7 美元去证明它；四条线各自独立写出「这是原料的结构性属性，作者构造不出来」 |
| `loom-07-migration-v9` | 2026-12-18 | 接入统一并行验题入口并保留逐项结果 | 支持公开源码题包验收及交付前复判 |