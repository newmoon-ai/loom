# 06-refactor 的原料笔记：什么样的超集镜像能出重构题

统一输入只有一个超集镜像 id（`docs/MATERIAL.md`）。这一类对原料的要求比别的类窄，要同时满足四条：
**多模块**、有**真实耦合**（最好带环或横切）、有**可观察的边界**（公开 API / CLI / 服务端点）、
有**跑得起来且稳定的上游测试套件**。下面七步是候选阶段「看清仓库」那一步的「收不收」分流；精确的图测量是作者 `meas/` 下脚本的事（见 `../CARD.md` 难度杠杆）。

```bash
S=loom-src/<repo_id>:v1                 # bash $CODE/tools/load_superset.sh <repo_id> 先载入
D() { docker run --rm --network none "$S" bash -lc "$1"; }

# 0 仓库在哪、什么语言、上游测试怎么跑（下面的 $W 就是这里的 workdir）
D 'python3 -c "import json;m=json.load(open(\"/repo2env/manifest.json\"));
print(m[\"workdir\"],m[\"languages\"],m[\"test_cmd\"],m[\"test_runner\"])"'
# 1 多模块、规模（非测试源文件 < ~80 或顶层只有一个包 → 放弃）
D 'cd $W && ls -d */ && find . -name "*.py" -not -path "*/test*" | wc -l'   # 换成 *.go / *.rs / *.java

# 2 耦合密度的廉价代理：谁被 import 得最多。环与横切符号要用 meas/cycles.py、meas/crosscut.py 实测
D 'cd $W && grep -rhoE "^ *(from|import) +[A-Za-z_][A-Za-z0-9_.]*" --include=*.py . \
     | awk "{print \$2}" | cut -d. -f1 | sort | uniq -c | sort -rn | head -15'

# 3 可观察的公开面（全空 → 行为保持测试没地方站 → 放弃）
D 'cd $W && grep -rn "__all__" --include=*.py . | head
   grep -rnE "console_scripts|\[project.scripts\]|entry_points" pyproject.toml setup.cfg setup.py 2>/dev/null; ls bin cmd 2>/dev/null'
# 4 上游测试跑得起来、而且两遍一致吗（行为保持测试的唯一可信来源）
D 'cd $W && timeout 1800 <test_cmd> 2>&1 | tail -20'      # 跑两遍，比对通过清单

# 5 结构检查要用的工具和离线缓存在不在（缺就判不出分，见 SUPERDOC §1 第 5 条）
D 'command -v python3 go cargo javac jdeps gcc cpp node nm; ls /go/pkg/mod /root/.cargo/registry /opt/wheels 2>/dev/null | head
   cd $W && (go build ./... || cargo build --offline || true) 2>&1 | tail -5'
# 6 泄漏源：git 历史和写出「目标结构」的文字（命中要么删、要么换考点、要么放弃）
D 'cd $W && git log --oneline | head -5; git tag | tail -5
   grep -rniE "refactor|split .* into|move .* out of|extract .* (module|package)|decouple|architecture" \
     --include=*.md --include=CHANGELOG* --include=TODO* . | head -30'
# 7 dedup 子类专用：规范化函数体后哈希，同构簇 >1 的就是重复实现候选
D 'cd $W && python3 - <<PY
import ast, collections, hashlib, os
c = collections.defaultdict(list)
for r, _, fs in sorted(os.walk(".")):
    for f in sorted(x for x in fs if x.endswith(".py")):
        p = os.path.join(r, f)
        try: t = ast.parse(open(p).read())
        except Exception: continue
        for n in ast.walk(t):
            if isinstance(n, ast.FunctionDef) and len(n.body) > 4:
                k = ast.dump(n, annotate_fields=False).encode()
                c[hashlib.sha1(k).hexdigest()[:12]].append(p + "::" + n.name)
print("\n".join("%d %s" % (len(v), v[:4]) for v in c.values() if len(v) > 1))
PY'
```

## 直接放弃（判 `UNSUITABLE`，一轮成本；硬做的成本是一道废题）

- 单文件 / 单包 / 全在一两个文件里：没有边界可判。
- 第 2 步显示无环、无横切：`behavior-only` 臂（只挪文件改名）会拿满分。
- 第 3 步全空：行为保持测试只能 import 内部路径，而内部路径正是要改的东西，判据自相矛盾。
- 第 4 步跑不起来、两遍不一致、或要网络 / 外部服务 / 硬件。
- 第 5 步缺工具链或缺离线缓存：Go / Rust / Java / C 的结构检查靠构建产物，缺了四条臂全 `invalid`。
- 第 6 步发现上游后来真做过这个拆分，或文档写出了目标结构：可推断性红线。
- 语言里没有工具链看得见的边界（纯脚本堆，无包 / crate / module 概念）。
- 结构性质只能用文件名、目录名、行数、圈复杂度表达。
