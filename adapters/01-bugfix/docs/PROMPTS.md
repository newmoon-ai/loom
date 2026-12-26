# `01-bugfix` 这条管线自己的提示词版本

**两个轴，别混**：
- **基础提示词**（`prompts/base/*.md` 四条线，十类共用）有自己的全局版本，见
  `docs/PROMPT-VERSIONS.md`。改它影响全部十类。
- **这条管线自己的**（下面这张表）只影响自己。管线自己找出来的问题、自己做的热更新，
  改的就是 `CARD.md` / `JUDGING.md` / `quality.toml` 这三样 —— 改完**自己升版号、自己打 tag**。

<!-- class-version: v11 sha256=54c055dccc608e1e40cab6db75a1760aa38b64e19b521a265df580482a3491e3 -->

| 项 | 值 |
|---|---|
| 当前版本 | **v11** |
| 自己的文件 | `CARD.md`、`JUDGING.md`、`quality.toml` |
| 内容指纹 | `54c055dccc608e1e40cab6db75a1760a` |
| git tag | `loom-01-bugfix-v11` |

## 怎么升

1. 改 `CARD.md` / `JUDGING.md` / `quality.toml`；
2. 跑 `python3 tools/class_version.py bump 01-bugfix "这一版改了什么" "为什么"` ——
   它会升版号、重算指纹、往下面的记录里加一行；
3. `python3 tools/render_prompts.py --force` 重渲染（渲染标记里带这个版本号）；
4. 打带注解的 tag：`git tag -a loom-01-bugfix-v<新版本> -m "<改了什么 / 为什么>"`。

**不升会红**：`tests/test_versions_bump_with_content.py` 把上面那行
`class-version` 里的 sha256 和当前内容重算的比对。

## 版本记录

| tag | 日期 | 改动 | 原因 |
|---|---|---|---|
| `loom-01-bugfix-v1` | 2026-11-30 | 建立这条管线自己的版本轴（此前只有 04 有自己的台账，其余九类没有） | 11-29 一天里四条基础提示词被改 16 次而版本号一个没升；而且全局版本号说不出哪条管线自己迭代了什么 |

| `loom-01-bugfix-v2` | 2026-11-30 | 实现闸门加 official（交付门第 2 步的官方检查提前到每轮） | 156 的 27 个在建题包里 8 个会在交付门挂，作者要到审计 READY 之后才知道，各白走一轮 |
| `loom-01-bugfix-v3` | 2026-12-11 | 声明对输入超集镜像的硬性要求（机器可读） | 一批新镜像进来要能自动路由到能用它的类；散文真源是 docs/MATERIAL-REQUEST.md 第三节 |
| `loom-01-bugfix-v4` | 2026-12-11 | 结构审查的前置补丁：规则卡与闸门对齐、门槛接到真读的通道、补上静默回落的槽位 | 放量前第一轮候选会在一条查不到来处的规则上被打回 |
| `loom-01-bugfix-v5` | 2026-12-11 | 补 partial 臂族的骨架 | 上一笔把 partial 接成臂族却没留骨架，骨架守卫红了 |
| `loom-01-bugfix-v6` | 2026-12-11 | 注释里的裸机器编号去掉，教训留下 | 脱敏的两条机器名模式都漏了不带前缀的裸三位编号 |
| `loom-01-bugfix-v7` | 2026-12-12 | 声明 history-depth：这一类要的历史深度以世代数计 | 18 条要求里此前没有一条提到历史深度，而那正是卡住这四类的东西；探针现在从镜像 label 采 eras_total，所以它可机器判了。min_eras=2 是从机制推出的下界，不是量出来的 |
| `loom-01-bugfix-v8` | 2026-12-14 | no-uninjected-copy 从 unmeasured 翻成 no_uninjected_copy | 探针新发 DUPSRC 事实（同内容源文件的重复组数 + 分母）。实跑对照：基线 files 187/groups 0，造一个同内容副本后 files 188/groups 1，删掉后回到 0 —— 判别力成立。注意判词写明基准率未知：超集镜像里有重复是常态还是异常还没在整批上量过 |
| `loom-01-bugfix-v9` | 2026-12-14 | no-uninjected-copy 从 needs 升成实测 | 探针的 DUPSRC 字段早就加了，而 needs 还写着「现在只能开线后在镜像里查」。route_material.py 只要看到一条要求没有 evidence 就不给 OK，于是能力等于不存在。实测 11 张 superset：确定无重复组 4、确定有 5、量不到 2（撞 LOOM_DUP_MAX=5000 截断，capped=1 时 groups 是下界不是计数，故判 UNKNOWN 不判 REJECT） |
| `loom-01-bugfix-v10` | 2026-12-14 | history-depth 的 evidence 补 12-14 全族清点与路由实测 | 96 张 loom-src 的 label 清点：eras_total>=2 的 48/96；路由 89 仓 x 10 类 = 890 判决，REJECT 288，其中 history-depth 一条占 152 次（48.7%），全部是「只有 1 个世代」。这个阈值在 ADAPTER 里自己写着是没量出来的下界，现在量到它是全系统最大的单一过滤器 |
| `loom-01-bugfix-v11` | 2026-12-18 | 接入统一并行验题入口并保留逐项结果 | 支持公开源码题包验收及交付前复判 |