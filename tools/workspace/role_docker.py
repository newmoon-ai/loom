"""Narrow Docker inventory queries by P19 roles on shared workstations.

Install only in the registered lane bin directory. This is a latency guard,
not a security boundary. Existing engine and station checks still apply.
"""
from pathlib import Path
import os
import shlex

SCRIPT = r"""#!/bin/bash
set -u
# Bound at installation to the same station wrapper the lane used previously.
station=@station@
case "${LOOM_P19_ROLE:-}" in
  author|reviewer)
    # Non-interactive tool shells can inherit a live control socket as stdin.
    # An input reader cannot make progress until it receives bytes. Only guard
    # disposable offline imports, never a pipe, file or terminal.
    if [[ ( "${1:-} ${2:-} ${3:-}" == 'run -i --rm' || "${1:-} ${2:-} ${3:-}" == 'run --rm -i' ) &&
          -S /proc/self/fd/0 && $# -ge 10 ]]; then
        program="${!#}"
        previous="${@: -2:1}"
        archive_read='^[[:space:]]*(mkdir[[:blank:]]+-p[[:blank:]]+[/a-zA-Z0-9._ -]+[[:blank:]]*&&[[:blank:]]*)?tar[[:blank:]]+-C[[:blank:]]+/tmp(/[a-zA-Z0-9._/-]+)?[[:blank:]]+-xf[[:blank:]]+[-][[:blank:]]*($|[[:cntrl:]])'
        # A plain copy followed by cat > /tmp/... still requires stdin.
        # Exclude explicit redirects, pipelines, heredocs and compound input.
        to_file='^[[:space:]]*(mkdir[[:blank:]]+-p[[:blank:]]+/tmp/[a-zA-Z0-9._/-]+[[:blank:]]*&&[[:blank:]]*)?(cp[[:blank:]]+-a[[:blank:]]+/workspace/\.[[:blank:]]+/tmp/[a-zA-Z0-9._/-]+[[:blank:]]*&&[[:blank:]]*)?cat[[:blank:]]*>[[:blank:]]*/tmp/[a-zA-Z0-9._/-]+[[:blank:]]*($|&&|;|[[:cntrl:]])'
        if [[ "$previous" =~ ^-(c|uc|ec|euc)$ &&
              ( "$program" =~ $archive_read || ( "$program" =~ $to_file && "$program" != *'<'* ) ) &&
              ( "${4} ${5}" == '--network none' || "${4} ${5} ${6}" == '--pull=never --network none' ) &&
              "${@: -5:1}" == --entrypoint && "${@: -4:1}" == /bin/sh ]]; then
            # Poll without consuming even the first byte. A normal archive
            # piped from another program bypasses this branch altogether.
            for ((tick=0;tick<30;tick++)); do
                if read -r -t 0; then break; fi
                sleep 1
            done
            if ! read -r -t 0; then
                if [[ "$program" =~ $to_file ]]; then
                    printf '%s\n' 'No input arrived for cat. Redirect the intended file into docker run -i or supply a pipe. The container has not started.' >&2
                else
                    printf '%s\n' 'No archive arrived on the inherited socket. Supply the tar stream through a pipe or redirect a local archive into docker run -i. The container has not started.' >&2
                fi
                exit 64
            fi
        fi
    fi
    case "${1:-} ${2:-}" in
      "system df") category=capacity ;;
      "stats "*|"container stats")
        category=stats
        skip=0
        start=1
        [[ "$1" == container ]] && start=2
        for arg in "$@"; do
            if (( start )); then start=$((start-1)); continue; fi
            if (( skip )); then skip=0; continue; fi
            case "$arg" in
                --format) skip=1 ;;
                --help|-h) category=other; break ;;
                -*) ;;
                ?*) category=other; break ;;
            esac
        done
        ;;
      "volume ls"|"volume list"|"container ls"|"container list"|"container ps"|"ps "*)
        category=list ;;
      *) category=other ;;
    esac
    found=0
    prev=
    for k in "$@"; do
        case "$k" in
            --help|-h) category=other ;;
            --filter=?*=?*|-f=?*=?*|-f?*=?*) found=1 ;;
            ?*=?*) if [[ "$prev" == --filter || "$prev" == -f ]]; then found=1; fi ;;
        esac
        prev=$k
    done
    if [[ "$category" == capacity || "$category" == stats || ( "$category" == list && "$found" == 0 ) ]]; then
        printf '%s\n' 'P19 shared host. A machine-wide Docker inventory can block other builds. Use df -P . for free space, check this task’s own records, or target its container by exact ID or a specific name/label filter. Do not retry the global query.' >&2
        exit 64
    fi
    ;;
esac
exec "$station" "$@"
"""


def render(executable: Path) -> str:
    if (not executable.is_absolute() or executable.resolve(strict=True) != executable or
            not executable.is_file() or not os.access(executable, os.X_OK) or
            any(ord(c) < 32 for c in str(executable))):
        raise ValueError('station wrapper must be an absolute regular executable')
    return SCRIPT.replace('@station@', shlex.quote(str(executable)))
