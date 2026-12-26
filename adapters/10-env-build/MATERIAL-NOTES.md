# 原料笔记：什么样的超集镜像适合 10-env-build

统一输入只有一个超集 docker 镜像（`docs/MATERIAL.md`），本仓不碰它怎么造。这张纸只回答一件事：
**拿到一个超集 id，怎么用几条命令判断它能不能出这一类的题。** 每条都在一次性容器里做：
`docker run --rm --network none -u agent <id> bash -lc '...'`。规格见 `docs/SUPERDOC.md`，门槛值见 `CARD.md`。

## 第一道门：修好的环境本来就得能离线跑过（不过就放弃）

`cat /repo2env/manifest.json` 取 `languages` 与 `test_cmd`，然后**断网跑一遍完整的构建 + 测试**，记通过条数与墙钟。
这是分母的来处，也是唯一不能将就的一条：**连好的时候都离线跑不过的原料直接判 UNSUITABLE** —— 注入故障
只会把原料本身的毛病伪装成题。

- 通过的用例数必须 ≥ **40**（`min_build_test_cases`）。少于 40 就换原料，不许把门槛往下调。
- 一次完整判分串行跑 setup + build + tests + 三轴探针；墙钟放不进一个合理的 `[verifier].timeout_sec`
  （留 2× 余量）就换原料。

## 第二道门：有真实的构建系统

要有一个**真的编译/打包步骤**，不是「解释器直接跑源码」。`ls` 一眼：`Cargo.toml` / `Makefile`+`configure` /
`CMakeLists.txt` / `pom.xml` / `build.gradle` / `go.mod` / `pyproject.toml`（带 build-backend 或 C 扩展）/
`package.json`（带真的 build 脚本）。纯脚本仓没有构建步骤 → 这一类没东西可坏，放弃。

## 第三道门：有可离线的依赖缓存（这是修复的唯一材料）

断网装不上的依赖不是难度，是废题。所以镜像里必须**已经有**那份缓存，并且它的位置能被 `ENV` 钉成绝对路径：

| 语言 | 看什么 |
|---|---|
| Rust | `$CARGO_HOME/registry/{cache,src}`、`vendor/`、`.cargo/config.toml` 里的 source replacement |
| Python | wheelhouse 目录、`$PIP_CACHE_DIR`、site-packages、venv |
| Node | `$NPM_CONFIG_CACHE` / `~/.npm/_cacache`、`node_modules`、`.npmrc` |
| Java | `.m2/repository` 或 `$GRADLE_USER_HOME/caches` |
| Go | `$GOMODCACHE`、`vendor/` |
| C/C++ | `/var/cache/apt/archives/*.deb`、已装的 `-dev` 包、`*.pc`、头文件 |

两条一起查：`du -sh` 看它是不是真有内容（空目录骗过了不少人）；`env | grep -iE 'cargo|gopath|gomodcache|pip|npm|maven|gradle'`
看根有没有钉在绝对路径上 —— **落在 `$HOME` 下的根不能用**（三条执行路径给的 HOME 不同，见 SUPERDOC 2.5），
实现阶段必须用 `ENV` 改掉。

## 第四道门：有发行物概念（`packaging` 子类型的前提）

至少有一个「可以交给别人用」的产出：`cargo build --release` 的 bin target、wheel/sdist、jar、`make install DESTDIR=`、
`npm pack`、静态或带 rpath 的可执行文件 —— `grep -n 'project.scripts\|\[\[bin\]\]\|entry_points\|DESTDIR'` 一眼能看出来。
没有发行物概念的仓仍可出 `env-setup` / `offline-deps`，但**不要硬塞 `packaging`**。

## 第五道门：agent 可写的绝对前缀

`id agent`、`ls -ld` 工作区、`sudo -n true`（必须失败）。工作区之外还要有一处 agent 可写的绝对前缀（`/opt/...` 之类）
来放「工作区之外的那处故障」；没有就在实现阶段 `chown` 出来，并记进 `BREAK.md`。

## 直接放弃

纯脚本仓（没有构建步骤）；测试 < 40 条，或测试要网络、要起服务、要 GPU；超集里 `test_cmd` 本来就跑不过；
镜像里没有任何离线缓存；构建墙钟过长；多服务编排的镜像；故障只能靠 root 修（求解者非 root 且无免密 sudo）。

## 和别的类抢镜像时

每仓至多 3 道题且分属不同类别（`docs/CATEGORIES.md`）。**「有离线缓存 + 有发行物概念」的镜像优先给 10**：
这两样是这一类的刚性前提，而 04 程序重建要的是「有可执行产物 + 行为面宽」—— 两边的刚性条件不一样，
别把这一类唯一能用的原料先用掉。
