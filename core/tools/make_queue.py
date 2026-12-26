#!/usr/bin/env python3
"""make_queue.py [> $P/queue.txt]: one entry per scanned repo, ordered by how strong the evidence is that it builds a
command-line program. Order is a priority, not a gate -- the candidate stage decides suitability, and a repo that
is never tried costs a task while a wrong start costs one round.

Tiers: A probes actually ran a built binary with arguments; B compiled language but the probe only ran tests
(123 of the 193 -- the weakest reason to skip, and it threw away real CLIs); C build system not recognised;
D name looks like a library or plugin. For each repo use the strongest tier, breaking revision ties by archive path.
Within a tier: higher repo2env env score first, then smaller image, then repo ID.
"""
import glob
import json
import os
import re
import tarfile

P = os.environ["P"]
# 清单不在类目录里，它是**全场共用**的一份，在 pbforge 仓根（$P 的上两级）。
# 2026-11-27 实测：这个脚本从类目录找它，FileNotFoundError，于是「队列」一直是空的 ——
# 而空队列看起来就像「料用完了」，所以这个 bug 会被误读成缺料（实际 193 里有 154 个没被用过）。
_inv_candidates = [
    os.path.join(P, "pb200_inventory.json"),
    os.path.join(os.path.dirname(os.path.dirname(P)), "pb200_inventory.json"),
    os.environ.get("LOOM_INVENTORY", ""),
]
_inv_path = next((x for x in _inv_candidates if x and os.path.exists(x)), None)
if not _inv_path:
    raise SystemExit("找不到 pb200_inventory.json，试过：" + " ".join(x for x in _inv_candidates if x))
inv = {r["repo"]: r for r in json.load(open(_inv_path))}
LIB = re.compile(r"^lib|lib$|[-_]lua$|plugin|[-_]sdk$|headers?$|bindings?$", re.I)
EXEC = re.compile(r"(^|[;&|]\s*)(\./|/\w[\w/]*/)?[\w.-]+\s+(--help|--version|-h\b|-V\b|version\b)|"
                  r"\./(build/)?[\w.-]+\s+-{1,2}\w")
archives = glob.glob(os.path.join(glob.escape(P), "superset", "*", "*", "records", "evidence-bundle.tar.gz"))
representatives = {}
for ev in archives:
    archive = os.path.relpath(ev, P)
    # The repo ID is the directory above the revision in the matched archive layout.
    repo = archive.split(os.sep)[-4]
    try:
        with tarfile.open(ev) as t:
            spec = json.load(t.extractfile("contracts/spec.json"))
    except Exception:
        spec = {}
    blob = " ; ".join(" ".join(p.get("command", [])) + " " + p.get("expected_signal", "")
                      for p in spec.get("probes", []))
    build = ("rust" if re.search(r"\bcargo\b", blob) else "go" if re.search(r"\bgo (build|test|install)\b", blob)
             else "cmake" if "cmake" in blob else "make" if re.search(r"\bmake\b", blob) else "?")
    name = repo.split("__")[-1]
    cli = bool(EXEC.search(blob)) or bool(re.search(r"\b(cli|command[- ]line|usage|stdout)\b", blob, re.I))
    tier = ("A" if (build != "?" and cli and not LIB.search(name)) else
            "D" if LIB.search(name) else "C" if build == "?" else "B")
    repo_spec = spec.get("repo")
    commit = repo_spec.get("commit") if isinstance(repo_spec, dict) else None
    revision = (tier, archive, build, commit)
    if repo not in representatives or revision[:2] < representatives[repo][:2]:
        representatives[repo] = revision

rows = []
for repo, (tier, archive, build, commit) in representatives.items():
    row = inv.get(repo, {})
    rows.append((tier, -(row.get("score") or 0), (row.get("bytes") or 0), repo, build, archive, commit))
rows.sort()
print(f"# Loom 开线队列: {len(archives)} 个输入修订，{len(rows)} 个唯一仓库，按证据强度排序(顺序是优先级,不是门槛)")
print("# A 探针跑过带参数的二进制 | B 编译型但探针只跑测试 | C 构建系统未识别 | D 名字像库")
cur = None
for tier, nsc, b, repo, build, archive, commit in rows:
    if tier != cur:
        cur = tier
        print("# ---- tier %s" % tier)
    # JSON escapes preserve surrogate-escaped filename bytes in a UTF-8-readable queue.
    source = f"archive={json.dumps(archive)}"
    if commit is not None:
        source += f" commit={json.dumps(commit)}"
    print(f"{repo:44s} # {tier} {build} {b / 1e9:.1f}GB env{-nsc} {source}")
