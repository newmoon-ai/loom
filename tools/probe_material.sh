#!/bin/bash
# probe_material.sh <输出 jsonl> [镜像筛选正则]
# probe_material.sh <输出 jsonl> --image sha256:<64 位摘要> owner__repo
#
# 从**镜像里**量原料的结构性事实。一个仓几秒，不开 agent、不起线。
#
# 为什么要有它：`prescreen.py` 读的是 repo2env 的证据包。一批新超集如果只带了
# 「仓库 url + commit」的空壳证据包（实测 259 字节），prescreen 就无从下手 ——
# 于是 2026-11-28 一天里烧掉 4 条线、每条约 5 小时，才得出「原料结构性不适合」的结论：
#
#   04/apache__artemis       纯 Java/Maven：5117 个 `.java`、**0 个** C/C++/Rust/Go/Zig 源。
#                            04 的前提是「判据要跑编出来的原生程序」，字节码要由 JVM 进程读 —— 载体不存在。
#   07/{upgit, aiac, …}      vendor 目录 == lock 图本身：每个候选迁移目标都已经是传递依赖，
#                            唯一能动的同 crate 升级只改 2 个清单文件、源码 0 行变化 —— 迁移目标不存在。
#
# 这两类事实都在镜像里躺着，`find` 一下就有。所以这一步把 5 小时的死胡同变成几秒的否决。
#
# 它只量**客观形态**，不判题：源码按扩展名计数、PATH 上有哪些工具链、有哪些 lock/vendor。
#
# 源码计数**排除** .git / node_modules / vendor / third_party / target / dist / .cargo ——
# 实测 `ad-si__transity` 数出 1874 个 `.rs`，而它其实是个 JS 项目，那些是 vendored 依赖。
# 不排除的话「主语言」会被算错。
# 判断留给 `prescreen.py`（按类的载体规则）和各类的规则卡。
#
# 已知局限（别把它当成全部真相）：工具链是按 PATH 查的，装在 `~/.cargo/bin`、`/opt/…`
# 而没进登录 PATH 的会漏报 —— 实测三个 Rust 仓只认出 `gcc`，没认出 `cargo`。
# 所以按类拒绝请用**源码计数**（find 出来的，可靠），不要用工具链列表。
set -u
OUT=${1:?用法: probe_material.sh <输出 jsonl> [镜像筛选正则]}
FILTER=${2:-'^superset/.*:'}
pinned_repo=''
if [[ $FILTER == --image ]]; then
  # Only an exact, local config digest may bypass tag enumeration.
  if [[ $# != 4 || ! ${3:-} =~ ^sha256:[0-9a-f]{64}$ ||
        ! ${4:-} =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*__[a-zA-Z0-9._-]+$ ]]; then
    echo 'expected --image sha256:<64 lowercase hex characters> owner__repo' >&2
    exit 2
  fi
  images=("$3")
  pinned_repo=$4
else
  images=()
  while IFS= read -r tag; do
    [[ -n $tag ]] && images+=("$tag")
  done < <(docker images --format '{{.Repository}}:{{.Tag}}' 2>/dev/null | grep -E "$FILTER" | sort -u)
fi
: > "$OUT"

SCRIPT='
cd /workspace 2>/dev/null || cd /
echo "WS=$(pwd)"
for e in c cc cpp cxx h hpp rs go zig java kt py js mjs cjs jsx ts tsx rb php cs swift m mm; do
  n=$(find . -name "*.$e" -type f -not -path "*/.git/*" -not -path "*/node_modules/*" \
        -not -path "*/vendor/*" -not -path "*/third_party/*" -not -path "*/target/*" \
        -not -path "*/dist/*" -not -path "*/.cargo/*" 2>/dev/null | head -20000 | wc -l)
  [ "$n" -gt 0 ] && echo "EXT $e $n"
done
for t in gcc g++ clang cargo rustc go zig java javac mvn gradle python3 node npm tsc ruby bundle php composer dotnet make cmake ninja; do
  p=$(command -v $t 2>/dev/null) && echo "TOOL $t $p"
done
for f in Cargo.lock go.mod go.sum package-lock.json yarn.lock poetry.lock requirements.txt \
         pom.xml build.gradle build.gradle.kts Gemfile.lock composer.lock packages.lock.json global.json \
         pnpm-lock.yaml CMakeLists.txt Makefile configure.ac; do
  [ -e "$f" ] && echo "LOCK $f"
done
# 同内容源文件的重复组（01-bugfix 的 no-uninjected-copy）。
# 镜像里已经存在同文件副本的话，我们往其中一份注入病灶之后，解题方直接
# 拿另一份对比就能定位。两个数都发：**分母**（哈希了几个）和重复组数 ——
# 只发后者的话，哈希了 0 个文件也会被读成「干净」。
# 用 POSIX 的 cksum（输出 crc size name），不用 md5sum/sha1sum（不保证有），
# 也不用 awk（它的 $1 在内层 shell 里会被当成位置参数）。
DUPLIST=$(find . -type f -size +1k \
  \( -name "*.py" -o -name "*.c" -o -name "*.cc" -o -name "*.cpp" -o -name "*.h" \
     -o -name "*.go" -o -name "*.rs" -o -name "*.java" -o -name "*.rb" \
     -o -name "*.js" -o -name "*.ts" -o -name "*.mjs" -o -name "*.cjs" -o -name "*.jsx" -o -name "*.tsx" \
     -o -name "*.kt" -o -name "*.cs" -o -name "*.php" \) \
  ! -path "*/vendor/*" ! -path "*/node_modules/*" ! -path "*/.git/*" \
  2>/dev/null)
# 上限可调（默认 5000 不变）；**先数再截断** —— 事后拿 files==5000 去猜，
# 在「恰好 5000 个文件」的镜像上会误判成截断。
DUPMAX=${LOOM_DUP_MAX:-5000}
DUPN=$(echo "$DUPLIST" | grep -c .)
if [ "$DUPN" -ge "$DUPMAX" ]; then
  echo "DUPSRC capped 1"
  DUPLIST=$(echo "$DUPLIST" | head -n "$DUPMAX")
else
  echo "DUPSRC capped 0"
fi
if [ -n "$DUPLIST" ]; then
  echo "$DUPLIST" | xargs cksum 2>/dev/null > /tmp/.dupck
  echo "DUPSRC files $(wc -l < /tmp/.dupck)"
  echo "DUPSRC groups $(cut -d\  -f1,2 /tmp/.dupck | sort | uniq -d | wc -l)"
  rm -f /tmp/.dupck
else
  echo "DUPSRC files 0"
  echo "DUPSRC groups 0"
fi
# 版本号是不是从 git 推出来的（05 的 version-pinnable-without-git）。
# 判分工作区没有 .git，setuptools_scm / hatch-vcs 那套在那里取不到版本号。
# 注意：这段在**单引号包起来的**容器内脚本里，不能出现单引号 ——
# 所以静态版本号那条正则不含任何引号字符。
for f in pyproject.toml setup.py setup.cfg; do
  [ -e "$f" ] || continue
  if grep -qE "setuptools[_-]scm|hatch[_-]vcs|versioneer|dunamai|setuptools-git-versioning" "$f" 2>/dev/null; then
    echo "VERSIONSRC git-derived $f"
  elif grep -qE "version[[:space:]]*=[[:space:]]*[^a-z]*[0-9]" "$f" 2>/dev/null; then
    echo "VERSIONSRC static $f"
  else
    echo "VERSIONSRC unknown $f"
  fi
done
for d in vendor cargo-vendor node_modules; do
  [ -d "$d" ] && echo "VENDORDIR $d $(ls "$d" 2>/dev/null | wc -l)"
done
# cargo-has-vendored-sources：`.cargo` 只有在里面真有 vendor 下来的源码时才算。
# 实测 ripgrep / clap / rust-lang__cargo 三张镜像的 .cargo 里**只有 config.toml** ——
# 那是 repo2env 为了让构建离线可跑写的配置，是造镜像的方式，不是上游仓的属性。
# 把它算成 vendor 会让这三个仓被判「依赖完全 vendor 死，没有换一个版本的空间」，
# 而事实正好相反。拿仪器的产物当被测物的属性。
for d in .cargo/registry .cargo/vendor; do
  [ -d "$d" ] && echo "VENDORDIR $d $(ls "$d" 2>/dev/null | wc -l)"
done

# ---- compose 文件 / GPU 标记（single-container-no-gpu 的 needs 点名要的）--------
# 只报事实，不下判断：**不数有几个 service** —— 按缩进数 ^  name: 在非常规缩进的
# compose 上会错，而一个错的服务数比没有更糟，它看起来像测量。
for f in docker-compose.yml docker-compose.yaml compose.yml compose.yaml; do
  if [ -f "$f" ]; then
    echo "COMPOSEFILE $f $(wc -c < "$f" 2>/dev/null)"
  fi
done
# GPU 只认无歧义的三个词，且只看仓根的依赖声明。**torch 不算** ——
# 装了 torch 不等于要 GPU，把它算进去就是拿相关性当规则。
for f in requirements.txt requirements-dev.txt pyproject.toml setup.py setup.cfg \
         Dockerfile Dockerfile.dev go.mod Cargo.toml pom.xml build.gradle; do
  if [ -f "$f" ]; then
    hit=$(grep -ioE "nvidia|cuda|rocm" "$f" 2>/dev/null | sort -u | tr "\n" "/" )
    if [ -n "$hit" ]; then
      echo "GPUMARK $f $hit"
    fi
  fi
done

# ---- 依赖缓存里「有源码的发行版」vs「只有清单的」--------------------------------
# 07 的 `target-set-nonempty` 要的是「离线能构建的迁移目标」。只有清单（Go 的 .mod）
# 的条目**没有源码**，离线构建不了，所以不能算进目标集。
# 实测反例（2026-12-13，zap）：modcache 里的 .mod-only 条目没有对应 .zip，
# 作者原话 "The `.mod`-only entries … have **no .zip** ⇒ no source ⇒ cannot be built against offline"。
for base in /repo2env/cache/go/mod/cache/download "$GOMODCACHE/cache/download" "$HOME/go/pkg/mod/cache/download"; do
  [ -d "$base" ] || continue
  z=$(find "$base" -name "*.zip" -type f 2>/dev/null | head -20000 | wc -l)
  m=$(find "$base" -name "*.mod" -type f 2>/dev/null | head -20000 | wc -l)
  echo "CACHE go_src $z"
  echo "CACHE go_modonly $(( m > z ? m - z : 0 ))"
  break
done
for base in /repo2env/cache/ruby/bundle-cache "$HOME/.bundle/cache" vendor/cache; do
  [ -d "$base" ] && { echo "CACHE ruby_src $(find "$base" -name "*.gem" 2>/dev/null | head -20000 | wc -l)"; break; }
done
for base in /opt/wheels /repo2env/cache/python/wheels "$HOME/.cache/pip/wheels"; do
  [ -d "$base" ] && { echo "CACHE py_src $(find "$base" \( -name "*.whl" -o -name "*.tar.gz" \) 2>/dev/null | head -20000 | wc -l)"; break; }
done
# rust：cargo 的离线缓存按设计在家目录，不在工作区。实测 cberner__redb
# 的 ~/.cargo/registry 有 415 MB，而它没有 Cargo.lock、工作区也没有 vendor/ ——
# 只看工作区会把它判成「离线构建缓存不存在」。
# 和上面几行一样**只数有源码的条目**（.crate 是源码包）。
for base in "$CARGO_HOME/registry/cache" "$HOME/.cargo/registry/cache"; do
  [ -d "$base" ] && { echo "CACHE rust_src $(find "$base" -name "*.crate" 2>/dev/null | head -20000 | wc -l)"; break; }
done
[ -d "$HOME/.m2/repository" ] && echo "CACHE java_src $(find "$HOME/.m2/repository" -name "*.jar" 2>/dev/null | head -20000 | wc -l)"
[ -d "$HOME/.npm/_cacache/content-v2" ] && echo "CACHE node_src $(find "$HOME/.npm/_cacache/content-v2" -type f 2>/dev/null | head -20000 | wc -l)"

# ---- 声明的运行期依赖数（目标集合的分母）---------------------------------------
# 实测反例（rake）：gemspec 一条 runtime 依赖都没有 —— 作者原话
# "runtime_deps=[] — confirmed: rake declares ZERO runtime dependencies.
#  This is the decisive structural fact."
# 分母为 0 时「迁移目标集合」必然为空，这一条开线前就能判。
[ -f go.mod ] && echo "DEPS declared $(grep -cE "^[[:space:]]+[a-z0-9.-]+\.[a-z]+/" go.mod 2>/dev/null)"
if ls *.gemspec >/dev/null 2>&1; then
  echo "DEPS declared $(cat *.gemspec 2>/dev/null | grep -c add_runtime_dependency)"
fi

# ---- 检查器可得性：三条路，不是 command -v 一条 ---------------------------------
# 08 的 `debt-without-existing-checker` 原先只能靠 SUPERDOC 的 `command -v` 探测，
# 而那个判法有两个现成反例（2026-12-13 实测）：
#   * rake：rubocop **不在 PATH**，但在镜像自带的 gem 缓存里，能跑，85 条真违规 ⇒ 可用；
#   * Catch2：所有 C++ linter 都没有，但 g++ -Werror 全套 + 仓库自带的 checkLicense.py
#     等脚本就是真值引擎 ⇒ 可用。
# 所以这里把「在 PATH」「在离线缓存里」「仓库自带检查脚本」分三类各自上报，
# 让判定那一侧去取并集，而不是在这里就把三类压成一个布尔。
for t in ruff flake8 pylint mypy pyright black isort bandit golangci-lint staticcheck \
         errcheck eslint tsc clippy rubocop clang-tidy cppcheck shellcheck; do
  command -v $t >/dev/null 2>&1 && echo "CHECKER path $t"
done
for pat in rubocop ruff mypy flake8 pylint eslint golangci clang-tidy cppcheck; do
  if find /repo2env/cache /opt/wheels "$HOME/.bundle" "$HOME/.npm" "$HOME/.m2" \
       -maxdepth 6 -iname "*$pat*" 2>/dev/null | head -1 | grep -q .; then
    echo "CHECKER cached $pat"
  fi
done
n=$(find . -maxdepth 3 \( -name "check*.py" -o -name "check*.sh" -o -name "lint*.sh" \) \
      -not -path "*/.git/*" 2>/dev/null | head -50 | wc -l)
[ "$n" -gt 0 ] && echo "CHECKER repo_scripts $n"

# ---- 本地流水线驱动：要的是「离线跑得动」，不是「文件存在」-----------------------
# 实测反例：nunit 的 `dotnet build nunit.slnx` **离线失败**（有包不在离线缓存里），
# 而 AGENTS.md 把它写成「Build clean」；gin 的 Makefile 有 lint 目标但它会 `go get -u`（要网）。
# 这里只上报「有哪些驱动文件」和「它们里面有没有要联网的配方」，离不离线跑得动留给判定侧说。
for f in Makefile Justfile Taskfile.yml noxfile.py tox.ini .golangci.yml AGENTS.md CONTRIBUTING.md; do
  [ -e "$f" ] && echo "DRIVER file $f"
done
if ls Makefile Justfile Taskfile.yml >/dev/null 2>&1; then
  g=$(grep -lE "go get -u|pip install|npm install|gem install|curl |wget " \
        Makefile Justfile Taskfile.yml 2>/dev/null | head -3 | tr "\n" "," )
  [ -n "$g" ] && echo "DRIVER needs_network $g"
fi
'

for img in ${images[@]+"${images[@]}"}; do
  repo=$pinned_repo
  if [[ -z $repo ]]; then repo=${img#*/}; repo=${repo%%:*}; fi
  # stderr 和退出码都要留（issue #176）：原先是 `2>/dev/null`，于是 probe_empty
  # 这一个布尔要同时表示「timeout 把容器杀了（rc=124，我们预算不够）」、
  # 「容器起不来（rc≠0，镜像有问题）」和「跑完了但没打印（rc=0，镜像里真的没东西）」。
  # 前者是**我们的仪器问题**，后者是**料源属性** —— 混成一个布尔就分不开了。
  _perr=$(mktemp)
  # **退出码不经管道取**：`raw=$( … )` 之后紧接着取 $?，中间不插任何命令。
  # 可调（issue #177）：上一轮给 UNPROBED 的判词说「加大 timeout 再探一次」，
  # 而那时它是写死的 —— 一条读的人做不到的建议。默认 180 不动：改默认值属于
  # 「等多久才算放弃」的取舍，这里只补「能不能调」。
  # 实测耗时：单镜像热启动 3–17 秒，11 张全探一遍 96 秒（≈9 秒/张）；
  # 唯一一次疑似超时是冷启动（同一镜像第二次跑 17 秒就完了）。
  raw=$(timeout "${LOOM_PROBE_TIMEOUT:-180}" docker run --rm --network none --cpus 2 --memory 2048m \
          --pull=never --entrypoint bash "$img" -c "$SCRIPT" 2>"$_perr")
  _prc=$?
  _ptail=$(tail -c 300 "$_perr" 2>/dev/null | tr "\n" " ")
  rm -f "$_perr"
  # **不要用 `-lc`**：login shell 会读 /etc/profile，而上游镜像的 /etc/profile 把 PATH
  # 重置掉了（镜像的 Config.Env 里是对的）。实测同一张 Go 镜像：
  #   -c  → PATH=/go/bin:/usr/local/go/bin:…  go 找得到
  #   -lc → PATH=/usr/local/bin:/usr/bin:…    GO_NOT_ON_PATH
  # 用 -lc 的后果是探针报不出工具链，而那会被读成「这张镜像没有工具链」——
  # 我们自己的仪器缺口冒充料源缺陷。
  # 镜像 label 里有交付窗口的权威数（docker image inspect 就能读，不用起容器，
  # 连容器起不起来都不影响）。eras_total / eras_covered / months 是 01/06/07/09
  # 唯一真正的拦路数据：能用的历史 ≈ 世代数（HANDBOOK §3：世代内部的非预热点提交
  # 只是更慢，不是不能用）。实测这批 63 张都带这三个。
  lbl=$(docker image inspect "$img" --format '{{json .Config.Labels}}' 2>/dev/null)
  RAW="$raw" REPO="$repo" OUTF="$OUT" IMG="$img" LBL="$lbl" \
  PRC="$_prc" PERR="$_ptail" python3 - <<'PY'
import json, os

raw = os.environ.get("RAW", "")
repo, out, img = os.environ["REPO"], os.environ["OUTF"], os.environ["IMG"]
ext, tools, locks, vend, ws = {}, [], [], {}, ""
# 新量的四组事实。**缺省是 None/空，不是 0** —— 「没量到」和「量到是 0」必须分得开，
# 否则路由那侧会把「这台没有 Go 缓存可查」当成「缓存里一个有源码的包都没有」而误拒。
cache, checkers, drivers = {}, {}, {}
declared = None
versionsrc = {}
dupsrc = {}
compose = {}
gpumark = {}
for ln in raw.split("\n"):
    if ln.startswith("WS="):
        ws = ln[3:]
        continue
    p = ln.split()
    if len(p) >= 2 and p[0] == "TOOL":
        tools.append(p[1])
    elif len(p) >= 2 and p[0] == "LOCK":
        locks.append(p[1])
    elif len(p) >= 3 and p[0] == "EXT":
        ext[p[1]] = int(p[2])
    elif len(p) >= 3 and p[0] == "VENDORDIR":
        vend[p[1]] = int(p[2])
    elif len(p) >= 3 and p[0] == "COMPOSEFILE":
        compose[p[1]] = int(p[2])
    elif len(p) >= 3 and p[0] == "GPUMARK":
        gpumark[p[1]] = p[2].strip("/")
    elif len(p) >= 3 and p[0] == "CACHE":
        cache[p[1]] = int(p[2])
    elif len(p) >= 3 and p[0] == "DEPS" and p[1] == "declared":
        # 多个生态可能各报一次（go.mod 和 gemspec），取最大的那个当声明依赖数
        declared = max(declared, int(p[2])) if declared is not None else int(p[2])
    elif len(p) >= 3 and p[0] == "CHECKER":
        checkers.setdefault(p[1], []).append(p[2])
    elif len(p) >= 3 and p[0] == "DRIVER":
        drivers.setdefault(p[1], []).append(p[2])
    elif len(p) >= 3 and p[0] == "VERSIONSRC":
        versionsrc.setdefault(p[1], []).append(p[2])
    elif len(p) >= 3 and p[0] == "DUPSRC":
        dupsrc[p[1]] = int(p[2])

NATIVE_EXT = ("c", "cc", "cpp", "cxx", "rs", "go", "zig", "m", "mm")
NATIVE_TOOL = ("gcc", "g++", "clang", "cargo", "rustc", "go", "zig")
LOCKED = {"Cargo.lock", "go.sum", "yarn.lock", "package-lock.json", "poetry.lock"}
native = sum(ext.get(e, 0) for e in NATIVE_EXT)
rec = {
    "repo": repo, "image": img, "workspace": ws,
    "ext": ext, "tools": tools, "locks": locks, "vendor": vend,
        "compose": compose,
        "gpumark": gpumark,
    "native_sources": native,
    "native_toolchain": [t for t in tools if t in NATIVE_TOOL],
    "jvm_only": bool(ext.get("java", 0) or ext.get("kt", 0)) and native == 0,
    "fully_vendored": bool(vend) and bool(set(locks) & LOCKED),
    "probe_empty": not raw.strip(),
    # 每次都写：它每次都被量到。124 = timeout 杀的（我们的预算不够），
    # 其它非 0 = 容器自己的问题，0 = 容器正常退出。
    "probe_rc": int(os.environ.get("PRC") or 0),
}

# 探针没跑成 ⇒ 上面那些「事实」一个都不是量出来的，必须置 None 让路由走 UNKNOWN。
# 实测 2026-12-14：LOOM_PROBE_TIMEOUT=90 下 5 张里 4 张 rc=124，记录里是
# ext={} locks=[] vendor={} fully_vendored=False —— 没有一个是测量。而路由那侧
# 把 ext={} 读成「一个源文件都没有」(REJECT)、把 fully_vendored=False 读成
# 「不是完全 vendored」(OK)：**一次失败的探测同时制造误拒和误过**，两个方向都看不出来。
# 键保留不删 —— u_any_source_nonzero 的守卫判的是 `is None`。
# 这和下面 versionsrc 那几行是同一条原则：只在量到时才写值。
if rec["probe_empty"] or rec["probe_rc"] != 0:
    for _k in ("ext", "tools", "locks", "vendor", "compose", "gpumark",
               "native_sources", "native_toolchain", "jvm_only", "fully_vendored"):
        rec[_k] = None
# 同样「只在量到时才写键」：一个包装文件都没有 ⇒ 键不在 ⇒ 路由器走 UNKNOWN。
# 写成空 dict 会被读成「量过了，没有 git 派生的版本号」—— 那是两回事。
# stderr 尾部，非空才写（空的时候写个空串会被读成「量过了，没有报错」）。
if (os.environ.get("PERR") or "").strip():
    rec["probe_err"] = os.environ["PERR"].strip()[:300]
if versionsrc:
    rec["versionsrc"] = versionsrc
# 同样「只在量到时才写键」。注意 files=0 **要**写出来 —— 那是「哈希了 0 个」，
# 和「键不在」（探针根本没跑这一段）是两回事。
if dupsrc:
    rec["dupsrc"] = dupsrc
# 新量的四组事实，**只在量到时才写键** —— 和下面 eras 那几个键同一个规矩：
# 键不在 ⇒ 路由器走 UNKNOWN；写成空 dict / 0 会被读成「量到了，而且是零」。
#
# 2026-12-13：上一版把这四组解析进了局部变量**然后再也没写出去**。
# 语法通过、10 条单测全绿、在 11 张真镜像上**三组字段一个都没出现**。
# 容器那头是对的（手工在 rake 镜像里跑同一段，得到 `CACHE ruby_src 38` / `DEPS declared 0`，
# 后者还和审查实测的「rake 声明 0 条运行期依赖」一致）—— 漏的是采集到输出之间这一段。
# 那 10 条守卫测的是**消费侧**（route_material 的判据函数吃合成 dict），
# 没有一条测**生产侧**真的把键写出来了。所以单测绿 ≠ 这条链通。
if cache:
    rec["cache"] = cache
if checkers:
    rec["checkers"] = checkers
if drivers:
    rec["drivers"] = drivers
if declared is not None:
    rec["declared"] = declared
# 交付窗口：从镜像 label 读，不是从容器里探。缺了就不写这几个键 ——
# 路由器那边「键不在」走 UNKNOWN，而不是当成 0（0 会被误读成「没有历史」）。
try:
    _L = json.loads(os.environ.get("LBL") or "null") or {}
except Exception:
    _L = {}
# 仓名从 label 取，不要从镜像名解析：镜像名的 b2-<hash>- 前缀和 -fh8-N 后缀是
# 我们编的，label 是作者写的。少了这一个字段，路由器按仓聚合时同一个仓会在
# 两种拼法下算成两个（实测 97 个仓 vs label 口径的 89 个）。
for _k, _dst in (("org.opencontainers.image.source", "source"),
                 ("repo2env.window.eras_total", "eras_total"),
                 ("repo2env.window.eras_covered", "eras_covered"),
                 ("repo2env.window.months", "window_months")):
    _v = _L.get(_k)
    if _v not in (None, ""):
        try:
            rec[_dst] = int(_v)
        except (TypeError, ValueError):
            rec[_dst] = _v
open(out, "a").write(json.dumps(rec, ensure_ascii=False) + "\n")
print("%-34s native=%-6s 工具链=%-22s jvm_only=%-5s vendored=%s%s"
      % (repo, native, ",".join(rec["native_toolchain"]) or "-", rec["jvm_only"],
         rec["fully_vendored"], "  ⚠探针无输出" if rec["probe_empty"] else ""))
PY
done
echo "写到 $OUT"
