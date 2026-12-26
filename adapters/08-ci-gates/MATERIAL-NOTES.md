# 08-ci-gates 要什么样的超集镜像

选料只问三件事：**有没有真实技术债**、**检查器在不在镜像里且解题身份跑得动**、**流水线能不能在本地执行**。
缺任意一条，这个仓就出不了这一类的题。下面的命令都在超集镜像的新容器里跑：
`I=<超集镜像 id>`、`R=<仓库根>`、`D() { docker run --rm --network none -w "$R" "$I" bash -lc "$1"; }`；
以解题身份跑就把 `--user 2000` 加上。

## 1. 检查器在不在（先验这条，省时间）

```bash
D 'for t in ruff flake8 pylint mypy pyright black isort bandit golangci-lint staticcheck \
     errcheck eslint tsc clippy; do printf "%-15s %s\n" $t "$(command -v $t || echo MISSING)"; done'
D 'ruff --version; mypy --version; golangci-lint --version'      # 版本号必须记档
```

- 一个语义型检查器都没有 → **放弃**（判分断网，装不上就不是难度，是废题）。
- 跑得出来的每个版本号都要记：配置必须适配**这个版本**的规则 id，不是最新版的。
- **再以 `--user 2000` 跑一遍同样的命令。** 检查器常被装进 root 的 venv/conda，`agent` 的 PATH 上没有 →
  解题者跑不动自己的门禁 → **放弃**。

## 2. 有没有真实技术债（决定能不能做 `strict-lint`）

```bash
D 'ruff check --select ALL --statistics . 2>/dev/null | head -40'   # 按规则 id 数一遍违规
D 'mypy --strict . 2>&1 | tail -5; golangci-lint run --enable-all ./... 2>&1 | tail -5'
D 'ruff check --select ALL --output-format=concise . | cut -d: -f1 | sort -u | wc -l'  # 铺在几个文件
```

要的形状：**≥4 种违规类型各有真实实例**、违规铺在 **≥3 个模块 / ≥10 个文件**上。统计里只有排版和导入顺序
（`E`/`W`/`I` 系列）→ 深度不够，`strict-lint` 放弃，看能不能改做 `gate-build`。

## 3. 答案在不在镜像里（在 = 要清掉，清不掉就放弃）

```bash
D 'ls -a .github/workflows 2>/dev/null; cat .pre-commit-config.yaml ruff.toml mypy.ini .golangci.yml 2>/dev/null | head -60'
D 'git log --oneline | wc -l; git log --all --oneline -- .pre-commit-config.yaml | head
   ls ~/.cache/pre-commit .tox .nox .mypy_cache .ruff_cache 2>/dev/null'
```

上游自带的严格配置就是参考配置：**能清掉（连 `.git`、`tox`/`nox`/`pre-commit` 缓存、依赖缓存里的副本一起）就留这个仓；清掉之后仓库里再也推断不出「这个项目不接受什么」→ 放弃**（没有可推断的违规面）。

## 4. 流水线能不能在本地执行（决定能不能做 `pipeline-fix`）

```bash
D 'ls Makefile tox.ini noxfile.py justfile Taskfile.yml scripts/ci.sh 2>/dev/null; \
   grep -nE "^[a-z-]+:|\|\| true|set -e|pipefail" Makefile scripts/*.sh 2>/dev/null | head -30'
D 'make -n ci lint check test 2>&1 | head -20'
```

有本地驱动、而且 `-n` 看得出阶段 → 可以做。**只有 `.github/workflows/*.yml` 没有本地驱动 → 放弃**
（没有 runner、不联网、不装 `act`，YAML 语义我们判不了）。

## 5. 直接放弃的仓

- 检查器缺失、或只有 formatter；或 `--user 2000` 跑不动检查器。
- 债务只有格式类，凑不出 4 种违规类型。
- 上游已经有一套严格门禁且全绿（清掉它就等于清掉题）。
- 质量门要靠外部服务才能判（SonarCloud、Codecov 上传、远端缓存）。
- 仓太小（源文件 < ~30，债务和样本落点都铺不开）或是纯生成代码 / vendored 目录。
- 检查器在这个仓上太慢（`D 'time ruff check .'` 单次 > 60 秒；臂要跑 `样本数 × 臂数` ≥ 80 次门禁）。
