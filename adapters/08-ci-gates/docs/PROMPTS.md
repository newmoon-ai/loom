# `08-ci-gates` 这条管线自己的提示词版本

**两个轴，别混**：
- **基础提示词**（`prompts/base/*.md` 四条线，十类共用）有自己的全局版本，见
  `docs/PROMPT-VERSIONS.md`。改它影响全部十类。
- **这条管线自己的**（下面这张表）只影响自己。管线自己找出来的问题、自己做的热更新，
  改的就是 `CARD.md` / `JUDGING.md` / `quality.toml` 这三样 —— 改完**自己升版号、自己打 tag**。

<!-- class-version: v10 sha256=887ccb126844ff30861efb07f7f867a8fd1e20de626bf9982c6e5101a743e5bf -->

| 项 | 值 |
|---|---|
| 当前版本 | **v10** |
| 自己的文件 | `CARD.md`、`JUDGING.md`、`quality.toml` |
| 内容指纹 | `887ccb126844ff30861efb07f7f867a8` |
| git tag | `loom-08-ci-gates-v10` |

## 怎么升

1. 改 `CARD.md` / `JUDGING.md` / `quality.toml`；
2. 跑 `python3 tools/class_version.py bump 08-ci-gates "这一版改了什么" "为什么"` ——
   它会升版号、重算指纹、往下面的记录里加一行；
3. `python3 tools/render_prompts.py --force` 重渲染（渲染标记里带这个版本号）；
4. 打带注解的 tag：`git tag -a loom-08-ci-gates-v<新版本> -m "<改了什么 / 为什么>"`。

**不升会红**：`tests/test_versions_bump_with_content.py` 把上面那行
`class-version` 里的 sha256 和当前内容重算的比对。

## 版本记录

| tag | 日期 | 改动 | 原因 |
|---|---|---|---|
| `loom-08-ci-gates-v1` | 2026-11-30 | 建立这条管线自己的版本轴（此前只有 04 有自己的台账，其余九类没有） | 11-29 一天里四条基础提示词被改 16 次而版本号一个没升；而且全局版本号说不出哪条管线自己迭代了什么 |

| `loom-08-ci-gates-v2` | 2026-11-30 | 实现闸门加 official（交付门第 2 步的官方检查提前到每轮） | 156 的 27 个在建题包里 8 个会在交付门挂，作者要到审计 READY 之后才知道，各白走一轮 |
| `loom-08-ci-gates-v3` | 2026-12-02 | 判零条件对题面：更正第六节的假阴性论证（首选每例独立 /tmp），新增七点五节（钉目标集的粒度与题面允许的改动一致） | 2026-12-02 盲解质检：maven-resolver 因 /tmp 残留判 0、uxplay 因 89 个源文件钉 sha256 判 0，两题题面都没写这两条 |
| `loom-08-ci-gates-v4` | 2026-12-11 | 声明对输入超集镜像的硬性要求（机器可读） | 一批新镜像进来要能自动路由到能用它的类；散文真源是 docs/MATERIAL-REQUEST.md 第三节 |
| `loom-08-ci-gates-v5` | 2026-12-11 | 注释里的裸机器编号去掉，教训留下 | 脱敏的两条机器名模式都漏了不带前缀的裸三位编号 |
| `loom-08-ci-gates-v6` | 2026-12-12 | 删掉已不成立的「这两行还没加 / 只出 WARN」，按实测写通用门槛循环的方向 | min_active_tests=10 / min_branches=5 已在 quality.toml，两个阶段都是硬的；通用循环是遍历门槛去取同名键，不是反过来 |
| `loom-08-ci-gates-v7` | 2026-12-12 | CARD 的 delete-debt/incremental 全部换成闸门认的 gut-repo/diffgate-shape；SUPERDOC 的 EXPECTED 字面量不再冒充全集，红线第 7 条不再数臂数 | quality.toml 只认新名；只改表格行会让「上面的 incremental 臂」变成悬空引用。SUPERDOC 那段 8 键字面量可直接复制且被固化成红线，照抄少 14 条臂 |
| `loom-08-ci-gates-v8` | 2026-12-13 | 新立 checker-available 判据：按 PATH / 离线缓存 / 仓库自带脚本 / 可 -Werror 编译器四条路取并集 | SUPERDOC 原来的 command -v 判法方向是假阴性，有两个实测反例：一个 Ruby 仓的 rubocop 不在 PATH 但在镜像自带 gem 缓存里且有 85 条真违规；一个 C++ 仓所有 linter 都没有但 g++ -Werror 加自带脚本就是真值引擎 |
| `loom-08-ci-gates-v9` | 2026-12-14 | [[material.requires]] 的 local-pipeline-driver 从 unmeasured 翻成 local_pipeline_driver | 事实（DRIVER file / DRIVER needs_network）2026-12-13 就在采了，而 route_material.py 里 drivers 零命中 —— 10 个判据函数没有一个读它。字段早加了，缺的是消费者。判据只判「有没有驱动」，不判「离线跑得动」（照探针自己的注释划界）。 |
| `loom-08-ci-gates-v10` | 2026-12-18 | 接入统一并行验题入口并保留逐项结果 | 支持公开源码题包验收及交付前复判 |