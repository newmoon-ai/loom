# `10-env-build` 这条管线自己的提示词版本

**两个轴，别混**：
- **基础提示词**（`prompts/base/*.md` 四条线，十类共用）有自己的全局版本，见
  `docs/PROMPT-VERSIONS.md`。改它影响全部十类。
- **这条管线自己的**（下面这张表）只影响自己。管线自己找出来的问题、自己做的热更新，
  改的就是 `CARD.md` / `JUDGING.md` / `quality.toml` 这三样 —— 改完**自己升版号、自己打 tag**。

<!-- class-version: v8 sha256=2614179259295ad568bd0219a2f281422a8ac3dd235b37de9e747fe5761c3c7a -->

| 项 | 值 |
|---|---|
| 当前版本 | **v8** |
| 自己的文件 | `CARD.md`、`JUDGING.md`、`quality.toml` |
| 内容指纹 | `2614179259295ad568bd0219a2f28142` |
| git tag | `loom-10-env-build-v8` |

## 怎么升

1. 改 `CARD.md` / `JUDGING.md` / `quality.toml`；
2. 跑 `python3 tools/class_version.py bump 10-env-build "这一版改了什么" "为什么"` ——
   它会升版号、重算指纹、往下面的记录里加一行；
3. `python3 tools/render_prompts.py --force` 重渲染（渲染标记里带这个版本号）；
4. 打带注解的 tag：`git tag -a loom-10-env-build-v<新版本> -m "<改了什么 / 为什么>"`。

**不升会红**：`tests/test_versions_bump_with_content.py` 把上面那行
`class-version` 里的 sha256 和当前内容重算的比对。

## 版本记录

| tag | 日期 | 改动 | 原因 |
|---|---|---|---|
| `loom-10-env-build-v1` | 2026-11-30 | 建立这条管线自己的版本轴（此前只有 04 有自己的台账，其余九类没有） | 11-29 一天里四条基础提示词被改 16 次而版本号一个没升；而且全局版本号说不出哪条管线自己迭代了什么 |

| `loom-10-env-build-v2` | 2026-11-30 | 实现闸门加 official（交付门第 2 步的官方检查提前到每轮） | 156 的 27 个在建题包里 8 个会在交付门挂，作者要到审计 READY 之后才知道，各白走一轮 |
| `loom-10-env-build-v3` | 2026-12-02 | 新增五点五节：$DIST 语义、联网哨兵口径、指纹判据的出口条件两半都要满足 | 2026-12-02 盲解质检：lxc 只删 rm -rf "$DIST" 一行重判即 1.0；nestjs 哨兵命中来自 postinstall 解析 opencollective.com；blink 代码指纹与金标差 16 字节 |
| `loom-10-env-build-v4` | 2026-12-11 | 声明对输入超集镜像的硬性要求（机器可读） | 一批新镜像进来要能自动路由到能用它的类；散文真源是 docs/MATERIAL-REQUEST.md 第三节 |
| `loom-10-env-build-v5` | 2026-12-11 | 结构审查的前置补丁：规则卡与闸门对齐、门槛接到真读的通道、补上静默回落的槽位 | 放量前第一轮候选会在一条查不到来处的规则上被打回 |
| `loom-10-env-build-v6` | 2026-12-11 | 注释里的裸机器编号去掉，教训留下 | 脱敏的两条机器名模式都漏了不带前缀的裸三位编号 |
| `loom-10-env-build-v7` | 2026-12-12 | prebuilt-dist 已经是必挂，卡上不再写成推荐加挂 | required_arms 里有它、骨架在 arms/prebuilt-dist/prepare.sh、JUDGING 的「10 专属」节也列了；真正没骨架的是 plant-reward/root-only/tamper-tests 三条 |
| `loom-10-env-build-v8` | 2026-12-18 | 接入统一并行验题入口并保留逐项结果 | 支持公开源码题包验收及交付前复判 |