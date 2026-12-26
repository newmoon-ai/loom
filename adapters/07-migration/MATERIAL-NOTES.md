# 07-migration 的原料笔记：什么样的超集镜像能出迁移题

给挑原料的人和候选作者第一轮用。判定标准与门槛在 `CARD.md` / `docs/SUPERDOC.md`，这里只讲**怎么看一眼就知道能不能做**。
统一输入只有一个超集镜像的 id（`docs/MATERIAL.md`），所以下面全部是**镜像里的命令**，都在 `--network none` 的容器里跑。

## 要同时具备四样东西

1. **依赖声明文件**（`requirements.txt` / `pyproject.toml` / `go.mod`+`go.sum` / `Cargo.toml`+`Cargo.lock` /
   `package.json`+lock / `pom.xml` / `build.gradle`）。没有依赖声明，就没有**切换表面**（SUPERDOC §3.1），
   改了也不改变加载什么 —— 这是最常见的直接放弃原因。
2. **新旧两个版本都能拿到**：旧的已装在用，新的已装或能从镜像内缓存离线装上。
3. **能离线跑的测试套件**（`/repo2env/manifest.json` 的 `test_cmd`）。契约集的期望值要在镜像里跑
   **迁移前**的代码实测出来，没有可跑的套件就没有基准。
4. **这个依赖在仓里有自定封装**：一层自己的 client / wrapper / 配置映射，而不是到处散着直接调。
   得分点要压在这层封装上（本仓自己的用法不在任何公开迁移指南里）。

## 怎么查镜像里有哪些版本可用

```bash
D="docker run --rm --network none <超集 id>"
# Python：已装的全部发行版 + 版本
$D python3 -c "import importlib.metadata as m;print(sorted((d.metadata['Name'],d.version) for d in m.distributions()))"
$D sh -c 'ls /opt/wheels /wheelhouse 2>/dev/null; pip cache dir; find / -xdev -name "*.whl" | head -50'
# Node / Go / Rust / JVM：已解析的图 + 本地缓存
$D sh -c 'npm ls --depth=0 2>/dev/null; ls "$(npm config get cache)"/_cacache 2>/dev/null'
$D sh -c 'go list -m all 2>/dev/null | head; ls "$(go env GOMODCACHE)"/cache/download 2>/dev/null'
$D sh -c 'cargo tree 2>/dev/null | head; ls ~/.cargo/registry/cache/*/ 2>/dev/null | head'
$D sh -c 'ls ~/.m2/repository 2>/dev/null; ls /usr/lib/jvm 2>/dev/null'
# 原生库 / 系统包 / 多运行时
$D sh -c 'ldconfig -p | grep -i <lib>; dpkg -l | grep -i <pkg>; ls /var/cache/apt/archives/*.deb | head'
$D sh -c 'ls /usr/bin/python3.* /usr/local/bin/python3.* 2>/dev/null; update-alternatives --list python3 2>/dev/null'
```

## 怎么判断「离线能不能装上目标版本」

```bash
$D sh -c 'getent hosts pypi.org; echo rc=$?'            # 必须失败，先证明真的断网
$D pip install --no-index --find-links=/opt/wheels --dry-run '<pkg>==3.*'
$D sh -c 'cd /src && GOFLAGS=-mod=mod GOPROXY=off GONOSUMDB="*" go build ./...'
$D sh -c 'cd /src && cargo build --offline'
$D sh -c 'cd /src && npm ci --offline'
$D sh -c 'apt-get install -s --no-download <pkg>'
```

三条纪律：**别用带代理的容器**（出口代理会假接受 TCP，「连上了吗」不是可靠判据，`--network none` 才是）；
`--dry-run` / `-s` 过了还要真装一次看拿到的是哪个版本；**同一组命令要在派生出的任务镜像上再跑一遍** ——
派生时删 `/repo2env` 顺手删掉 wheelhouse / module cache，是这一类最常见的废题方式。

## 直接放弃

- **没有依赖声明文件**（纯脚本仓、依赖全靠系统包）→ 没有切换表面。
- **依赖整个 vendor 进源码树、没有包管理器** → 没有「加载来源」可判，P1 无从归属。
- **目标版本只能联网装**（镜像内缓存里没有，仓库源也取不到）。
- **只有一个版本可得，且和源码声明的一致** → 没有「换」可做。
- **新旧同顶层名、同版本、同文件哈希** → 三类探针都不可实现。
- **核心依赖是 libc 或编译器自身**；或依赖只被构建期用、运行期根本不加载。
- **测试套件要网络 / 外部服务 / 硬件 / GPU**，或离线跑不起来。
- **超集钉在迁移之后的提交上**且摆不出迁移前的状态（锁文件已经是新版本、代码已经是新写法）。
- **`runtime` 子类型**：镜像里只有一套运行时 → 做不了。
