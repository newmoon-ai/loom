#!/bin/bash
# Keep the adapter entry point and the coordinator on the same measurement path.
set -eu
base=$(dirname "$(readlink -f "$0")")
core=${CODE:-${LOOM_CORE:-$base/../../../core}}
exec "${LOOM_PY:-python3}" -B "$core/tools/run_arms.py" "$@"
