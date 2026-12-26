#!/usr/bin/env python3
"""make_brief.py <repo_id> <line_id>: print BRIEF.md for a line from the inventory and the superset records."""
import glob
import json
import os
import sys
import tarfile

P = os.environ["P"]
INV = os.environ.get("LOOM_INVENTORY", os.path.join(P, "inventory.json"))  # repo2env records for the pool
rid, lid = sys.argv[1], sys.argv[2]
inv = {r["repo"]: r for r in json.load(open(INV))} if os.path.exists(INV) else {}
row = inv.get(rid, {})
if os.environ.get("LOOM_BATCH")=="P19-checkpoint":  # P19 brief
    import runpy
    from pathlib import Path
    info=runpy.run_path(str(Path(__file__).with_name("p19_input.py")))["check"](Path(P)/"lines"/lid)
    print(f"# {lid}  {info['pipeline']}")
    print(f"| 上游 | {rid} @ {info['commit']} |")
    print(f"| 超集镜像 id | `{info['config_digest']}` |")
    print(f"| 原料来源 | {info['docker']} |")
    print(f"| 原料归档 SHA-256 | {info['archive_sha256']} |")
    print(f"| 仅供合成的本地手册 | {P}/superset/{rid}/HANDBOOK.md |")
    print("本地检查点，仅用于改造题目。自行设计并实测验证。")
    sys.exit(0)
material_prefix = glob.escape(os.path.join(P, "superset", rid))
tars = glob.glob(os.path.join(material_prefix, "*", "images", "sha256-*", "image.tar.gz"))
spec = {}
for ev in glob.glob(os.path.join(material_prefix, "*", "records", "evidence-bundle.tar.gz")):
    try:
        with tarfile.open(ev) as t:
            spec = json.load(t.extractfile("contracts/spec.json"))
    except Exception:
        pass
repo = spec.get("repo", {})
url, commit = repo.get("url", ""), repo.get("commit", "")
owner_repo = url.replace("https://github.com/", "").strip("/")
iid = "%s.%s" % (owner_repo.lower().replace("/", "__"), commit[:7]) if owner_repo and commit else "?"
# 探针命令要**整条**打出来，带上探针 id。原先只取 command 数组的最后一个元素：
# 对 ['bash','-lc','GOFLAGS=… go test ./...'] 还行，对 ['go','test','./...'] 就只剩 `./...`，
# 作者看到的是一行废话；而带 heredoc 的那条会把整段脚本糊进 BRIEF。
# repo2env 自己的机器校验探针（runtime_manifest_*）对出题没用，过滤掉。
_probes = []
for p in spec.get("probes", []):
    pid = p.get("id") or "?"
    if pid.startswith("runtime_manifest"):
        continue
    cmd = p.get("command")
    cmd = " ".join(cmd) if isinstance(cmd, list) else str(cmd or "")
    cmd = " ".join(cmd.split())                      # 折掉换行和连续空白
    _probes.append("%-28s %s" % (pid, cmd[:200]))
probes = _probes[:6]

# repo2env 当初量到的套件规模。**这是它量的，不是我们量的** —— 但先摆在作者面前，
# 能省掉一整轮「这个仓到底够不够大」的自行发现：实测有 8 条线烧掉 8 小时才得出
# 「上游套件只有 26 个节点、本类硬门 80」这种结论。预筛的口径见 tools/prescreen.py。
suite = ""
for ev in glob.glob(os.path.join(material_prefix, "*", "records", "evidence-bundle.tar.gz")):
    try:
        with tarfile.open(ev) as t:
            fm = json.load(t.extractfile("post-stage/final-measurement.json"))
        best = None
        for pr in (fm.get("per_probe") or []):
            if not isinstance(pr, dict) or pr.get("kind") not in ("official_test", "ci_subset"):
                continue
            n = pr.get("tests_total") or 0
            if n and (best is None or n > best[1]):
                best = (pr.get("id"), n, pr.get("tests_passed"), pr.get("status"))
        if best:
            suite = "`%s` 通过 %s / 共 %s（%s）" % (best[0], best[2], best[1], best[3])
        elif fm.get("valid") is None:
            suite = "**repo2env 没有留下有效测量**（valid=null）——这个仓的规模要你自己在镜像里量"
        break
    except Exception:
        pass
# 统一输入就是这一个超集镜像（docs/MATERIAL.md）。把它的 id 也打出来：id 是不可变摘要，
# 候选的 material.superset_id 和交付包的 IMAGE.json.derived_from 都要能和它对上。
sup_id = ""
for ev in glob.glob(os.path.join(material_prefix, "*", "images", "sha256-*", "sealed.json")):
    try:
        sup_id = json.load(open(ev)).get("config_digest", "")
        break
    except Exception:
        pass
if not sup_id and tars:
    sup_id = "(载入后用 docker image inspect 取；sealed.json 里没有 config_digest)"
# 2026-12-14（issue #160）：`superset/` 这个目录整个不存在 ⇒ 上面两条路都必空，
# 而原先的兜底写成 `if not sup_id and tars:` —— **tars 也空时它不触发**，于是
# 打印一个空串，紧挨着「统一输入就是它」那句断言。10/10 条线都是这样。
#
# 池清单里一直有它：`inventory.json` 的 `id` 字段就是超集镜像 id
# （实测 `sha256:c74e97bb9f28…`）。脚本原先读的是 `bytes`/`score`/`perfect`，
# 那三个键在清单里一个都不存在。
if not sup_id:
    sup_id = row.get("id") or ""
    if sup_id:
        sup_id = "%s（按池清单 inventory.json）" % sup_id
# 还是空就**响亮地说出来**，不要留一个空格子在「统一输入就是它」旁边。
if not sup_id:
    sup_id = "**取不到** —— sealed.json、归档、池清单三处都没有；不要拿这一行当锚点"

# 归档大小**以盘上的文件为准**，不要只信清单：清单读不到时原先会打印「0.00 GB 压缩」，
# 一个 0 字节的归档在作者眼里就是「这个原料是空的」。量得到就量，量不到就说量不到。
if tars:
    try:
        arch_size = "%.2f GB" % (os.path.getsize(tars[0]) / 1e9)
    except OSError:
        arch_size = "大小读不到"
elif row.get("bytes"):
    arch_size = "%.2f GB（按池清单）" % (row["bytes"] / 1e9)
elif row.get("archive_sha256"):
    # 清单里没有 `bytes` 这个键（实测 0 命中），但有 `archive_sha256`。
    # 「盘上没有这个归档」和「这个原料是空的」是两件事 —— 作者按后者理解过
    # （`04-5.author-r1.txt line=128` 第一步就是去质疑原料）。
    arch_size = "本机没有归档文件；池清单记着它 %s" % row["archive_sha256"][:23]
else:
    arch_size = "**归档不在盘上，池清单里也没有它的摘要**"
score_txt = ("%s / %s" % (row.get("score"), row.get("perfect"))
             if row.get("score") is not None else "池清单里没有这一行的分数")
# 清单里确实有的质量信号是交付窗口，不是分数。它和分数**不是同一个量**，
# 所以另起一行写，不塞进 score_txt 冒充分数。
if row.get("eras_covered") is not None and row.get("eras_total") is not None:
    score_txt = "%s（交付窗口 %s/%s 纪元，%s 个月）" % (
        score_txt, row["eras_covered"], row["eras_total"], row.get("months", "?"))

# Quote paths as JSON so surrogate escapes cannot be confused with literal backslashes.
# Escape Markdown table and code delimiters inside the JSON string as well.
image_path = "MISSING"
if tars:
    image_path = json.dumps(tars[0]).replace("|", r"\u007c").replace("`", r"\u0060")

print("""# BRIEF · %s

| 项 | 值 |
|---|---|
| line_id | `%s` |
| repo_id | `%s` |
| 上游 | %s @ `%s` |
| 建议 instance_id | `%s`(以你核对过的 repository/commit 为准) |
| 超集镜像归档 | `%s`(%s 压缩，路径以 JSON 字符串显示) |
| **超集镜像 id** | `%s` ← **统一输入就是它**，候选与交付都要对上这个 id |
| 载入 | `bash $CODE/tools/load_superset.sh %s` → `loom-src/%s:v1` |
| repo2env 环境分 | %s(环境质量,不是题目难度) |
| **这批镜像的使用文档** | %s |
| **镜像内手册** | %s |
| **历史时代覆盖** | %s |
| repo2env 量到的权威套件 | %s |

repo2env 当初验证环境时跑过的命令(供参考,不一定是你要的构建方式):
%s

%s
> 上面两行是 **repo2env 建环境时**量的，不是你量的。它只用来让你少走弯路；
> 规模、分散度、剔除比例这些要卡的数字，**必须你自己在镜像里跑三次**，并把原始输出留证。
""" % (lid, lid, rid, url or "?", commit or "?", iid, image_path,
       # 超集底座的命名空间是**固定的** `loom-src/` —— 不是 $LOOM_ORG。
       # 2026-11-29：这里原先套了 $LOOM_ORG，于是 BRIEF 告诉作者去找
       # `<org>-src/<仓>:v1`，而 `load_superset.sh` 创建的是 `loom-src/<仓>:v1`。
       # 第一条车道上 LOOM_ORG 恰好是 `loom`，两边碰巧一样，所以一直没暴露；
       # 换成别的 org（接第二条车道时就是）作者会去找一个永远不存在的镜像。
       # 按 env.sh 的注释，$LOOM_ORG 是**题包任务镜像**的命名空间，底座不走它 ——
       # docker_gc.sh 的 5 处保护名单也都写死 `loom-src/*`，跟着 org 变会让 GC 误删底座。
       arch_size, sup_id, rid, rid.lower(),
       score_txt,
       # 有些镜像家族自带「拿到镜像怎么用」的文档，依赖放在哪、要哪些环境变量都写在里面
       # （2026-12-05 接 r2e-clean 那批时加：它的依赖在 `/repo2env/`（wheelhouse 等），
       #  靠 PIP_CONFIG_FILE / PIP_NO_BUILD_ISOLATION 这类变量指过去，不读文档会当成「环境坏了」）。
       (row.get("usage_doc") or "(这批镜像没带使用文档)"),
       # 有的镜像把手册**放在自己里面**（比 外部文档更准：它是按这张镜像生成的）。
       (row.get("usage_doc_in_image") or "(镜像里没有手册)"),
       # 时代覆盖是**能不能出历史时代的题**的唯一硬指标。
       #
       # 2026-12-05 我自己踩的：在 yuin__goldmark 里 checkout 到两年前的提交、断网 go build 成功，
       # 我因此以为「时代回滚可用」。查标签才发现它 `eras_total=12 / eras_covered=0` ——
       # 成功只是因为 **goldmark 零依赖**，缓存一个时代都没覆盖。
       # 在覆盖 0 的镜像上出历史时代的题，一定踩空。
       (row.get("era_coverage") or "(清单里没记；去读 /repo2env/HANDBOOK.md 第 6 节「覆盖边界」)"),
       suite or "(证据包里没有)",
       "\n".join("- `%s`" % p for p in probes) or "- (无)",
       ("> **开工第一件事：把上面那份使用文档读完。** 这批镜像把依赖放在约定好的位置\n"
        "> （比如 `/repo2env/` 下的 wheelhouse、离线 pip 配置），并靠环境变量指过去。\n"
        "> 不读文档就在镜像里乱试，很容易把「依赖在别处」当成「环境是坏的」，\n"
        "> 然后得出错误的 UNSUITABLE 结论。文档里写了哪些是必需的、哪些是可选的。\n"
        if row.get("usage_doc") else "")))
