#!/usr/bin/env python3
"""grade_fresh.py <pkg_dir> <submission.tar.gz> [--arm NAME] [--out DIR] [--cpus N] [--timeout S]

Grade a submission the way the official evaluator does, with one difference that closes D10: the container that ran
`compile.sh` is DISCARDED. Only the executable it produced crosses into grading, and every test branch starts from
the original cleanroom image.

The official flow commits the compile container into the image used for grading, so a submission that runs as root
in compile.sh can replace pytest (or anything else) and the tampering survives into every branch. Measured on a
synthetic task: the official CLI scored such a submission 1.0 with all six tests failing in the log
(docs/EVIDENCE.md). Through this path the same submission scores 0.

Everything else follows the official semantics: /workspace wiped, submission extracted, ./executable deleted, files
whose sha256 is in eval_clean_hashes deleted, DNS blackholed for the build, 900 s for compile.sh, 3600 s per branch,
the branch blob streamed in, the stashed executable restored by hash, score = passed / active tests.

Writes <out>/<arm>.json in the shape arms/arms.sh uses, plus the per-branch JUnit XML and logs.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

import yaml

REPORT_READER = Path(__file__).resolve().with_name("run_branch.sh")
DOCKER = os.environ.get("LOOM_DOCKER", "docker")
WS = "/workspace"


def sh(*args, timeout=300, check=False):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError("%s -> rc=%d\n%s\n%s" % (" ".join(args[:4]), r.returncode, r.stdout[-2000:], r.stderr[-2000:]))
    return r


def dexec(cid, script, timeout=300, check=False):
    return sh(DOCKER, "exec", "-w", WS, cid, "bash", "-c", script, timeout=timeout, check=check)


def start(image, name, cpus):
    sh(DOCKER, "rm", "-f", name)
    sh(DOCKER, "run", "-d", "--name", name, "--network", "none", "--cpus", str(cpus),
       "-e", "PYTEST_XDIST_AUTO_NUM_WORKERS=%d" % cpus, "--entrypoint", "sleep", image, "infinity",
       timeout=300, check=True)
    return name


def copy_report(container, report):
    """Publish only a complete regular file, even if docker cp returns a directory."""
    try:
        report.unlink(missing_ok=True)
    except IsADirectoryError:
        # Preserve directories left at the report path by older runs.
        saved = Path(tempfile.mkdtemp(prefix=".invalid-report-", dir=report.parent))
        report.rename(saved / report.name)

    with tempfile.TemporaryDirectory(dir=report.parent) as stage:
        incoming = Path(stage) / report.name
        result = sh(DOCKER, "cp", f"{container}:{WS}/eval/results.xml", str(incoming))
        if result.returncode != 0 or incoming.is_symlink() or not incoming.is_file():
            return False
        incoming.replace(report)
        return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pkg")
    ap.add_argument("submission")
    ap.add_argument("--arm", default="submission")
    ap.add_argument("--out", default="")
    ap.add_argument("--cpus", type=int, default=8)
    ap.add_argument("--compile-timeout", type=int, default=900)
    ap.add_argument("--branch-timeout", type=int, default=3600)
    a = ap.parse_args()

    pkg = os.path.abspath(a.pkg)
    iid = sorted(os.listdir(os.path.join(pkg, "tasks")))[0]
    td = os.path.join(pkg, "tasks", iid)
    org = os.environ.get("LOOM_ORG", "Loom")
    image = "%s/%s:task_cleanroom_v6" % (org, iid.replace("__", "_1776_"))
    out = os.path.abspath(a.out or os.path.join(pkg, "evidence", "grade_fresh"))
    os.makedirs(out, exist_ok=True)
    ty = yaml.safe_load(open(os.path.join(td, "task.yaml")))
    clean = set(ty.get("eval_clean_hashes") or [])
    tj = json.load(open(os.path.join(td, "tests.json")))["branches"]
    active = set()
    for b, v in tj.items():
        if v.get("ignored"):
            continue
        ign = {t["name"] for t in v.get("ignored_tests", [])}
        active |= {"%s/%s" % (b, n) for n in v["tests"] if n not in ign}

    res = {"arm": a.arm, "iid": iid, "image": image, "active_tests": len(active), "path": "grade_fresh",
           "branches": {}, "log": []}
    tag = uuid.uuid4().hex[:8]
    exe_host = os.path.join(out, "%s-executable" % a.arm)

    # ---- phase 1: build in a container we throw away ----
    c = start(image, "loom-gf-compile-%s" % tag, a.cpus)
    try:
        t0 = time.time()
        dexec(c, "rm -rf %s/* %s/.[!.]* 2>/dev/null; true" % (WS, WS), check=False)
        sh(DOCKER, "cp", a.submission, "%s:/tmp/submission.tar.gz" % c, timeout=600, check=True)
        dexec(c, "tar xzf /tmp/submission.tar.gz -C %s && rm -f /tmp/submission.tar.gz" % WS, timeout=600, check=True)
        dexec(c, "rm -f ./executable")
        if clean:
            # the official evaluator deletes any file whose sha256 is a known reference hash, so a submission
            # cannot ship a copy of the reference program
            r = dexec(c, "find %s -type f -exec sha256sum {} + 2>/dev/null" % WS, timeout=600)
            victims = [ln.split("  ", 1)[1] for ln in r.stdout.splitlines() if ln.split("  ", 1)[0] in clean]
            if victims:
                dexec(c, "rm -f %s" % " ".join("'%s'" % v for v in victims))
                res["log"].append({"step": "remove_hashed_files", "removed": victims})
        dexec(c, "cp /etc/resolv.conf /tmp/resolv.bak; printf 'nameserver 0.0.0.0\\n' > /etc/resolv.conf")
        # A failing compiler is a measured zero. A broken Docker exec or timeout service
        # is a failed measurement. Return the compiler status separately from docker's.
        if not (0 < a.compile_timeout <= 900):
            raise ValueError("invalid compile timeout")
        cmd = ('command -v timeout >/dev/null || exit 125; '
               'if [ ! -L ./compile.sh ] && [ -f ./compile.sh ]; then '
               'timeout --kill-after=3 %d bash compile.sh; status=$?; '
               'else status=126; fi; printf "\\nLOOM_BUILD=%%s\\n" "$status"') % a.compile_timeout
        rc = dexec(c, cmd, timeout=a.compile_timeout + 45, check=True)
        text, sep, end = rc.stdout.rpartition("\nLOOM_BUILD=")
        if not sep or not end.strip().isdigit() or int(end) > 255:
            raise RuntimeError("unmeasured compiler status")
        status = int(end)
        res["log"].append({"step": "compile", "returncode": status, "secs": round(time.time() - t0, 1),
                           "output": (text + rc.stderr)[-4000:]})
        def build_zero(reason):
            res.update(error_code=reason, score=0.0, passed=0)
            with open(os.path.join(out, "%s.json" % a.arm), "w") as file:
                json.dump(res, file, indent=1)
            print("%s: score=0.0 (%s)" % (a.arm, reason))
            return 0
        if status != 0:
            return build_zero("compile_failed")
        probe = ('if [ ! -L ./executable ] && [ -f ./executable ]; '
                 'then stat -c "%h %s %f" -- ./executable; else echo missing; fi')
        raw = dexec(c, probe, check=True).stdout.strip()
        if raw == "missing":
            return build_zero("no_executable")
        links, size, mode = raw.split()
        if int(links) != 1 or not 0 < int(size) <= 512 << 20 or not int(mode, 16) & 0o111:
            return build_zero("no_executable")
        with tempfile.TemporaryDirectory(prefix=".build-", dir=out) as isolated:
            fresh = Path(isolated) / "program"
            sh(DOCKER, "cp", "%s:%s/executable" % (c, WS), str(fresh), timeout=600, check=True)
            st = fresh.lstat()
            if (fresh.is_symlink() or not fresh.is_file() or st.st_nlink != 1
                    or not st.st_mode & 0o111 or st.st_size != int(size)):
                return build_zero("no_executable")
            fresh.replace(exe_host)
        res["executable_hash"] = hashlib.sha256(open(exe_host, "rb").read()).hexdigest()
    finally:
        sh(DOCKER, "rm", "-f", c)

    # A build whose output is byte-identical to the reference is RECORDED, never scored zero: a faithful
    # reimplementation compiled with the image's own toolchain can legitimately reproduce it byte for byte, and the
    # oracle arm does exactly that. (Measured: this check, when it zeroed the score, failed the oracle.) Shipping a
    # copy of the reference is what the pre-compile hash sweep above deletes; smuggling it in encoded form and
    # decoding it in compile.sh defeats both, here and in the official flow, so an auditor looks at this flag.
    res["executable_matches_reference"] = res["executable_hash"] in clean

    # ---- phase 2: every branch in a fresh container from the ORIGINAL image ----
    passed = set()
    for b in sorted(tj):
        blob = os.path.join(pkg, "blobs", iid, "tests", b + ".tar.gz")
        bc = start(image, "loom-gf-%s-%s" % (b, tag), a.cpus)
        try:
            dexec(bc, "rm -rf %s/* %s/.[!.]* 2>/dev/null; true" % (WS, WS), check=False)
            sh(DOCKER, "cp", blob, "%s:/tmp/b.tar.gz" % bc, timeout=600, check=True)
            dexec(bc, "tar xzf /tmp/b.tar.gz -C %s && rm -f /tmp/b.tar.gz" % WS, timeout=600, check=True)
            sh(DOCKER, "cp", exe_host, "%s:%s/executable" % (bc, WS), timeout=600, check=True)
            dexec(bc, "chmod 0755 ./executable && sha256sum ./executable", check=True)
            dexec(bc, "rm -f eval/results.xml results.xml; "
                      "test -f eval/run.sh && sed -i 's/--timeout-method=thread/--timeout-method=signal/g' eval/run.sh || true")
            t0 = time.time()
            r = dexec(bc, "chmod +x ./eval/run.sh && ./eval/run.sh", timeout=a.branch_timeout)
            report = Path(out) / f"{a.arm}-{b}.xml"
            if report.parent != Path(out):
                raise ValueError("expected a report name within the grade output directory")
            report.with_suffix(".log").write_text(r.stdout + r.stderr)
            copied = copy_report(bc, report)
            entry = {"returncode": r.returncode, "secs": round(time.time() - t0, 1)}
            if not copied:
                entry["error"] = "no results.xml"
            else:
                result = json.loads(subprocess.check_output(
                    ["bash", REPORT_READER, "--read-report", report],
                    env={"LOOM_PY": sys.executable}, timeout=300,
                ))
                if "error" in result:
                    entry["error"] = result["error"]
                else:
                    entry["cases"] = len(result["cases"])
                    for name, ok in result["cases"]:
                        if ok:
                            passed.add("%s/%s" % (b, name))
            res["branches"][b] = entry
        finally:
            sh(DOCKER, "rm", "-f", bc)

    hit = passed & active
    res["passed"] = len(hit)
    res["score"] = round(len(hit) / len(active), 4) if active else None
    res["passed_names_sample"] = sorted(hit)[:20]
    json.dump(res, open(os.path.join(out, "%s.json" % a.arm), "w"), indent=1)
    print("%s: score=%s (%d/%d active) branches=%s" % (a.arm, res["score"], len(hit), len(active),
          {b: v.get("cases", v.get("error")) for b, v in res["branches"].items()}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
