#!/usr/bin/env bash
# Replay only the examples shipped in this checkout, using three fresh containers.
set -euo pipefail
umask 077
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
out=${1:?Choose a new output directory}
python3 -IB "$here/demo.py" "$out"
cd -- "$out"
tar -xpf task.tar
args=()
if [[ -n ${LOOM_DEMO_BASE:-} ]]; then
    # An offline host can reuse the pinned linux/amd64 image under its local name.
    expected=$(python3 -IB - "$here/../../tools/p19-extra-bases.json" <<'PY'
import json, sys
from pathlib import Path
print(json.loads(Path(sys.argv[1]).read_bytes())["python"]["config"]["digest"])
PY
    )
    test "$(docker image inspect "$LOOM_DEMO_BASE" --format '{{.Id}}')" = "$expected"
    args=(--build-arg "TOOLCHAIN_BASE=$LOOM_DEMO_BASE")
fi
docker build --platform=linux/amd64 --network=none --pull=false --iidfile image.id \
    ${args[@]+"${args[@]}"} pkg/environment
image=$(cat image.id)
for role in starter partial reference
do
    (
        cid=$(docker run --network=none --platform=linux/amd64 --pull=never --init \
            --cpus=1 --memory=1g --pids-limit=96 --security-opt=no-new-privileges -d "$image")
        trap 'docker rm -f "$cid" >/dev/null' EXIT
        docker exec --user 2000:2000 "$cid" sh -ec '
            test ! -e /tests
            test ! -e /solution
            test "$(id -u)" = 2000
            test -z "$(git remote)"
            test -z "$(git status --porcelain --ignored)"
            test "$(echo /sys/class/net/*/ifindex)" = /sys/class/net/lo/ifindex
        '
        case "$role" in
            reference)
                docker cp pkg/solution "$cid:/solution"
                docker exec --user root "$cid" /bin/sh /solution/solve.sh ;;
            partial)
                docker exec --user 2000:2000 -i "$cid" sh -ec 'cat > /workspace/choose.py' < "$here/partial.py" ;;
        esac
        docker cp pkg/tests "$cid:/tests"
        if ! docker exec --user root "$cid" bash /tests/test.sh; then
            docker cp "$cid:/logs/verifier" "$role" || true
            exit 1
        fi
        docker cp "$cid:/logs/verifier" "$role"
        python3 -IB - "$role" <<'PY'
import json, sys
from pathlib import Path
folder = Path(sys.argv[1])
tests = json.loads((folder / "ctrf.json").read_bytes())["results"]["tests"]
expected = json.loads(Path("results.json").read_bytes())["controls"][folder.name]
passed = {test["name"]: test["status"] == "passed" for test in tests}
reward = int((folder / "reward.txt").read_text())
if (any(test["status"] not in ("passed", "failed") for test in tests)
        or len(passed) != len(tests) or passed != expected["cases"]
        or reward != expected["reward"]):
    raise SystemExit(f"Results differ for {folder}")
print(f"Docker {folder} {sum(passed.values())}/{len(tests)} reward {reward}")
PY
    )
done
