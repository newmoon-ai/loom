#!/bin/bash
# leakscan.sh <pkg_dir>
# Scan the cleanroom image for anything the solver must not see. Writes evidence/image.json and evidence/leakscan.json.
#  - image facts: id, layer count (must be 1), size, user, workdir;
#  - /workspace listing; the reference: path, owner, mode (0111/0511), sha256 in eval_clean_hashes;
#  - the strong check: sha256 of every regular file in the image vs every file of the upstream checkout in the
#    superset (/workspace there), minus the docs the task ships on purpose and trivial files;
#  - /repo2env present?, source-like files under /workspace, extra executable-only files, .git commit count.
set -u
# env.sh 在**引擎**里（core/tools/），不在本脚本的目录里。
# 2026-11-28（04/primes i4 审计发现）：原先写的是同目录的 env.sh，那个文件不存在 ——
# `.` 失败后脚本没有 set -e，于是继续用**调用方继承来的环境**跑，并且照样打 PASS。
# 报错只出现在闸门输出的第一行（`.../arms/env.sh: No such file or directory`），很容易被当成噪声。
# 直接跑这个脚本（不经 run_gates.sh）时，它会在没有 $P/$CODE/$ADAPTER 的情况下运行。
. "${LOOM_CORE:-$(dirname "$(readlink -f "$0")")/../../../core}/tools/env.sh"
PKG=$(readlink -f "$1")
# 证据写不写进题包：**默认不写**（2026-12-14，issue #161；核心版 2026-11-27 就这么改了，
# 这份副本没跟上 —— `grep -c WRITE_EV` 核心 6、这份 0）。
#
# 闸门是在封印之后跑的，所以每跑一次闸门就把封印弄坏，还会盖掉作者自己放在
# 同名文件里的逐类证据。实测（`04/review/COORD-NOTE.md:1394` A10）：作者 11:32 写的
# 正确 `evidence/image.json`（带 `tag_collision` / `tag_now_points_to`）在 11:40:36 被
# 引擎覆盖成外来 id，那两个键没了，而 `snap/i2/pkg/` 冻结的就是被污染那版 ——
# 交付件和它自己 README 的自述不一致。这是「仪器改了被测物」。
#
# 作者在封包阶段用 `--write-evidence` 显式要求写入；闸门不传，于是封印一直有效。
# 接口照核心版 `core/tools/leakscan.sh`，不另发明一套。
WRITE_EV=0; EVDIR=""
shift || true          # $1 是 pkg，已经读进 PKG 了
while [ $# -gt 0 ]; do
  case $1 in
    --write-evidence) WRITE_EV=1; shift ;;
    --evidence-dir) EVDIR=$2; WRITE_EV=1; shift 2 ;;
    *) shift ;;
  esac
done
[ -n "$EVDIR" ] || EVDIR="$PKG/evidence"
IID=$(ls "$PKG/tasks" | head -1); TD=$PKG/tasks/$IID
IMG=$LOOM_ORG/$(echo "$IID" | sed 's/__/_1776_/'):task_cleanroom_v6
SRC=$(grep -m1 -E '^FROM +loom-src/' "$TD/Dockerfile" | awk '{print $2}')
[ -n "$SRC" ] || { echo "Dockerfile has no 'FROM loom-src/...' line"; exit 2; }
W=$(mktemp -d /tmp/loom-leak-XXXXXX); trap 'rm -rf "$W"' EXIT
cat > "$W/hashes.py" <<'PY'
import hashlib, json, os, stat, sys
root = sys.argv[1]; skip = ("/proc", "/sys", "/dev", "/run", "/tmp/loom-scan")
CAP = 512 * 1024 * 1024
out, big = {}, []
for d, dirs, fs in os.walk(root):
    if d.startswith(skip):
        dirs[:] = []; continue
    for f in fs:
        p = os.path.join(d, f)
        try:
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode):
                continue
            if st.st_size > CAP:
                big.append([p, st.st_size]); continue
            h = hashlib.sha256(open(p, "rb").read()).hexdigest()
            out[p] = [h, st.st_size, oct(st.st_mode & 0o7777), st.st_uid]
        except Exception:
            pass
# a file too large to hash is REPORTED, never silently dropped: a leak the scan never looked at must be visible
json.dump({"files": out, "too_large": big}, open(sys.argv[2], "w"))
PY
C1=loom-${LINE_ID:-x}-leak-img-$$; C2=loom-${LINE_ID:-x}-leak-src-$$
docker run -d --name "$C1" --network none --entrypoint sleep "$IMG" infinity >/dev/null || exit 2
docker run -d --name "$C2" --network none --entrypoint sleep "$SRC" infinity >/dev/null || { docker rm -f "$C1"; exit 2; }
for c in "$C1" "$C2"; do docker exec "$c" mkdir -p /tmp/loom-scan; docker cp "$W/hashes.py" "$c:/tmp/loom-scan/hashes.py"; done
docker exec "$C1" python3 /tmp/loom-scan/hashes.py / /tmp/loom-scan/img.json
docker exec "$C2" python3 /tmp/loom-scan/hashes.py /workspace /tmp/loom-scan/src.json
docker cp "$C1:/tmp/loom-scan/img.json" "$W/img.json"; docker cp "$C2:/tmp/loom-scan/src.json" "$W/src.json"
docker exec "$C1" bash -c 'cd /workspace && git rev-list --count HEAD 2>/dev/null; git log --format=%s 2>/dev/null | head -3' > "$W/git.txt" 2>&1
# git 对象里的 blob 要按**内容哈希**扫，不能只扫文件。
# 2026-11-28（04/primes 审计实测）：镜像 `/workspace/.git` 的 Initial commit 把参考程序作为 blob 提交了，
# `git show HEAD:executable` 拿到**逐字节相同**的参考程序，作者用那些字节实测 `embed-ref` 213/213、
# `executable_matches_reference=true`；而 leakscan 报 `ref_copies=0` —— 因为 git 对象是压缩的，
# 文件哈希永远不会命中，而 docs_hashes/src_hashes 又都显式跳过了 `/.git/`。
# 只数提交次数、或按 `.repo2env` 这类名字匹配（1b 那条）都查不出它。
docker exec "$C1" bash -c '
  set -u
  for g in $(find / -xdev -name .git -maxdepth 6 -type d 2>/dev/null); do
    r=$(dirname "$g")
    git -C "$r" cat-file --batch-all-objects --batch-check="%(objectname) %(objecttype)" 2>/dev/null \
      | awk "\$2==\"blob\"{print \$1}" \
      | while read -r o; do
          printf "%s %s %s\n" "$(git -C "$r" cat-file blob "$o" 2>/dev/null | sha256sum | cut -d" " -f1)" "$r" "$o"
        done
  done' > "$W/gitblobs.txt" 2>/dev/null || : 
docker rm -f "$C1" "$C2" >/dev/null
docker image inspect "$IMG" > "$W/inspect.json"
# program name for the same-function scan: LOOM_PROG_NAME, else the line's candidate.json executable.name
NAME=${LOOM_PROG_NAME:-$("$LOOM_PY" -c 'import json,os; p=os.path.join(os.environ.get("LINE_DIR",""),"work/out/candidate.json"); print(json.load(open(p))["executable"]["name"] if os.path.exists(p) else "")' 2>/dev/null)}
# Red line 1 is about FUNCTION, not spelling: a library implementing the task's core algorithm under another name
# (libsodium for argon2, for instance) is just as much a free pass. Extra names, one per line, in
# <line_dir>/SAME-FUNCTION-NAMES; the author lists them from the candidate's survey and the auditor checks them.
EXTRA=$(cat "${LINE_DIR:-/nonexistent}/SAME-FUNCTION-NAMES" 2>/dev/null | tr -d ' \t' | grep -v '^#' | grep . | tr '\n' ',' )
export LOOM_LEAKSCAN_WRITE_EV="$WRITE_EV" LOOM_LEAKSCAN_EVDIR="$EVDIR"
"$LOOM_PY" - "$PKG" "$IID" "$IMG" "$W" "$NAME" "$EXTRA" <<'PY'
import json, os, re, sys, yaml
pkg, iid, img, w, name, extra = sys.argv[1:7]
td = os.path.join(pkg, "tasks", iid)
ins = json.load(open(os.path.join(w, "inspect.json")))[0]
_img = json.load(open(os.path.join(w, "img.json")))
_src = json.load(open(os.path.join(w, "src.json")))
imgf, srcf = _img["files"], _src["files"]
too_large = {"image": _img["too_large"], "source": _src["too_large"]}
hashes = set((yaml.safe_load(open(os.path.join(td, "task.yaml"))) or {}).get("eval_clean_hashes") or [])
ws = {p: v for p, v in imgf.items() if p.startswith("/workspace/")}
docs_hashes = {v[0] for p, v in ws.items() if "/.git/" not in p and p != "/workspace/executable"}
src_hashes = {}
FLOOR = 64   # a kats/*.shasum holding expected hashes can be tiny; only truly trivial files sit below this
for p, v in srcf.items():
    if "/.git/" in p or v[1] < FLOOR:
        continue
    src_hashes.setdefault(v[0], p)
hits, benign = [], []
lic = re.compile(r"(^|/)(LICEN[CS]E|COPYING|NOTICE|AUTHORS|CONTRIBUTORS|CHANGELOG|README)[^/]*$|\.(md|txt|rst)$", re.I)
for p, v in imgf.items():
    if p == "/workspace/executable" or v[0] not in src_hashes or v[0] in docs_hashes or v[1] < FLOOR:
        continue
    item = {"image_path": p, "source_path": src_hashes[v[0]], "bytes": v[1]}
    (benign if lic.search(src_hashes[v[0]]) else hits).append(item)
ref = imgf.get("/workspace/executable")
ref_copies = [p for p, v in imgf.items() if v[0] in hashes and p != "/workspace/executable"]
# git blob 的内容哈希（见上面那段注释：压缩过的对象文件哈希永远不命中）
git_ref_blobs = []
_gb = os.path.join(w, "gitblobs.txt")
if os.path.exists(_gb):
    for _l in open(_gb):
        _f = _l.split()
        if len(_f) >= 3 and _f[0] in hashes:
            git_ref_blobs.append({"sha256": _f[0], "repo": _f[1], "object": _f[2]})
exec_only = [p for p, v in imgf.items() if v[2] in ("0o111", "0o511", "0o711", "0o110", "0o100") and p != "/workspace/executable"]
src_like = [p for p in ws if re.search(r"\.(c|h|cc|cpp|cxx|hpp|rs|go|java|zig|hs|ml)$", p) and "/.git/" not in p]
# a ready-made implementation of the same program (SUPERDOC red line 1, D11): same-named commands outside
# /workspace, lib<name>*.so*/.a, a python package <name>, a cargo crate <name>-<ver>, a Go module path ending in /<name>@
same = []
names = [x for x in [name.lower()] + [e.lower() for e in extra.split(",")] if x]
pats = []
for n in {re.escape(x) for x in names}:
    pats += [re.compile(r"/(s?bin|libexec)/%s(\.\w+)?$" % n), re.compile(r"/lib%s([._-][^/]*)?\.(so(\.[0-9.]+)?|a)$" % n),
             re.compile(r"/(site|dist)-packages/%s([_-][^/]*)?/" % n), re.compile(r"/registry/src/[^/]+/%s-[0-9][^/]*/" % n),
             re.compile(r"/pkg/mod/.*/%s@[^/]+/" % n)]
if pats:
    for p, v in imgf.items():
        pl = p.lower()
        if pl.startswith("/workspace/"):
            continue
        if any(rx.search(pl) for rx in pats):
            same.append(p)
git = open(os.path.join(w, "git.txt")).read().split("\n")
image = {"image": img, "id": ins["Id"], "layers": len(ins["RootFS"]["Layers"]), "size": ins["Size"],
         "user": ins["Config"].get("User") or "root", "workdir": ins["Config"].get("WorkingDir"),
         "reference": {"path": "/workspace/executable", "present": ref is not None,
                       "sha256": ref[0] if ref else None, "mode": ref[2] if ref else None, "uid": ref[3] if ref else None,
                       "in_eval_clean_hashes": bool(ref and ref[0] in hashes)},
         "workspace_files": sorted(p for p in ws if "/.git/" not in p), "git_commits": git[0].strip() if git else None}
leak = {"source_hash_hits": hits[:200], "n_source_hash_hits": len(hits), "benign_doc_license_hits": benign[:50],
        "reference_copies": ref_copies, "git_reference_blobs": git_ref_blobs, "same_function_names": names, "same_function_hits": sorted(same)[:100],
        "execute_only_files": exec_only, "source_like_in_workspace": src_like,
        "repo2env_present": any(p.startswith("/repo2env/") for p in imgf),
        "n_image_files": len(imgf), "n_source_files_compared": len(src_hashes), "source_floor_bytes": FLOOR,
        "too_large_unhashed": too_large}
# 同功能扫描**有没有真跑**，和「跑了没命中」是两件事。
# 2026-11-28（04/primes i4 审计指出）：闸门打印的是 `same_function(?)=0` ——
# 那个 `?` 是「名字列表为空」，于是 `len(same)` 必然是 0，而 `ok` 把它当成通过了。
# 这和「一条臂都没跑起来却判 PASS」是同一个形状（run_arms.py 吃过一次）：
# **没量到不是通过。** 名字从 LOOM_PROG_NAME / candidate.json 的 executable.name
# 以及 <line_dir>/SAME-FUNCTION-NAMES 来；一个都没有就说明这条红线没有被检查过。
leak["same_function_scanned"] = bool(names)
if not names:
    leak["same_function_note"] = (
        "没有名字可扫 —— 这条红线没被检查过，不是通过。"
        "名字来源：LOOM_PROG_NAME、work/out/candidate.json 的 executable.name、"
        "以及 <line_dir>/SAME-FUNCTION-NAMES（作者从候选阶段的同功能调查里列，审计方核）。")
ok = (not too_large["image"] and not too_large["source"] and image["layers"] == 1 and image["reference"]["present"] and image["reference"]["in_eval_clean_hashes"]
      and image["reference"]["mode"] in ("0o111", "0o511") and image["reference"]["uid"] == 0
      and not hits and not ref_copies and not git_ref_blobs and not exec_only and not src_like and not leak["repo2env_present"] and not same
      and bool(names))
leak["verdict"] = "PASS" if ok else "FAIL"
# 只有显式要求时才写进题包（见文件头那段）。不写的时候**要说出来** ——
# 否则「没写」和「写了但内容是空的」在调用方眼里一样。
if os.environ.get("LOOM_LEAKSCAN_WRITE_EV") == "1":
    ev = os.environ.get("LOOM_LEAKSCAN_EVDIR") or os.path.join(pkg, "evidence")
    os.makedirs(ev, exist_ok=True)
    json.dump(image, open(os.path.join(ev, "image.json"), "w"), indent=1)
    json.dump(leak, open(os.path.join(ev, "leakscan.json"), "w"), indent=1)
    print("[leakscan] 证据已写入 %s（--write-evidence）" % ev)
else:
    print("[leakscan] 没有往题包里写证据（默认不写；要写就传 --write-evidence）")
print("unhashed=%d/%d layers=%d ref=%s mode=%s source_hits=%d ref_copies=%d git_ref_blobs=%d exec_only=%d src_like=%d repo2env=%s "
      "same_function(%s)=%d -> %s" % (
          len(too_large["image"]), len(too_large["source"]), image["layers"], image["reference"]["present"],
          image["reference"]["mode"], len(hits), len(ref_copies), len(git_ref_blobs), len(exec_only), len(src_like),
          leak["repo2env_present"],
          ",".join(names) if names else "NOT-SCANNED：没有名字可扫，这不是通过",
          len(same), leak["verdict"]))
# 规范末行。十个 adapter 的 pass_re 都是 `^LEAKSCAN PASS`，另外九个用 core/tools/leakscan.sh
# （它第 285 行就打这一行），只有 04 用自己这份，而它从来只打 `-> PASS`。
# 后果（2026-11-29 实测）：38 个实现轮 leak=FAIL 38/38、0 次 PASS —— leakscan 自己说 PASS，闸门记 FAIL，
# 而 leak 是必过闸门，于是 04 整类永远判不出 READY，交付门一次都没被引擎跑过。
print("LEAKSCAN " + leak["verdict"])   # verdict 只会是 PASS / FAIL（见上面 leak["verdict"] 的赋值）
PY
