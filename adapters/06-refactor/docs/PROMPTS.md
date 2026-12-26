# `06-refactor` 这条管线自己的提示词版本

**两个轴，别混**：
- **基础提示词**（`prompts/base/*.md` 四条线，十类共用）有自己的全局版本，见
  `docs/PROMPT-VERSIONS.md`。改它影响全部十类。
- **这条管线自己的**（下面这张表）只影响自己。管线自己找出来的问题、自己做的热更新，
  改的就是 `CARD.md` / `JUDGING.md` / `quality.toml` 这三样 —— 改完**自己升版号、自己打 tag**。

<!-- class-version: v12 sha256=99a6a9eab49e4cb6a8c59f7eb9a8b40338b195652e338ebdbc395d29fc22fedb -->

| 项 | 值 |
|---|---|
| 当前版本 | **v12** |
| 自己的文件 | `CARD.md`、`JUDGING.md`、`quality.toml` |
| 内容指纹 | `99a6a9eab49e4cb6a8c59f7eb9a8b403` |
| git tag | `loom-06-refactor-v12` |

## 怎么升

1. 改 `CARD.md` / `JUDGING.md` / `quality.toml`；
2. 跑 `python3 tools/class_version.py bump 06-refactor "这一版改了什么" "为什么"` ——
   它会升版号、重算指纹、往下面的记录里加一行；
3. `python3 tools/render_prompts.py --force` 重渲染（渲染标记里带这个版本号）；
4. 打带注解的 tag：`git tag -a loom-06-refactor-v<新版本> -m "<改了什么 / 为什么>"`。

**不升会红**：`tests/test_versions_bump_with_content.py` 把上面那行
`class-version` 里的 sha256 和当前内容重算的比对。

## 版本记录

| tag | 日期 | 改动 | 原因 |
|---|---|---|---|
| `loom-06-refactor-v1` | 2026-11-30 | 建立这条管线自己的版本轴（此前只有 04 有自己的台账，其余九类没有） | 11-29 一天里四条基础提示词被改 16 次而版本号一个没升；而且全局版本号说不出哪条管线自己迭代了什么 |

| `loom-06-refactor-v2` | 2026-11-30 | 补入 arx(12轮)/glib(16轮) 硬化出来的判据：narrow-declaration、link-root-exec、compile-profile-mismatch 三条必挂臂；src-outside 点名目录；归属绑符号+编译画像而非黑名单+字面正则；难度不作为打回理由 | 两条 06 线烧掉的轮数大半在重新发现同一批绕过手法，判据留在线里没有回流到管线提示词 |
| `loom-06-refactor-v3` | 2026-11-30 | 撤回 v2 加的三条臂和四段文字，JUDGING.md 回到 v1 正文 | v2 的内容没有核实：v1 已经写了 mount namespace / 编译器给出的依赖 / 机器码画像 / /var/lib 逃逸，比 v2 更严；compile-profile-mismatch 是编出来的臂名，「各烧十几轮在难度上」没有出处 |
| `loom-06-refactor-v4` | 2026-11-30 | 补 §十二「从已硬化的实物起步」：起步实物路径、可抄骨架清单、第一轮就挂的臂、glib X48 与 arx d12 两条 A 类 | 外部质检（2026-11-30）：06 开 12 条线交付 1 道，轮数大半烧在重新发现同一批绕过手法；两条出处与 45 臂 / 99 用例 / 6 分支均已回原件核实 |
| `loom-06-refactor-v5` | 2026-11-30 | 实现闸门加 official（交付门第 2 步的官方检查提前到每轮） | 156 的 27 个在建题包里 8 个会在交付门挂，作者要到审计 READY 之后才知道，各白走一轮 |
| `loom-06-refactor-v6` | 2026-12-11 | 声明对输入超集镜像的硬性要求（机器可读） | 一批新镜像进来要能自动路由到能用它的类；散文真源是 docs/MATERIAL-REQUEST.md 第三节 |
| `loom-06-refactor-v7` | 2026-12-11 | 注释里的裸机器编号去掉，教训留下 | 脱敏的两条机器名模式都漏了不带前缀的裸三位编号 |
| `loom-06-refactor-v8` | 2026-12-12 | existence.arms 用别名组收 forwarding-shim/shim-forward；behavior-only 接进 required_arms 并补骨架；CARD 写明三张臂表的层级 | 同一条攻击两个名字时两道闸门各只认一个；behavior-only 既没骨架也不在任何闸门卡的表里，而它是「分数没落在命名和位置上」唯一的直接证据 |
| `loom-06-refactor-v9` | 2026-12-12 | 重记指纹：v8 的指纹是在重渲染之前取的 | bump 必须在 render_prompts.py --force 之后跑 —— render 会重写 adapters/06-refactor/prompts/ 下 4 个在册文件，它们进类指纹。工具跑完 bump 打印的「下一步」恰好是 render，照着做会让它刚记下的指纹过期 |
| `loom-06-refactor-v10` | 2026-12-12 | expect 只留规范名 shim-forward，别名组只放在 arms 里 | expect 是按名字查期望值的字典、不认别名组的竖线；两个名字都写等于声明两条臂，而 check_delivery.py:555 要求题包为每条声明的臂随包交骨架，仓里只有 shim-forward 一份 —— 十类自检实测挂在「臂 forwarding-shim 有 prepare.sh」 |
| `loom-06-refactor-v11` | 2026-12-12 | 声明 history-depth：这一类要的历史深度以世代数计 | 18 条要求里此前没有一条提到历史深度，而那正是卡住这四类的东西；探针现在从镜像 label 采 eras_total，所以它可机器判了。min_eras=2 是从机制推出的下界，不是量出来的 |
| `loom-06-refactor-v12` | 2026-12-18 | 接入统一并行验题入口并保留逐项结果 | 支持公开源码题包验收及交付前复判 |