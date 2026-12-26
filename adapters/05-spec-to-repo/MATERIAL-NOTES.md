# 什么样的超集镜像适合这一类（05-spec-to-repo）

引擎只交给一条线**一个超集镜像的 id**（`docs/MATERIAL.md`）。这一类的判据是**上游自己的测试套件**，
所以原料好不好，几乎等于**那套测试好不好**。下面全部在容器里实测，`--network none`，以非 root 身份，
先把工作区拷到临时目录再动手。**镜像里的事实只在镜像里量**。

## 必须量的六件事

| 要判断 | 怎么量 | 过线标准 |
|---|---|---|
| 套件规模 | `python -m pytest --collect-only -q 2>&1 \| tail -3` | 节点数 ≥ 80（`quality.toml` 的 `min_frozen_total`）。上游每题测试数 p25 62 / 中位 133 / p75 298，范围 2–2182：主体带是 50–2000，两端要单独说明 |
| 分散度 | `--collect-only -q \| sed 's/\[.*//' \| sort -u \| wc -l`（去参数化的函数数）；再按节点数算最大单函数占比 | 最大单函数占比 ≤ 0.2；一个函数背几百条参数化的套件直接放弃 |
| 跨模块 | `--collect-only -q \| cut -d: -f1 \| sort \| uniq -c` 对照 `find <pkg> -name '*.py' \| wc -l` | 节点要散在多个测试文件、打到多个实现模块；**分数能压在一个模块上的不要** |
| 被测私有面 | `grep -rnE "patch(\.object)?\(|monkeypatch\.setattr|from .* import _|\._[a-z]" tests/` | 要有量：这是这一类最强的难度杠杆（`CARD.md` 杠杆 1） |
| 离线三次一致 | `python -m pytest -q` 连跑 3 次，记耗时与逐条结果 | 三次一致的节点数仍 ≥ 80；总耗时够一轮判分（2000 条以上先算墙钟） |
| 打包可装 | `sed -n '1,40p' pyproject.toml setup.cfg setup.py 2>/dev/null`；`grep -A5 build-system pyproject.toml` | 后端必须能离线装（后端 wheel 在镜像里或能补进去） |

## 必须查的四个否决项

```bash
# 1 本库自己装在环境里吗？卸不干净就放弃（空解会满分，而且会遮住候选代码）
pip show <dist>; python -c "import <top>; print(<top>.__file__)"; find / -xdev -name "<dist>*.whl" -o -name "<dist>*.dist-info"
# 2 在构建后端 / pip vendoring 闭包里吗？抽掉它会把判据自己弄坏
ls "$(python -c 'import pip._vendor,os;print(os.path.dirname(pip._vendor.__file__))')"
grep -rl "<top>" "$(python -c 'import setuptools,os;print(os.path.dirname(setuptools.__file__))')/_vendor" | head
# 3 版本号从 VCS 来吗？判据工作区没有 .git，要钉 pretend-version（SUPERDOC §2.5）
grep -nE "setuptools_scm|hatch-vcs|pbr|pdm-backend|version_file|dynamic" pyproject.toml setup.cfg setup.py 2>/dev/null
# 4 测试要网络 / 外部服务 / 凭据 / 硬件吗？
grep -rniE "socket|requests\.|http://|urlopen|localhost:|postgres|redis|boto3|docker|AWS_|_TOKEN|_SECRET|cuda" tests/ | wc -l
```

另外两条扫描：**测试树能不能按目录粒度整棵删**（`ls tests/`；测试与实现交错在同一源码目录的放弃 —— 删不干净，
候选留下的原测试会被当成他的产物参与收集）；**行为是不是靠大数据表**（`find <pkg> -size +200k | head`，
时区表、拼音表一类放弃，规格写不下）。

## 直接放弃的原料

- 与 NL2Repo 官方 104 题撞题，以及它们的 fork、改名、vendored 副本。
- 本库装在环境里且卸不干净（卸掉会带走测试工具链）；或同源副本 vendored 进了别的依赖。
- 在构建后端闭包里（`pathspec`、`pluggy`、`packaging` 一类）或是测试工具链的传递依赖。
- 节点数 < 80、或分数压在 1–2 个函数 / 1 个模块上。
- 核心逻辑完全由公开规范 / RFC 决定（模型凭记忆就能写对，见 `CARD.md` 杠杆 5）。
- 测试需要外网、外部服务、真凭据、硬件；或三次跑不一致的比例已经超过 5%（剔除上限）。
- 带 C / Rust 扩展且在超集镜像里离线构建不出来（上游 102/104 是纯 Python，非纯 Python 要先自证离线可构建）。

**量完就写进 `candidate.json`**：节点数、函数数、最大单函数占比、按模块分布、触及私有名的节点数、三次一致数、
判分一轮墙钟、打包后端与装包 argv、否决项逐条结论。脚本留在 `work/meas/`，复核方会重跑 —— 跑不出来的数字按伪造处理。
