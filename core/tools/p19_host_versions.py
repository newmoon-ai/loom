"""Read-only CLI checks for the P19 operator's line scope.

Call check_versions(probe_env) *inside* the applied scope, before exec.
The scope supplies its existing minimal environment and records success
only after both commands pass. Neither command consumes the role prompt.
"""
import shutil
import subprocess as sp
import sys


def check_versions(env):
    for argv in (["harbor", "--version"], ["docker", "compose", "version"]):
        if not shutil.which(argv[0], path=env["PATH"]):
            raise SystemExit("infra_preflight_failed missing " + argv[0])
        for attempts, seconds in enumerate((45, 90), 1):
            try:
                result = sp.run(argv, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.PIPE,
                                env=env, timeout=seconds)
            except (OSError, sp.TimeoutExpired) as exc:
                if isinstance(exc, sp.TimeoutExpired) and attempts == 1:
                    print("infra_preflight_timeout", argv[0], "version only, retry once",
                          file=sys.stderr, flush=True)
                    continue
                raise SystemExit("infra_preflight_failed " + argv[0] + " " + type(exc).__name__)
            if result.returncode or not result.stdout.strip():
                raise SystemExit("infra_preflight_failed " + argv[0] + " rc=" + str(result.returncode))
            break
