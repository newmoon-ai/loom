#!/bin/bash
# run_branch.sh <pkg_dir> <branch|all> [runs=3]
# Run a test branch against the REFERENCE program the way the evaluator runs a branch: fresh container from the
# cleanroom image, branch files copied into /workspace, ./eval/run.sh, read eval/results.xml.
# (In the cleanroom image /workspace/executable IS the reference, so this is the gold arm without a compile step.)
# Writes <pkg>/evidence/gold-runs/<branch>/run<i>.xml and updates <pkg>/evidence/determinism.json.
set -u

usage() {
  echo "Usage: run_branch.sh <pkg_dir> <branch|all> [runs=3]"
  echo "       run_branch.sh --read-report <report.xml>"
}

# Both entry points read reports in an isolated interpreter from this checkout.
read_reports() {
  exec "${LOOM_PY:-python3}" -I -S - "$0" "$@" <<'PY'
import json
import os
from pathlib import Path
import sys

script, *args = sys.argv[1:]
tools = Path(script).resolve().parents[3] / "core" / "tools"
sys.path.insert(0, str(tools))
import junitxml

if Path(junitxml.__file__).resolve() != tools / "junitxml.py":
    sys.exit("unexpected report reader location")


def read_report(path):
    try:
        root = junitxml.parse_junit(path)
    except (junitxml.BadReport, OSError) as error:
        return {"error": str(error)}
    except (ValueError, LookupError) as error:
        # ElementTree raises these directly for unsupported or unknown encodings.
        return {"error": f"malformed XML: {error}"}
    return {"cases": list(junitxml.cases(root))}


if args[0] == "--read-report":
    json.dump(read_report(args[1]), sys.stdout)
    sys.exit(0)

pkg, which, *reports = args
path = os.path.join(pkg, "evidence", "determinism.json")
# Only a targeted rerun needs to merge the other branches' previous results.
det = json.load(open(path)) if which != "all" and os.path.exists(path) else {}
by_branch = {}
for branch, report in zip(reports[::2], reports[1::2]):
    by_branch.setdefault(branch, []).append(report)
for b, runs in by_branch.items():
    tests = {}
    for i, r in enumerate(runs):
        if not r:
            continue
        result = read_report(r)
        if "error" in result:
            print("  %s run %d unusable: %s" % (b, i + 1, result["error"]))
            continue
        for name, okc in result["cases"]:
            tests.setdefault(name, [None] * len(runs))[i] = "passed" if okc else "failure"
    stable = sum(1 for v in tests.values() if all(s == "passed" for s in v))
    det[b] = {"runs": len(runs), "n_tests": len(tests), "all_pass": stable, "tests": tests}
    print("%s: runs=%d tests=%d pass-all-runs=%d" % (b, len(runs), len(tests), stable))
os.makedirs(os.path.dirname(path), exist_ok=True)
json.dump(det, open(path, "w"), indent=1, sort_keys=True)
PY
}

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  --read-report)
    [ "$#" -eq 2 ] || { usage >&2; exit 2; }
    read_reports "$@"
    ;;
esac

# env.sh 在**引擎**里（core/tools/），不在本脚本的目录里。
# 2026-11-28（04/primes i4 审计发现）：原先写的是同目录的 env.sh，那个文件不存在 ——
# `.` 失败后脚本没有 set -e，于是继续用**调用方继承来的环境**跑，并且照样打 PASS。
# 报错只出现在闸门输出的第一行（`.../arms/env.sh: No such file or directory`），很容易被当成噪声。
# 直接跑这个脚本（不经 run_gates.sh）时，它会在没有 $P/$CODE/$ADAPTER 的情况下运行。
. "${LOOM_CORE:-$(dirname "$(readlink -f "$0")")/../../../core}/tools/env.sh"
PKG=$(readlink -f "$1"); WHICH=$2; RUNS=${3:-3}
if [[ ! $RUNS =~ ^0*[1-9][0-9]*$ ]]; then
  echo "runs must be a positive integer" >&2
  exit 2
fi
IID=$(ls "$PKG/tasks" | head -1)
tests_dir=$PKG/tasks/$IID/tests
if [ "$WHICH" = all ]; then
  sources=()
  for SRC in "$tests_dir"/*; do
    [ -d "$SRC" ] && sources+=("$SRC")
  done
  if [ "${#sources[@]}" -eq 0 ]; then
    echo "no test branches in $tests_dir" >&2
    exit 2
  fi
else
  case "$WHICH" in
    ""|.|..|*/*) echo "expected a branch name, got '$WHICH'" >&2; exit 2 ;;
  esac
  sources=("$tests_dir/$WHICH")
fi
# Check the entire selection before replacing any previous run evidence.
for SRC in ${sources[@]+"${sources[@]}"}; do
  if [ ! -f "$SRC/eval/run.sh" ]; then
    echo "no $SRC/eval/run.sh" >&2
    exit 2
  fi
done
IMG=$LOOM_ORG/$(echo "$IID" | sed 's/__/_1776_/'):task_cleanroom_v6
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "image $IMG not built"; exit 2; }

# A failed exec may leave the copied branch untouched. Never seed it with a prior report.
copy_branch() (
  local src=$1 dest=$2 stage
  if [[ -e "$src/eval/results.xml" || -L "$src/eval/results.xml" ]]; then
    stage=$(mktemp -d) || exit 1
    trap 'rm -rf -- "$stage"' EXIT
    set -o pipefail
    tar -C "$src" --exclude=./eval/results.xml -cf - . | tar -C "$stage" -xf - || exit 1
    src=$stage
  fi
  docker cp "$src/." "$dest"
)

# Older runs could leave a directory at the final path. Move it aside intact.
clear_report() {
  local path=$1 saved
  if [[ -d "$path" && ! -L "$path" ]]; then
    saved=$(mktemp -d "${path%/*}/.invalid-report-XXXXXXXX") || return 1
    mv -- "$path" "$saved/"
  else
    rm -f -- "$path"
  fi
}

# Keep directory copies, symlinks and partial files out of the published evidence.
copy_report() (
  local container=$1 path=$2 branch=$3 stage incoming
  stage=$(mktemp -d "${path%/*}/.incoming-XXXXXXXX") || exit 1
  trap 'rm -rf -- "$stage"' EXIT
  incoming=$stage/$branch/${path##*/}
  mkdir -- "$stage/$branch" || exit 1
  docker cp "$container:/workspace/eval/results.xml" "$incoming" 2>/dev/null &&
    [[ -f "$incoming" && ! -L "$incoming" ]] &&
    mv -T -- "$incoming" "$path"
)

# One (branch, report) pair per planned run, with an empty path for a failed copy.
reports=()
for SRC in ${sources[@]+"${sources[@]}"}; do
  b=${SRC##*/}
  OUT=$PKG/evidence/gold-runs/$b; mkdir -p "$OUT"
  for i in $(seq 1 "$RUNS"); do
    C=loom-${LINE_ID:-x}-rb-$b-$i-$$
    reports+=("$b" "")
    report=$OUT/run$i.xml
    if ! clear_report "$report"; then
      echo "run $i: cannot clear previous report" > "$OUT/run$i.log"
      continue
    fi
    if ! docker run -d --name "$C" --network none --cpus 8 -e PYTEST_XDIST_AUTO_NUM_WORKERS=8 "$IMG" sleep infinity >/dev/null; then
      echo "run $i: container start failed" > "$OUT/run$i.log"
      continue
    fi
    if ! copy_branch "$SRC" "$C:/workspace/"; then
      echo "run $i: branch copy failed" > "$OUT/run$i.log"
    else
      # A failing test can still produce a complete report.
      docker exec "$C" bash -c "cd /workspace && rm -f eval/results.xml && sed -i 's/--timeout-method=thread/--timeout-method=signal/g' eval/run.sh && chmod +x eval/run.sh && ./eval/run.sh" > "$OUT/run$i.log" 2>&1
      if copy_report "$C" "$report" "$b"; then
        reports[${#reports[@]}-1]=$report
      else
        echo "run $i: no results.xml" >> "$OUT/run$i.log"
      fi
    fi
    docker rm -f "$C" >/dev/null
  done
done
read_reports "$PKG" "$WHICH" ${reports[@]+"${reports[@]}"}
