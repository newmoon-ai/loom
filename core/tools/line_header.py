#!/usr/bin/env python3
"""line_header.py <line_id>: the fixed header every round input starts with (paths and environment).

Category- and host-agnostic: the spec document and the official evaluator are named by the adapter, the docker
socket and container prefix by loom.env. Nothing internal is written into this file.
"""
import os
import subprocess
import sys

P = os.environ["P"]
A = os.environ["LOOM_ADAPTER"]
lid = sys.argv[1]
L = os.path.join(P, "lines", lid)
rf = os.path.join(L, "REPO_ID")
rid = open(rf).read().strip() if os.path.exists(rf) else "?"


if os.environ.get('LOOM_BATCH')=='P19-checkpoint':
    print('P19 / '+lid+' / '+rid)
    print('Read the intake and current workspace agreement. Only operate in this line at '+L)
    print('The campaign is local-only. Source, solver and reviewer evidence stay separate.')
    sys.exit(0)


def ad(key, default=""):  # empty means the manifest said nothing; callers below require real values
    try:
        out = subprocess.run([os.environ.get("LOOM_PY", "python3"),
                              os.path.join(os.environ["CODE"], "tools", "adapter.py"), "get", key],
                             capture_output=True, text=True).stdout.strip()
        return out or default
    except Exception:
        return default


# 没写 SUPERDOC 的类别，权威输入就是类卡（共用规格在 docs/ 里，基础提示词会指过去）
superdoc = os.path.join(A, ad("prompts.superdoc") or ad("prompts.card") or "CARD.md")
cand = ad("artifact.candidate")
pkg = ad("artifact.package")
print("""# 线 `%s`(repo `%s`)

- 线目录 `%s`;作者工作目录 `%s/work`,候选产物 `work/%s`,任务包 `work/%s`;复核/审计写 `%s/review/`。
- 环境变量已设好:`P=%s`、`DOCKER_HOST=%s`(只用这个 docker)、`LINE_DIR`、`LINE_ID`、`REPO_ID`、`ADAPTER`。
- 共用文档:`$DOCS/`(FORMAT.md 交付格式与判分契约、CATEGORIES.md 十类定稿、MATERIAL.md 原料契约、STAGES.md 工作流)。
- 规格(全文必读):`%s`。本类的闸门与模板都在 `$ADAPTER/` 下:`gate/`、`arms/`、`grade/`、`env/`、`delivery/`。
- 无外网。容器一律 `--network none`,名字前缀 `%s-%s-`,用完删。""" % (
    lid, rid, L, L, cand, pkg, L, P, os.environ.get("DOCKER_HOST", ""),
    superdoc, os.environ.get("LOOM_CPREFIX", "loom"), lid))
